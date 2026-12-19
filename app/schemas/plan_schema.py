"""Schemas for dynamic subscription plans, benefits and service entitlements."""

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PlanBenefitInput(BaseModel):
    code: Optional[str] = Field(default=None, max_length=80)
    label: str = Field(..., min_length=2, max_length=160)
    description: Optional[str] = Field(default=None, max_length=2000)
    benefit_type: Literal["operational", "display"] = "display"
    value: Any = None
    is_active: bool = True
    sort_order: int = 0


class PlanServiceEntitlementInput(BaseModel):
    service_type_id: Optional[int] = Field(default=None, gt=0)
    service_code: Optional[str] = Field(default=None, max_length=50)
    included: bool = True
    consumes_visit: bool = True
    usage_limit: Optional[int] = Field(default=None, ge=1, le=100000)
    is_active: bool = True
    notes: Optional[str] = Field(default=None, max_length=1000)


class SubscriptionPlanCreate(BaseModel):
    code: Optional[str] = Field(default=None, min_length=2, max_length=50, pattern=r"^[a-z0-9_]+$")
    plan_name: str = Field(..., min_length=2, max_length=100)
    plan_description: Optional[str] = Field(default=None, max_length=2000)
    features: list[str] = Field(default_factory=list)
    price: float = Field(..., ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    visits_included: int = Field(default=0, ge=0, le=1000)
    additional_visits: Optional[int] = Field(default=None, ge=0, le=1000)
    unlimited_visits: bool = False
    included_visit_distance_km: Optional[float] = Field(default=None, ge=0, le=1000)
    document_verification: bool = False
    online_submission: bool = False
    document_storage: bool = False
    storage_duration_days: Optional[int] = Field(default=None, ge=1, le=3650)
    priority_support: bool = False
    addon_eligibility: dict[str, bool] = Field(default_factory=dict)
    validity_value: int = Field(default=365, ge=1, le=3650)
    validity_unit: Literal["days", "months", "years"] = "days"
    validity_days: Optional[int] = Field(default=None, ge=1, le=3650)
    max_policies: Optional[int] = Field(default=None, ge=0)
    max_family_members: Optional[int] = Field(default=None, ge=1)
    max_adult_members: Optional[int] = Field(default=None, ge=1)
    max_child_members: Optional[int] = Field(default=None, ge=0)
    plan_type: Literal["individual", "family"] = "individual"
    family_visit_mode: Literal["shared"] = "shared"
    family_benefit_mode: Literal["shared", "individual"] = "shared"
    is_active: bool = True
    is_published: bool = False
    recommended: bool = False
    sort_order: int = 0
    benefits: list[PlanBenefitInput] = Field(default_factory=list)
    services: list[PlanServiceEntitlementInput] = Field(default_factory=list)

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        return value.strip().upper()


class SubscriptionPlanUpdate(BaseModel):
    code: Optional[str] = Field(default=None, min_length=2, max_length=50, pattern=r"^[a-z0-9_]+$")
    plan_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    plan_description: Optional[str] = Field(default=None, max_length=2000)
    features: Optional[list[str]] = None
    price: Optional[float] = Field(default=None, ge=0)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    visits_included: Optional[int] = Field(default=None, ge=0, le=1000)
    additional_visits: Optional[int] = Field(default=None, ge=0, le=1000)
    unlimited_visits: Optional[bool] = None
    included_visit_distance_km: Optional[float] = Field(default=None, ge=0, le=1000)
    document_verification: Optional[bool] = None
    online_submission: Optional[bool] = None
    document_storage: Optional[bool] = None
    storage_duration_days: Optional[int] = Field(default=None, ge=1, le=3650)
    priority_support: Optional[bool] = None
    addon_eligibility: Optional[dict[str, bool]] = None
    validity_value: Optional[int] = Field(default=None, ge=1, le=3650)
    validity_unit: Optional[Literal["days", "months", "years"]] = None
    validity_days: Optional[int] = Field(default=None, ge=1, le=3650)
    max_policies: Optional[int] = Field(default=None, ge=0)
    max_family_members: Optional[int] = Field(default=None, ge=1)
    max_adult_members: Optional[int] = Field(default=None, ge=1)
    max_child_members: Optional[int] = Field(default=None, ge=0)
    plan_type: Optional[Literal["individual", "family"]] = None
    family_visit_mode: Optional[Literal["shared"]] = None
    family_benefit_mode: Optional[Literal["shared", "individual"]] = None
    is_active: Optional[bool] = None
    is_published: Optional[bool] = None
    recommended: Optional[bool] = None
    sort_order: Optional[int] = None
    benefits: Optional[list[PlanBenefitInput]] = None
    services: Optional[list[PlanServiceEntitlementInput]] = None

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: Optional[str]) -> Optional[str]:
        return value.strip().upper() if value else value


class PlanBenefitResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    label: str
    description: Optional[str] = None
    benefit_type: str
    value: Any = None
    is_active: bool = True
    sort_order: int = 0
    operational: bool = False
    known_identifier: Optional[bool] = None


class PlanServiceEntitlementResponse(BaseModel):
    id: int
    service_type_id: int
    service_code: str
    service_name: Optional[str] = None
    included: bool = True
    consumes_visit: bool = True
    usage_limit: Optional[int] = None
    is_active: bool = True
    notes: Optional[str] = None


class PlanVersionResponse(BaseModel):
    id: int
    version_number: int
    change_summary: Optional[str] = None
    created_by: Optional[int] = None
    created_at: Optional[datetime] = None
    snapshot: dict = Field(default_factory=dict)


class AdminPlanResponse(BaseModel):
    id: int
    code: Optional[str] = None
    plan_name: str
    plan_description: Optional[str] = None
    features: list[str] = Field(default_factory=list)
    price: float
    currency: str = "INR"
    visits_included: int = 0
    additional_visits: Optional[int] = None
    included_visit_distance_km: Optional[float] = None
    document_verification: bool = False
    online_submission: bool = False
    document_storage: bool = False
    storage_duration_days: Optional[int] = None
    priority_support: bool = False
    addon_eligibility: dict = Field(default_factory=dict)
    max_policies: Optional[int] = None
    max_family_members: Optional[int] = None
    max_adult_members: Optional[int] = None
    max_child_members: Optional[int] = None
    plan_type: str = "individual"
    family_visit_mode: str = "shared"
    family_benefit_mode: str = "shared"
    validity_value: int = 365
    validity_unit: str = "days"
    validity_days: int = 365
    effective_validity_days: int = 365
    unlimited_visits: bool = False
    is_active: bool = True
    is_published: bool = False
    is_archived: bool = False
    is_seeded: bool = False
    recommended: bool = False
    sort_order: int = 0
    current_version_id: Optional[int] = None
    current_version_number: Optional[int] = None
    benefits: list[PlanBenefitResponse] = Field(default_factory=list)
    services: list[PlanServiceEntitlementResponse] = Field(default_factory=list)
    entitlements: dict = Field(default_factory=dict)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    versions: Optional[list[PlanVersionResponse]] = None


class PlanDeleteResponse(BaseModel):
    message: str
    id: int
