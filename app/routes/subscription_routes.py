"""
Subscription endpoints.

Activation is impossible without a verified payment: ``/subscribe`` was removed
and the only way to gain visits is to pay for a plan and have an admin verify the
payment. ``/visits/balance`` is what the app shows on the home screen.

Phase 3 adds a dynamic customer catalogue, an eligibility summary and safe family
membership management. Catalogue browsing is always allowed; requesting a
service is not, and the API says so explicitly instead of hiding the catalogue.
"""

import logging
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.customer_profile import CustomerProfile
from app.models.payment import Payment, PaymentStatus
from app.models.subscription_family_member import SubscriptionFamilyMember
from app.models.subscription_plan import SubscriptionPlan
from app.models.user import User
from app.models.user_subscription import UserSubscription
from app.schemas.subscription_schema import (
    FamilyMemberCreate,
    FamilyMemberResponse,
    PlanResponse,
    SubscriptionResponse,
    VisitBalanceResponse,
    VisitHistoryEntry,
)
from app.services import plan_admin_service
from app.services.entitlement_service import (
    eligibility_summary,
    entitlements_for_subscription,
)
from app.services.payment_service import PaymentService
from app.services.subscription_service import SubscriptionService, plan_entitlements
from app.services.visit_service import VisitService
from app.utils.dependencies import customer_required

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/subscriptions", tags=["Subscriptions"])


def _published_query(db: Session):
    return db.query(SubscriptionPlan).filter(
        SubscriptionPlan.is_active.is_(True),
        SubscriptionPlan.is_published.is_(True),
        SubscriptionPlan.is_archived.is_(False),
        # Defense in depth: NULL means "unconfigured", not "unlimited". Even if
        # inconsistent data flags such a family plan as published, it must never
        # appear as a sellable option in the customer catalogue.
        or_(
            SubscriptionPlan.plan_type.is_(None),
            SubscriptionPlan.plan_type != "family",
            SubscriptionPlan.max_family_members.is_not(None),
        ),
    )


@router.get("/catalogue")
def customer_catalogue(
    db: Session = Depends(get_db), current_user: User = Depends(customer_required)
):
    """Every published plan, browseable even without an active subscription."""
    plans = (
        _published_query(db)
        .order_by(SubscriptionPlan.sort_order, SubscriptionPlan.price, SubscriptionPlan.id)
        .all()
    )
    active = VisitService.get_active_subscription(db, current_user.id)
    summary = eligibility_summary(active)
    return {
        "plans": [plan_admin_service.customer_catalogue_entry(db, plan) for plan in plans],
        "eligibility": summary,
        "browse_only": not summary["eligible"],
        "prompt": (
            None
            if summary["eligible"]
            else "Choose a plan and complete payment to request doorstep services."
        ),
    }


@router.get("/plans", response_model=list[PlanResponse])
def list_plans(db: Session = Depends(get_db), _: User = Depends(customer_required)):
    return (
        _published_query(db)
        .order_by(SubscriptionPlan.sort_order, SubscriptionPlan.price)
        .all()
    )


@router.get("/plans/{plan_id}", response_model=PlanResponse)
def get_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(customer_required),
):
    return SubscriptionService.get_plan(db, plan_id)


@router.get("/pricing-info")
def pricing_info(db: Session = Depends(get_db), _: User = Depends(customer_required)):
    """The distance/charge rules customers are told about, from the database."""
    from app.services.pricing_service import get_pricing_config

    config = get_pricing_config(db)
    return {
        "threshold_km": config.threshold_km,
        "charge_per_km": config.charge_per_km,
        "tax_percent": config.tax_percent,
        "round_trip_factor": config.round_trip_factor,
        "message": (
            f"Up to {config.threshold_km:g} km is included in your plan. Beyond that, "
            f"Rs {config.charge_per_km:g} per km is charged for the return trip "
            f"(x{config.round_trip_factor:g}), plus {config.tax_percent:g}% tax."
        ),
    }


