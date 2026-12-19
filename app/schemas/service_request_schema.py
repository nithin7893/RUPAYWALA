import math
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator


LOCATION_TYPES = {"current_location", "saved_home", "other_address"}


def _strip_required_text(v: str) -> str:
    value = (v or "").strip()
    if not value:
        raise ValueError("This field is required")
    return value


def _validate_lat_lng_pair(lat: float, lng: float) -> None:
    if lat == 0.0 and lng == 0.0:
        raise ValueError("Enter a valid service location")


# ======================================================================
# Location search / place details
# ======================================================================
class LocationSearchRequest(BaseModel):
    query: str = Field(..., min_length=3, max_length=200)
    # Optional Google Places autocomplete session token (client-generated and
    # reused for the whole selection session). Additive and backward compatible.
    session_token: Optional[str] = Field(default=None, max_length=128)

    @field_validator("query")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


class PlaceSuggestionResponse(BaseModel):
    place_id: str
    name: str
    address: str
    # Autocomplete suggestions do not carry coordinates; they are optional so
    # clients do not receive invented locations.
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class PlaceDetailsResponse(BaseModel):
    place_id: Optional[str] = None
    name: str
    address: str
    latitude: float
    longitude: float
    city: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None
    country: Optional[str] = None


class PlaceDetailsRequest(BaseModel):
    place_id: str = Field(..., min_length=1, max_length=200)
    session_token: Optional[str] = Field(default=None, max_length=128)


class ReverseGeocodeRequest(BaseModel):
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)

    @model_validator(mode="after")
    def _reject_origin(self) -> "ReverseGeocodeRequest":
        _validate_lat_lng_pair(self.latitude, self.longitude)
        return self


# ======================================================================
# Distance / charge
# ======================================================================
class DistanceQuoteRequest(BaseModel):
    """Either a branch_id, or an explicit destination coordinate pair."""

    customer_latitude: float = Field(..., ge=-90, le=90)
    customer_longitude: float = Field(..., ge=-180, le=180)
    branch_id: Optional[int] = Field(default=None, gt=0)
    destination_latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    destination_longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    base_amount: float = Field(default=0.0, ge=0)


class DistanceQuoteResponse(BaseModel):
    branch_id: Optional[int] = None
    branch_name: Optional[str] = None
    distance_km: float
    duration_minutes: float
    threshold_km: float
    charge_per_km: float
    round_trip_factor: float
    excess_distance_km: float
    base_amount: float
    extra_charge: float
    tax_percent: float
    tax_amount: float
    total_amount: float
    within_threshold: bool
    requires_payment: bool
    message: str


# ======================================================================
# Shared service-location snapshot (booking-time, not signed pricing)
# ======================================================================
class ServiceLocationSnapshot(BaseModel):
    service_location_type: Optional[str] = Field(default=None, max_length=30)
    service_address_line: Optional[str] = Field(default=None, max_length=255)
    service_area: Optional[str] = Field(default=None, max_length=200)
    service_city: Optional[str] = Field(default=None, max_length=100)
    service_state: Optional[str] = Field(default=None, max_length=100)
    service_postal_code: Optional[str] = Field(default=None, max_length=20)
    service_formatted_address: Optional[str] = Field(default=None, max_length=1000)
    service_latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    service_longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    service_place_id: Optional[str] = Field(default=None, max_length=200)

    @field_validator("service_location_type")
    @classmethod
    def _validate_location_type(cls, v):
        if v is None or str(v).strip() == "":
            return None
        value = str(v).strip()
        if value not in LOCATION_TYPES:
            raise ValueError(
                "service_location_type must be one of: current_location, saved_home, other_address"
            )
        return value

    @field_validator("service_postal_code")
    @classmethod
    def _validate_postal(cls, v):
        if v is None or str(v).strip() == "":
            return None
        value = str(v).strip()
        if not value.isdigit() or len(value) != 6:
            raise ValueError("PIN code must be 6 digits")
        return value

    @model_validator(mode="after")
    def _check_snapshot_coords(self):
        lat, lng = self.service_latitude, self.service_longitude
        if lat is None and lng is None:
            return self
        if lat is None or lng is None:
            raise ValueError("Both service_latitude and service_longitude are required")
        _validate_lat_lng_pair(float(lat), float(lng))
        return self


