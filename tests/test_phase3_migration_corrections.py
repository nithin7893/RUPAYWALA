"""Regression tests for the Phase 3 migration corrections.

These tests pin the behaviour that the safety audit required:

* B1 - family plans are recognised by code (including ``premium_family``) and a
  NULL member limit is treated as unconfigured, so the plan cannot be sold.
* W1/W6 - existing subscription snapshots and visit counters are never rewritten
  by later plan edits or deactivation.
* W2 - a legacy payment that was never bound to an immutable version cannot be
  silently activated with today's terms.
* W3 - concurrent admin edits serialise on the plan row and each produce a
  distinct, immutable version.
* W4 - a shared service usage limit is enforced atomically across concurrent
  requests.
* W5 - the downgrade is documented as destructive with a backup checklist.
* W7 - concurrent duplicate completion deducts a visit exactly once.

Nothing here applies the Alembic migration; migration-shape assertions read the
source file and the runtime checks exercise the live service code against the
throwaway ``rupaywala_test`` database only.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
import threading
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import sessionmaker

from app.models.payment import Payment, PaymentStatus, PaymentType
from app.models.plan_version import SubscriptionPlanVersion
from app.models.service_request import RequestStatus, ServiceRequest
from app.models.subscription_plan import SubscriptionPlan
from app.models.user_subscription import SubscriptionStatus, UserSubscription
from app.models.visit_ledger import VisitEntryType, VisitLedgerEntry
from app.services import plan_admin_service
from app.services.entitlement_service import entitlements_for_subscription
from app.services.payment_service import PaymentService
from app.services.plan_catalog import seed_subscription_plans
from app.services.subscription_service import SubscriptionService
from app.services.visit_service import VisitService
from tests import factories as f


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------
def _worker_sessions(db):
    """Sessions bound to the fixture's test database, never production."""
    bind = db.get_bind()
    assert bind is not None
    assert bind.dialect.name == "postgresql"
    assert bind.url.database == "rupaywala_test"
    return sessionmaker(
        bind=bind, autocommit=False, autoflush=False, expire_on_commit=False
    )


