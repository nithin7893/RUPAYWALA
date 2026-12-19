"""Phase 1 admin financial reporting tests.

Every row used here is created in the disposable test database by this file.
No production or demo records are read or modified.
"""

import csv
import io
import uuid
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal

import pytest
from sqlalchemy.dialects import postgresql

from app.models.payment import Payment, PaymentStatus, PaymentType
from app.models.service_request import RequestStatus
from app.routes.finance_routes import CSV_HEADERS
from app.services.finance_service import (
    DEFAULT_REPORTING_TIMEZONE,
    MAX_PAGE_SIZE,
    build_buckets,
    reporting_timestamp_expression,
    resolve_timezone,
)
from app.utils.jwt_handler import create_access_token
from tests import factories as f

RANGE = {"from": "2025-04-01", "to": "2025-04-30"}
FY_25_26 = {"from": "2025-04-01", "to": "2026-03-31"}
FY_26_27 = {"from": "2026-04-01", "to": "2027-03-31"}


def _auth(user) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token({'user_id': user.id})}"}


def _local_to_db(value: datetime) -> datetime:
    tz = resolve_timezone(DEFAULT_REPORTING_TIMEZONE)
    return value.replace(tzinfo=tz).astimezone(dt_timezone.utc).replace(tzinfo=None)


def _local(year: int, month: int, day: int, hour: int = 12, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute)


