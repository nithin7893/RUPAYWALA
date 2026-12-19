from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.schemas.service_request_schema import QuoteCreate, ServiceRequestCreate
from app.services.quote_service import _snapshot_fields_from_payload


class _Payload:
    def __init__(self, **kw):
        self.customer_address = kw.get("customer_address", "123 Main St")
        self.customer_place_id = kw.get("customer_place_id", "place-1")
        self.service_location_type = kw.get("service_location_type", "current_location")
        self.service_formatted_address = kw.get("service_formatted_address")
        self.service_address_line = kw.get("service_address_line")
        self.service_area = kw.get("service_area")
        self.service_city = kw.get("service_city")
        self.service_state = kw.get("service_state")
        self.service_postal_code = kw.get("service_postal_code")
        self.service_place_id = kw.get("service_place_id")
        self.service_latitude = kw.get("service_latitude")
        self.service_longitude = kw.get("service_longitude")


def test_snapshot_defaults_to_signed_coords():
    p = _Payload(service_latitude=None, service_longitude=None)
    snap = _snapshot_fields_from_payload(p, latitude=Decimal("12.9716000"), longitude=Decimal("77.5946000"))
    assert snap["service_latitude"] == Decimal("12.9716000")
    assert snap["service_longitude"] == Decimal("77.5946000")
    assert snap["service_place_id"] == "place-1"


def test_snapshot_rejects_mismatched_coords():
    p = _Payload(service_latitude=1.0, service_longitude=2.0)
    with pytest.raises(HTTPException) as exc:
        _snapshot_fields_from_payload(p, latitude=Decimal("12.9716000"), longitude=Decimal("77.5946000"))
    assert exc.value.status_code == 400
    assert "must match" in exc.value.detail


def test_snapshot_accepts_matching_coords():
    p = _Payload(service_latitude=12.9716, service_longitude=77.5946, service_location_type="saved_home")
    snap = _snapshot_fields_from_payload(p, latitude=Decimal("12.9716000"), longitude=Decimal("77.5946000"))
    assert snap["service_location_type"] == "saved_home"


def test_quote_create_rejects_zero_coords():
    with pytest.raises(Exception):
        QuoteCreate(
            policy_id=1, request_type="ac", customer_latitude=0.0, customer_longitude=0.0,
            customer_address="123 Main St, City", branch_id=1,
        )


def test_service_request_create_allows_optional_snapshot():
    req = ServiceRequestCreate(
        policy_id=1, request_type="ac", customer_latitude=12.9, customer_longitude=77.5,
        customer_address="123 Main St, City", branch_id=1,
    )
    assert req.service_location_type is None