@router.get("/eligibility")
def my_eligibility(
    db: Session = Depends(get_db), current_user: User = Depends(customer_required)
):
    """Explicit browse-only vs request-eligible state for the customer app."""
    subscription = VisitService.get_active_subscription(db, current_user.id)
    return eligibility_summary(subscription)


def _to_response(subscription: UserSubscription | None) -> SubscriptionResponse | None:
    if subscription is None:
        return None
    plan = subscription.plan
    days_remaining = None
    if subscription.end_date:
        days_remaining = max(0, (subscription.end_date - date.today()).days)
    entitlements = entitlements_for_subscription(subscription) if plan else {}
    return SubscriptionResponse(
        id=subscription.id,
        plan_id=subscription.plan_id,
        plan_version_id=subscription.plan_version_id,
        plan_name=subscription.plan_name_snapshot or (plan.plan_name if plan else None),
        price=(
            float(subscription.price_snapshot)
            if subscription.price_snapshot is not None
            else (float(plan.price) if plan else None)
        ),
        currency=entitlements.get("currency") or "INR",
        entitlements=entitlements,
        status=subscription.status.value,
        total_visits=subscription.total_visits or 0,
        used_visits=subscription.used_visits or 0,
        remaining_visits=subscription.remaining_visits,
        unlimited_visits=bool(subscription.unlimited_visits),
        start_date=subscription.start_date,
        end_date=subscription.end_date,
        days_remaining=days_remaining,
        number_of_policies=subscription.number_of_policies or 0,
        number_of_persons=subscription.number_of_persons or 0,
        activated_at=subscription.activated_at,
        created_at=subscription.created_at,
    )


@router.get("/my-subscription", response_model=SubscriptionResponse)
def my_subscription(
    db: Session = Depends(get_db), current_user: User = Depends(customer_required)
):
    subscription = SubscriptionService.current(db, current_user.id)
    if subscription is None:
        raise HTTPException(
            status_code=404, detail="You do not have a subscription yet. Choose a plan to begin."
        )
    return _to_response(subscription)


@router.get("/my-subscriptions", response_model=list[SubscriptionResponse])
def my_subscriptions(
    db: Session = Depends(get_db), current_user: User = Depends(customer_required)
):
    rows = (
        db.query(UserSubscription)
        .filter(UserSubscription.user_id == current_user.id)
        .order_by(desc(UserSubscription.id))
        .all()
    )
    return [_to_response(r) for r in rows]


@router.post("/subscribe")
def subscribe_placeholder():
    """Intentionally removed.

    A subscription is activated only after a payment is verified, so this
    endpoint can never grant visits for free. Use:
        POST /payments/create  { "plan_id": n }
        POST /payments/submit  { "txn_id": "...", "utr_number": "..." }
        POST /admin/payments/verify (admin)
    """
    raise HTTPException(
        status_code=410,
        detail=(
            "Direct subscription is no longer available. Complete a payment to activate "
            "your plan."
        ),
    )


# ======================================================================
# Visit balance
# ======================================================================
@router.get("/visits/balance", response_model=VisitBalanceResponse)
def visit_balance(
    db: Session = Depends(get_db), current_user: User = Depends(customer_required)
):
    balance = VisitService.get_balance(db, current_user.id)
    plan_name = None
    if balance.get("subscription_id"):
        subscription = db.get(UserSubscription, balance["subscription_id"])
        plan = subscription.plan if subscription else None
        plan_name = (
            subscription.plan_name_snapshot
            or (plan.plan_name if plan else None)
        )

    has_active = bool(balance["has_active_subscription"])
    unlimited = bool(balance.get("unlimited_visits"))
    remaining = balance["remaining_visits"]
    reason = None
    if not has_active:
        reason = "Choose a plan to start using our doorstep service."
    elif not unlimited and (remaining or 0) <= 0:
        reason = "You have used all the visits in your plan. Renew to request another service."

    return VisitBalanceResponse(
        has_active_subscription=has_active,
        subscription_id=balance["subscription_id"],
        plan_name=plan_name,
        total_visits=balance["total_visits"],
        used_visits=balance["used_visits"],
        remaining_visits=remaining,
        unlimited_visits=unlimited,
        start_date=balance["start_date"],
        end_date=balance["end_date"],
        status=balance["status"],
        can_request_service=has_active and (unlimited or (remaining or 0) > 0),
        reason=reason,
    )