def _pending_legacy_subscription_payment(
    db,
    *,
    user,
    plan,
    amount: Decimal | None = None,
) -> Payment:
    """Create a pre-versioning payment intent exactly as legacy rows looked."""
    value = Decimal(str(plan.price if amount is None else amount))
    now = datetime.utcnow()
    payment = Payment(
        txn_id=str(uuid.uuid4()),
        user_id=user.id,
        plan_id=plan.id,
        plan_version_id=None,
        payment_type=PaymentType.subscription,
        base_amount=value,
        extra_charge=Decimal("0"),
        tax_amount=Decimal("0"),
        amount=value,
        currency="INR",
        status=PaymentStatus.pending_verification,
        attempts=1,
        qr_generated_at=now,
        expires_at=now + timedelta(hours=1),
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment


def _version_snapshot(plan, *, price=None):
    return {
        "plan_name": plan.plan_name,
        "plan_description": plan.plan_description,
        "features": [],
        "price": float(plan.price if price is None else price),
        "currency": plan.currency or "INR",
        "visits_included": plan.visits_included,
        "additional_visits": plan.additional_visits,
        "unlimited_visits": bool(plan.unlimited_visits),
        "validity_value": plan.validity_value,
        "validity_unit": plan.validity_unit,
        "validity_days": plan.validity_days,
        "plan_type": plan.plan_type or "individual",
        "family_visit_mode": "shared",
        "family_benefit_mode": "shared",
        "max_family_members": plan.max_family_members,
        "max_adult_members": plan.max_adult_members,
        "max_child_members": plan.max_child_members,
        "max_policies": plan.max_policies,
        "service_entitlements": {},
        "operational_benefits": {},
        "display_benefits": [],
    }


# ======================================================================
# B1 / plan catalogue: NULL family limit is unconfigured, not unlimited
# ======================================================================
def test_seeded_premium_family_is_active_but_unpublished_until_configured(db):
    seed_subscription_plans(db)

    premium = db.query(SubscriptionPlan).filter_by(code="premium_family").one()
    family = db.query(SubscriptionPlan).filter_by(code="family").one()

    assert premium.plan_type == "family"
    assert premium.max_family_members is None
    # Still present and active (never deleted), but not on sale.
    assert premium.is_active is True
    assert premium.is_published is False
    assert premium.current_version_id is None

    # A family plan with a real limit is published and versioned normally.
    assert family.is_published is True
    assert family.current_version_id is not None


def test_publishing_a_family_plan_without_a_member_limit_is_rejected(db):
    plan = f.make_plan(
        db,
        plan_name="Unconfigured family",
        max_family_members=None,
        plan_type="family",
        is_published=False,
    )

    with pytest.raises(HTTPException) as exc:
        plan_admin_service.publish_plan(db, plan.id, actor_id=None)
    assert exc.value.status_code == 409
    assert "maximum number of family members" in exc.value.detail.lower()
    db.rollback()

    # Configuring the limit is the only way to make it publishable.
    plan_admin_service.update_plan(
        db, plan.id, {"max_family_members": 4}, actor_id=None
    )
    plan_admin_service.publish_plan(db, plan.id, actor_id=None)
    db.commit()
    db.refresh(plan)

    assert plan.is_published is True
    assert plan.is_active is True
    assert plan.current_version_id is not None


def test_unconfigured_family_plan_cannot_be_bought_even_if_flagged_published(db):
    plan = f.make_plan(
        db,
        plan_name="Accidental family",
        max_family_members=None,
        plan_type="family",
        is_published=True,
    )
    user = f.make_user(db)

    with pytest.raises(HTTPException) as exc:
        SubscriptionService.get_plan(db, plan.id)
    assert exc.value.status_code == 409

    with pytest.raises(HTTPException) as intent_exc:
        PaymentService.create_subscription_payment(db, user=user, plan_id=plan.id)
    assert intent_exc.value.status_code == 409


def test_migration_source_classifies_family_codes_and_unpublishes_null_limit():
    """Static guard: the migration must not be executed to check its backfill."""
    path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0009_dynamic_plan_versioning.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source.split("def downgrade", 1)[0]

    # B1: known family codes in addition to a positive member limit.
    assert "code IN ('family', 'premium_family')" in upgrade
    assert "max_family_members IS NOT NULL AND max_family_members > 1" in upgrade
    # NULL is unconfigured: such a family plan is hidden from sale.
    assert "SET is_published = false" in upgrade
    assert "plan_type = 'family' AND max_family_members IS NULL" in upgrade
    # The ineffective backfill must be gone.
    assert "WHERE is_active IS NULL" not in upgrade
    assert "UPDATE subscription_family_members" not in upgrade
    # No plan price/description/feature/validity rewrite.
    assert "SET price" not in upgrade
    assert "SET plan_description" not in upgrade
    assert "SET features" not in upgrade
    # W1/W6: snapshots only filled when absent; version ref only from payment.
    assert "json_build_object" in upgrade
    assert "entitlements_snapshot IS NULL" in upgrade
    assert "s.payment_id = p.id" in upgrade
    assert "p.plan_version_id IS NOT NULL" in upgrade


# ======================================================================
# W1/W6: legacy subscription snapshots and counters are immutable
# ======================================================================
def test_plan_edit_and_deactivation_never_rewrite_an_existing_subscription(db):
    user = f.make_user(db)
    plan = f.make_plan(db, price=1000, visits_included=5)
    subscription = f.make_subscription(
        db, user, plan, total_visits=5, used_visits=2
    )

    # A legacy row: real name/price snapshots, real counter history, and a
    # non-empty entitlement snapshot that must win over the current plan.
    subscription.plan_name_snapshot = "Historical family"
    subscription.price_snapshot = Decimal("777.00")
    subscription.entitlements_snapshot = {
        "visits_included": 5,
        "unlimited_visits": False,
        "plan_type": "family",
        "display_benefits": ["Historical benefit wording"],
    }
    db.commit()

    plan_admin_service.ensure_current_version(db, plan, change_summary="initial")
    plan_admin_service.update_plan(db, plan.id, {"price": 2000}, actor_id=None)
    plan_admin_service.set_active(db, plan.id, False, actor_id=None)
    db.commit()

    db.refresh(subscription)
    db.refresh(plan)

    assert plan.price == Decimal("2000.00")
    assert plan.is_active is False
    assert subscription.plan_name_snapshot == "Historical family"
    assert Decimal(str(subscription.price_snapshot)) == Decimal("777.00")
    assert subscription.total_visits == 5
    assert subscription.used_visits == 2
    assert subscription.status == SubscriptionStatus.active
    assert subscription.entitlements_snapshot == {
        "visits_included": 5,
        "unlimited_visits": False,
        "plan_type": "family",
        "display_benefits": ["Historical benefit wording"],
    }
    # Runtime entitlement resolution keeps using the stored snapshot.
    resolved = entitlements_for_subscription(subscription)
    assert resolved["display_benefits"] == ["Historical benefit wording"]


# ======================================================================
# W2: legacy unbound payments cannot silently inherit today's terms
# ======================================================================
def test_unbound_legacy_payment_stays_pending_and_creates_no_subscription(db):
    plan = f.make_plan(db, price=1000, visits_included=2)  # no version history
    user = f.make_user(db)
    admin = f.make_admin(db)
    payment = _pending_legacy_subscription_payment(db, user=user, plan=plan)

    with pytest.raises(HTTPException) as exc:
        PaymentService.verify_payment(
            db, admin=admin, txn_id=payment.txn_id, approve=True
        )
    assert exc.value.status_code == 409
    assert "immutable plan version" in exc.value.detail.lower()
    db.rollback()

    fresh = db.get(Payment, payment.id)
    assert fresh.status == PaymentStatus.pending_verification
    assert fresh.plan_version_id is None
    assert (
        db.query(UserSubscription)
        .filter(UserSubscription.user_id == user.id)
        .count()
        == 0
    )


def test_legacy_payment_binds_a_provable_earlier_version_and_activates(db):
    plan = f.make_plan(db, price=1000, visits_included=2)
    version = SubscriptionPlanVersion(
        plan_id=plan.id,
        version_number=1,
        snapshot=_version_snapshot(plan),
        change_summary="Legacy terms reconstructed from a prior immutable version",
    )
    db.add(version)
    db.commit()
    db.refresh(version)

    user = f.make_user(db)
    admin = f.make_admin(db)
    payment = _pending_legacy_subscription_payment(db, user=user, plan=plan)
    assert payment.created_at >= version.created_at

    verified = PaymentService.verify_payment(
        db, admin=admin, txn_id=payment.txn_id, approve=True
    )
    assert verified.status == PaymentStatus.success
    assert verified.plan_version_id == version.id

    subscription = (
        db.query(UserSubscription)
        .filter(UserSubscription.user_id == user.id)
        .one()
    )
    assert subscription.plan_version_id == version.id
    assert subscription.status == SubscriptionStatus.active
    assert Decimal(str(subscription.price_snapshot)) == Decimal("1000")
    assert subscription.total_visits == 2


def test_rejecting_a_legacy_payment_does_not_disturb_an_earlier_success(db):
    # A normal, bound purchase succeeds first.
    user = f.make_user(db)
    good_plan = f.make_plan(db, price=500, visits_included=1)
    admin = f.make_admin(db)
    good, _, _, _ = PaymentService.create_subscription_payment(
        db, user=user, plan_id=good_plan.id
    )
    PaymentService.submit_payment(
        db, user=user, txn_id=good.txn_id, utr_number=f.utr()
    )
    PaymentService.verify_payment(
        db, admin=admin, txn_id=good.txn_id, approve=True
    )
    db.refresh(good)
    assert good.status == PaymentStatus.success

    # An unrelated legacy intent has no provable version and is rejected.
    legacy_plan = f.make_plan(db, price=700, visits_included=1)
    legacy = _pending_legacy_subscription_payment(
        db, user=user, plan=legacy_plan
    )
    with pytest.raises(HTTPException) as exc:
        PaymentService.verify_payment(
            db, admin=admin, txn_id=legacy.txn_id, approve=True
        )
    assert exc.value.status_code == 409
    db.rollback()

    db.expire_all()
    assert db.get(Payment, good.id).status == PaymentStatus.success
    assert db.get(Payment, legacy.id).status == PaymentStatus.pending_verification
    # Exactly one subscription exists, from the successful purchase.
    assert (
        db.query(UserSubscription)
        .filter(UserSubscription.user_id == user.id)
        .count()
        == 1
    )


# ======================================================================
# W3: concurrent admin edits serialise into distinct immutable versions
# ======================================================================
def test_concurrent_admin_edits_create_distinct_versions_and_keep_both_changes(db):
    plan = f.make_plan(db, price=1000, visits_included=2)
    plan_admin_service.ensure_current_version(db, plan, change_summary="initial")
    db.commit()
    plan_id = plan.id

    WorkerSession = _worker_sessions(db)
    barrier = threading.Barrier(2)
    results: list[tuple[str, str]] = []
    lock = threading.Lock()

    def worker(field: str, value):
        session = WorkerSession()
        try:
            barrier.wait(timeout=10)
            plan_admin_service.update_plan(
                session, plan_id, {field: value}, actor_id=None
            )
            session.commit()
            with lock:
                results.append(("ok", field))
        except Exception as exc:  # pragma: no cover - diagnostics
            session.rollback()
            with lock:
                results.append(("error", repr(exc)))
        finally:
            session.close()

    threads = [
        threading.Thread(target=worker, args=("price", 1500)),
        threading.Thread(target=worker, args=("visits_included", 9)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
        assert not thread.is_alive()

    assert sorted(kind for kind, _ in results) == ["ok", "ok"], results

    db.expire_all()
    plan = db.get(SubscriptionPlan, plan_id)
    versions = (
        db.query(SubscriptionPlanVersion)
        .filter(SubscriptionPlanVersion.plan_id == plan_id)
        .order_by(SubscriptionPlanVersion.version_number)
        .all()
    )
    assert [version.version_number for version in versions] == [1, 2, 3]
    assert len({version.version_number for version in versions}) == 3

    # Both edits survive because the second writer observed the first commit.
    assert plan.price == Decimal("1500.00")
    assert plan.visits_included == 9
    assert plan.current_version_id == versions[-1].id

    # Every successful published edit has its own immutable snapshot, so the two
    # concurrent edits never share (or reuse) another transaction's version.
    assert versions[1].snapshot != versions[2].snapshot
    assert Decimal(str(versions[1].snapshot["price"])) in {
        Decimal("1000.00"),
        Decimal("1500.00"),
    }
    assert Decimal(str(versions[2].snapshot["price"])) == Decimal("1500.00")


# ======================================================================
# W4: shared usage limits are serialised through the subscription row
# ======================================================================
def test_concurrent_shared_usage_limit_allows_only_one_request(db):
    user = f.make_user(db)
    service = f.make_service_type(db, code="claim_form_assistance")
    plan = f.make_plan(db, visits_included=5, max_family_members=1)
    subscription = f.make_subscription(db, user, plan, total_visits=5)
    subscription.entitlements_snapshot = {
        "visits_included": 5,
        "unlimited_visits": False,
        "family_benefit_mode": "shared",
        "plan_type": "individual",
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

    user_id = user.id
    subscription_id = subscription.id
    service_id = service.id

    WorkerSession = _worker_sessions(db)
    barrier = threading.Barrier(2)
    results: list[tuple[str, object]] = []
    lock = threading.Lock()

    def worker():
        session = WorkerSession()
        try:
            barrier.wait(timeout=10)
            resolved, _ = SubscriptionService.authorize_request(
                session,
                user_id,
                "claim_form_assistance",
                service_type_id=service_id,
            )
            session.add(
                ServiceRequest(
                    user_id=user_id,
                    service_type_id=service_id,
                    request_type="claim_form_assistance",
                    status=RequestStatus.waiting_for_assignment,
                    subscription_id=resolved.id,
                    visit_required=False,
                )
            )
            # The lock is held until this commit, so the second worker counts
            # the row only after it is visible.
            session.commit()
            with lock:
                results.append(("ok", subscription_id))
        except HTTPException as exc:
            session.rollback()
            with lock:
                results.append(("blocked", exc.status_code))
        except Exception as exc:  # pragma: no cover - diagnostics
            session.rollback()
            with lock:
                results.append(("error", repr(exc)))
        finally:
            session.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
        assert not thread.is_alive()

    assert sorted(kind for kind, _ in results) == ["blocked", "ok"], results
    blocked_status = next(value for kind, value in results if kind == "blocked")
    assert blocked_status == 403

    assert (
        db.query(ServiceRequest)
        .filter(ServiceRequest.subscription_id == subscription_id)
        .count()
        == 1
    )


# ======================================================================
# W5: downgrade documentation
# ======================================================================
def test_migration_documents_a_destructive_downgrade_with_a_backup_checklist():
    path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0009_dynamic_plan_versioning.py"
    )
    source = path.read_text(encoding="utf-8")

    assert "DESTRUCTIVE" in source
    assert "pg_dump" in source
    assert "backup" in source.lower()
    for lost in (
        "subscription_plan_versions",
        "plan_benefits",
        "plan_service_entitlements",
    ):
        assert lost in source


# ======================================================================
# W7: duplicate completion deducts exactly once under concurrency
# ======================================================================
def test_concurrent_duplicate_completion_deducts_exactly_one_visit(db):
    user = f.make_user(db)
    plan = f.make_plan(db, visits_included=2, max_family_members=1)
    subscription = f.make_subscription(db, user, plan, total_visits=2)
    service = f.make_service_type(db)
    request = f.make_request(
        db,
        user,
        service_type=service,
        status=RequestStatus.waiting_for_assignment,
        subscription=subscription,
    )
    request.visit_required = True
    request.visit_consumed = False
    db.commit()

    subscription_id = subscription.id
    request_id = request.id

    WorkerSession = _worker_sessions(db)
    barrier = threading.Barrier(2)
    results: list[tuple[str, object]] = []
    lock = threading.Lock()

    def worker():
        session = WorkerSession()
        try:
            barrier.wait(timeout=10)
            local_request = session.get(ServiceRequest, request_id)
            deducted = VisitService.consume_for_request(session, local_request)
            session.commit()
            with lock:
                results.append(("ok", deducted))
        except Exception as exc:  # pragma: no cover - diagnostics
            session.rollback()
            with lock:
                results.append(("error", repr(exc)))
        finally:
            session.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
        assert not thread.is_alive()

    assert [kind for kind, _ in results] == ["ok", "ok"], results
    deductions = sorted(value for _, value in results)
    assert deductions == [False, True]

    db.expire_all()
    subscription = db.get(UserSubscription, subscription_id)
    request = db.get(ServiceRequest, request_id)
    ledger_rows = (
        db.query(VisitLedgerEntry)
        .filter(
            VisitLedgerEntry.subscription_id == subscription_id,
            VisitLedgerEntry.service_request_id == request_id,
            VisitLedgerEntry.entry_type == VisitEntryType.consumed,
        )
        .count()
    )

    assert subscription.used_visits == 1
    assert ledger_rows == 1
    assert request.visit_consumed is True
