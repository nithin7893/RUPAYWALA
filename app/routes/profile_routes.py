"""Customer profile endpoints - always scoped to the signed-in user."""

import logging
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.customer_profile import CustomerProfile
from app.models.policy import Policy
from app.models.user import User
from app.schemas.profile_schema import (
    HomeAddressPayload,
    HomeAddressResponse,
    ProfileCreate,
    ProfileResponse,
    ProfileUpdate,
)
from app.services.pricing_service import get_pricing_config
from app.services.subscription_service import SubscriptionService
from app.services.visit_service import VisitService
from app.utils.dependencies import customer_required

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/profile", tags=["Profile"])


def _coord_to_str(value):
    if value is None or value == "":
        return None
    return str(float(value))


def _coord_to_float(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _compose_formatted_address(*, house_number=None, street_name=None, area_locality=None, city=None, state=None, pincode=None, formatted_address=None):
    if formatted_address and str(formatted_address).strip():
        return str(formatted_address).strip()
    parts = [house_number, street_name, area_locality, city, state, pincode]
    cleaned = [str(p).strip() for p in parts if p and str(p).strip()]
    return ", ".join(cleaned) if cleaned else None


def _apply(profile: CustomerProfile, payload) -> CustomerProfile:
    data = payload.model_dump(exclude_unset=True)
    # Handle lat/lng stored as strings in DB.
    if "home_latitude" in data:
        data["home_latitude"] = _coord_to_str(data["home_latitude"])
    if "home_longitude" in data:
        data["home_longitude"] = _coord_to_str(data["home_longitude"])
    for field, value in data.items():
        setattr(profile, field, value)

    # Keep legacy/default coordinate fields in sync.
    if profile.home_latitude:
        profile.default_address_latitude = profile.home_latitude
    if profile.home_longitude:
        profile.default_address_longitude = profile.home_longitude

    # Keep legacy address text in sync when structured address is present.
    composed = _compose_formatted_address(
        house_number=profile.house_number,
        street_name=profile.street_name,
        area_locality=profile.area_locality,
        city=profile.city,
        state=profile.state,
        pincode=profile.pincode,
        formatted_address=profile.formatted_address,
    )
    if composed:
        profile.formatted_address = composed
        if not profile.address:
            profile.address = composed

    # Required fields for a "complete" profile.
    profile.profile_completed = bool(profile.full_name and profile.phone_number)
    return profile


@router.post("/create", response_model=ProfileResponse, status_code=status.HTTP_201_CREATED)
def create_profile(
    payload: ProfileCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(customer_required),
):
    existing = (
        db.query(CustomerProfile)
        .filter(CustomerProfile.user_id == current_user.id)
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=409, detail="A profile already exists. Use PUT /profile to update it."
        )

    profile = CustomerProfile(user_id=current_user.id)
    _apply(profile, payload)
    if not profile.phone_number:
        profile.phone_number = current_user.phone_number
    if not profile.email:
        profile.email = current_user.email

    db.add(profile)
    db.commit()
    db.refresh(profile)
    return _profile_response(profile, current_user)


@router.put("/update", response_model=ProfileResponse)
def update_profile(
    payload: ProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(customer_required),
):
    profile = (
        db.query(CustomerProfile)
        .filter(CustomerProfile.user_id == current_user.id)
        .first()
    )
    if profile is None:
        profile = CustomerProfile(user_id=current_user.id, full_name=payload.full_name)
        db.add(profile)

    _apply(profile, payload)
    if not profile.phone_number:
        profile.phone_number = current_user.phone_number

    # The profile email is contact information only. It is deliberately never
    # copied into User.email: that column is an account identity used for
    # sign-in and linking, so its ownership must be proved through a dedicated
    # verification flow rather than an arbitrary profile update.
    if profile.phone_number and current_user.phone_number is None:
        current_user.phone_number = profile.phone_number

    db.commit()
    db.refresh(profile)
    return _profile_response(profile, current_user)


@router.get("/me", response_model=ProfileResponse)
def my_profile(
    db: Session = Depends(get_db), current_user: User = Depends(customer_required)
):
    profile = (
        db.query(CustomerProfile)
        .filter(CustomerProfile.user_id == current_user.id)
        .first()
    )
    if profile is None:
        # Return a placeholder so the app can render the form straight away.
        return _profile_response(None, current_user)
    return _profile_response(profile, current_user)


def _profile_response(profile: CustomerProfile | None, current_user: User) -> ProfileResponse:
    return ProfileResponse(
        id=profile.id if profile else 0,
        user_id=current_user.id,
        full_name=profile.full_name if profile else (current_user.username or ""),
        date_of_birth=profile.date_of_birth if profile else None,
        gender=profile.gender if profile else None,
        email=(profile.email if profile else None) or current_user.email,
        phone_number=(profile.phone_number if profile else None) or current_user.phone_number,
        address=profile.address if profile else None,
        city=profile.city if profile else None,
        state=profile.state if profile else None,
        pincode=profile.pincode if profile else None,
        house_number=profile.house_number if profile else None,
        street_name=profile.street_name if profile else None,
        area_locality=profile.area_locality if profile else None,
        address_instructions=profile.address_instructions if profile else None,
        formatted_address=profile.formatted_address if profile else None,
        home_place_id=profile.home_place_id if profile else None,
        home_latitude=_coord_to_float(profile.home_latitude) if profile else None,
        home_longitude=_coord_to_float(profile.home_longitude) if profile else None,
        policy_number=profile.policy_number if profile else None,
        insurance_provider=profile.insurance_provider if profile else None,
        policy_type=profile.policy_type if profile else None,
        policy_details=profile.policy_details if profile else None,
        policy_valid_from=profile.policy_valid_from if profile else None,
        policy_valid_till=profile.policy_valid_till if profile else None,
        emergency_contact_name=profile.emergency_contact_name if profile else None,
        emergency_contact_number=profile.emergency_contact_number if profile else None,
        profile_completed=bool(profile and profile.profile_completed),
        created_at=profile.created_at if profile else None,
        updated_at=profile.updated_at if profile else None,
    )


def _home_address_response(profile: CustomerProfile | None) -> HomeAddressResponse:
    if profile is None:
        return HomeAddressResponse(has_saved_address=False)
    lat = _coord_to_float(profile.home_latitude)
    lng = _coord_to_float(profile.home_longitude)
    has = bool(
        profile.house_number and profile.street_name and profile.area_locality
        and profile.city and profile.state and profile.pincode
        and lat is not None and lng is not None
    )
    return HomeAddressResponse(
        house_number=profile.house_number,
        street_name=profile.street_name,
        area_locality=profile.area_locality,
        city=profile.city,
        state=profile.state,
        pincode=profile.pincode,
        address_instructions=profile.address_instructions,
        formatted_address=profile.formatted_address or _compose_formatted_address(
            house_number=profile.house_number, street_name=profile.street_name,
            area_locality=profile.area_locality, city=profile.city,
            state=profile.state, pincode=profile.pincode,
        ),
        place_id=profile.home_place_id,
        latitude=lat,
        longitude=lng,
        has_saved_address=has,
    )


@router.get("/address", response_model=HomeAddressResponse)
def get_home_address(
    db: Session = Depends(get_db), current_user: User = Depends(customer_required)
):
    profile = db.query(CustomerProfile).filter(CustomerProfile.user_id == current_user.id).first()
    return _home_address_response(profile)


@router.put("/address", response_model=HomeAddressResponse)
def save_home_address(
    payload: HomeAddressPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(customer_required),
):
    profile = db.query(CustomerProfile).filter(CustomerProfile.user_id == current_user.id).first()
    if profile is None:
        profile = CustomerProfile(
            user_id=current_user.id,
            full_name=current_user.username or "Customer",
            phone_number=current_user.phone_number,
            email=current_user.email,
        )
        db.add(profile)
        db.flush()

    profile.house_number = payload.house_number
    profile.street_name = payload.street_name
    profile.area_locality = payload.area_locality
    profile.city = payload.city
    profile.state = payload.state
    profile.pincode = payload.pincode
    profile.address_instructions = payload.address_instructions
    profile.home_place_id = payload.place_id
    profile.home_latitude = _coord_to_str(payload.latitude)
    profile.home_longitude = _coord_to_str(payload.longitude)
    profile.default_address_latitude = profile.home_latitude
    profile.default_address_longitude = profile.home_longitude
    profile.formatted_address = _compose_formatted_address(
        house_number=payload.house_number, street_name=payload.street_name,
        area_locality=payload.area_locality, city=payload.city,
        state=payload.state, pincode=payload.pincode,
        formatted_address=payload.formatted_address,
    )
    profile.address = profile.formatted_address
    profile.profile_completed = bool(profile.full_name and profile.phone_number)

    db.commit()
    db.refresh(profile)
    return _home_address_response(profile)


@router.get("/summary")
def profile_summary(
    db: Session = Depends(get_db), current_user: User = Depends(customer_required)
):
    """Everything the profile screen needs in one call."""
    profile = (
        db.query(CustomerProfile)
        .filter(CustomerProfile.user_id == current_user.id)
        .first()
    )
    balance = VisitService.get_balance(db, current_user.id)
    subscription = SubscriptionService.current(db, current_user.id)
    config = get_pricing_config(db)

    policy_count = (
        db.query(func.count(Policy.id))
        .filter(Policy.user_id == current_user.id, Policy.is_active.is_(True))
        .scalar() or 0
    )
    active_policies = policy_count
    expiring_soon = (
        db.query(func.count(Policy.id))
        .filter(
            Policy.user_id == current_user.id,
            Policy.is_active.is_(True),
            Policy.expiry_date.isnot(None),
            Policy.expiry_date >= date.today(),
            Policy.expiry_date <= date.today() + timedelta(days=60),
        )
        .scalar() or 0
    )

    plan = subscription.plan if subscription else None
    return {
        "profile": _profile_response(profile, current_user),
        "home_address": _home_address_response(profile),
        "visits": {
            "has_active_subscription": balance["has_active_subscription"],
            "total_visits": balance["total_visits"],
            "used_visits": balance["used_visits"],
            "remaining_visits": balance["remaining_visits"],
            "end_date": balance["end_date"],
            "plan_name": plan.plan_name if plan else None,
        },
        "policies": {
            "active": active_policies,
            "total": policy_count,
            "expiring_within_60_days": expiring_soon,
        },
        "pricing": {
            "threshold_km": config.threshold_km,
            "charge_per_km": config.charge_per_km,
            "tax_percent": config.tax_percent,
            "round_trip_factor": config.round_trip_factor,
        },
    }
