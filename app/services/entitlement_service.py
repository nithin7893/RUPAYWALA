"""Central subscription entitlement authority.

This module replaces the hard-coded service classification that used to live in
``SubscriptionService``. Every consumer - the customer catalogue, eligibility
check, quotation creation/consumption, request creation and visit accounting -
must ask this module whether a service is included and whether it consumes a
visit.

Security rules
--------------
* Structured plan benefits are typed. Only identifiers in
  :data:`OPERATIONAL_BENEFITS` may be marked ``operational``; display-only text
  can never grant access.
* Service access comes from an explicit per-plan service mapping. A plan that
  defines mappings is authoritative: an unmapped service is not included.
* Legacy plans without mappings keep the historical classification until they
  are next published or purchased, at which point a version snapshot freezes the
  new rules.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.service_type import ServiceType
from app.models.user_subscription import SubscriptionStatus, UserSubscription

logger = logging.getLogger(__name__)


# ======================================================================
# Typed operational benefit registry
# ======================================================================
@dataclass(frozen=True)
class OperationalBenefitSpec:
    code: str
    label: str
    value_type: str  # boolean | integer | number | text
    entitlement_key: str | None = None
    description: str | None = None


OPERATIONAL_BENEFITS: dict[str, OperationalBenefitSpec] = {
    "claim_form_assistance": OperationalBenefitSpec(
        "claim_form_assistance", "Claim form assistance", "boolean"
    ),
    "document_scanning": OperationalBenefitSpec(
        "document_scanning", "Document scanning", "boolean"
    ),
    "document_organization": OperationalBenefitSpec(
        "document_organization", "Document organisation", "boolean"
    ),
    "claim_document_checklist": OperationalBenefitSpec(
        "claim_document_checklist", "Claim document checklist", "boolean"
    ),
    "document_verification": OperationalBenefitSpec(
        "document_verification",
        "Document verification",
        "boolean",
        entitlement_key="document_verification",
    ),
    "online_submission": OperationalBenefitSpec(
        "online_submission",
        "Online submission",
        "boolean",
        entitlement_key="online_submission",
    ),
    "document_storage": OperationalBenefitSpec(
        "document_storage",
        "Document storage",
        "boolean",
        entitlement_key="document_storage",
    ),
    "storage_duration_days": OperationalBenefitSpec(
        "storage_duration_days",
        "Storage duration",
        "integer",
        entitlement_key="storage_duration_days",
    ),
    "priority_support": OperationalBenefitSpec(
        "priority_support",
        "Priority support",
        "boolean",
        entitlement_key="priority_support",
    ),
    "included_home_visits": OperationalBenefitSpec(
        "included_home_visits",
        "Included home visits",
        "integer",
        entitlement_key="visits_included",
    ),
    "unlimited_home_visits": OperationalBenefitSpec(
        "unlimited_home_visits",
        "Unlimited home visits",
        "boolean",
        entitlement_key="unlimited_visits",
    ),
    "included_visit_distance_km": OperationalBenefitSpec(
        "included_visit_distance_km",
        "Included visit distance",
        "number",
        entitlement_key="included_visit_distance_km",
    ),
    "max_family_members": OperationalBenefitSpec(
        "max_family_members",
        "Maximum family members",
        "integer",
        entitlement_key="max_family_members",
    ),
    "max_adult_members": OperationalBenefitSpec(
        "max_adult_members",
        "Maximum adult members",
        "integer",
        entitlement_key="max_adult_members",
    ),
    "max_child_members": OperationalBenefitSpec(
        "max_child_members",
        "Maximum child members",
        "integer",
        entitlement_key="max_child_members",
    ),
    "max_policies": OperationalBenefitSpec(
        "max_policies",
        "Maximum policies",
        "integer",
        entitlement_key="max_policies",
    ),
}

BENEFIT_TYPES = {"operational", "display"}

#: Historical digital services that never consumed a doorstep visit.
LEGACY_DIGITAL_SERVICES = {
    "claim_form_assistance",
    "document_scanning",
    "document_organization",
    "claim_document_checklist",
}

#: Services historically gated by a boolean plan entitlement.
LEGACY_GATED_SERVICES = {
    "document_verification": "document_verification",
    "online_submission": "online_submission",
}


class UnknownOperationalBenefit(ValueError):
    """Raised when an admin tries to store an unknown operational identifier."""


def normalise_service_code(value: str | None) -> str:
    import re

    return re.sub(r"[\s-]+", "_", (value or "").strip().lower())


def validate_operational_benefit(code: str) -> OperationalBenefitSpec:
    if code not in OPERATIONAL_BENEFITS:
        raise UnknownOperationalBenefit(
            f"Unknown operational benefit '{code}'. Operational benefits must be one of "
            f"{sorted(OPERATIONAL_BENEFITS)}."
        )
    return OPERATIONAL_BENEFITS[code]


def validate_benefit(code: str, benefit_type: str) -> None:
    if benefit_type not in BENEFIT_TYPES:
        raise ValueError("Benefit type must be 'operational' or 'display'.")
    if benefit_type == "operational":
        validate_operational_benefit(code)


# ======================================================================
# Decision value object
# ======================================================================
@dataclass
class EntitlementDecision:
    service_code: str
    service_type_id: int | None
    allowed: bool = False
    included: bool = False
    consumes_visit: bool = False
    reason: str | None = None
    source: str = "none"  # mapping | legacy | none
    usage_limit: int | None = None
    usage_used: int = 0
    usage_remaining: int | None = None
    unlimited_visits: bool = False
    remaining_visits: int | None = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "service_code": self.service_code,
            "service_type_id": self.service_type_id,
            "allowed": self.allowed,
            "included": self.included,
            "consumes_visit": self.consumes_visit,
            "reason": self.reason,
            "source": self.source,
            "usage_limit": self.usage_limit,
            "usage_used": self.usage_used,
            "usage_remaining": self.usage_remaining,
            "unlimited_visits": self.unlimited_visits,
            "remaining_visits": self.remaining_visits,
        }


# ======================================================================
# Snapshot / plan helpers
# ======================================================================
def _decimal(value) -> float | None:
    if value is None:
        return None
    return float(value)


def plan_features(plan) -> list[str]:
    value = getattr(plan, "features", None)
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def benefits_for_plan(db: Session, plan) -> list:
    from app.models.plan_benefit import PlanBenefit

    return (
        db.query(PlanBenefit)
        .filter(PlanBenefit.plan_id == plan.id)
        .order_by(PlanBenefit.sort_order, PlanBenefit.id)
        .all()
    )


def service_mappings_for_plan(db: Session, plan) -> list:
    from app.models.plan_service_entitlement import PlanServiceEntitlement

    return (
        db.query(PlanServiceEntitlement)
        .filter(PlanServiceEntitlement.plan_id == plan.id)
        .order_by(PlanServiceEntitlement.id)
        .all()
    )


def _benefit_snapshot(benefit) -> dict[str, Any]:
    return {
        "code": benefit.code,
        "label": benefit.label,
        "description": benefit.description,
        "benefit_type": benefit.benefit_type,
        "value": benefit.value,
        "is_active": bool(benefit.is_active),
        "sort_order": int(benefit.sort_order or 0),
    }


def _mapping_snapshot(mapping) -> dict[str, Any]:
    return {
        "service_type_id": mapping.service_type_id,
        "service_code": mapping.service_code,
        "included": bool(mapping.included),
        "consumes_visit": bool(mapping.consumes_visit),
        "usage_limit": mapping.usage_limit,
        "is_active": bool(mapping.is_active),
        "notes": mapping.notes,
    }


def plan_configuration(
    db: Session,
    plan,
    *,
    benefits: list | None = None,
    mappings: list | None = None,
) -> dict[str, Any]:
    """Complete serialisable plan configuration used for immutable versions."""
    benefits = benefits_for_plan(db, plan) if benefits is None else benefits
    mappings = service_mappings_for_plan(db, plan) if mappings is None else mappings
    return {
        "plan_name": plan.plan_name,
        "code": plan.code,
        "description": plan.plan_description,
        "features": plan_features(plan),
        "price": _decimal(plan.price),
        "currency": plan.currency or "INR",
        "visits_included": int(plan.visits_included or 0),
        "additional_visits": plan.additional_visits,
        "included_visit_distance_km": _decimal(plan.included_visit_distance_km),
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
        "unlimited_visits": bool(plan.unlimited_visits),
        "recommended": bool(plan.recommended),
        "sort_order": int(plan.sort_order or 0),
        "benefits": [_benefit_snapshot(item) for item in benefits],
        "service_entitlements": [_mapping_snapshot(item) for item in mappings],
    }


def entitlements_from_configuration(config: dict[str, Any]) -> dict[str, Any]:
    """Flatten a full plan configuration into the subscription snapshot.

    Legacy keys stay at the top level so every existing reader keeps working;
    the typed structures are additive.
    """
    mappings = {
        normalise_service_code(item.get("service_code")): {
            "service_type_id": item.get("service_type_id"),
            "included": bool(item.get("included", True)),
            "consumes_visit": bool(item.get("consumes_visit", True)),
            "usage_limit": item.get("usage_limit"),
            "is_active": bool(item.get("is_active", True)),
        }
        for item in config.get("service_entitlements", [])
        if item.get("is_active", True)
    }
    benefits = config.get("benefits", [])
    operational = {
        item.get("code"): item.get("value")
        for item in benefits
        if item.get("is_active", True) and item.get("benefit_type") == "operational"
    }
    display = [
        item.get("label")
        for item in benefits
        if item.get("is_active", True) and item.get("benefit_type") == "display"
    ]
    return {
        # Legacy keys (unchanged shape).
        "visits_included": int(config.get("visits_included") or 0),
        "additional_visits": config.get("additional_visits"),
        "included_visit_distance_km": config.get("included_visit_distance_km"),
        "max_family_members": config.get("max_family_members"),
        "max_adult_members": config.get("max_adult_members"),
        "max_child_members": config.get("max_child_members"),
        "document_verification": bool(config.get("document_verification")),
        "online_submission": bool(config.get("online_submission")),
        "document_storage": bool(config.get("document_storage")),
        "storage_duration_days": config.get("storage_duration_days"),
        "priority_support": bool(config.get("priority_support")),
        "addon_eligibility": config.get("addon_eligibility") or {},
        # Phase 3 additions.
        "currency": config.get("currency") or "INR",
        "plan_type": config.get("plan_type") or "individual",
        "family_visit_mode": config.get("family_visit_mode") or "shared",
        "family_benefit_mode": config.get("family_benefit_mode") or "shared",
        "validity_value": int(config.get("validity_value") or 365),
        "validity_unit": config.get("validity_unit") or "days",
        "validity_days": int(config.get("validity_days") or 365),
        "unlimited_visits": bool(config.get("unlimited_visits")),
        "max_policies": config.get("max_policies"),
        "operational_benefits": operational,
        "display_benefits": display,
        "service_entitlements": mappings,
    }


def entitlements_for_plan(plan, *, version=None) -> dict[str, Any]:
    """Return the entitlement snapshot a purchase should receive."""
    if version is not None and isinstance(version.snapshot, dict):
        return entitlements_from_configuration(version.snapshot)
    # Legacy shape constructed directly from columns (no DB session required).
    config = {
        "plan_name": plan.plan_name,
        "code": plan.code,
        "description": plan.plan_description,
        "features": plan_features(plan),
        "price": _decimal(plan.price),
        "currency": getattr(plan, "currency", None) or "INR",
        "visits_included": int(plan.visits_included or 0),
        "additional_visits": plan.additional_visits,
        "included_visit_distance_km": _decimal(plan.included_visit_distance_km),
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
        "plan_type": getattr(plan, "plan_type", None) or "individual",
        "family_visit_mode": getattr(plan, "family_visit_mode", None) or "shared",
        "family_benefit_mode": getattr(plan, "family_benefit_mode", None) or "shared",
        "validity_value": int(getattr(plan, "validity_value", None) or plan.validity_days or 365),
        "validity_unit": getattr(plan, "validity_unit", None) or "days",
        "validity_days": int(plan.validity_days or 365),
        "unlimited_visits": bool(getattr(plan, "unlimited_visits", False)),
        "benefits": [],
        "service_entitlements": [],
    }
    return entitlements_from_configuration(config)


def entitlements_for_subscription(subscription: UserSubscription) -> dict[str, Any]:
    """Return the stored entitlement snapshot, falling back to the plan row.

    Reserved metadata such as ``snapshot_provenance`` is carried through for
    auditing only. Callers resolve capabilities from the explicit keys
    (``service_entitlements``/``operational_benefits``); unknown metadata never
    grants access.
    """
    snapshot = subscription.entitlements_snapshot
    if isinstance(snapshot, dict) and snapshot:
        return snapshot
    if subscription.plan is not None:
        return entitlements_for_plan(subscription.plan)
    return {}


# ======================================================================
# Default mappings for newly seeded plans
# ======================================================================
def default_service_mapping_values(db: Session, plan_or_entitlements) -> list[dict]:
    """Derive a complete, explicit mapping set from legacy semantics.

    Used only when creating a canonical seeded plan or lazily materialising a
    legacy plan's first version. Admins can then change individual rows without
    any code release.
    """
    if isinstance(plan_or_entitlements, dict):
        entitlements = plan_or_entitlements
    else:
        entitlements = entitlements_for_plan(plan_or_entitlements)

    services = (
        db.query(ServiceType)
        .filter(ServiceType.is_active.is_(True))
        .order_by(ServiceType.sort_order, ServiceType.id)
        .all()
    )
    rows: list[dict] = []
    for service in services:
        code = normalise_service_code(service.code)
        included = True
        consumes_visit = True
        if code in LEGACY_DIGITAL_SERVICES:
            included = True
            consumes_visit = False
        elif code in LEGACY_GATED_SERVICES:
            included = bool(entitlements.get(LEGACY_GATED_SERVICES[code], False))
            consumes_visit = False
        rows.append(
            {
                "service_type_id": service.id,
                "service_code": code,
                "included": included,
                "consumes_visit": consumes_visit,
                "usage_limit": None,
                "is_active": True,
            }
        )
    return rows


# ======================================================================
# Runtime decisions
# ======================================================================
def _service_usage_count(
    db: Session,
    *,
    subscription_id: int,
    service_code: str,
    service_type_id: int | None,
    family_member_id: int | None,
) -> int:
    from app.models.service_request import RequestStatus, ServiceRequest

    query = db.query(ServiceRequest).filter(
        ServiceRequest.subscription_id == subscription_id,
        ServiceRequest.status != RequestStatus.cancelled,
    )
    if service_type_id is not None:
        query = query.filter(ServiceRequest.service_type_id == service_type_id)
    elif service_code:
        query = query.filter(ServiceRequest.request_type == service_code)
    if family_member_id is not None:
        query = query.filter(ServiceRequest.family_member_id == family_member_id)
    return int(query.count())


def _legacy_fields(
    entitlements: dict[str, Any], code: str
) -> tuple[bool, bool, str]:
    if code in LEGACY_DIGITAL_SERVICES:
        return True, False, "legacy-digital"
    if code in LEGACY_GATED_SERVICES:
        key = LEGACY_GATED_SERVICES[code]
        if not entitlements.get(key, False):
            return False, False, f"{key} is not included in this plan."
        return True, False, "legacy-boolean"
    return True, True, "legacy-visit"


def resolve_service_entitlement(
    db: Session,
    subscription: UserSubscription,
    service_code: str | None,
    *,
    service_type_id: int | None = None,
    family_member_id: int | None = None,
) -> EntitlementDecision:
    code = normalise_service_code(service_code)
    entitlements = entitlements_for_subscription(subscription)
    mappings = entitlements.get("service_entitlements") or {}
    unlimited = bool(
        subscription.unlimited_visits or entitlements.get("unlimited_visits")
    )
    remaining = subscription.remaining_visits
    decision = EntitlementDecision(
        service_code=code,
        service_type_id=service_type_id,
        unlimited_visits=unlimited,
        remaining_visits=remaining,
    )

    if not isinstance(mappings, dict) or not mappings:
        included, consumes_visit, source = _legacy_fields(entitlements, code)
        decision.source = source
        decision.included = included
        decision.consumes_visit = consumes_visit
        if not included:
            decision.reason = (
                f"{code.replace('_', ' ').title()} is not included in your active plan."
            )
            return decision
    else:
        mapping = mappings.get(code)
        if mapping is None or not bool(mapping.get("included", False)):
            decision.source = "mapping"
            decision.reason = (
                "This service is not included in your active plan. "
                "Choose a plan that covers it or contact support."
            )
            return decision
        decision.source = "mapping"
        decision.included = True
        decision.consumes_visit = bool(mapping.get("consumes_visit", True))
        decision.usage_limit = mapping.get("usage_limit")
        if decision.usage_limit is not None:
            benefit_mode = entitlements.get("family_benefit_mode", "shared")
            scoped_member_id = family_member_id if benefit_mode == "individual" else None
            used = _service_usage_count(
                db,
                subscription_id=subscription.id,
                service_code=code,
                service_type_id=service_type_id or mapping.get("service_type_id"),
                family_member_id=scoped_member_id,
            )
            decision.usage_used = used
            decision.usage_remaining = max(0, int(decision.usage_limit) - used)
            if used >= int(decision.usage_limit):
                decision.reason = (
                    "The usage limit for this service on your plan has been reached."
                )
                return decision

    if decision.consumes_visit and not unlimited and (remaining or 0) <= 0:
        decision.reason = (
            "No included home visits remain. Purchase an additional visit or renew "
            "your plan to continue."
        )
        return decision

    decision.allowed = True
    return decision


def authorize_service(
    db: Session,
    subscription: UserSubscription,
    service_code: str | None,
    *,
    service_type_id: int | None = None,
    family_member_id: int | None = None,
) -> EntitlementDecision:
    """Resolve and raise a customer-safe 403 when access is not allowed."""
    if subscription.status != SubscriptionStatus.active:
        raise HTTPException(
            status_code=403,
            detail="Your subscription is not active. Choose a plan to request a service.",
        )
    decision = resolve_service_entitlement(
        db,
        subscription,
        service_code,
        service_type_id=service_type_id,
        family_member_id=family_member_id,
    )
    if not decision.allowed:
        raise HTTPException(status_code=403, detail=decision.reason)
    return decision


def eligibility_summary(subscription: UserSubscription | None) -> dict[str, Any]:
    if subscription is None:
        return {
            "has_active_subscription": False,
            "eligible": False,
            "browse_only": True,
            "reason": "Choose an active subscription to request services.",
            "subscription_id": None,
            "plan_name": None,
            "status": "none",
            "unlimited_visits": False,
            "remaining_visits": 0,
            "entitlements": {},
        }
    entitlements = entitlements_for_subscription(subscription)
    unlimited = bool(subscription.unlimited_visits or entitlements.get("unlimited_visits"))
    remaining = subscription.remaining_visits
    if subscription.status != SubscriptionStatus.active:
        reason = "Your subscription is not active. Renew to request services."
        eligible = False
    elif not unlimited and (remaining or 0) <= 0:
        reason = "You have used all included home visits. Renew to request another service."
        eligible = False
    else:
        reason = None
        eligible = True
    return {
        "has_active_subscription": subscription.status == SubscriptionStatus.active,
        "eligible": eligible,
        "browse_only": not eligible,
        "reason": reason,
        "subscription_id": subscription.id,
        "plan_name": subscription.plan_name_snapshot
        or (subscription.plan.plan_name if subscription.plan else None),
        "status": subscription.status.value,
        "unlimited_visits": unlimited,
        "remaining_visits": remaining,
        "start_date": subscription.start_date,
        "end_date": subscription.end_date,
        "entitlements": entitlements,
    }


def service_catalogue_for_subscription(
    db: Session, subscription: UserSubscription | None
) -> list[dict[str, Any]]:
    services = (
        db.query(ServiceType)
        .filter(ServiceType.is_active.is_(True))
        .order_by(ServiceType.sort_order, ServiceType.id)
        .all()
    )
    rows: list[dict[str, Any]] = []
    for service in services:
        if subscription is None:
            decision = EntitlementDecision(
                service_code=normalise_service_code(service.code),
                service_type_id=service.id,
                reason="Choose an active subscription to use this service.",
            )
        elif subscription.status != SubscriptionStatus.active:
            decision = EntitlementDecision(
                service_code=normalise_service_code(service.code),
                service_type_id=service.id,
                reason="Your subscription is not active. Renew to use this service.",
            )
        else:
            decision = resolve_service_entitlement(
                db,
                subscription,
                service.code,
                service_type_id=service.id,
            )
        rows.append(
            {
                "id": service.id,
                "code": service.code,
                "name": service.name,
                "description": service.description,
                "icon": service.icon,
                "included": decision.included,
                "available": decision.allowed,
                "consumes_visit": decision.consumes_visit,
                "usage_limit": decision.usage_limit,
                "usage_remaining": decision.usage_remaining,
                "reason": decision.reason,
                "source": decision.source,
            }
        )
    return rows


def display_benefits(entitlements: dict[str, Any]) -> list[str]:
    values = entitlements.get("display_benefits") or []
    return [str(item) for item in values if str(item).strip()]


__all__ = [
    "BENEFIT_TYPES",
    "EntitlementDecision",
    "LEGACY_DIGITAL_SERVICES",
    "LEGACY_GATED_SERVICES",
    "OPERATIONAL_BENEFITS",
    "OperationalBenefitSpec",
    "UnknownOperationalBenefit",
    "authorize_service",
    "default_service_mapping_values",
    "display_benefits",
    "eligibility_summary",
    "entitlements_for_plan",
    "entitlements_for_subscription",
    "entitlements_from_configuration",
    "normalise_service_code",
    "plan_configuration",
    "resolve_service_entitlement",
    "service_catalogue_for_subscription",
    "validate_benefit",
    "validate_operational_benefit",
]
