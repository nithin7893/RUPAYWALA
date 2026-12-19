"""Canonical, idempotent subscription catalog seeding.

Safety contract
---------------
Seeding only **inserts missing canonical plans**. It never updates, re-prices,
re-features, re-publishes or deactivates an existing row. An administrator's
price, benefits, service mappings, activation/archive state and IDs are always
preserved across restarts.

New canonical rows are published with an immutable version 1 and an explicit
service map, except a family plan whose member limit is unconfigured: NULL means
"not configured", so such a plan stays hidden until an administrator sets the
limit and publishes it. Existing rows are left exactly as they are; legacy rows
are versioned lazily on first publish, edit or purchase.
"""

from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.services.entitlement_service import default_service_mapping_values
from app.models.plan_service_entitlement import PlanServiceEntitlement
from app.models.subscription_plan import SubscriptionPlan


_ADD_ONS = {
    "additional_home_visit": True,
    "distance": True,
    "document_verification": True,
    "online_submission": True,
    "document_storage": True,
    "additional_family_member": True,
}

_PLANS = (
    {
        "code": "silver",
        "plan_name": "Silver",
        "plan_description": "Essential claim documentation, approximately Rs 1 per day.",
        "features": [
            "Claim form filling",
            "Document scanning",
            "Soft-copy document delivery",
            "Digital document organization",
            "Claim-document checklist",
        ],
        "price": 365,
        "visits_included": 0,
        "max_family_members": 1,
        "document_verification": False,
        "online_submission": False,
        "document_storage": False,
        "priority_support": False,
        "sort_order": 10,
    },
    {
        "code": "gold",
        "plan_name": "Gold",
        "plan_description": "Documentation plus document verification.",
        "features": [
            "All Silver benefits",
            "Document verification",
            "Missing-document identification",
            "Basic claim-document review",
            "Digital document organization",
        ],
        "price": 599,
        "visits_included": 0,
        "max_family_members": 1,
        "document_verification": True,
        "online_submission": False,
        "document_storage": False,
        "priority_support": False,
        "sort_order": 20,
    },
    {
        "code": "platinum",
        "plan_name": "Platinum",
        "plan_description": "Complete digital claim assistance.",
        "features": [
            "All Gold benefits",
            "Online document submission",
            "Submission assistance and checklist",
            "Status and support assistance",
        ],
        "price": 799,
        "visits_included": 0,
        "max_family_members": 1,
        "document_verification": True,
        "online_submission": True,
        "document_storage": False,
        "priority_support": False,
        "sort_order": 30,
    },
    {
        "code": "diamond",
        "plan_name": "Diamond",
        "plan_description": "Insurance assistance at the customer's doorstep.",
        "features": [
            "All Platinum benefits",
            "Document pickup",
            "Basic verification",
            "Up to 3 home visits within 10 km per subscription year",
        ],
        "price": 999,
        "visits_included": 3,
        "included_visit_distance_km": 10,
        "max_family_members": 1,
        "document_verification": True,
        "online_submission": True,
        "document_storage": False,
        "priority_support": False,
        "sort_order": 40,
    },
    {
        "code": "family",
        "plan_name": "Family",
        "plan_description": "One shared membership for up to five family members.",
        "features": [
            "Claim form assistance",
            "Document scanning and digital copies",
            "Document verification",
            "Online submission",
            "5 shared home visits per subscription year",
            "Document pickup and basic verification",
        ],
        "price": 1299,
        "visits_included": 5,
        "max_family_members": 5,
        "max_adult_members": 2,
        "max_child_members": 3,
        "document_verification": True,
        "online_submission": True,
        "document_storage": False,
        "priority_support": False,
        "sort_order": 50,
    },
    {
        "code": "elite",
        "plan_name": "Elite",
        "plan_description": "Individual doorstep assistance with one-year document storage.",
        "features": [
            "All Diamond benefits",
            "One-year digital document storage entitlement",
            "Claim-document history",
            "Priority support",
            "Digital document organization",
        ],
        "price": 1499,
        "visits_included": 3,
        "included_visit_distance_km": 10,
        "max_family_members": 1,
        "document_verification": True,
        "online_submission": True,
        "document_storage": True,
        "storage_duration_days": 365,
        "priority_support": True,
        "sort_order": 60,
    },
    {
        "code": "premium_family",
        "plan_name": "Premium Family",
        "plan_description": "Extended family assistance, with limits configurable by an administrator.",
        "features": [
            "All Family benefits",
            "5 shared base home visits per subscription year",
            "One-year digital document storage entitlement",
            "Priority support",
            "Claim submission assistance",
            "Additional visits and extended-family limit are awaiting admin configuration",
        ],
        "price": 1999,
        "visits_included": 5,
        "additional_visits": None,
        "max_family_members": None,
        "max_adult_members": None,
        "max_child_members": None,
        "document_verification": True,
        "online_submission": True,
        "document_storage": True,
        "storage_duration_days": 365,
        "priority_support": True,
        "sort_order": 70,
    },
)