def _payment(
    db,
    user,
    *,
    status: PaymentStatus,
    amount,
    created_at: datetime | None = None,
    verified_at: datetime | None = None,
    currency: str = "INR",
    payment_type: PaymentType = PaymentType.subscription,
    plan=None,
    request=None,
    txn_id: str | None = None,
    utr: str | None = None,
    base=None,
    extra=None,
    tax=None,
    idempotency_key: str | None = None,
    admin_note: str | None = None,
) -> Payment:
    row = Payment(
        txn_id=txn_id or str(uuid.uuid4()),
        user_id=user.id,
        plan_id=plan.id if plan else None,
        payment_type=payment_type,
        related_request_id=request.id if request else None,
        base_amount=Decimal(str(base if base is not None else 0)),
        extra_charge=Decimal(str(extra if extra is not None else 0)),
        tax_amount=Decimal(str(tax if tax is not None else 0)),
        amount=Decimal(str(amount)),
        currency=currency,
        utr_number=utr or f.utr(),
        status=status,
        idempotency_key=idempotency_key,
        verified_at=_local_to_db(verified_at) if verified_at else None,
        admin_note=admin_note,
        expires_at=datetime.utcnow() + timedelta(days=1),
        created_at=_local_to_db(created_at) if created_at else datetime.utcnow(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _summary(client, admin, params=None):
    query = dict(RANGE)
    query.update(params or {})
    return client.get(
        "/admin/finance/summary", params=query, headers=_auth(admin)
    )


class TestCollectionCorrectness:
    def test_only_success_counts_as_verified_collection(self, client, db):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)

        _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=100,
            plan=plan,
            created_at=_local(2025, 4, 10),
            verified_at=_local(2025, 4, 10),
        )
        _payment(db, user, status=PaymentStatus.pending, amount=20, plan=plan, created_at=_local(2025, 4, 11))
        _payment(
            db,
            user,
            status=PaymentStatus.pending_verification,
            amount=30,
            plan=plan,
            created_at=_local(2025, 4, 12),
        )
        # A rejected payment also carries verified_at; it must never be money.
        _payment(
            db,
            user,
            status=PaymentStatus.failed,
            amount=40,
            plan=plan,
            created_at=_local(2025, 4, 13),
            verified_at=_local(2025, 4, 13),
        )
        _payment(db, user, status=PaymentStatus.expired, amount=50, plan=plan, created_at=_local(2025, 4, 14))
        _payment(db, user, status=PaymentStatus.cancelled, amount=60, plan=plan, created_at=_local(2025, 4, 15))

        response = _summary(client, admin, {"granularity": "day"})
        assert response.status_code == 200
        body = response.json()
        inr = body["by_currency"]["INR"]

        assert inr["verified_amount"] == 100.0
        assert inr["verified_count"] == 1
        assert inr["pending_amount"] == 20.0
        assert inr["pending_count"] == 1
        assert inr["pending_verification_amount"] == 30.0
        assert inr["pending_verification_count"] == 1
        assert body["pending"] == {"amount": 50.0, "currency": "INR", "count": 2}
        assert body["not_collected"] == {
            "failed_count": 1,
            "expired_count": 1,
            "cancelled_count": 1,
        }
        assert body["verified_collections"] == {
            "amount": 100.0,
            "currency": "INR",
            "count": 1,
        }
        assert "not bank-settled" in body["basis"]

    def test_subscription_and_extra_charge_totals_are_separated(self, client, db):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)
        request = f.make_request(
            db, user, status=RequestStatus.payment_pending, extra_charge=25.0
        )

        _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=100,
            plan=plan,
            created_at=_local(2025, 4, 10),
            verified_at=_local(2025, 4, 10),
        )
        _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=25,
            payment_type=PaymentType.extra_charge,
            request=request,
            created_at=_local(2025, 4, 11),
            verified_at=_local(2025, 4, 11),
        )

        body = _summary(client, admin).json()
        assert body["verified_subscription_collections"]["amount"] == 100.0
        assert body["verified_extra_charge_collections"]["amount"] == 25.0
        assert body["verified_collections"]["amount"] == 125.0
        assert body["payment_counts"]["subscription_verified"] == 1
        assert body["payment_counts"]["extra_charge_verified"] == 1

    def test_amount_comes_from_payment_amount_not_its_components(self, client, db):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)
        _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=500,
            base=1,
            extra=2,
            tax=3,
            plan=plan,
            created_at=_local(2025, 4, 10),
            verified_at=_local(2025, 4, 10),
        )
        body = _summary(client, admin).json()
        assert body["verified_collections"]["amount"] == 500.0

    def test_different_currencies_are_not_combined(self, client, db):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)
        _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=100,
            currency="INR",
            plan=plan,
            created_at=_local(2025, 4, 10),
            verified_at=_local(2025, 4, 10),
        )
        _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=20,
            currency="USD",
            plan=plan,
            created_at=_local(2025, 4, 11),
            verified_at=_local(2025, 4, 11),
        )

        body = _summary(client, admin).json()
        assert body["mixed_currency"] is True
        assert body["currency_aggregation"] == "grouped_separately"
        assert body["verified_collections"] is None
        assert body["by_currency"]["INR"]["verified_amount"] == 100.0
        assert body["by_currency"]["USD"]["verified_amount"] == 20.0


