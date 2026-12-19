"""Administrator-facing subscription plan management.

This module owns the complete lifecycle of a dynamic plan:

* validation of prices, validity, family limits and typed benefits;
* immutable version creation (a published plan is never edited in place);
* benefit and per-service entitlement management;
* publish / deactivate / archive / safe-delete.

Every write is server-authoritative. Text features are display-only and can
never grant a service; access comes from :mod:`app.services.entitlement_service`.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.payment import Payment
from app.models.plan_benefit import PlanBenefit
from app.models.plan_service_entitlement import PlanServiceEntitlement
from app.models.plan_version import SubscriptionPlanVersion
from app.models.service_type import ServiceType
from app.models.subscription_plan import SubscriptionPlan
from app.models.user_subscription import UserSubscription
from app.services.entitlement_service import (
    OPERATIONAL_BENEFITS,
    UnknownOperationalBenefit,
    default_service_mapping_values,
    entitlements_from_configuration,
    normalise_service_code,
    plan_configuration,
    validate_benefit,
    validate_operational_benefit,
)

VALIDITY_UNITS = {"days", "months", "years"}
PLAN_TYPES = {"individual", "family"}
FAMILY_BENEFIT_MODES = {"shared", "individual"}
FAMILY_VISIT_MODES = {"shared"}


# ======================================================================
# Validity arithmetic (inclusive start and end)
# ======================================================================
def _add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def compute_validity_end(start: date, value: int, unit: str) -> date:
    """End date for an inclusive validity period.

    ``days``: start + N - 1. ``months``/``years``: calendar addition with
    month-end clamping, then minus one day (e.g. 31 Jan + 1 month -> 28/29 Feb).
    """
    value = int(value)
    if value < 1:
        raise ValueError("Validity value must be at least 1")
    if unit == "days":
        return start + timedelta(days=value - 1)
    if unit == "months":
        return _add_months(start, value) - timedelta(days=1)
    if unit == "years":
        return _add_months(start, value * 12) - timedelta(days=1)
    raise ValueError("Validity unit must be days, months or years")


def validity_span_days(value: int, unit: str, start: date | None = None) -> int:
    """Number of calendar days the period covers, used to sync ``validity_days``."""
    start = start or date.today()
    return (compute_validity_end(start, value, unit) - start).days + 1


def plan_validity_days(plan: SubscriptionPlan) -> int:
    value = int(plan.validity_value or plan.validity_days or 365)
    unit = plan.validity_unit or "days"
    try:
        return validity_span_days(value, unit)
    except ValueError:
        return int(plan.validity_days or 365)


# ======================================================================
# Validation helpers
# ======================================================================
def _clean_code(value: str | None, fallback: str) -> str:
    candidate = (value or "").strip().lower()
    if not candidate:
        candidate = re.sub(r"[^a-z0-9]+", "_", fallback.strip().lower()).strip("_")
    if not candidate or not re.fullmatch(r"[a-z0-9_]+", candidate):
        raise HTTPException(
            status_code=400,
            detail="Plan code may only contain lowercase letters, numbers and underscores",
        )
    return candidate


def _require_text(value: str | None, field: str, *, minimum: int = 2) -> str:
    text = (value or "").strip()
    if len(text) < minimum:
        raise HTTPException(
            status_code=400, detail=f"{field} must contain at least {minimum} characters"
        )
    return text


def validate_plan_values(values: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    """Validate and normalise a complete plan payload before database writes.

    ``update_plan`` merges the current row with the requested changes and calls
    this with ``partial=False`` so a partial PATCH can never silently reset an
    unrelated field (for example a family plan's type).
    """
    cleaned = dict(values)

    if not partial or "plan_name" in cleaned:
        cleaned["plan_name"] = _require_text(cleaned.get("plan_name"), "Plan name")

    if not partial or "price" in cleaned:
        price = cleaned.get("price")
        if price is None or Decimal(str(price)) < 0:
            raise HTTPException(status_code=400, detail="Price must be zero or greater")
        cleaned["price"] = Decimal(str(price))

    if "plan_description" in cleaned and cleaned["plan_description"] is not None:
        cleaned["plan_description"] = str(cleaned["plan_description"]).strip() or None

    if "currency" in cleaned and cleaned["currency"]:
        currency = str(cleaned["currency"]).strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise HTTPException(status_code=400, detail="Currency must be a 3-letter ISO code")
        cleaned["currency"] = currency

    plan_type = cleaned.get("plan_type") or "individual"
    if plan_type not in PLAN_TYPES:
        raise HTTPException(status_code=400, detail="Plan type must be individual or family")
    cleaned["plan_type"] = plan_type

    family_visit_mode = cleaned.get("family_visit_mode") or "shared"
    if family_visit_mode not in FAMILY_VISIT_MODES:
        raise HTTPException(
            status_code=400,
            detail=(
                "Family visits are shared by the visit ledger; family_visit_mode must be "
                "'shared'. Per-member visit allocation is not supported."
            ),
        )
    cleaned["family_visit_mode"] = family_visit_mode

    family_benefit_mode = cleaned.get("family_benefit_mode") or "shared"
    if family_benefit_mode not in FAMILY_BENEFIT_MODES:
        raise HTTPException(
            status_code=400, detail="family_benefit_mode must be shared or individual"
        )
    cleaned["family_benefit_mode"] = family_benefit_mode

    unit = cleaned.get("validity_unit") or "days"
    if unit not in VALIDITY_UNITS:
        raise HTTPException(status_code=400, detail="Validity unit must be days, months or years")
    cleaned["validity_unit"] = unit

    value = cleaned.get("validity_value")
    if value is None:
        value = cleaned.get("validity_days", 365)
    try:
        value = int(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Validity value must be a whole number")
    if value < 1 or value > 3650:
        raise HTTPException(status_code=400, detail="Validity value must be between 1 and 3650")
    cleaned["validity_value"] = value
    cleaned["validity_days"] = validity_span_days(value, unit)

    for key in (
        "visits_included",
        "additional_visits",
        "max_policies",
        "max_family_members",
        "max_adult_members",
        "max_child_members",
        "storage_duration_days",
        "sort_order",
    ):
        if key in cleaned and cleaned[key] is not None:
            try:
                cleaned[key] = int(cleaned[key])
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"{key} must be a whole number")
            if cleaned[key] < 0:
                raise HTTPException(status_code=400, detail=f"{key} cannot be negative")

    unlimited = bool(cleaned.get("unlimited_visits", False))
    cleaned["unlimited_visits"] = unlimited
    if unlimited:
        # An explicit unlimited flag is the only representation; no sentinel
        # number is stored anywhere.
        cleaned["visits_included"] = 0
        cleaned["additional_visits"] = None
    elif cleaned.get("visits_included") is None:
        cleaned["visits_included"] = 0

    if plan_type == "individual":
        cleaned["family_visit_mode"] = "shared"

    max_members = cleaned.get("max_family_members")
    max_adults = cleaned.get("max_adult_members")
    max_children = cleaned.get("max_child_members")
    if max_adults is not None and max_adults < 1:
        raise HTTPException(status_code=400, detail="max_adult_members must include the primary holder")
    if max_members is not None and max_members < 1:
        raise HTTPException(status_code=400, detail="max_family_members must include the primary holder")
    if (
        max_members is not None
        and max_adults is not None
        and max_children is not None
        and max_adults + max_children > max_members
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "Adult and child limits cannot exceed max_family_members "
                "(the subscriber counts toward the adult limit)"
            ),
        )

    return cleaned


def require_publishable_family(
    plan_type: str | None, max_family_members: int | None
) -> None:
    """Reject publishing a family plan whose member limit is unconfigured.

    ``NULL`` means "not configured", never "unlimited". The dedicated publish
    endpoint and the generic update path both use this guard so a PATCH that
    flips ``is_published`` cannot bypass it.
    """
    if (plan_type or "individual") == "family" and max_family_members is None:
        raise HTTPException(
            status_code=409,
            detail=(
                "Set the maximum number of family members before publishing a "
                "family plan. A missing limit is treated as unconfigured, not "
                "unlimited."
            ),
        )


# ======================================================================
# Serialisation
# ======================================================================
def _number(value):
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return value


def serialize_benefit(benefit: PlanBenefit) -> dict[str, Any]:
    return {
        "id": benefit.id,
        "code": benefit.code,
        "label": benefit.label,
        "description": benefit.description,
        "benefit_type": benefit.benefit_type,
        "value": benefit.value,
        "is_active": bool(benefit.is_active),
        "sort_order": int(benefit.sort_order or 0),
        "operational": benefit.benefit_type == "operational",
        "known_identifier": (
            benefit.code in OPERATIONAL_BENEFITS
            if benefit.benefit_type == "operational"
            else None
        ),
    }


def serialize_mapping(mapping: PlanServiceEntitlement) -> dict[str, Any]:
    return {
        "id": mapping.id,
        "service_type_id": mapping.service_type_id,
        "service_code": mapping.service_code,
        "service_name": mapping.service_type.name if mapping.service_type else None,
        "included": bool(mapping.included),
        "consumes_visit": bool(mapping.consumes_visit),
        "usage_limit": mapping.usage_limit,
        "is_active": bool(mapping.is_active),
        "notes": mapping.notes,
    }


def serialize_plan(
    db: Session,
    plan: SubscriptionPlan,
    *,
    include_history: bool = False,
    include_entitlements: bool = True,
) -> dict[str, Any]:
    benefits = (
        db.query(PlanBenefit)
        .filter(PlanBenefit.plan_id == plan.id)
        .order_by(PlanBenefit.sort_order, PlanBenefit.id)
        .all()
    )
    mappings = (
        db.query(PlanServiceEntitlement)
        .filter(PlanServiceEntitlement.plan_id == plan.id)
        .order_by(PlanServiceEntitlement.id)
        .all()
    )
    payload: dict[str, Any] = {
        "id": plan.id,
        "code": plan.code,
        "plan_name": plan.plan_name,
        "plan_description": plan.plan_description,
        "features": plan.features if isinstance(plan.features, list) else [],
        "price": _number(plan.price),
        "currency": plan.currency or "INR",
        "visits_included": int(plan.visits_included or 0),
        "additional_visits": plan.additional_visits,
        "included_visit_distance_km": _number(plan.included_visit_distance_km),
        "document_verification": bool(plan.document_verification),
        "online_submission": bool(plan.online_submission),
        "document_storage": bool(plan.document_storage),
        "storage_duration_days": plan.storage_duration_days,
        "priority_support": bool(plan.priority_support),
        "addon_eligibility": plan.addon_eligibility or {},
        "max_policies": plan.max_policies,
        "max_family_members": plan.max_family_members,
        "max_adult_members": plan.max_adult_members,
        "max_child_members": plan.max_child_members,
        "plan_type": plan.plan_type or "individual",
        "family_visit_mode": plan.family_visit_mode or "shared",
        "family_benefit_mode": plan.family_benefit_mode or "shared",
        "validity_value": int(plan.validity_value or plan.validity_days or 365),
        "validity_unit": plan.validity_unit or "days",
        "validity_days": int(plan.validity_days or 365),
        "effective_validity_days": plan_validity_days(plan),
        "unlimited_visits": bool(plan.unlimited_visits),
        "is_active": bool(plan.is_active),
        "is_published": bool(plan.is_published),
        "is_archived": bool(plan.is_archived),
        "is_seeded": bool(plan.is_seeded),
        "recommended": bool(plan.recommended),
        "sort_order": int(plan.sort_order or 0),
        "current_version_id": plan.current_version_id,
        "current_version_number": (
            plan.current_version.version_number if plan.current_version else None
        ),
        "benefits": [serialize_benefit(item) for item in benefits],
        "services": [serialize_mapping(item) for item in mappings],
        "created_at": plan.created_at,
        "updated_at": plan.updated_at,
    }
    if include_entitlements:
        config = plan_configuration(db, plan, benefits=benefits, mappings=mappings)
        payload["entitlements"] = entitlements_from_configuration(config)
    if include_history:
        versions = (
            db.query(SubscriptionPlanVersion)
            .filter(SubscriptionPlanVersion.plan_id == plan.id)
            .order_by(SubscriptionPlanVersion.version_number.desc())
            .all()
        )
        payload["versions"] = [
            {
                "id": version.id,
                "version_number": version.version_number,
                "change_summary": version.change_summary,
                "created_by": version.created_by,
                "created_at": version.created_at,
                "snapshot": version.snapshot,
            }
            for version in versions
        ]
    return payload


def customer_catalogue_entry(db: Session, plan: SubscriptionPlan) -> dict[str, Any]:
    """Customer-safe view of a published plan (no audit/version internals)."""
    detail = serialize_plan(db, plan, include_history=False, include_entitlements=True)
    entitlements = detail.pop("entitlements", {})
    operational = entitlements.get("operational_benefits") or {}
    payload = {
        "id": detail["id"],
        "code": detail["code"],
        "plan_name": detail["plan_name"],
        "plan_description": detail["plan_description"],
        "features": detail["features"],
        "price": detail["price"],
        "currency": detail["currency"],
        "plan_type": detail["plan_type"],
        "validity_value": detail["validity_value"],
        "validity_unit": detail["validity_unit"],
        "validity_days": detail["validity_days"],
        "unlimited_visits": detail["unlimited_visits"],
        "visits_included": detail["visits_included"],
        "additional_visits": detail["additional_visits"],
        "included_visit_distance_km": detail["included_visit_distance_km"],
        "max_family_members": detail["max_family_members"],
        "max_adult_members": detail["max_adult_members"],
        "max_child_members": detail["max_child_members"],
        "recommended": detail["recommended"],
        "sort_order": detail["sort_order"],
        "benefits": detail["benefits"],
        "services": detail["services"],
        "operational_benefits": operational,
        "display_benefits": entitlements.get("display_benefits") or [],
    }
    return payload


# ======================================================================
# Versioning
# ======================================================================
def _next_version_number(db: Session, plan_id: int) -> int:
    current = (
        db.query(func.max(SubscriptionPlanVersion.version_number))
        .filter(SubscriptionPlanVersion.plan_id == plan_id)
        .scalar()
    )
    return int(current or 0) + 1


def _lock_plan(db: Session, plan_id: int) -> SubscriptionPlan:
    """Lock the plan row and refresh any stale identity-map state.

    Every administrator mutation takes this lock before reading or changing
    published terms. That serialises concurrent edits: the second writer waits,
    then observes the version the first writer committed instead of returning a
    version that belongs to different changes.
    """
    plan = (
        db.query(SubscriptionPlan)
        .filter(SubscriptionPlan.id == plan_id)
        .populate_existing()
        .with_for_update()
        .first()
    )
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found")
    return plan


def _create_version(
    db: Session,
    plan: SubscriptionPlan,
    *,
    actor_id: int | None,
    change_summary: str | None,
) -> SubscriptionPlanVersion:
    """Create an immutable snapshot.

    The caller MUST already hold the plan row lock. Pending plan changes are
    flushed first so the snapshot describes the exact terms being saved, and the
    version number is read under that lock so concurrent writers cannot both
    create version N.
    """
    db.flush()
    mappings = (
        db.query(PlanServiceEntitlement)
        .filter(PlanServiceEntitlement.plan_id == plan.id)
        .all()
    )
    if not mappings:
        # The first explicit version freezes the legacy behaviour as real rows,
        # so a published plan never relies on a hidden fallback.
        for values in default_service_mapping_values(db, plan):
            db.add(PlanServiceEntitlement(plan_id=plan.id, **values))
        db.flush()
    snapshot = plan_configuration(db, plan)
    version = SubscriptionPlanVersion(
        plan_id=plan.id,
        version_number=_next_version_number(db, plan.id),
        snapshot=snapshot,
        change_summary=change_summary,
        created_by=actor_id,
    )
    db.add(version)
    db.flush()
    plan.current_version_id = version.id
    db.flush()
    return version


def ensure_current_version(
    db: Session,
    plan: SubscriptionPlan,
    *,
    actor_id: int | None = None,
    change_summary: str | None = None,
    lock: bool = True,
) -> SubscriptionPlanVersion:
    """Return the version sold to new purchases, materialising version 1 lazily.

    ``lock=False`` is used by callers that already hold the plan row lock and
    have pending edits; re-locking there would reload the row and discard them.
    """
    if lock and plan.id is not None:
        plan = _lock_plan(db, plan.id)
    if plan.current_version_id:
        version = db.get(SubscriptionPlanVersion, plan.current_version_id)
        if version is not None:
            return version
    version = _create_version(
        db,
        plan,
        actor_id=actor_id,
        change_summary=change_summary or "Initial version (legacy plan materialised)",
    )
    return version


def _bump_version(
    db: Session, plan: SubscriptionPlan, *, actor_id: int | None, summary: str
) -> SubscriptionPlanVersion | None:
    """Record an edit as a new version when the plan is (or was) published."""
    if not plan.is_published and not plan.current_version_id:
        return None
    return _create_version(db, plan, actor_id=actor_id, change_summary=summary)


def version_for_payment(db: Session, payment: Payment) -> SubscriptionPlanVersion | None:
    if not payment.plan_version_id:
        return None
    return db.get(SubscriptionPlanVersion, payment.plan_version_id)


# ======================================================================
# Plan CRUD
# ======================================================================
def get_plan_or_404(db: Session, plan_id: int) -> SubscriptionPlan:
    plan = db.get(SubscriptionPlan, plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found")
    return plan


def list_plans(db: Session, *, include_archived: bool = True) -> list[dict]:
    query = db.query(SubscriptionPlan)
    if not include_archived:
        query = query.filter(SubscriptionPlan.is_archived.is_(False))
    plans = query.order_by(
        SubscriptionPlan.sort_order, SubscriptionPlan.price, SubscriptionPlan.id
    ).all()
    return [serialize_plan(db, plan) for plan in plans]


def _insert_benefits(db: Session, plan: SubscriptionPlan, rows: list[dict[str, Any]]) -> None:
    """Insert/replace benefits on a plan without creating a version."""
    for row in rows or []:
        benefit_type = row.get("benefit_type", "display")
        label = _require_text(row.get("label"), "Benefit label", minimum=2)
        code = normalise_service_code(row.get("code") or label)
        try:
            validate_benefit(code, benefit_type)
        except UnknownOperationalBenefit as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        value = _validate_benefit_value(benefit_type, code, row.get("value"))
        benefit = (
            db.query(PlanBenefit)
            .filter(PlanBenefit.plan_id == plan.id, PlanBenefit.code == code)
            .first()
        )
        if benefit is None:
            benefit = PlanBenefit(plan_id=plan.id, code=code)
            db.add(benefit)
        benefit.label = label
        benefit.description = row.get("description")
        benefit.benefit_type = benefit_type
        benefit.value = value
        benefit.is_active = bool(row.get("is_active", True))
        benefit.sort_order = int(row.get("sort_order") or 0)
    db.flush()


def create_plan(db: Session, values: dict[str, Any], *, actor_id: int | None) -> SubscriptionPlan:
    raw = dict(values)
    benefits = raw.pop("benefits", []) or []
    services = raw.pop("services", None)
    cleaned = validate_plan_values(raw, partial=False)
    cleaned["code"] = _clean_code(cleaned.get("code"), cleaned["plan_name"])
    if db.query(SubscriptionPlan).filter(SubscriptionPlan.code == cleaned["code"]).first():
        raise HTTPException(status_code=409, detail="A plan with that code already exists")
    cleaned.setdefault("features", [])
    cleaned.setdefault("addon_eligibility", {})
    plan = SubscriptionPlan(**cleaned, created_by=actor_id, updated_by=actor_id)
    db.add(plan)
    db.flush()
    _insert_benefits(db, plan, benefits)
    if services is not None:
        replace_service_entitlements(
            db, plan.id, services, actor_id=actor_id, bump=False
        )
    if plan.is_published:
        publish_plan(db, plan.id, actor_id=actor_id)
    return plan


def update_plan(
    db: Session,
    plan_id: int,
    values: dict[str, Any],
    *,
    actor_id: int | None,
) -> SubscriptionPlan:
    plan = _lock_plan(db, plan_id)
    values = dict(values)
    benefits = values.pop("benefits", None)
    services = values.pop("services", None)
    current = {
        "plan_name": plan.plan_name,
        "plan_description": plan.plan_description,
        "features": plan.features if isinstance(plan.features, list) else [],
        "price": plan.price,
        "currency": plan.currency or "INR",
        "visits_included": plan.visits_included,
        "additional_visits": plan.additional_visits,
        "included_visit_distance_km": plan.included_visit_distance_km,
        "document_verification": plan.document_verification,
        "online_submission": plan.online_submission,
        "document_storage": plan.document_storage,
        "storage_duration_days": plan.storage_duration_days,
        "priority_support": plan.priority_support,
        "addon_eligibility": plan.addon_eligibility or {},
        "max_policies": plan.max_policies,
        "max_family_members": plan.max_family_members,
        "max_adult_members": plan.max_adult_members,
        "max_child_members": plan.max_child_members,
        "plan_type": plan.plan_type or "individual",
        "family_visit_mode": plan.family_visit_mode or "shared",
        "family_benefit_mode": plan.family_benefit_mode or "shared",
        "validity_value": plan.validity_value,
        "validity_unit": plan.validity_unit or "days",
        "validity_days": plan.validity_days,
        "unlimited_visits": plan.unlimited_visits,
        "is_active": plan.is_active,
        "is_published": plan.is_published,
        "recommended": plan.recommended,
        "sort_order": plan.sort_order,
    }
    if "code" in values:
        current["code"] = values["code"]
    current.update({key: value for key, value in values.items() if key != "code"})
    cleaned = validate_plan_values(current, partial=False)

    if "code" in values:
        code = _clean_code(values.get("code"), plan.plan_name)
        if code != plan.code:
            duplicate = (
                db.query(SubscriptionPlan)
                .filter(SubscriptionPlan.code == code, SubscriptionPlan.id != plan.id)
                .first()
            )
            if duplicate:
                raise HTTPException(status_code=409, detail="A plan with that code already exists")
        cleaned["code"] = code

    # A PATCH may set ``is_published`` directly. Enforce the same invariant as
    # publish_plan() *before* writing any field, so a rejected publication never
    # partially persists the other requested changes. Checking the merged result
    # also blocks clearing the limit on a plan that is already published.
    if cleaned.get("is_published"):
        require_publishable_family(
            cleaned.get("plan_type"), cleaned.get("max_family_members")
        )

    changed = False
    for key, value in cleaned.items():
        if getattr(plan, key, None) != value:
            setattr(plan, key, value)
            changed = True
    plan.updated_by = actor_id

    if benefits is not None:
        db.query(PlanBenefit).filter(PlanBenefit.plan_id == plan.id).delete(
            synchronize_session=False
        )
        db.flush()
        _insert_benefits(db, plan, benefits)
        changed = True

    if services is not None:
        replace_service_entitlements(
            db, plan.id, services, actor_id=actor_id, bump=False, lock=False
        )
        changed = True

    # A published (or versioned) plan is immutable history: the edit becomes a
    # new version for future purchases. Existing subscriptions keep snapshots.
    if changed:
        _bump_version(
            db,
            plan,
            actor_id=actor_id,
            summary="Plan terms updated by administrator",
        )
    elif plan.is_published and not plan.current_version_id:
        ensure_current_version(
            db,
            plan,
            actor_id=actor_id,
            change_summary="Published by administrator",
            lock=False,
        )
    db.flush()
    return plan


def publish_plan(db: Session, plan_id: int, *, actor_id: int | None) -> SubscriptionPlan:
    plan = _lock_plan(db, plan_id)
    if plan.is_archived:
        raise HTTPException(status_code=409, detail="Un-archive the plan before publishing it")
    require_publishable_family(plan.plan_type, plan.max_family_members)
    validate_plan_values(
        {
            "plan_name": plan.plan_name,
            "price": plan.price,
            "plan_type": plan.plan_type,
            "family_visit_mode": plan.family_visit_mode,
            "family_benefit_mode": plan.family_benefit_mode,
            "validity_value": plan.validity_value,
            "validity_unit": plan.validity_unit,
            "unlimited_visits": plan.unlimited_visits,
            "visits_included": plan.visits_included,
            "max_family_members": plan.max_family_members,
            "max_adult_members": plan.max_adult_members,
            "max_child_members": plan.max_child_members,
        },
        partial=False,
    )
    # Publishing is itself the moment the terms are frozen for sale.
    if not plan.is_published or not plan.current_version_id:
        ensure_current_version(
            db,
            plan,
            actor_id=actor_id,
            change_summary="Published by administrator",
            lock=False,
        )
    plan.is_published = True
    plan.is_active = True
    plan.updated_by = actor_id
    db.flush()
    return plan


def set_active(db: Session, plan_id: int, active: bool, *, actor_id: int | None) -> SubscriptionPlan:
    plan = _lock_plan(db, plan_id)
    # Deactivation never touches existing subscriptions or version snapshots.
    plan.is_active = active
    plan.updated_by = actor_id
    db.flush()
    return plan


def set_archived(
    db: Session, plan_id: int, archived: bool, *, actor_id: int | None
) -> SubscriptionPlan:
    plan = _lock_plan(db, plan_id)
    plan.is_archived = archived
    plan.updated_by = actor_id
    if archived:
        # Archiving hides the plan from the customer catalogue but never
        # invalidates subscriptions already sold under it.
        plan.is_published = False
    db.flush()
    return plan


def delete_plan(db: Session, plan_id: int, *, actor_id: int | None) -> None:
    plan = _lock_plan(db, plan_id)
    subscription_count = (
        db.query(func.count(UserSubscription.id))
        .filter(UserSubscription.plan_id == plan.id)
        .scalar()
        or 0
    )
    payment_count = (
        db.query(func.count(Payment.id)).filter(Payment.plan_id == plan.id).scalar() or 0
    )
    version_count = (
        db.query(func.count(SubscriptionPlanVersion.id))
        .filter(SubscriptionPlanVersion.plan_id == plan.id)
        .scalar()
        or 0
    )
    if subscription_count or payment_count or version_count:
        raise HTTPException(
            status_code=409,
            detail=(
                "This plan has subscription, payment or version history and cannot be "
                "permanently deleted. Deactivate or archive it instead."
            ),
        )
    plan.current_version_id = None
    db.flush()
    db.query(PlanBenefit).filter(PlanBenefit.plan_id == plan.id).delete(
        synchronize_session=False
    )
    db.query(PlanServiceEntitlement).filter(
        PlanServiceEntitlement.plan_id == plan.id
    ).delete(synchronize_session=False)
    db.delete(plan)
    db.flush()


# ======================================================================
# Benefits
# ======================================================================
def _validate_benefit_value(benefit_type: str, code: str, value: Any) -> Any:
    if benefit_type == "display":
        return value
    spec = validate_operational_benefit(code)
    if spec.value_type == "boolean":
        return bool(value)
    if spec.value_type == "integer":
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=400, detail=f"{spec.label} requires a whole number"
            )
    if spec.value_type == "number":
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"{spec.label} requires a number")
    return str(value or "")


def upsert_benefit(
    db: Session,
    plan_id: int,
    values: dict[str, Any],
    *,
    benefit_id: int | None = None,
    actor_id: int | None,
) -> PlanBenefit:
    plan = _lock_plan(db, plan_id)
    benefit_type = values.get("benefit_type", "display")
    label = _require_text(values.get("label"), "Benefit label", minimum=2)
    code = (values.get("code") or "").strip()
    if not code:
        code = normalise_service_code(label)
    else:
        code = normalise_service_code(code)
    try:
        validate_benefit(code, benefit_type)
    except UnknownOperationalBenefit as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    value = _validate_benefit_value(benefit_type, code, values.get("value"))

    if benefit_id is not None:
        benefit = (
            db.query(PlanBenefit)
            .filter(PlanBenefit.id == benefit_id, PlanBenefit.plan_id == plan.id)
            .first()
        )
        if benefit is None:
            raise HTTPException(status_code=404, detail="Benefit not found")
    else:
        benefit = (
            db.query(PlanBenefit)
            .filter(PlanBenefit.plan_id == plan.id, PlanBenefit.code == code)
            .first()
        )
        if benefit is None:
            benefit = PlanBenefit(plan_id=plan.id, code=code, label=label)
            db.add(benefit)

    duplicate = (
        db.query(PlanBenefit)
        .filter(
            PlanBenefit.plan_id == plan.id,
            PlanBenefit.code == code,
            PlanBenefit.id != benefit.id,
        )
        .first()
        if benefit.id
        else None
    )
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="That benefit code already exists on this plan")

    benefit.label = label
    benefit.description = values.get("description")
    benefit.benefit_type = benefit_type
    benefit.value = value
    benefit.is_active = bool(values.get("is_active", True))
    benefit.sort_order = int(values.get("sort_order") or 0)
    db.flush()

    _bump_version(
        db,
        plan,
        actor_id=actor_id,
        summary=f"Benefit '{code}' updated by administrator",
    )
    db.flush()
    return benefit


def remove_benefit(
    db: Session, plan_id: int, benefit_id: int, *, actor_id: int | None
) -> None:
    plan = _lock_plan(db, plan_id)
    benefit = (
        db.query(PlanBenefit)
        .filter(PlanBenefit.id == benefit_id, PlanBenefit.plan_id == plan.id)
        .first()
    )
    if benefit is None:
        raise HTTPException(status_code=404, detail="Benefit not found")
    code = benefit.code
    db.delete(benefit)
    db.flush()
    _bump_version(
        db, plan, actor_id=actor_id, summary=f"Benefit '{code}' removed by administrator"
    )
    db.flush()


# ======================================================================
# Service entitlements
# ======================================================================
def _service_for_mapping(
    db: Session, *, service_type_id: int | None, service_code: str | None
) -> ServiceType:
    service = None
    if service_type_id is not None:
        service = db.get(ServiceType, service_type_id)
    elif service_code:
        service = (
            db.query(ServiceType)
            .filter(func.lower(ServiceType.code) == normalise_service_code(service_code))
            .first()
        )
    if service is None:
        raise HTTPException(status_code=404, detail="Service type not found")
    return service


def upsert_service_entitlement(
    db: Session,
    plan_id: int,
    values: dict[str, Any],
    *,
    mapping_id: int | None = None,
    actor_id: int | None,
) -> PlanServiceEntitlement:
    plan = _lock_plan(db, plan_id)
    service = _service_for_mapping(
        db,
        service_type_id=values.get("service_type_id"),
        service_code=values.get("service_code"),
    )
    code = normalise_service_code(service.code)

    if mapping_id is not None:
        mapping = (
            db.query(PlanServiceEntitlement)
            .filter(
                PlanServiceEntitlement.id == mapping_id,
                PlanServiceEntitlement.plan_id == plan.id,
            )
            .first()
        )
        if mapping is None:
            raise HTTPException(status_code=404, detail="Service entitlement not found")
    else:
        mapping = (
            db.query(PlanServiceEntitlement)
            .filter(
                PlanServiceEntitlement.plan_id == plan.id,
                or_(
                    PlanServiceEntitlement.service_type_id == service.id,
                    PlanServiceEntitlement.service_code == code,
                ),
            )
            .first()
        )
        if mapping is None:
            mapping = PlanServiceEntitlement(plan_id=plan.id)
            db.add(mapping)

    usage_limit = values.get("usage_limit")
    if usage_limit is not None:
        try:
            usage_limit = int(usage_limit)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="usage_limit must be a whole number")
        if usage_limit < 1:
            raise HTTPException(status_code=400, detail="usage_limit must be at least 1")

    mapping.service_type_id = service.id
    mapping.service_code = code
    mapping.included = bool(values.get("included", True))
    mapping.consumes_visit = bool(values.get("consumes_visit", True))
    mapping.usage_limit = usage_limit
    mapping.is_active = bool(values.get("is_active", True))
    mapping.notes = values.get("notes")
    db.flush()

    _bump_version(
        db,
        plan,
        actor_id=actor_id,
        summary=f"Service entitlement '{code}' updated by administrator",
    )
    db.flush()
    return mapping


def remove_service_entitlement(
    db: Session, plan_id: int, mapping_id: int, *, actor_id: int | None
) -> None:
    plan = _lock_plan(db, plan_id)
    mapping = (
        db.query(PlanServiceEntitlement)
        .filter(
            PlanServiceEntitlement.id == mapping_id,
            PlanServiceEntitlement.plan_id == plan.id,
        )
        .first()
    )
    if mapping is None:
        raise HTTPException(status_code=404, detail="Service entitlement not found")
    code = mapping.service_code
    db.delete(mapping)
    db.flush()
    _bump_version(
        db,
        plan,
        actor_id=actor_id,
        summary=f"Service entitlement '{code}' removed by administrator",
    )
    db.flush()


def replace_service_entitlements(
    db: Session,
    plan_id: int,
    rows: list[dict[str, Any]],
    *,
    actor_id: int | None,
    bump: bool = True,
    lock: bool = True,
) -> list[PlanServiceEntitlement]:
    """Replace the complete mapping set atomically (admin bulk editor).

    ``lock=False`` is used by ``update_plan`` after it has already taken the
    plan lock; re-locking would reload the row and discard pending edits.
    """
    plan = _lock_plan(db, plan_id) if lock else get_plan_or_404(db, plan_id)
    seen: set[int] = set()
    for row in rows:
        service = _service_for_mapping(
            db,
            service_type_id=row.get("service_type_id"),
            service_code=row.get("service_code"),
        )
        if service.id in seen:
            raise HTTPException(
                status_code=400,
                detail=f"Service '{service.code}' is listed more than once",
            )
        seen.add(service.id)
        usage_limit = row.get("usage_limit")
        if usage_limit is not None and int(usage_limit) < 1:
            raise HTTPException(status_code=400, detail="usage_limit must be at least 1")

    db.query(PlanServiceEntitlement).filter(
        PlanServiceEntitlement.plan_id == plan.id
    ).delete(synchronize_session=False)
    db.flush()
    created: list[PlanServiceEntitlement] = []
    for row in rows:
        service = _service_for_mapping(
            db,
            service_type_id=row.get("service_type_id"),
            service_code=row.get("service_code"),
        )
        mapping = PlanServiceEntitlement(
            plan_id=plan.id,
            service_type_id=service.id,
            service_code=normalise_service_code(service.code),
            included=bool(row.get("included", True)),
            consumes_visit=bool(row.get("consumes_visit", True)),
            usage_limit=row.get("usage_limit"),
            is_active=bool(row.get("is_active", True)),
            notes=row.get("notes"),
        )
        db.add(mapping)
        created.append(mapping)
    db.flush()
    if bump:
        _bump_version(
            db, plan, actor_id=actor_id, summary="Complete service map updated by administrator"
        )
    db.flush()
    return created


__all__ = [
    "VALIDITY_UNITS",
    "compute_validity_end",
    "create_plan",
    "customer_catalogue_entry",
    "delete_plan",
    "ensure_current_version",
    "get_plan_or_404",
    "list_plans",
    "plan_validity_days",
    "publish_plan",
    "remove_benefit",
    "remove_service_entitlement",
    "replace_service_entitlements",
    "serialize_plan",
    "set_active",
    "set_archived",
    "update_plan",
    "upsert_benefit",
    "upsert_service_entitlement",
    "validity_span_days",
    "validate_plan_values",
    "version_for_payment",
]
