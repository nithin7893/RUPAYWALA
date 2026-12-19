"""Regression tests for the final Phase 3 family safety corrections.

Covers the two blockers from the read-only migration audit:

* B1 - a PATCH that flips ``is_published`` may not bypass the family
  member-limit guard, must not partially persist, and the customer catalogue
  hides an unconfigured family plan even if inconsistent data flags it.
* B2 - restoring a removed family member locks the subscription row and
  enforces the total, adult and child limits, including under concurrency.

It also pins the recommended, inert provenance marker written only on
migration-reconstructed snapshots.

Nothing here applies Alembic; the concurrency helpers assert they are bound to
the throwaway ``rupaywala_test`` database.
"""

from datetime import datetime
from pathlib import Path
import threading

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import sessionmaker

from app.models.subscription_family_member import SubscriptionFamilyMember
from app.models.subscription_plan import SubscriptionPlan
from app.routes import subscription_routes
from app.services.entitlement_service import (
    entitlements_for_subscription,
    resolve_service_entitlement,
)
from app.utils.jwt_handler import create_access_token
from tests import factories as f


TEST_DB_NAME = "rupaywala_test"


def _bearer(user) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token({'user_id': user.id})}"}


def _worker_sessions(db):
    """Sessions bound to the fixture's test database, never production."""
    bind = db.get_bind()
    assert bind is not None
    assert bind.dialect.name == "postgresql"
    assert bind.url.database == TEST_DB_NAME
    return sessionmaker(
        bind=bind, autocommit=False, autoflush=False, expire_on_commit=False
    )


def _set_family_snapshot(
    db, subscription, *, total: int | None, adults=None, children=None
) -> None:
    subscription.entitlements_snapshot = {
        "visits_included": int(subscription.total_visits or 0),
        "unlimited_visits": False,
        "max_family_members": total,
        "max_adult_members": adults,
        "max_child_members": children,
        "plan_type": "family",
        "family_visit_mode": "shared",
        "family_benefit_mode": "shared",
        "service_entitlements": {},
    }
    db.commit()


def _make_family_subscription(db, *, total, adults=None, children=None):
    user = f.make_user(db)
    plan = f.make_plan(db, plan_type="family", max_family_members=total)
    subscription = f.make_subscription(db, user, plan)
    _set_family_snapshot(db, subscription, total=total, adults=adults, children=children)
    return user, plan, subscription