class TestReportingCalendar:
    @pytest.mark.parametrize(
        "granularity,from_date,to_date,expected",
        [
            (
                "day",
                date(2025, 4, 1),
                date(2025, 4, 2),
                [("2025-04-01", "2025-04-02"), ("2025-04-02", "2025-04-03")],
            ),
            (
                "week",
                date(2025, 4, 2),
                date(2025, 4, 14),
                [("2025-03-31", "2025-04-07"), ("2025-04-07", "2025-04-14"), ("2025-04-14", "2025-04-21")],
            ),
            (
                "month",
                date(2025, 4, 15),
                date(2025, 5, 15),
                [("2025-04-01", "2025-05-01"), ("2025-05-01", "2025-06-01")],
            ),
            (
                "quarter",
                date(2025, 4, 15),
                date(2025, 10, 15),
                [("2025-04-01", "2025-07-01"), ("2025-07-01", "2025-10-01"), ("2025-10-01", "2026-01-01")],
            ),
            (
                "half_year",
                date(2025, 4, 15),
                date(2025, 11, 15),
                [("2025-04-01", "2025-10-01"), ("2025-10-01", "2026-04-01")],
            ),
            (
                "financial_year",
                date(2025, 3, 31),
                date(2025, 4, 1),
                [("2024-04-01", "2025-04-01"), ("2025-04-01", "2026-04-01")],
            ),
        ],
    )
    def test_bucket_boundaries(self, granularity, from_date, to_date, expected):
        buckets = build_buckets(
            from_date, to_date, granularity, DEFAULT_REPORTING_TIMEZONE
        )
        actual = [
            (bucket.start.date().isoformat(), bucket.end.date().isoformat())
            for bucket in buckets
        ]
        assert actual == expected

    def test_week_starts_on_monday(self):
        buckets = build_buckets(
            date(2025, 4, 2), date(2025, 4, 8), "week", DEFAULT_REPORTING_TIMEZONE
        )
        assert buckets[0].start.weekday() == 0
        assert buckets[0].start.date() == date(2025, 3, 31)

    def test_financial_quarter_and_half_year_labels(self):
        quarter = build_buckets(
            date(2025, 7, 1), date(2025, 7, 1), "quarter", DEFAULT_REPORTING_TIMEZONE
        )
        half = build_buckets(
            date(2025, 10, 1), date(2025, 10, 1), "half_year", DEFAULT_REPORTING_TIMEZONE
        )
        january = build_buckets(
            date(2026, 1, 15), date(2026, 1, 15), "half_year", DEFAULT_REPORTING_TIMEZONE
        )
        assert quarter[0].label == "Q2 FY 2025-26"
        assert half[0].label == "H2 FY 2025-26"
        assert january[0].start.date() == date(2025, 10, 1)
        assert january[0].label == "H2 FY 2025-26"

    def test_asia_kolkata_midnight_boundary(self, client, db):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)
        _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=75,
            plan=plan,
            created_at=_local(2025, 4, 1, 0, 0),
            verified_at=_local(2025, 4, 1, 0, 0),
        )

        april = _summary(
            client,
            admin,
            {"from": "2025-04-01", "to": "2025-04-01", "granularity": "day"},
        ).json()
        march = _summary(
            client,
            admin,
            {"from": "2025-03-31", "to": "2025-03-31", "granularity": "day"},
        ).json()

        assert april["verified_collections"]["amount"] == 75.0
        assert april["reporting_range"]["start_inclusive"].endswith("+05:30")
        assert march["verified_collections"] is None

    def test_explicit_timezone_changes_the_reporting_day(self, client, db):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)
        _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=75,
            plan=plan,
            created_at=_local(2025, 4, 1, 0, 0),
            verified_at=_local(2025, 4, 1, 0, 0),
        )

        utc_response = _summary(
            client,
            admin,
            {
                "from": "2025-03-31",
                "to": "2025-03-31",
                "granularity": "day",
                "timezone": "UTC",
            },
        )
        assert utc_response.status_code == 200
        assert utc_response.json()["verified_collections"]["amount"] == 75.0
        assert utc_response.json()["reporting_range"]["timezone"] == "UTC"

    def test_inclusive_start_exclusive_end_between_adjacent_days(self, client, db):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)
        _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=10,
            plan=plan,
            created_at=_local(2025, 4, 1, 0, 0),
            verified_at=_local(2025, 4, 1, 0, 0),
        )
        _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=20,
            plan=plan,
            created_at=_local(2025, 4, 2, 0, 0),
            verified_at=_local(2025, 4, 2, 0, 0),
        )

        two_days = _summary(
            client,
            admin,
            {"from": "2025-04-01", "to": "2025-04-02", "granularity": "day"},
        ).json()
        amounts = [
            bucket["by_currency"].get("INR", {}).get("verified_amount", 0)
            for bucket in two_days["series"]
        ]
        assert amounts == [10.0, 20.0]

        day_one = _summary(
            client,
            admin,
            {"from": "2025-04-01", "to": "2025-04-01", "granularity": "day"},
        ).json()
        day_two = _summary(
            client,
            admin,
            {"from": "2025-04-02", "to": "2025-04-02", "granularity": "day"},
        ).json()
        assert day_one["verified_collections"]["amount"] == 10.0
        assert day_two["verified_collections"]["amount"] == 20.0


