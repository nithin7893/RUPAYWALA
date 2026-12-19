"""Phase 3: dynamic plans, immutable versions, benefits and entitlements."""

from datetime import date

import pytest
from fastapi import HTTPException

from app.models.service_request import ServiceRequest
from app.models.subscription_plan import SubscriptionPlan
from app.models.user import User
from app.services import plan_admin_service
from app.services.entitlement_service import (
    eligibility_summary,
    entitlements_for_plan,
    resolve_service_entitlement,
)
from app.services.payment_service import PaymentService
from app.services.subscription_service import SubscriptionService, plan_entitlements
from app.utils.jwt_handler import create_access_token
from tests import factories as f


def _bearer(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token({'user_id': user.id})}"}


# ----------------------------------------------------------------------
# Validity arithmetic
# ----------------------------------------------------------------------
def test_validity_arithmetic_is_inclusive_for_days_months_and_years():
    assert plan_admin_service.compute_validity_end(date(2026, 1, 1), 1, "days") == date(
        2026, 1, 1
    )
    assert plan_admin_service.compute_validity_end(date(2026, 1, 1), 30, "days") == date(
        2026, 1, 30
    )
    # Month-end clamping: 31 Jan + 1 month -> 28/29 Feb, minus one day.
    assert plan_admin_service.compute_validity_end(date(2026, 1, 31), 1, "months") == date(
        2026, 2, 27
    )
    assert plan_admin_service.compute_validity_end(date(2024, 1, 31), 1, "months") == date(
        2024, 2, 28
    )
    assert plan_admin_service.compute_validity_end(date(2026, 1, 1), 1, "years") == date(
        2026, 12, 31
    )