@router.get("/entitlements")
def my_entitlements(
    db: Session = Depends(get_db), current_user: User = Depends(customer_required)
):
    subscription = VisitService.get_active_subscription(db, current_user.id)
    if subscription is None:
        return {
            "subscription_id": None,
            "entitlements": {},
            "unlimited_visits": False,
            "remaining_visits": 0,
        }
    return {
        "subscription_id": subscription.id,
        "plan_name": subscription.plan_name_snapshot
        or (subscription.plan.plan_name if subscription.plan else None),
        "entitlements": entitlements_for_subscription(subscription),
        "unlimited_visits": bool(subscription.unlimited_visits),
        "remaining_visits": subscription.remaining_visits,
    }


# ======================================================================
# Family membership
# ======================================================================
def _family_subscription(db: Session, user_id: int) -> UserSubscription:
    subscription = VisitService.get_active_subscription(db, user_id)
    if subscription is None:
        raise HTTPException(status_code=403, detail="An active subscription is required.")
    entitlements = entitlements_for_subscription(subscription)
    member_limit = entitlements.get("max_family_members")
    plan_type = entitlements.get("plan_type") or "individual"
    if member_limit is None:
        raise HTTPException(
            status_code=409,
            detail="The family member limit has not been configured by an administrator.",
        )
    if member_limit <= 1 or plan_type != "family":
        raise HTTPException(
            status_code=403, detail="Family membership is not included in this plan."
        )
    return subscription


def _active_family_rows(db: Session, subscription_id: int):
    query = (
        db.query(SubscriptionFamilyMember)
        .filter(
            SubscriptionFamilyMember.subscription_id == subscription_id,
            SubscriptionFamilyMember.is_active.is_(True),
        )
        .order_by(SubscriptionFamilyMember.id)
    )
    return query.all()


def _family_limits(subscription: UserSubscription) -> dict:
    entitlements = entitlements_for_subscription(subscription)
    return {
        "max_family_members": entitlements.get("max_family_members"),
        "max_adult_members": entitlements.get("max_adult_members"),
        "max_child_members": entitlements.get("max_child_members"),
        "family_visit_mode": entitlements.get("family_visit_mode") or "shared",
        "family_benefit_mode": entitlements.get("family_benefit_mode") or "shared",
        "plan_type": entitlements.get("plan_type") or "individual",
    }


@router.get("/family/summary")
def family_summary(
    db: Session = Depends(get_db), current_user: User = Depends(customer_required)
):
    subscription = _family_subscription(db, current_user.id)
    limits = _family_limits(subscription)
    members = _active_family_rows(db, subscription.id)
    profile = (
        db.query(CustomerProfile).filter(CustomerProfile.user_id == current_user.id).first()
    )
    adults = sum(1 for m in members if m.member_type == "adult")
    children = sum(1 for m in members if m.member_type == "child")
    max_members = limits["max_family_members"]
    return {
        "subscription_id": subscription.id,
        "plan_name": subscription.plan_name_snapshot,
        "primary_holder": {
            "user_id": current_user.id,
            "name": profile.full_name if profile else current_user.username,
            "phone_number": current_user.phone_number,
            "member_type": "adult",
        },
        "limits": limits,
        "counts": {
            "total_including_primary": 1 + len(members),
            "added_members": len(members),
            "adults_including_primary": 1 + adults,
            "children": children,
            "remaining_member_slots": (
                max(0, max_members - 1 - len(members)) if max_members is not None else None
            ),
        },
        "members": [
            {
                "id": m.id,
                "member_name": m.member_name,
                "relationship": m.relationship,
                "member_type": m.member_type,
                "date_of_birth": m.date_of_birth,
                "created_at": m.created_at,
            }
            for m in members
        ],
    }