class TestApiSecurity:
    @pytest.mark.parametrize(
        "path",
        ["/admin/finance/summary", "/admin/finance/payments", "/admin/finance/export"],
    )
    def test_admin_can_access(self, client, db, path):
        admin = f.make_admin(db)
        response = client.get(path, params=RANGE, headers=_auth(admin))
        assert response.status_code == 200

    @pytest.mark.parametrize(
        "path",
        ["/admin/finance/summary", "/admin/finance/payments", "/admin/finance/export"],
    )
    def test_customer_is_forbidden(self, client, db, path):
        customer = f.make_user(db)
        response = client.get(path, params=RANGE, headers=_auth(customer))
        assert response.status_code == 403

    @pytest.mark.parametrize(
        "path",
        ["/admin/finance/summary", "/admin/finance/payments", "/admin/finance/export"],
    )
    def test_field_member_is_forbidden(self, client, db, path):
        from app.models.user import UserRole

        member = f.make_user(db, role=UserRole.field_member)
        response = client.get(path, params=RANGE, headers=_auth(member))
        assert response.status_code == 403

    @pytest.mark.parametrize(
        "path",
        ["/admin/finance/summary", "/admin/finance/payments", "/admin/finance/export"],
    )
    def test_unauthenticated_is_rejected(self, client, db, path):
        response = client.get(path, params=RANGE)
        assert response.status_code == 401

    @pytest.mark.parametrize(
        "path,params",
        [
            ("/admin/finance/summary", {"from": "2025-04-02", "to": "2025-04-01"}),
            ("/admin/finance/summary", {"from": "2025-04-01", "to": "2025-04-30", "granularity": "year"}),
            ("/admin/finance/summary", {"from": "2025-04-01", "to": "2025-04-30", "timezone": "Mars/Phobos"}),
            ("/admin/finance/summary", {"from": "2025-04-01"}),
            ("/admin/finance/summary", {"from": "not-a-date", "to": "2025-04-30"}),
            ("/admin/finance/payments", {"from": "2025-04-01", "to": "2025-04-30", "limit": MAX_PAGE_SIZE + 1}),
            ("/admin/finance/payments", {"from": "2025-04-01", "to": "2025-04-30", "offset": -1}),
            ("/admin/finance/payments", {"from": "2025-04-01", "to": "2025-04-30", "status": "bogus"}),
        ],
    )
    def test_invalid_inputs_are_rejected(self, client, db, path, params):
        admin = f.make_admin(db)
        response = client.get(path, params=params, headers=_auth(admin))
        assert response.status_code == 400


class TestPaymentListing:
    def test_pagination_filters_and_timestamp_semantics(self, client, db):
        admin = f.make_admin(db)
        user_a = f.make_user(db)
        user_b = f.make_user(db)
        plan = f.make_plan(db)
        for day in (10, 11, 12):
            _payment(
                db,
                user_a,
                status=PaymentStatus.success,
                amount=day,
                plan=plan,
                created_at=_local(2025, 4, day),
                verified_at=_local(2025, 4, day),
            )
        _payment(
            db,
            user_b,
            status=PaymentStatus.pending,
            amount=999,
            plan=plan,
            created_at=_local(2025, 4, 13),
        )

        response = client.get(
            "/admin/finance/payments",
            params={**RANGE, "user_id": user_a.id, "limit": 1, "offset": 1},
            headers=_auth(admin),
        )
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 3
        assert body["limit"] == 1
        assert body["offset"] == 1
        assert len(body["items"]) == 1
        assert body["items"][0]["user_id"] == user_a.id
        assert body["items"][0]["created_at"].endswith("+05:30")
        assert "submitted_at" not in body["items"][0]
        assert "idempotency_key" not in body["items"][0]