_FAMILY_CODES = {"family", "premium_family"}


def _ensure_subscription_plans_sequence(db: Session) -> None:
    """Advance subscription_plans.id sequence when behind max(id).

    Uses nextval (USAGE) only - no setval/UPDATE privilege required. Never moves
    the sequence backward. A boundary case where last_value == max(id) may advance
    by one extra value when the sequence was already consistent; this is harmless
    and preserves existing IDs/data.
    """
    bind = db.get_bind()
    if bind is None or bind.dialect.name != "postgresql":
        return

    seq_name = db.execute(
        text("SELECT pg_get_serial_sequence('public.subscription_plans', 'id')")
    ).scalar()
    if not seq_name:
        return

    max_id = db.query(func.max(SubscriptionPlan.id)).scalar()
    if max_id is None:
        return
    max_id = int(max_id)

    row = db.execute(
        text(
            "SELECT last_value "
            "FROM pg_sequences "
            "WHERE schemaname = split_part(:seq, '.', 1) "
            "AND sequencename = split_part(:seq, '.', 2)"
        ),
        {"seq": str(seq_name)},
    ).first()
    last_value = int(row[0]) if row and row[0] is not None else None

    # Already safely ahead.
    if last_value is not None and last_value > max_id:
        return

    # Behind, unknown, or exact boundary: advance until nextval >= max_id.
    while True:
        current = int(
            db.execute(
                text("SELECT nextval(CAST(:seq AS regclass))"),
                {"seq": str(seq_name)},
            ).scalar()
        )
        if current >= max_id:
            return


_SEED_ADVISORY_LOCK_KEY = "rupaywala:subscription_plan_seed"


def _insert_canonical_plan(db: Session, values: dict) -> SubscriptionPlan:
    from app.services.plan_admin_service import ensure_current_version

    code = values["code"]
    plan_type = "family" if code in _FAMILY_CODES else "individual"
    # A family plan with no member limit is unconfigured, not unlimited. Keep it
    # hidden (but active) so it cannot be bought until an admin sets the limit.
    family_unconfigured = (
        plan_type == "family" and values.get("max_family_members") is None
    )
    publish = not family_unconfigured
    plan = SubscriptionPlan(
        **values,
        currency="INR",
        plan_type=plan_type,
        family_visit_mode="shared",
        family_benefit_mode="shared",
        validity_value=365,
        validity_unit="days",
        validity_days=365,
        unlimited_visits=False,
        addon_eligibility=_ADD_ONS,
        is_active=True,
        is_published=publish,
        is_archived=False,
        is_seeded=True,
        recommended=False,
    )
    db.add(plan)
    db.flush()

    # Publish an explicit service map immediately; legacy hidden fallbacks are
    # not used for newly seeded plans.
    for mapping in default_service_mapping_values(db, plan):
        db.add(PlanServiceEntitlement(plan_id=plan.id, **mapping))
    db.flush()
    if publish:
        ensure_current_version(
            db, plan, actor_id=None, change_summary="Canonical seed plan published"
        )
    return plan


def seed_subscription_plans(db: Session) -> None:
    """Insert missing canonical plans only. Never touch an existing row."""
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        # Serialize concurrent startup workers. Transaction-scoped lock releases
        # automatically on commit/rollback and cannot leak across pooled connections.
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
            {"lock_key": _SEED_ADVISORY_LOCK_KEY},
        )

    _ensure_subscription_plans_sequence(db)

    for values in _PLANS:
        existing = (
            db.query(SubscriptionPlan)
            .filter(SubscriptionPlan.code == values["code"])
            .first()
        )
        if existing is not None:
            # Deliberately do nothing: an administrator's state is authoritative.
            continue
        _insert_canonical_plan(db, values)

    db.commit()