@router.get("/family-members", response_model=list[FamilyMemberResponse])
def list_family_members(
    include_removed: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(customer_required),
):
    subscription = _family_subscription(db, current_user.id)
    query = db.query(SubscriptionFamilyMember).filter(
        SubscriptionFamilyMember.subscription_id == subscription.id
    )
    if not include_removed:
        query = query.filter(SubscriptionFamilyMember.is_active.is_(True))
    return query.order_by(SubscriptionFamilyMember.id).all()


@router.post(
    "/family-members",
    response_model=FamilyMemberResponse,
    status_code=201,
)
def add_family_member(
    payload: FamilyMemberCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(customer_required),
):
    subscription = _family_subscription(db, current_user.id)
    subscription = (
        db.query(UserSubscription)
        .filter(UserSubscription.id == subscription.id)
        .with_for_update()
        .first()
    )
    limits = _family_limits(subscription)
    member_limit = limits["max_family_members"]
    adult_limit = limits["max_adult_members"]
    child_limit = limits["max_child_members"]
    active_members = _active_family_rows(db, subscription.id)

    name = payload.member_name.strip()
    relationship = payload.relationship.strip()
    dob = payload.date_of_birth.isoformat() if payload.date_of_birth else ""
    identity_key = f"{name.casefold()}|{relationship.casefold()}|{dob}"

    existing = (
        db.query(SubscriptionFamilyMember)
        .filter(
            SubscriptionFamilyMember.subscription_id == subscription.id,
            SubscriptionFamilyMember.identity_key == identity_key,
        )
        .first()
    )
    if existing is not None and existing.is_active:
        raise HTTPException(status_code=409, detail="This family member is already added.")

    if len(active_members) + 2 > member_limit:
        raise HTTPException(
            status_code=409,
            detail=(
                f"This plan allows {member_limit} total family members, including "
                "the primary holder."
            ),
        )
    added_adults = sum(1 for m in active_members if m.member_type == "adult")
    added_children = sum(1 for m in active_members if m.member_type == "child")
    if payload.member_type == "adult" and adult_limit is not None:
        if added_adults + 2 > adult_limit:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"This plan allows {adult_limit} adults in total, including the "
                    "primary holder."
                ),
            )
    if payload.member_type == "child" and child_limit is not None:
        if added_children + 1 > child_limit:
            raise HTTPException(
                status_code=409,
                detail=f"This plan allows up to {child_limit} children.",
            )

    if existing is not None:
        # Reactivate the same identity row rather than creating a duplicate.
        existing.member_name = name
        existing.relationship = relationship
        existing.member_type = payload.member_type
        existing.date_of_birth = payload.date_of_birth
        existing.is_active = True
        existing.removed_at = None
        member = existing
    else:
        member = SubscriptionFamilyMember(
            subscription_id=subscription.id,
            member_name=name,
            relationship=relationship,
            member_type=payload.member_type,
            date_of_birth=payload.date_of_birth,
            identity_key=identity_key,
            is_active=True,
        )
        db.add(member)
    db.commit()
    db.refresh(member)
    return member


@router.delete("/family-members/{member_id}", status_code=204)
def remove_family_member(
    member_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(customer_required),
):
    """Soft-remove a member so request history and audit remain intact."""
    subscription = _family_subscription(db, current_user.id)
    member = (
        db.query(SubscriptionFamilyMember)
        .filter(
            SubscriptionFamilyMember.id == member_id,
            SubscriptionFamilyMember.subscription_id == subscription.id,
            SubscriptionFamilyMember.is_active.is_(True),
        )
        .with_for_update()
        .first()
    )
    if member is None:
        raise HTTPException(status_code=404, detail="Family member not found.")
    member.is_active = False
    member.removed_at = datetime.utcnow()
    db.commit()


