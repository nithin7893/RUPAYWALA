"""Subscription activation, renewal and reporting.

Activation is the only place a subscription is created. It always uses an
immutable plan version snapshot so the customer keeps the exact terms that were
quoted when the payment intent was created, even if an administrator edits the
plan while verification is pending.
"""

import logging
from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.plan_version import SubscriptionPlanVersion
from app.models.subscription_plan import SubscriptionPlan
from app.models.user import User
from app.models.user_subscription import SubscriptionStatus, UserSubscription
from app.services import plan_admin_service
from app.services.entitlement_service import (
    authorize_service,
    entitlements_for_plan,
    entitlements_from_configuration,
)
from app.services.visit_service import VisitService

logger = logging.getLogger(__name__)


def plan_entitlements(plan: SubscriptionPlan) -> dict:
    """Return the server-authoritative benefits for a plan.

    Kept as a compatibility helper: the implementation lives in the central
    entitlement engine so there is one authority for every caller.
    """
    return entitlements_for_plan(plan)


def _snapshot_value(config: dict, plan: SubscriptionPlan, key: str, fallback=None):
    value = config.get(key)
    if value is None:
        return getattr(plan, key, fallback)
    return value


class SubscriptionService:
    @staticmethod
    def get_plan(db: Session, plan_id: int) -> SubscriptionPlan:
        plan = db.get(SubscriptionPlan, plan_id)
        if (
            plan is None
            or not plan.is_active
            or plan.is_archived
            or not plan.is_published
        ):
            raise HTTPException(status_code=404, detail="This plan is not available")
        if (plan.plan_type or "individual") == "family" and plan.max_family_members is None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "This family plan is not available until an administrator "
                    "configures its member limit."
                ),
            )
        return plan

    @staticmethod
    def authorize_request(
        db: Session,
        user_id: int,
        service_code: str | None,
        *,
        service_type_id: int | None = None,
        family_member_id: int | None = None,
    ) -> tuple[UserSubscription, bool]:
        """Authorise a service through the central entitlement engine.

        The subscription row is locked while the usage limit and visit balance
        are counted and checked, so two concurrent requests cannot both squeeze
        past a shared per-service limit. Returns the active subscription and
        whether this request consumes a doorstep visit. Raises a customer-safe
        403 otherwise.
        """
        subscription = VisitService.get_active_subscription(db, user_id, for_update=True)
        if subscription is None:
            raise HTTPException(
                status_code=403, detail="Choose an active subscription to request a service."
            )
        decision = authorize_service(
            db,
            subscription,
            service_code,
            service_type_id=service_type_id,
            family_member_id=family_member_id,
        )
        return subscription, decision.consumes_visit

    @staticmethod
    def current(db: Session, user_id: int) -> UserSubscription | None:
        """Return the current period, or the latest period if none is current."""
        today = date.today()
        active = (
            db.query(UserSubscription)
            .filter(
                UserSubscription.user_id == user_id,
                UserSubscription.status == SubscriptionStatus.active,
                (UserSubscription.start_date.is_(None) | (UserSubscription.start_date <= today)),
                (UserSubscription.end_date.is_(None) | (UserSubscription.end_date >= today)),
            )
            .order_by(
                UserSubscription.end_date.desc().nullslast(),
                UserSubscription.id.desc(),
            )
            .first()
        )
        if active is not None:
            return active
        return (
            db.query(UserSubscription)
            .filter(UserSubscription.user_id == user_id)
            .order_by(UserSubscription.end_date.desc().nullslast(), UserSubscription.id.desc())
            .first()
        )

    @staticmethod
    def activate_for_payment(
        db: Session,
        *,
        user: User,
        plan: SubscriptionPlan,
        payment_id: int,
        number_of_policies: int = 0,
        number_of_persons: int = 0,
        version: SubscriptionPlanVersion | None = None,
        payment=None,
    ) -> UserSubscription:
        """Activate (or extend) a subscription after a successful payment.

        The plan version is resolved from the payment first. Direct internal
        callers may pass ``version`` explicitly; otherwise the current version is
        materialised lazily. Existing subscriptions are never modified.
        """
        if version is None and payment is not None:
            version = plan_admin_service.version_for_payment(db, payment)
            if version is None:
                # A legacy payment that was never bound to an immutable version
                # must not silently inherit today's terms at verification time.
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "This payment is not bound to an immutable plan version. "
                        "Its original terms cannot be proven; re-quote it or let it "
                        "expire before collecting payment again."
                    ),
                )
        if version is None:
            version = plan_admin_service.ensure_current_version(
                db,
                plan,
                change_summary="Materialised at purchase",
            )

        config = version.snapshot if isinstance(version.snapshot, dict) else {}
        entitlements = entitlements_from_configuration(config)

        today = date.today()
        existing_period = (
            db.query(UserSubscription)
            .filter(
                UserSubscription.user_id == user.id,
                UserSubscription.status.in_(
                    [SubscriptionStatus.active, SubscriptionStatus.expired]
                ),
            )
            .order_by(UserSubscription.end_date.desc().nullslast(), UserSubscription.id.desc())
            .with_for_update()
            .first()
        )

        unlimited = bool(entitlements.get("unlimited_visits"))
        visits = 0
        if not unlimited:
            visits = int(entitlements.get("visits_included") or 0) + int(
                entitlements.get("additional_visits") or 0
            )

        validity_value = int(
            _snapshot_value(config, plan, "validity_value", plan.validity_days or 365) or 365
        )
        validity_unit = _snapshot_value(config, plan, "validity_unit", "days") or "days"

        next_start = today
        if existing_period is not None and existing_period.end_date is not None:
            if existing_period.end_date >= today:
                next_start = existing_period.end_date + timedelta(days=1)

        try:
            end_date = plan_admin_service.compute_validity_end(
                next_start, validity_value, validity_unit
            )
        except ValueError:
            end_date = next_start + timedelta(days=int(plan.validity_days or 365) - 1)

        plan_name = config.get("plan_name") or plan.plan_name
        price = config.get("price")
        if price is None:
            price = plan.price
        currency = config.get("currency") or plan.currency or "INR"

        subscription = UserSubscription(
            user_id=user.id,
            plan_id=plan.id,
            plan_version_id=version.id,
            payment_id=payment_id,
            plan_name_snapshot=plan_name,
            price_snapshot=Decimal(str(price)) if price is not None else None,
            entitlements_snapshot=entitlements,
            total_visits=0,
            used_visits=0,
            unlimited_visits=unlimited,
            start_date=next_start,
            end_date=end_date,
            status=SubscriptionStatus.active,
            activated_at=datetime.utcnow(),
            number_of_policies=(
                number_of_policies
                or entitlements.get("max_policies")
                or plan.max_policies
                or 0
            ),
            number_of_persons=(
                number_of_persons
                or entitlements.get("max_family_members")
                or plan.max_family_members
                or 0
            ),
        )
        db.add(subscription)
        db.flush()
        note = (
            f"Plan {'renewed' if existing_period else 'activated'}: {plan_name} "
            f"(v{version.version_number}, {currency})"
        )

        if visits:
            VisitService.allocate(db, subscription, visits, note=note)

        db.flush()
        logger.info(
            "Subscription %s active for user %s until %s with %s visits%s",
            subscription.id,
            user.id,
            subscription.end_date,
            subscription.total_visits,
            " (unlimited)" if unlimited else "",
        )
        return subscription

    @staticmethod
    def expire_lapsed(db: Session) -> int:
        today = date.today()
        rows = (
            db.query(UserSubscription)
            .filter(
                UserSubscription.status == SubscriptionStatus.active,
                UserSubscription.end_date < today,
            )
            .all()
        )
        for row in rows:
            row.status = SubscriptionStatus.expired
        db.flush()
        return len(rows)

    @staticmethod
    def cancel(db: Session, subscription_id: int, actor_user_id: int) -> UserSubscription:
        subscription = (
            db.query(UserSubscription)
            .filter(UserSubscription.id == subscription_id)
            .with_for_update()
            .first()
        )
        if subscription is None:
            raise HTTPException(status_code=404, detail="Subscription not found")
        if subscription.status == SubscriptionStatus.cancelled:
            raise HTTPException(status_code=409, detail="Subscription is already cancelled")
        subscription.status = SubscriptionStatus.cancelled
        subscription.cancelled_at = datetime.utcnow()
        db.flush()
        return subscription