# ======================================================================
# Fixed, persisted quotation
# ======================================================================
class QuoteCreate(ServiceLocationSnapshot):
    """Inputs for a fixed quotation.

    The client never supplies a price, distance, tax or amount. Every monetary
    value is calculated by the backend from the effective database pricing
    configuration.
    """

    service_type_id: Optional[int] = Field(default=None, gt=0)
    request_type: str = Field(..., min_length=2, max_length=100)
    family_member_id: Optional[int] = Field(default=None, gt=0)
    policy_id: int = Field(..., gt=0)
    branch_id: int = Field(..., gt=0)

    customer_latitude: float = Field(..., ge=-90, le=90)
    customer_longitude: float = Field(..., ge=-180, le=180)
    customer_address: str = Field(..., min_length=5, max_length=1000)
    customer_place_id: Optional[str] = Field(default=None, max_length=200)

    # Optional preferred appointment slot (requested, not confirmed).
    preferred_slot_start: Optional[datetime] = None
    preferred_slot_end: Optional[datetime] = None
    alternate_slot_start: Optional[datetime] = None
    alternate_slot_end: Optional[datetime] = None
    scheduling_instructions: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("request_type", "customer_address")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @field_validator("customer_latitude", "customer_longitude")
    @classmethod
    def _finite(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("Coordinates must be finite numbers")
        return v

    @model_validator(mode="after")
    def _reject_origin_placeholder(self) -> "QuoteCreate":
        # Missing coordinates must never be silently treated as 0,0.
        if self.customer_latitude == 0.0 and self.customer_longitude == 0.0:
            raise ValueError("Enter a valid service location")
        return self


class QuoteResponse(BaseModel):
    """Customer-visible quote summary. Values come from the persisted row."""

    quote_id: str
    status: str

    service_type_id: Optional[int] = None
    service_type_name: Optional[str] = None
    request_type: str

    branch_id: Optional[int] = None
    branch_name: Optional[str] = None
    branch_address: Optional[str] = None
    policy_id: Optional[int] = None
    policy_label: Optional[str] = None
    family_member_id: Optional[int] = None

    distance_km: Optional[float] = None
    duration_minutes: Optional[float] = None
    threshold_km: Optional[float] = None
    charge_per_km: Optional[float] = None
    round_trip_factor: Optional[float] = None
    excess_distance_km: Optional[float] = None
    entitlement_included_distance_km: Optional[float] = None

    base_amount: float = 0.0
    extra_charge: float = 0.0
    tax_percent: Optional[float] = None
    tax_amount: float = 0.0
    total_amount: float = 0.0
    currency: str = "INR"

    within_threshold: bool = False
    requires_payment: bool = False

    # Service location snapshot (booking context)
    service_location_type: Optional[str] = None
    service_address_line: Optional[str] = None
    service_area: Optional[str] = None
    service_city: Optional[str] = None
    service_state: Optional[str] = None
    service_postal_code: Optional[str] = None
    service_formatted_address: Optional[str] = None
    service_latitude: Optional[float] = None
    service_longitude: Optional[float] = None
    service_place_id: Optional[str] = None

    created_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    consumed_at: Optional[datetime] = None
    service_request_id: Optional[int] = None


# ======================================================================
# Service request
# ======================================================================
class SchedulingSlotInput(BaseModel):
    preferred_slot_start: Optional[datetime] = None
    preferred_slot_end: Optional[datetime] = None
    alternate_slot_start: Optional[datetime] = None
    alternate_slot_end: Optional[datetime] = None
    scheduling_instructions: Optional[str] = Field(default=None, max_length=1000)


class ServiceRequestCreate(ServiceLocationSnapshot):
    policy_id: int = Field(..., gt=0)
    family_member_id: Optional[int] = Field(default=None, gt=0)
    request_type: str = Field(..., min_length=2, max_length=100)
    description: Optional[str] = Field(default=None, max_length=2000)
    service_type_id: Optional[int] = Field(default=None, gt=0)

    customer_latitude: float = Field(..., ge=-90, le=90)
    customer_longitude: float = Field(..., ge=-180, le=180)
    customer_address: str = Field(..., min_length=5, max_length=1000)
    customer_place_id: Optional[str] = Field(default=None, max_length=200)

    branch_id: int = Field(..., gt=0)

    # Additive and optional: existing clients can keep using the legacy
    # recalculation path, while quote-backed submissions are fixed-price.
    quote_id: Optional[str] = Field(default=None, max_length=128)

    # Optional preferred appointment slot (requested, not confirmed).
    preferred_slot_start: Optional[datetime] = None
    preferred_slot_end: Optional[datetime] = None
    alternate_slot_start: Optional[datetime] = None
    alternate_slot_end: Optional[datetime] = None
    scheduling_instructions: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("request_type", "customer_address")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


class ServiceRequestUpdateStatus(BaseModel):
    status: str
    reason: Optional[str] = Field(default=None, max_length=255)


class ServiceRequestResponse(BaseModel):
    id: int
    reference: str
    user_id: int
    policy_id: Optional[int] = None
    policy_label: Optional[str] = None
    service_type_id: Optional[int] = None
    request_type: str
    description: Optional[str] = None

    customer_latitude: Optional[float] = None
    customer_longitude: Optional[float] = None
    customer_address: Optional[str] = None

    # Service location snapshot (booking-time)
    service_location_type: Optional[str] = None
    service_address_line: Optional[str] = None
    service_area: Optional[str] = None
    service_city: Optional[str] = None
    service_state: Optional[str] = None
    service_postal_code: Optional[str] = None
    service_formatted_address: Optional[str] = None
    service_latitude: Optional[float] = None
    service_longitude: Optional[float] = None
    service_place_id: Optional[str] = None

    branch_id: Optional[int] = None
    branch_name: Optional[str] = None
    branch_address: Optional[str] = None
    branch_latitude: Optional[float] = None
    branch_longitude: Optional[float] = None

    distance_km: Optional[float] = None
    duration_minutes: Optional[float] = None
    threshold_km: Optional[float] = None
    charge_per_km: Optional[float] = None
    round_trip_factor: Optional[float] = None
    excess_distance_km: Optional[float] = None

    base_amount: float = 0.0
    extra_charge: float = 0.0
    tax_percent: Optional[float] = None
    tax_amount: float = 0.0
    total_amount: float = 0.0
    charge_paid: bool = True
    requires_payment: bool = False

    subscription_id: Optional[int] = None
    family_member_id: Optional[int] = None
    visit_required: bool = True
    visit_consumed: bool = False

    status: str
    status_label: str
    cancellation_reason: Optional[str] = None
    completion_notes: Optional[str] = None
    proof_image_url: Optional[str] = None
    proof_document_id: Optional[str] = None

    assignment: Optional["AssignmentSummary"] = None
    payment: Optional["PaymentSummary"] = None
    scheduling: Optional["SchedulingSummary"] = None

    assigned_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class AssignmentSummary(BaseModel):
    assignment_id: int
    field_member_id: int
    field_member_name: Optional[str] = None
    field_member_phone: Optional[str] = None
    employee_code: Optional[str] = None
    status: str
    assigned_at: Optional[datetime] = None


class PaymentSummary(BaseModel):
    txn_id: str
    amount: float
    status: str
    utr_number: Optional[str] = None
    created_at: Optional[datetime] = None


class SchedulingSummary(BaseModel):
    scheduling_status: Optional[str] = None
    scheduling_status_label: Optional[str] = None
    preferred_slot_start: Optional[datetime] = None
    preferred_slot_end: Optional[datetime] = None
    alternate_slot_start: Optional[datetime] = None
    alternate_slot_end: Optional[datetime] = None
    proposed_slot_start: Optional[datetime] = None
    proposed_slot_end: Optional[datetime] = None
    confirmed_slot_start: Optional[datetime] = None
    confirmed_slot_end: Optional[datetime] = None
    scheduling_instructions: Optional[str] = None
    slot_rejection_reason: Optional[str] = None
    slot_reschedule_reason: Optional[str] = None
    slot_reviewed_at: Optional[datetime] = None
    slot_confirmed_at: Optional[datetime] = None


class SchedulingHistoryItem(BaseModel):
    id: int
    action: str
    from_status: Optional[str] = None
    to_status: Optional[str] = None
    requested_slot_start: Optional[datetime] = None
    requested_slot_end: Optional[datetime] = None
    proposed_slot_start: Optional[datetime] = None
    proposed_slot_end: Optional[datetime] = None
    confirmed_slot_start: Optional[datetime] = None
    confirmed_slot_end: Optional[datetime] = None
    actor_user_id: Optional[int] = None
    actor_role: Optional[str] = None
    note: Optional[str] = None
    created_at: Optional[datetime] = None


class SlotActionRequest(BaseModel):
    preferred_slot_start: Optional[datetime] = None
    preferred_slot_end: Optional[datetime] = None
    alternate_slot_start: Optional[datetime] = None
    alternate_slot_end: Optional[datetime] = None
    proposed_slot_start: Optional[datetime] = None
    proposed_slot_end: Optional[datetime] = None
    note: Optional[str] = Field(default=None, max_length=1000)
    reason: Optional[str] = Field(default=None, max_length=1000)


class ProposeSlotRequest(BaseModel):
    proposed_slot_start: datetime
    proposed_slot_end: datetime
    reason: Optional[str] = Field(default=None, max_length=1000)


class RejectSlotRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


class RescheduleRequest(BaseModel):
    preferred_slot_start: datetime
    preferred_slot_end: datetime
    alternate_slot_start: Optional[datetime] = None
    alternate_slot_end: Optional[datetime] = None
    note: Optional[str] = Field(default=None, max_length=1000)


class ServiceTypeResponse(BaseModel):
    id: int
    code: str
    name: str
    description: Optional[str] = None
    icon: Optional[str] = None

    class Config:
        from_attributes = True


class CompleteRequestPayload(BaseModel):
    completion_notes: str = Field(..., min_length=5, max_length=2000)


class StartRequestPayload(BaseModel):
    note: Optional[str] = Field(default=None, max_length=500)


ServiceRequestResponse.model_rebuild()