class TestCsvExport:
    def test_export_uses_same_filters_and_correct_headings(self, client, db):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)
        _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=100,
            plan=plan,
            created_at=_local(2025, 4, 10),
            verified_at=_local(2025, 4, 10),
        )
        _payment(db, user, status=PaymentStatus.failed, amount=999, plan=plan, created_at=_local(2025, 4, 11))
        _payment(db, user, status=PaymentStatus.success, amount=50, plan=plan, created_at=_local(2025, 5, 10))

        response = client.get(
            "/admin/finance/export",
            params={**RANGE, "status": "success", "payment_type": "subscription", "limit": 500},
            headers=_auth(admin),
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/csv")
        assert "rupaywala-verified-collections-2025-04-01-to-2025-04-30.csv" in response.headers[
            "content-disposition"
        ]

        rows = list(csv.reader(io.StringIO(response.text)))
        assert rows[0] == CSV_HEADERS
        assert len(rows) == 2
        assert rows[1][CSV_HEADERS.index("amount")] == "100.00"
        assert rows[1][CSV_HEADERS.index("created_at")].endswith("+05:30")
        assert "999.00" not in response.text

    def test_formula_injection_is_mitigated(self, client, db):
        admin = f.make_admin(db)
        user = f.make_user(db, username="=SUM(1+1)")
        plan = f.make_plan(db)
        _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=10,
            plan=plan,
            utr='+HYPERLINK("http://example.com")',
            created_at=_local(2025, 4, 10),
            verified_at=_local(2025, 4, 10),
        )

        response = client.get(
            "/admin/finance/export", params=RANGE, headers=_auth(admin)
        )
        assert response.status_code == 200
        rows = list(csv.reader(io.StringIO(response.text)))
        row = rows[1]
        assert row[CSV_HEADERS.index("username")] == "'=SUM(1+1)"
        assert row[CSV_HEADERS.index("utr_number")] == "'+HYPERLINK(\"http://example.com\")"

    def test_internal_fields_are_excluded(self, client, db):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)
        _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=10,
            plan=plan,
            idempotency_key="SECRET-IDEM-123",
            admin_note="internal-only-note",
            created_at=_local(2025, 4, 10),
            verified_at=_local(2025, 4, 10),
        )

        response = client.get(
            "/admin/finance/export", params=RANGE, headers=_auth(admin)
        )
        assert response.status_code == 200
        assert "SECRET-IDEM-123" not in response.text
        assert "internal-only-note" not in response.text
        assert "idempotency_key" not in response.text
        assert "admin_note" not in response.text
        assert "submitted_at" not in response.text

    def test_empty_result_is_a_valid_csv(self, client, db):
        admin = f.make_admin(db)
        response = client.get(
            "/admin/finance/export",
            params={"from": "2030-01-01", "to": "2030-01-31"},
            headers=_auth(admin),
        )
        assert response.status_code == 200
        rows = list(csv.reader(io.StringIO(response.text)))
        assert rows == [CSV_HEADERS]