def _lock_active_subscription(db: Session, user_id: int) -> UserSubscription:
    """Resolve the caller's family subscription and lock it for counting.

    ``add_family_member`` and ``restore_family_member`` use the same order (the
    subscription row first, then the member row) so concurrent membership
    changes serialise instead of racing or deadlocking.
    """
    subscription = _family_subscription(db, user_id)
    locked = (
        db.query(UserSubscription)
        .filter(UserSubscription.id == subscription.id)
        .populate_existing()
        .with_for_update()
        .first()
    )
    if locked is None:
        raise HTTPException(status_code=403, detail="An active subscription is required.")
    return locked


def _restore_family_member_locked(
    db: Session, *, subscription: UserSubscription, member_id: int
) -> SubscriptionFamilyMember:
    """Reactivate a removed member. The caller MUST hold the subscription lock."""
    member = (
        db.query(SubscriptionFamilyMember)
        .filter(
            SubscriptionFamilyMember.id == member_id,
            SubscriptionFamilyMember.subscription_id == subscription.id,
        )
        .with_for_update()
        .first()
    )
    if member is None:
        raise HTTPException(status_code=404, detail="Family member not found.")
    if member.is_active:
        # Already active: idempotent, and never creates a duplicate row.
        return member

    limits = _family_limits(subscription)
    member_limit = limits["max_family_members"]
    adult_limit = limits["max_adult_members"]
    child_limit = limits["max_child_members"]
    active_members = _active_family_rows(db, subscription.id)

    if member_limit is None:
        raise HTTPException(
            status_code=409,
            detail="The family member limit has not been configured by an administrator.",
        )
    if len(active_members) + 2 > member_limit:
        raise HTTPException(
            status_code=409,
            detail=(
                f"This plan allows {member_limit} total family members, including "
                "the primary holder."
            ),
        )

    added_adults = sum(1 for m in active_members if m.member_type == "adult")
    added_children = sum(1 for m in active_members if m.member_type == "child")
    if member.member_type == "adult" and adult_limit is not None:
        if added_adults + 2 > adult_limit:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"This plan allows {adult_limit} adults in total, including the "
                    "primary holder."
                ),
            )
    if member.member_type == "child" and child_limit is not None:
        if added_children + 1 > child_limit:
            raise HTTPException(
                status_code=409,
                detail=f"This plan allows up to {child_limit} children.",
            )

    member.is_active = True
    member.removed_at = None
    db.flush()
    return member


@router.post("/family-members/{member_id}/restore", response_model=FamilyMemberResponse)
def restore_family_member(
    member_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(customer_required),
):
    subscription = _lock_active_subscription(db, current_user.id)
    member = _restore_family_member_locked(
        db, subscription=subscription, member_id=member_id
    )
    db.commit()
    db.refresh(member)
    return member


@router.get("/visits/history", response_model=list[VisitHistoryEntry])
def visit_history(
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(customer_required),
):
    """The auditable ledger: every allocation, consumption and refund."""
    entries = VisitService.history(db, current_user.id, limit=min(limit, 200))
    return [VisitHistoryEntry(**entry) for entry in entries]


@router.get("/payments/summary")
def payments_summary(
    db: Session = Depends(get_db), current_user: User = Depends(customer_required)
):
    from sqlalchemy import func

    total = (
        db.query(func.coalesce(func.sum(Payment.amount), 0))
        .filter(
            Payment.user_id == current_user.id,
            Payment.status == PaymentStatus.success,
        )
        .scalar()
    )
    pending = (
        db.query(func.count(Payment.id))
        .filter(
            Payment.user_id == current_user.id,
            Payment.status == PaymentStatus.pending_verification,
        )
        .scalar()
    )
    return {"total_paid": float(total or 0), "awaiting_verification": int(pending or 0)}