# ----------------------------------------------------------------------
# Admin plan creation, benefits and services
# ----------------------------------------------------------------------
def test_admin_can_create_plan_with_typed_benefits_and_service_map(client, db):
    admin = f.make_admin(db)
    service = f.make_service_type(db, code="document_verification")

    response = client.post(
        "/admin/plans",
        headers=_bearer(admin),
        json={
            "plan_name": "Verifier",
            "price": 750,
            "visits_included": 2,
            "validity_value": 6,
            "validity_unit": "months",
            "is_published": True,
            "benefits": [
                {
                    "code": "document_verification",
                    "label": "Document verification",
                    "benefit_type": "operational",
                    "value": True,
                },
                {
                    "label": "Priority help desk",
                    "benefit_type": "display",
                    "value": "Monday to Saturday",
                },
            ],
            "services": [
                {
                    "service_type_id": service.id,
                    "included": True,
                    "consumes_visit": False,
                }
            ],
        },
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["is_published"] is True
    assert payload["validity_unit"] == "months"
    assert len(payload["benefits"]) == 2
    assert len(payload["services"]) == 1
    assert payload["current_version_number"] == 1

    # Unknown operational identifiers are rejected outright.
    rejected = client.post(
        f"/admin/plans/{payload['id']}/benefits",
        headers=_bearer(admin),
        json={
            "code": "free_everything",
            "label": "Free everything",
            "benefit_type": "operational",
            "value": True,
        },
    )
    assert rejected.status_code == 400


def test_display_benefit_text_never_grants_a_service(db):
    user = f.make_user(db)
    service = f.make_service_type(db, code="home_visit")
    plan = f.make_plan(db, visits_included=3)
    subscription = f.make_subscription(db, user, plan)
    subscription.entitlements_snapshot = {
        "visits_included": 3,
        "unlimited_visits": False,
        "display_benefits": ["Free home visits for everyone"],
        # Explicit map: home_visit is deliberately absent from the plan.
        "service_entitlements": {},
    }
    db.commit()

    # Empty mappings keep the legacy fallback; add a mapping for another code
    # to prove the map is authoritative and unmapped services are excluded.
    subscription.entitlements_snapshot = {
        "visits_included": 3,
        "unlimited_visits": False,
        "display_benefits": ["Free home visits for everyone"],
        "service_entitlements": {
            "document_verification": {
                "service_type_id": service.id,
                "included": True,
                "consumes_visit": False,
            }
        },
    }
    db.commit()

    decision = resolve_service_entitlement(
        db, subscription, "home_visit", service_type_id=service.id
    )
    assert decision.allowed is False
    assert decision.included is False


def test_service_usage_limit_is_enforced_per_subscription(db):
    user = f.make_user(db)
    service = f.make_service_type(db, code="claim_form_assistance")
    plan = f.make_plan(db, visits_included=3)
    subscription = f.make_subscription(db, user, plan)
    subscription.entitlements_snapshot = {
        "visits_included": 3,
        "unlimited_visits": False,
        "family_benefit_mode": "shared",
        "service_entitlements": {
            "claim_form_assistance": {
                "service_type_id": service.id,
                "included": True,
                "consumes_visit": False,
                "usage_limit": 1,
            }
        },
    }
    db.commit()

    f.make_request(db, user, service_type=service, subscription=subscription)

    decision = resolve_service_entitlement(
        db, subscription, "claim_form_assistance", service_type_id=service.id
    )
    assert decision.allowed is False
    assert decision.usage_remaining == 0
    assert "usage limit" in (decision.reason or "").lower()


# ----------------------------------------------------------------------
# Immutable versioning
# ----------------------------------------------------------------------
def test_editing_a_published_plan_creates_a_new_version_and_keeps_old_terms(db):
    plan = f.make_plan(db, price=1000, visits_included=3)
    plan_admin_service.ensure_current_version(db, plan, change_summary="first")
    db.commit()

    user = f.make_user(db)
    first_payment, _, _, _ = PaymentService.create_subscription_payment(
        db, user=user, plan_id=plan.id
    )
    first = SubscriptionService.activate_for_payment(
        db, user=user, plan=plan, payment_id=first_payment.id
    )
    db.commit()
    old_snapshot = dict(first.entitlements_snapshot)

    plan_admin_service.update_plan(db, plan.id, {"price": 1500}, actor_id=None)
    db.commit()
    db.refresh(plan)

    assert plan.current_version.version_number == 2
    db.refresh(first)
    assert first.entitlements_snapshot == old_snapshot
    assert float(first.price_snapshot) == 1000

    second_payment, _, _, _ = PaymentService.create_subscription_payment(
        db, user=user, plan_id=plan.id
    )
    second = SubscriptionService.activate_for_payment(
        db, user=user, plan=plan, payment_id=second_payment.id
    )
    assert float(second.price_snapshot) == 1500
    assert second.plan_version_id == plan.current_version_id


def test_payment_intent_binds_the_version_even_if_plan_is_edited_while_pending(db):
    plan = f.make_plan(db, price=1000, visits_included=2)
    plan_admin_service.ensure_current_version(db, plan, change_summary="first")
    db.commit()
    user = f.make_user(db)

    payment, _, _, _ = PaymentService.create_subscription_payment(
        db, user=user, plan_id=plan.id
    )
    bound_version = payment.plan_version_id
    assert bound_version is not None

    plan_admin_service.update_plan(db, plan.id, {"price": 2000}, actor_id=None)
    db.commit()

    subscription = SubscriptionService.activate_for_payment(
        db, user=user, plan=plan, payment_id=payment.id, payment=payment
    )
    db.refresh(payment)
    assert payment.plan_version_id == bound_version
    assert float(subscription.price_snapshot) == 1000


def test_version_materialisation_is_safe_under_concurrent_purchases(db):
    import threading

    from sqlalchemy.orm import sessionmaker

    from app.models.user import User as UserModel

    plan = f.make_plan(db)
    user_one = f.make_user(db)
    user_two = f.make_user(db)
    user_ids = (user_one.id, user_two.id)
    plan_id = plan.id

    bind = db.get_bind()
    WorkerSession = sessionmaker(
        bind=bind, autocommit=False, autoflush=False, expire_on_commit=False
    )
    barrier = threading.Barrier(2)
    results: list[tuple[str, str]] = []

    def worker(user_id: int):
        session = WorkerSession()
        try:
            local_user = session.get(UserModel, user_id)
            barrier.wait(timeout=10)
            payment, _, _, _ = PaymentService.create_subscription_payment(
                session, user=local_user, plan_id=plan_id
            )
            results.append(("ok", payment.txn_id))
        except Exception as exc:  # pragma: no cover - diagnostics
            session.rollback()
            results.append(("error", repr(exc)))
        finally:
            session.close()

    threads = [threading.Thread(target=worker, args=(uid,)) for uid in user_ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
        assert not thread.is_alive()

    assert [kind for kind, _ in results] == ["ok", "ok"], results
    db.refresh(plan)
    assert plan.current_version.version_number == 1


# ----------------------------------------------------------------------
# Unlimited visits
# ----------------------------------------------------------------------
def test_unlimited_visits_are_explicit_and_never_need_a_sentinel_balance(db):
    user = f.make_user(db)
    plan = f.make_plan(db, visits_included=0)
    plan.unlimited_visits = True
    db.commit()
    subscription = f.make_subscription(db, user, plan, total_visits=0)
    subscription.unlimited_visits = True
    subscription.entitlements_snapshot = plan_entitlements(plan)
    db.commit()

    assert subscription.remaining_visits is None
    summary = eligibility_summary(subscription)
    assert summary["eligible"] is True
    assert summary["unlimited_visits"] is True
    assert summary["remaining_visits"] is None

    _, visit_required = SubscriptionService.authorize_request(
        db, user.id, "home_visit"
    )
    assert visit_required is True


# ----------------------------------------------------------------------
# Customer catalogue and browse-only states
# ----------------------------------------------------------------------
def test_catalogue_is_browse_only_without_a_subscription(client, db):
    user = f.make_user(db)
    f.make_plan(db, plan_name="One", price=100)
    f.make_plan(db, plan_name="Two", price=200)

    response = client.get("/subscriptions/catalogue", headers=_bearer(user))
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["plans"]) == 2
    assert body["browse_only"] is True
    assert body["eligibility"]["eligible"] is False
    assert body["prompt"]


def test_archived_plan_is_hidden_from_the_customer_catalogue(client, db):
    user = f.make_user(db)
    visible = f.make_plan(db, plan_name="Visible", price=100)
    archived = f.make_plan(db, plan_name="Archived", price=200)
    archived.is_archived = True
    archived.is_published = False
    db.commit()

    response = client.get("/subscriptions/catalogue", headers=_bearer(user))
    assert response.status_code == 200, response.text
    names = [plan["plan_name"] for plan in response.json()["plans"]]
    assert names == ["Visible"]

    # Deactivation and archive never invalidate an existing subscription.
    plan_admin_service.set_active(db, visible.id, False, actor_id=None)
    db.commit()
    sub = f.make_subscription(db, user, visible)
    db.commit()
    assert sub.status.value == "active"


def test_service_catalogue_for_me_flags_included_and_available(client, db):
    user = f.make_user(db)
    plan = f.make_plan(db, visits_included=2)
    subscription = f.make_subscription(db, user, plan)
    subscription.entitlements_snapshot = plan_entitlements(plan)
    service = f.make_service_type(db, code="claim_form_assistance")
    db.commit()

    response = client.get("/service/catalogue/for-me", headers=_bearer(user))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["eligibility"]["eligible"] is True
    row = next(item for item in body["services"] if item["id"] == service.id)
    assert row["included"] is True
    assert row["available"] is True


# ----------------------------------------------------------------------
# Family membership
# ----------------------------------------------------------------------
def test_family_member_soft_removal_preserves_history_and_allows_restore(client, db):
    user = f.make_user(db)
    plan = f.make_plan(db, visits_included=5, max_family_members=4)
    subscription = f.make_subscription(db, user, plan)
    subscription.entitlements_snapshot = plan_entitlements(plan)
    db.commit()
    headers = _bearer(user)

    created = client.post(
        "/subscriptions/family-members",
        headers=headers,
        json={
            "member_name": "Alex Example",
            "relationship": "spouse",
            "member_type": "adult",
        },
    )
    assert created.status_code == 201, created.text
    member_id = created.json()["id"]

    removed = client.delete(
        f"/subscriptions/family-members/{member_id}", headers=headers
    )
    assert removed.status_code == 204

    active = client.get("/subscriptions/family-members", headers=headers)
    assert active.status_code == 200
    assert active.json() == []

    including_removed = client.get(
        "/subscriptions/family-members?include_removed=true", headers=headers
    )
    assert including_removed.status_code == 200
    assert including_removed.json()[0]["is_active"] is False
    assert including_removed.json()[0]["removed_at"] is not None

    restored = client.post(
        f"/subscriptions/family-members/{member_id}/restore", headers=headers
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["is_active"] is True


def test_family_limits_count_the_primary_holder(client, db):
    user = f.make_user(db)
    plan = f.make_plan(db, visits_included=5, max_family_members=3)
    subscription = f.make_subscription(db, user, plan)
    subscription.entitlements_snapshot = plan_entitlements(plan)
    db.commit()
    headers = _bearer(user)

    for name in ("Second adult", "Child one"):
        response = client.post(
            "/subscriptions/family-members",
            headers=headers,
            json={
                "member_name": name,
                "relationship": "family",
                "member_type": "child" if "Child" in name else "adult",
            },
        )
        assert response.status_code == 201, response.text

    over_limit = client.post(
        "/subscriptions/family-members",
        headers=headers,
        json={
            "member_name": "Child two",
            "relationship": "family",
            "member_type": "child",
        },
    )
    assert over_limit.status_code == 409


# ----------------------------------------------------------------------
# Safe deletion
# ----------------------------------------------------------------------
def test_safe_delete_refuses_plans_with_history_and_deletes_unused_plans(db):
    used = f.make_plan(db, plan_name="Used plan")
    plan_admin_service.ensure_current_version(db, used, change_summary="first")
    db.commit()

    with pytest.raises(HTTPException) as exc:
        plan_admin_service.delete_plan(db, used.id, actor_id=None)
    assert exc.value.status_code == 409

    fresh = f.make_plan(db, plan_name="Fresh plan")
    fresh_id = fresh.id
    db.commit()
    plan_admin_service.delete_plan(db, fresh_id, actor_id=None)
    db.commit()
    assert db.get(SubscriptionPlan, fresh_id) is None