def _add_member(client, headers, name: str, member_type: str) -> int:
    response = client.post(
        "/subscriptions/family-members",
        headers=headers,
        json={
            "member_name": name,
            "relationship": "family",
            "member_type": member_type,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _remove_member(client, headers, member_id: int) -> None:
    response = client.delete(
        f"/subscriptions/family-members/{member_id}", headers=headers
    )
    assert response.status_code == 204, response.text


def _removed_member_pair(client, headers, *, member_type: str) -> tuple[int, int]:
    """Leave two soft-removed members (and no active added members)."""
    first = _add_member(client, headers, f"First {member_type}", member_type)
    _remove_member(client, headers, first)
    second = _add_member(client, headers, f"Second {member_type}", member_type)
    _remove_member(client, headers, second)
    return first, second


# ======================================================================
# Blocker 1: PATCH cannot bypass the family publish guard
# ======================================================================
def test_patch_publishing_unconfigured_family_plan_is_rejected_and_atomic(client, db):
    admin = f.make_admin(db)
    plan = f.make_plan(
        db,
        plan_name="Unconfigured family",
        plan_type="family",
        max_family_members=None,
        is_published=False,
        price=999,
    )
    original_price = plan.price

    response = client.patch(
        f"/admin/plans/{plan.id}",
        headers=_bearer(admin),
        json={
            "is_published": True,
            "plan_name": "Renamed by rejected patch",
            "price": 1234,
        },
    )
    assert response.status_code == 409, response.text
    assert "maximum number of family members" in response.json()["detail"].lower()

    db.rollback()
    db.expire_all()
    fresh = db.get(SubscriptionPlan, plan.id)
    assert fresh.is_published is False
    assert fresh.plan_name == "Unconfigured family"
    assert fresh.price == original_price
    assert fresh.current_version_id is None


def test_patch_publishes_after_the_member_limit_is_configured(client, db):
    admin = f.make_admin(db)
    plan = f.make_plan(
        db,
        plan_type="family",
        max_family_members=None,
        is_published=False,
    )

    configured = client.patch(
        f"/admin/plans/{plan.id}",
        headers=_bearer(admin),
        json={"max_family_members": 4},
    )
    assert configured.status_code == 200, configured.text
    assert configured.json()["is_published"] is False

    published = client.patch(
        f"/admin/plans/{plan.id}",
        headers=_bearer(admin),
        json={"is_published": True},
    )
    assert published.status_code == 200, published.text
    body = published.json()
    assert body["is_published"] is True
    assert body["max_family_members"] == 4
    assert body["current_version_id"] is not None


def test_patch_cannot_clear_the_limit_on_an_already_published_family_plan(client, db):
    admin = f.make_admin(db)
    plan = f.make_plan(
        db,
        plan_type="family",
        max_family_members=4,
        is_published=True,
    )

    response = client.patch(
        f"/admin/plans/{plan.id}",
        headers=_bearer(admin),
        json={"max_family_members": None},
    )
    assert response.status_code == 409, response.text
    assert "maximum number of family members" in response.json()["detail"].lower()

    db.rollback()
    db.expire_all()
    fresh = db.get(SubscriptionPlan, plan.id)
    assert fresh.max_family_members == 4
    assert fresh.is_published is True


def test_normal_publish_endpoint_still_guards_and_then_succeeds(client, db):
    admin = f.make_admin(db)
    plan = f.make_plan(
        db,
        plan_type="family",
        max_family_members=None,
        is_published=False,
    )

    rejected = client.post(f"/admin/plans/{plan.id}/publish", headers=_bearer(admin))
    assert rejected.status_code == 409, rejected.text
    assert "maximum number of family members" in rejected.json()["detail"].lower()

    configured = client.patch(
        f"/admin/plans/{plan.id}",
        headers=_bearer(admin),
        json={"max_family_members": 4},
    )
    assert configured.status_code == 200, configured.text

    published = client.post(f"/admin/plans/{plan.id}/publish", headers=_bearer(admin))
    assert published.status_code == 200, published.text
    assert published.json()["is_published"] is True
    assert published.json()["current_version_id"] is not None


def test_catalogue_excludes_unconfigured_family_plans_even_if_flagged_published(
    client, db
):
    user = f.make_user(db)
    f.make_plan(
        db,
        plan_name="Broken family",
        plan_type="family",
        max_family_members=None,
        is_published=True,
    )
    f.make_plan(
        db,
        plan_name="Healthy family",
        plan_type="family",
        max_family_members=4,
        is_published=True,
    )
    f.make_plan(
        db,
        plan_name="Individual",
        plan_type="individual",
        max_family_members=None,
        is_published=True,
    )

    response = client.get("/subscriptions/catalogue", headers=_bearer(user))
    assert response.status_code == 200, response.text
    names = {plan["plan_name"] for plan in response.json()["plans"]}
    assert "Broken family" not in names
    assert "Healthy family" in names
    assert "Individual" in names


# ======================================================================
# Blocker 2: restore locks the subscription and enforces every limit
# ======================================================================
def test_restore_within_all_limits_succeeds(client, db):
    user, _plan, _subscription = _make_family_subscription(
        db, total=4, adults=3, children=2
    )
    headers = _bearer(user)
    member_id = _add_member(client, headers, "Spouse", "adult")
    _remove_member(client, headers, member_id)

    restored = client.post(
        f"/subscriptions/family-members/{member_id}/restore", headers=headers
    )
    assert restored.status_code == 200, restored.text
    body = restored.json()
    assert body["is_active"] is True
    assert body["removed_at"] is None


def test_restore_cannot_exceed_the_total_member_limit(client, db):
    user, _plan, _subscription = _make_family_subscription(
        db, total=2, adults=5, children=5
    )
    headers = _bearer(user)
    first, second = _removed_member_pair(client, headers, member_type="adult")

    allowed = client.post(
        f"/subscriptions/family-members/{first}/restore", headers=headers
    )
    assert allowed.status_code == 200, allowed.text

    blocked = client.post(
        f"/subscriptions/family-members/{second}/restore", headers=headers
    )
    assert blocked.status_code == 409, blocked.text
    assert "total family members" in blocked.json()["detail"].lower()

    db.expire_all()
    assert db.get(SubscriptionFamilyMember, second).is_active is False


def test_restore_cannot_exceed_the_adult_limit(client, db):
    user, _plan, _subscription = _make_family_subscription(
        db, total=5, adults=2, children=5
    )
    headers = _bearer(user)
    first, second = _removed_member_pair(client, headers, member_type="adult")

    allowed = client.post(
        f"/subscriptions/family-members/{first}/restore", headers=headers
    )
    assert allowed.status_code == 200, allowed.text

    blocked = client.post(
        f"/subscriptions/family-members/{second}/restore", headers=headers
    )
    assert blocked.status_code == 409, blocked.text
    assert "adults in total" in blocked.json()["detail"].lower()

    db.expire_all()
    assert db.get(SubscriptionFamilyMember, second).is_active is False


def test_restore_cannot_exceed_the_child_limit(client, db):
    user, _plan, _subscription = _make_family_subscription(
        db, total=5, adults=5, children=1
    )
    headers = _bearer(user)
    first, second = _removed_member_pair(client, headers, member_type="child")

    allowed = client.post(
        f"/subscriptions/family-members/{first}/restore", headers=headers
    )
    assert allowed.status_code == 200, allowed.text

    blocked = client.post(
        f"/subscriptions/family-members/{second}/restore", headers=headers
    )
    assert blocked.status_code == 409, blocked.text
    assert "children" in blocked.json()["detail"].lower()

    db.expire_all()
    assert db.get(SubscriptionFamilyMember, second).is_active is False


def test_restore_is_scoped_to_the_authenticated_customers_subscription(client, db):
    owner, _owner_plan, _owner_sub = _make_family_subscription(db, total=4)
    other, _other_plan, _other_sub = _make_family_subscription(db, total=4)

    other_headers = _bearer(other)
    member_id = _add_member(client, other_headers, "Other spouse", "adult")
    _remove_member(client, other_headers, member_id)

    response = client.post(
        f"/subscriptions/family-members/{member_id}/restore",
        headers=_bearer(owner),
    )
    assert response.status_code == 404, response.text

    db.expire_all()
    assert db.get(SubscriptionFamilyMember, member_id).is_active is False


def _run_concurrent_restores(db, *, user_id: int, member_ids: list[int]):
    WorkerSession = _worker_sessions(db)
    barrier = threading.Barrier(len(member_ids))
    results: list[tuple[str, object]] = []
    lock = threading.Lock()

    def worker(member_id: int):
        session = WorkerSession()
        try:
            barrier.wait(timeout=10)
            subscription = subscription_routes._lock_active_subscription(
                session, user_id
            )
            subscription_routes._restore_family_member_locked(
                session, subscription=subscription, member_id=member_id
            )
            session.commit()
            with lock:
                results.append(("ok", member_id))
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

    threads = [threading.Thread(target=worker, args=(mid,)) for mid in member_ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
        assert not thread.is_alive()
    return results


def test_concurrent_restore_uses_the_only_remaining_slot_once(client, db):
    user, _plan, subscription = _make_family_subscription(
        db, total=2, adults=5, children=5
    )
    headers = _bearer(user)
    first, second = _removed_member_pair(client, headers, member_type="adult")
    user_id = user.id
    subscription_id = subscription.id
    db.rollback()

    results = _run_concurrent_restores(db, user_id=user_id, member_ids=[first, second])
    assert sorted(kind for kind, _ in results) == ["blocked", "ok"], results
    assert next(value for kind, value in results if kind == "blocked") == 409

    db.expire_all()
    active = (
        db.query(SubscriptionFamilyMember)
        .filter(
            SubscriptionFamilyMember.subscription_id == subscription_id,
            SubscriptionFamilyMember.is_active.is_(True),
        )
        .count()
    )
    assert active == 1


@pytest.mark.parametrize(
    "member_type, adult_limit, child_limit",
    [
        ("adult", 2, 5),
        ("child", 5, 1),
    ],
)
def test_concurrent_restore_cannot_exceed_sub_limits(
    client, db, member_type, adult_limit, child_limit
):
    user, _plan, subscription = _make_family_subscription(
        db, total=6, adults=adult_limit, children=child_limit
    )
    headers = _bearer(user)
    first, second = _removed_member_pair(client, headers, member_type=member_type)
    user_id = user.id
    subscription_id = subscription.id
    db.rollback()

    results = _run_concurrent_restores(db, user_id=user_id, member_ids=[first, second])
    assert sorted(kind for kind, _ in results) == ["blocked", "ok"], results
    assert next(value for kind, value in results if kind == "blocked") == 409

    db.expire_all()
    active = (
        db.query(SubscriptionFamilyMember)
        .filter(
            SubscriptionFamilyMember.subscription_id == subscription_id,
            SubscriptionFamilyMember.is_active.is_(True),
        )
        .count()
    )
    assert active == 1


# ======================================================================
# Recommended: reconstructed-snapshot provenance is inert metadata
# ======================================================================
def test_migration_marks_only_reconstructed_snapshots():
    path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0009_dynamic_plan_versioning.py"
    )
    source = path.read_text(encoding="utf-8")

    assert "'snapshot_provenance', 'migration_0009_reconstructed'" in source

    reconstruction = source.split("SET entitlements_snapshot = json_build_object", 1)[1]
    reconstruction = reconstruction.split("def downgrade", 1)[0]
    assert "'snapshot_provenance', 'migration_0009_reconstructed'" in reconstruction
    # Existing non-empty snapshots are still never overwritten.
    assert "s.entitlements_snapshot IS NULL" in reconstruction
    assert "s.entitlements_snapshot::text IN ('{}', 'null')" in reconstruction


def test_reconstructed_snapshot_marker_grants_no_operational_benefit(db):
    user = f.make_user(db)
    plan = f.make_plan(db, plan_type="family", max_family_members=3)
    subscription = f.make_subscription(db, user, plan)
    subscription.entitlements_snapshot = {
        "visits_included": 0,
        "unlimited_visits": False,
        "max_family_members": 3,
        "max_adult_members": 2,
        "max_child_members": 1,
        "plan_type": "family",
        "family_visit_mode": "shared",
        "family_benefit_mode": "shared",
        "document_verification": False,
        "online_submission": False,
        "service_entitlements": {},
        "snapshot_provenance": "migration_0009_reconstructed",
    }
    db.commit()

    # The marker is carried for operators...
    assert (
        entitlements_for_subscription(subscription)["snapshot_provenance"]
        == "migration_0009_reconstructed"
    )

    # ...but access is still resolved from the explicit entitlement data, so the
    # gated service remains excluded and the marker cannot grant it.
    decision = resolve_service_entitlement(db, subscription, "document_verification")
    assert decision.included is False
    assert "not included" in decision.reason.lower()