class TestReportingTimestampConsistency:
    """Phase 1.1: one status-aware reporting timestamp across all endpoints."""

    def _listing_ids(self, client, admin, params):
        query = dict(params)
        query.setdefault("limit", 500)
        response = client.get(
            "/admin/finance/payments", params=query, headers=_auth(admin)
        )
        assert response.status_code == 200
        return [item["id"] for item in response.json()["items"]]

    def _csv_ids(self, client, admin, params):
        query = dict(params)
        query.setdefault("limit", 500)
        response = client.get(
            "/admin/finance/export", params=query, headers=_auth(admin)
        )
        assert response.status_code == 200
        rows = list(csv.reader(io.StringIO(response.text)))
        assert rows[0] == CSV_HEADERS
        return [int(row[CSV_HEADERS.index("id")]) for row in rows[1:]]

    def test_reporting_timestamp_expression_compiles_for_postgresql(self):
        sql = str(
            reporting_timestamp_expression().compile(dialect=postgresql.dialect())
        ).upper()
        assert "CASE WHEN" in sql
        assert "COALESCE" in sql

    def test_successful_payment_fy_boundary_is_consistent_across_endpoints(
        self, client, db
    ):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)

        boundary = _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=100,
            plan=plan,
            created_at=_local(2026, 3, 31),
            verified_at=_local(2026, 4, 1),
        )
        previous_fy = _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=25,
            plan=plan,
            created_at=_local(2025, 4, 10),
            verified_at=_local(2025, 4, 10),
        )

        summary_25 = _summary(
            client, admin, {**FY_25_26, "granularity": "financial_year"}
        ).json()
        summary_26 = _summary(
            client, admin, {**FY_26_27, "granularity": "financial_year"}
        ).json()

        assert summary_25["verified_collections"]["amount"] == 25.0
        assert summary_25["payment_counts"]["verified"] == 1
        assert summary_26["verified_collections"]["amount"] == 100.0
        assert summary_26["payment_counts"]["verified"] == 1

        listing_25 = self._listing_ids(client, admin, FY_25_26)
        listing_26 = self._listing_ids(client, admin, FY_26_27)
        csv_25 = self._csv_ids(client, admin, FY_25_26)
        csv_26 = self._csv_ids(client, admin, FY_26_27)

        assert previous_fy.id in listing_25 and previous_fy.id in csv_25
        assert boundary.id not in listing_25 and boundary.id not in csv_25
        assert boundary.id in listing_26 and boundary.id in csv_26
        assert previous_fy.id not in listing_26 and previous_fy.id not in csv_26

    def test_success_without_verified_at_uses_created_at_fallback_everywhere(
        self, client, db
    ):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)
        row = _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=40,
            plan=plan,
            created_at=_local(2025, 4, 10),
            verified_at=None,
        )
        march = {"from": "2025-03-01", "to": "2025-03-31"}

        april_summary = _summary(client, admin).json()
        march_summary = _summary(client, admin, march).json()

        assert april_summary["verified_collections"]["amount"] == 40.0
        assert april_summary["verified_collections"]["count"] == 1
        assert march_summary["verified_collections"] is None

        assert row.id in self._listing_ids(client, admin, RANGE)
        assert row.id in self._csv_ids(client, admin, RANGE)
        assert row.id not in self._listing_ids(client, admin, march)
        assert row.id not in self._csv_ids(client, admin, march)

    def test_pending_verification_uses_created_at_and_is_not_a_collection(
        self, client, db
    ):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)
        row = _payment(
            db,
            user,
            status=PaymentStatus.pending_verification,
            amount=70,
            plan=plan,
            created_at=_local(2025, 4, 12),
            verified_at=_local(2026, 4, 2),
        )

        summary_25 = _summary(
            client, admin, {**FY_25_26, "granularity": "financial_year"}
        ).json()
        summary_26 = _summary(
            client, admin, {**FY_26_27, "granularity": "financial_year"}
        ).json()

        assert summary_25["verified_collections"]["amount"] == 0.0
        assert summary_25["verified_collections"]["count"] == 0
        assert summary_25["payment_counts"]["verified"] == 0
        assert summary_25["by_currency"]["INR"]["pending_verification_count"] == 1
        assert summary_26["verified_collections"] is None
        assert summary_26["payment_counts"]["pending_verification"] == 0

        assert row.id in self._listing_ids(client, admin, FY_25_26)
        assert row.id in self._csv_ids(client, admin, FY_25_26)
        assert row.id not in self._listing_ids(client, admin, FY_26_27)
        assert row.id not in self._csv_ids(client, admin, FY_26_27)

    def test_kolkata_midnight_boundary_is_consistent_across_endpoints(
        self, client, db
    ):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)
        before = _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=10,
            plan=plan,
            created_at=_local(2025, 3, 1),
            verified_at=_local(2025, 3, 31, 23, 59),
        )
        at_start = _payment(
            db,
            user,
            status=PaymentStatus.success,
            amount=20,
            plan=plan,
            created_at=_local(2025, 3, 1),
            verified_at=_local(2025, 4, 1, 0, 0),
        )
        march_31 = {"from": "2025-03-31", "to": "2025-03-31"}
        april_1 = {"from": "2025-04-01", "to": "2025-04-01"}

        assert _summary(client, admin, march_31).json()["verified_collections"][
            "amount"
        ] == 10.0
        assert _summary(client, admin, april_1).json()["verified_collections"][
            "amount"
        ] == 20.0
        assert self._listing_ids(client, admin, march_31) == [before.id]
        assert self._listing_ids(client, admin, april_1) == [at_start.id]
        assert self._csv_ids(client, admin, march_31) == [before.id]
        assert self._csv_ids(client, admin, april_1) == [at_start.id]

        # The same UTC instants both fall on 2025-03-31 when timezone=UTC.
        utc_march_31 = {**march_31, "timezone": "UTC"}
        assert _summary(client, admin, utc_march_31).json()[
            "verified_collections"
        ]["amount"] == 30.0
        assert set(self._listing_ids(client, admin, utc_march_31)) == {
            before.id,
            at_start.id,
        }
        assert set(self._csv_ids(client, admin, utc_march_31)) == {
            before.id,
            at_start.id,
        }

    def test_listing_csv_ids_and_summary_membership_agree(self, client, db):
        admin = f.make_admin(db)
        user_a = f.make_user(db)
        user_b = f.make_user(db)
        plan = f.make_plan(db)

        in_range_a = _payment(
            db,
            user_a,
            status=PaymentStatus.success,
            amount=10,
            plan=plan,
            created_at=_local(2025, 4, 10),
            verified_at=_local(2025, 4, 10),
        )
        in_range_b = _payment(
            db,
            user_b,
            status=PaymentStatus.success,
            amount=20,
            plan=plan,
            created_at=_local(2025, 4, 11),
            verified_at=_local(2025, 4, 11),
        )
        next_fy = _payment(
            db,
            user_a,
            status=PaymentStatus.success,
            amount=30,
            plan=plan,
            created_at=_local(2026, 3, 31),
            verified_at=_local(2026, 4, 1),
        )
        misleading_verification = _payment(
            db,
            user_a,
            status=PaymentStatus.pending_verification,
            amount=40,
            plan=plan,
            created_at=_local(2025, 4, 12),
            verified_at=_local(2026, 4, 2),
        )

        listing_ids = self._listing_ids(client, admin, RANGE)
        csv_ids = self._csv_ids(client, admin, RANGE)
        summary = _summary(client, admin).json()

        assert listing_ids == csv_ids
        assert in_range_a.id in listing_ids and in_range_b.id in listing_ids
        assert next_fy.id not in listing_ids
        # Non-successful rows belong to the period of created_at, even when a
        # misleading verification timestamp falls in a later financial year.
        assert misleading_verification.id in listing_ids
        assert summary["verified_collections"]["count"] == 2
        assert summary["verified_collections"]["amount"] == 30.0

        filtered = {
            **RANGE,
            "status": "success",
            "payment_type": "subscription",
            "user_id": user_a.id,
        }
        assert self._listing_ids(client, admin, filtered) == [in_range_a.id]
        assert self._csv_ids(client, admin, filtered) == [in_range_a.id]

    def test_equal_reporting_timestamps_have_deterministic_order_and_pages(
        self, client, db
    ):
        admin = f.make_admin(db)
        user = f.make_user(db)
        plan = f.make_plan(db)
        rows = [
            _payment(
                db,
                user,
                status=PaymentStatus.success,
                amount=index,
                plan=plan,
                created_at=_local(2025, 4, 9),
                verified_at=_local(2025, 4, 10, 12, 0),
            )
            for index in (1, 2, 3)
        ]
        expected = [row.id for row in reversed(rows)]

        assert self._listing_ids(
            client, admin, {**RANGE, "limit": 1, "offset": 0}
        ) == expected[:1]
        assert self._listing_ids(
            client, admin, {**RANGE, "limit": 1, "offset": 1}
        ) == expected[1:2]
        assert self._listing_ids(
            client, admin, {**RANGE, "limit": 1, "offset": 2}
        ) == expected[2:3]
        assert self._csv_ids(client, admin, {**RANGE, "limit": 3}) == expected
