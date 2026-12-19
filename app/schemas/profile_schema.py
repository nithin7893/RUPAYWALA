from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

GENDERS = {"male", "female", "other"}
LOCATION_TYPES = {"current_location", "saved_home", "other_address"}


def _validate_coordinate_pair(lat, lng):
    if lat is None and lng is None:
        return lat, lng
    if lat is None or lng is None:
        raise ValueError("Both latitude and longitude are required")
    try:
        lat_f = float(lat)
        lng_f = float(lng)
    except (TypeError, ValueError):
        raise ValueError("Latitude and longitude must be numbers")
    if not (-90 <= lat_f <= 90):
        raise ValueError("Latitude must be between -90 and 90")
    if not (-180 <= lng_f <= 180):
        raise ValueError("Longitude must be between -180 and 180")
    if lat_f == 0.0 and lng_f == 0.0:
        raise ValueError("Enter a valid service location")
    return lat_f, lng_f


class ProfileBase(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    date_of_birth: Optional[date] = None
    gender: Optional[str] = None
    email: Optional[str] = Field(default=None, max_length=255)
    address: Optional[str] = Field(default=None, max_length=500)
    city: Optional[str] = Field(default=None, max_length=100)
    state: Optional[str] = Field(default=None, max_length=100)
    pincode: Optional[str] = Field(default=None, max_length=10)

    # Structured home address
    house_number: Optional[str] = Field(default=None, max_length=60)
    street_name: Optional[str] = Field(default=None, max_length=200)
    area_locality: Optional[str] = Field(default=None, max_length=200)
    address_instructions: Optional[str] = Field(default=None, max_length=500)
    formatted_address: Optional[str] = Field(default=None, max_length=1000)
    home_place_id: Optional[str] = Field(default=None, max_length=200)
    home_latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    home_longitude: Optional[float] = Field(default=None, ge=-180, le=180)

    # Policy information
    policy_number: Optional[str] = Field(default=None, max_length=100)
    insurance_provider: Optional[str] = Field(default=None, max_length=150)
    policy_type: Optional[str] = Field(default=None, max_length=100)
    policy_details: Optional[str] = Field(default=None, max_length=1000)
    policy_valid_from: Optional[date] = None
    policy_valid_till: Optional[date] = None

    emergency_contact_name: Optional[str] = Field(default=None, max_length=120)
    emergency_contact_number: Optional[str] = Field(default=None, max_length=20)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, v):
        if not v:
            return v
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("Enter a valid email address")
        return v.strip().lower()

    @field_validator("gender")
    @classmethod
    def _validate_gender(cls, v):
        if v is None or v == "":
            return None
        if v.lower() not in GENDERS:
            raise ValueError("Gender must be male, female or other")
        return v.lower()

    @field_validator("pincode")
    @classmethod
    def _validate_pincode(cls, v):
        if v is None or str(v).strip() == "":
            return v
        value = str(v).strip()
        if not value.isdigit():
            raise ValueError("PIN code must contain digits only")
        if len(value) != 6:
            raise ValueError("PIN code must be 6 digits")
        return value

    @field_validator("emergency_contact_number")
    @classmethod
    def _validate_emergency(cls, v):
        if v and not v.replace("+", "").isdigit():
            raise ValueError("Emergency contact must be a number")
        return v

    @model_validator(mode="after")
    def _check_dates(self):
        if self.date_of_birth and self.date_of_birth > date.today():
            raise ValueError("Date of birth cannot be in the future")
        if self.policy_valid_from and self.policy_valid_till:
            if self.policy_valid_till < self.policy_valid_from:
                raise ValueError("Policy validity end date cannot be before the start date")
        _validate_coordinate_pair(self.home_latitude, self.home_longitude)
        return self


class ProfileCreate(ProfileBase):
    pass


class ProfileUpdate(ProfileBase):
    pass


class ProfileResponse(BaseModel):
    id: int
    user_id: int
    full_name: str
    date_of_birth: Optional[date] = None
    gender: Optional[str] = None
    email: Optional[str] = None
    phone_number: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None
    house_number: Optional[str] = None
    street_name: Optional[str] = None
    area_locality: Optional[str] = None
    address_instructions: Optional[str] = None
    formatted_address: Optional[str] = None
    home_place_id: Optional[str] = None
    home_latitude: Optional[float] = None
    home_longitude: Optional[float] = None
    policy_number: Optional[str] = None
    insurance_provider: Optional[str] = None
    policy_type: Optional[str] = None
    policy_details: Optional[str] = None
    policy_valid_from: Optional[date] = None
    policy_valid_till: Optional[date] = None
    emergency_contact_name: Optional[str] = None
    emergency_contact_number: Optional[str] = None
    profile_completed: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class HomeAddressPayload(BaseModel):
    house_number: str = Field(..., min_length=1, max_length=60)
    street_name: str = Field(..., min_length=1, max_length=200)
    area_locality: str = Field(..., min_length=1, max_length=200)
    city: str = Field(..., min_length=1, max_length=100)
    state: str = Field(..., min_length=1, max_length=100)
    pincode: str = Field(..., min_length=6, max_length=6)
    address_instructions: Optional[str] = Field(default=None, max_length=500)
    formatted_address: Optional[str] = Field(default=None, max_length=1000)
    place_id: Optional[str] = Field(default=None, max_length=200)
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)

    @field_validator("pincode")
    @classmethod
    def _validate_pincode(cls, v: str) -> str:
        value = str(v).strip()
        if not value.isdigit() or len(value) != 6:
            raise ValueError("PIN code must be 6 digits")
        return value

    @field_validator("house_number", "street_name", "area_locality", "city", "state")
    @classmethod
    def _strip_required(cls, v: str) -> str:
        value = (v or "").strip()
        if not value:
            raise ValueError("This field is required")
        return value

    @model_validator(mode="after")
    def _check_coords(self):
        _validate_coordinate_pair(self.latitude, self.longitude)
        return self


class HomeAddressResponse(BaseModel):
    house_number: Optional[str] = None
    street_name: Optional[str] = None
    area_locality: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None
    address_instructions: Optional[str] = None
    formatted_address: Optional[str] = None
    place_id: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    has_saved_address: bool = False
