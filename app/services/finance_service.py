"""
Read-only financial reporting over the existing ``payments`` table.

This module never writes to the database. It is deliberately separate from
``PaymentService`` so payment creation, UTR submission and admin verification
remain untouched.

Definitions used here:

* A **verified collection** is a payment row with ``status = success``. Its
  money value is ``payments.amount``. It is an admin-verified UPI collection,
  not a bank-settled amount.
* Pending states (``pending`` and ``pending_verification``) are reported as
  pending amounts only; they are never collections.
* Failed, expired and cancelled rows are counted but never summed as money.
* Collections are bucketed by ``coalesce(verified_at, created_at)``; all other
  rows are bucketed by ``created_at``. The same status-aware reporting timestamp
  filters the summary, payment listing and CSV export. ``verified_at`` is never
  treated as a customer submission timestamp.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Any, Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.models.payment import Payment, PaymentStatus, PaymentType
from app.models.subscription_plan import SubscriptionPlan
from app.models.user import User

DEFAULT_REPORTING_TIMEZONE = "Asia/Kolkata"
MAX_REPORTING_DAYS = 3650  # ten years, inclusive
MAX_PAGE_SIZE = 500
GRANULARITIES = (
    "day",
    "week",
    "month",
    "quarter",
    "half_year",
    "financial_year",
)

# India has observed a fixed UTC+05:30 offset since 1945 and has no DST. A fixed
# offset keeps the approved reporting calendar deterministic on hosts that do
# not ship an IANA tzdata package. Other installed IANA zones are still
# accepted through zoneinfo when available.
_FIXED_OFFSET_ZONES = {
    "Asia/Kolkata": timedelta(hours=5, minutes=30),
    "UTC": timedelta(0),
}

_PENDING_STATUSES = (PaymentStatus.pending, PaymentStatus.pending_verification)
_NOT_COLLECTED_STATUSES = (
    PaymentStatus.failed,
    PaymentStatus.expired,
    PaymentStatus.cancelled,
)
_CENTS = Decimal("0.01")
_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=400, detail=detail)


def resolve_timezone(name: str) -> tzinfo:
    """Return a reporting timezone or fail with a client-safe 400."""
    if not isinstance(name, str) or not name.strip():
        raise _bad_request("timezone is required")

    value = name.strip()
    if value in _FIXED_OFFSET_ZONES:
        return timezone(_FIXED_OFFSET_ZONES[value], name=value)

    try:
        return ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise _bad_request(f"Unknown reporting timezone: {value}")


def parse_report_date(value: str | None, field_name: str) -> date | None:
    """Accept only unambiguous ISO calendar dates (YYYY-MM-DD)."""
    if value is None:
        return None
    if not _DATE_PATTERN.fullmatch(value):
        raise _bad_request(f"{field_name} must be an ISO date in YYYY-MM-DD format")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _bad_request(f"{field_name} is not a valid calendar date")


@dataclass(frozen=True)
class ReportingWindow:
    from_date: date
    to_date: date
    timezone_name: str
    tz: tzinfo
    start_local: datetime
    end_local: datetime  # exclusive
    db_start_utc: datetime  # naive UTC, matching the legacy TIMESTAMP columns
    db_end_utc: datetime  # exclusive, naive UTC

    def as_response(self) -> dict[str, str]:
        return {
            "from": self.from_date.isoformat(),
            "to": self.to_date.isoformat(),
            "timezone": self.timezone_name,
            "start_inclusive": self.start_local.isoformat(),
            "end_exclusive": self.end_local.isoformat(),
        }


def _current_financial_year(tz: tzinfo) -> tuple[date, date]:
    now = datetime.now(tz)
    start_year = now.year if now.month >= 4 else now.year - 1
    return date(start_year, 4, 1), date(start_year + 1, 3, 31)


def resolve_reporting_window(
    from_value: str | None = None,
    to_value: str | None = None,
    timezone_name: str = DEFAULT_REPORTING_TIMEZONE,
) -> ReportingWindow:
    """Resolve and validate an inclusive date window in the reporting timezone."""
    tz = resolve_timezone(timezone_name)
    from_date = parse_report_date(from_value, "from")
    to_date = parse_report_date(to_value, "to")

    if (from_date is None) != (to_date is None):
        raise _bad_request("Provide both from and to, or omit both for the current financial year")
    if from_date is None or to_date is None:
        from_date, to_date = _current_financial_year(tz)

    if from_date > to_date:
        raise _bad_request("from must be on or before to")
    if (to_date - from_date).days + 1 > MAX_REPORTING_DAYS:
        raise _bad_request(
            f"Reporting window cannot exceed {MAX_REPORTING_DAYS} days; narrow the range"
        )

    start_local = datetime.combine(from_date, time.min, tzinfo=tz)
    end_local = datetime.combine(to_date + timedelta(days=1), time.min, tzinfo=tz)
    return ReportingWindow(
        from_date=from_date,
        to_date=to_date,
        timezone_name=timezone_name.strip(),
        tz=tz,
        start_local=start_local,
        end_local=end_local,
        db_start_utc=_as_naive_utc(start_local),
        db_end_utc=_as_naive_utc(end_local),
    )


def _as_naive_utc(value: datetime) -> datetime:
    """Normalize a DB timestamp to naive UTC for legacy TIMESTAMP columns."""
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _as_local(value: datetime, tz: tzinfo) -> datetime:
    """Interpret a naive DB timestamp as UTC and render it in the report zone."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(tz)


@dataclass(frozen=True)
class PeriodBucket:
    start: datetime
    end: datetime  # exclusive
    label: str


def _add_months(month_start: date, months: int) -> date:
    total = month_start.year * 12 + (month_start.month - 1) + months
    year, month_index = divmod(total, 12)
    return date(year, month_index + 1, 1)


def _bucket_start(value: date, granularity: str) -> date:
    if granularity == "day":
        return value
    if granularity == "week":
        return value - timedelta(days=value.weekday())  # Monday
    if granularity == "month":
        return value.replace(day=1)
    if granularity == "quarter":
        return date(value.year, ((value.month - 1) // 3) * 3 + 1, 1)
    if granularity == "half_year":
        if 4 <= value.month <= 9:
            return date(value.year, 4, 1)
        if value.month >= 10:
            return date(value.year, 10, 1)
        # January to March belongs to the half-year that started the previous October.
        return date(value.year - 1, 10, 1)
    if granularity == "financial_year":
        year = value.year if value.month >= 4 else value.year - 1
        return date(year, 4, 1)
    raise _bad_request(f"Unsupported granularity: {granularity}")


def _bucket_end(start: date, granularity: str) -> date:
    if granularity == "day":
        return start + timedelta(days=1)
    if granularity == "week":
        return start + timedelta(days=7)
    if granularity == "month":
        return _add_months(start, 1)
    if granularity == "quarter":
        return _add_months(start, 3)
    if granularity == "half_year":
        return _add_months(start, 6)
    return _add_months(start, 12)  # financial_year


def _fy_label(start_year: int) -> str:
    return f"FY {start_year}-{str(start_year + 1)[-2:]}"


def _bucket_label(start: date, granularity: str) -> str:
    if granularity == "day":
        return start.isoformat()
    if granularity == "week":
        iso_year, iso_week, _ = start.isocalendar()
        return f"{iso_year}-W{iso_week:02d}"
    if granularity == "month":
        return start.strftime("%Y-%m")
    if granularity == "quarter":
        quarter = {4: 1, 5: 1, 6: 1, 7: 2, 8: 2, 9: 2, 10: 3, 11: 3, 12: 3, 1: 4, 2: 4, 3: 4}[
            start.month
        ]
        fy_year = start.year if start.month >= 4 else start.year - 1
        return f"Q{quarter} {_fy_label(fy_year)}"
    if granularity == "half_year":
        # Buckets start on 1 April (H1) or 1 October (H2); both belong to the
        # financial year that begins in the same calendar year.
        return f"H{1 if start.month == 4 else 2} {_fy_label(start.year)}"
    return _fy_label(start.year if start.month >= 4 else start.year - 1)


def build_buckets(
    from_date: date,
    to_date: date,
    granularity: str,
    timezone_name: str = DEFAULT_REPORTING_TIMEZONE,
) -> list[PeriodBucket]:
    """Build natural calendar buckets that intersect an inclusive date range."""
    normalized = granularity.strip().lower()
    if normalized not in GRANULARITIES:
        raise _bad_request(
            "granularity must be one of: " + ", ".join(GRANULARITIES)
        )
    tz = resolve_timezone(timezone_name)
    if from_date > to_date:
        raise _bad_request("from must be on or before to")

    limit = to_date + timedelta(days=1)
    cursor = _bucket_start(from_date, normalized)
    buckets: list[PeriodBucket] = []
    while cursor < limit:
        next_cursor = _bucket_end(cursor, normalized)
        buckets.append(
            PeriodBucket(
                start=datetime.combine(cursor, time.min, tzinfo=tz),
                end=datetime.combine(next_cursor, time.min, tzinfo=tz),
                label=_bucket_label(cursor, normalized),
            )
        )
        cursor = next_cursor
    return buckets


def _decimal(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    return Decimal(str(value))


def _money(value: Decimal) -> float:
    return float(value.quantize(_CENTS, rounding=ROUND_HALF_UP))


def _enum_value(value: Any) -> str:
    return value.value if isinstance(value, Enum) else str(value)


def reporting_timestamp_expression():
    """Single SQL expression used by every finance date filter.

    A successful payment is reported when it became an admin-verified
    collection: ``verified_at`` with ``created_at`` as the fallback. Every
    non-successful payment is reported by ``created_at`` only.
    """
    return case(
        (
            Payment.status == PaymentStatus.success,
            func.coalesce(Payment.verified_at, Payment.created_at),
        ),
        else_=Payment.created_at,
    )


def reporting_timestamp_value(
    status: Any,
    created_at: datetime | None,
    verified_at: datetime | None,
) -> datetime | None:
    """Python-side mirror of :func:`reporting_timestamp_expression`."""
    if _enum_value(status) == PaymentStatus.success.value:
        return verified_at if verified_at is not None else created_at
    return created_at


def _new_currency_stats() -> dict[str, Any]:
    return {
        "verified_amount": Decimal("0"),
        "verified_count": 0,
        "subscription_amount": Decimal("0"),
        "subscription_count": 0,
        "extra_charge_amount": Decimal("0"),
        "extra_charge_count": 0,
        "pending_amount": Decimal("0"),
        "pending_count": 0,
        "pending_verification_amount": Decimal("0"),
        "pending_verification_count": 0,
        "failed_count": 0,
        "expired_count": 0,
        "cancelled_count": 0,
    }


def _new_series_stats() -> dict[str, Any]:
    return {
        "verified_amount": Decimal("0"),
        "verified_count": 0,
        "subscription_amount": Decimal("0"),
        "extra_charge_amount": Decimal("0"),
    }


def _currency_key(value: Any) -> str:
    key = (str(value).strip().upper() if value else "") or "INR"
    return key


def build_summary(
    db: Session,
    *,
    from_value: str | None = None,
    to_value: str | None = None,
    granularity: str = "day",
    timezone_name: str = DEFAULT_REPORTING_TIMEZONE,
) -> dict[str, Any]:
    """Aggregate verified collections and pending counts from ``payments`` only."""
    window = resolve_reporting_window(from_value, to_value, timezone_name)
    normalized = granularity.strip().lower()
    buckets = build_buckets(window.from_date, window.to_date, normalized, window.timezone_name)
    bucket_starts = [bucket.start for bucket in buckets]
    series_stats: list[dict[str, dict[str, Any]]] = [
        defaultdict(_new_series_stats) for _ in buckets
    ]
    currency_stats: dict[str, dict[str, Any]] = defaultdict(_new_currency_stats)

    reporting_time = reporting_timestamp_expression()
    rows = (
        db.query(
            Payment.status,
            Payment.payment_type,
            Payment.amount,
            Payment.currency,
            Payment.created_at,
            Payment.verified_at,
        )
        .filter(
            reporting_time >= window.db_start_utc,
            reporting_time < window.db_end_utc,
        )
        .yield_per(500)
    )

    for status, payment_type, amount, currency, created_at, verified_at in rows:
        status_value = _enum_value(status)
        type_value = _enum_value(payment_type)
        # Same rule as the SQL filter: success uses verified_at with a created_at
        # fallback; every other status uses created_at only. Rejected rows also
        # carry verified_at, so it is never used for them.
        source_time = reporting_timestamp_value(status, created_at, verified_at)
        if source_time is None:
            continue
        local_time = _as_local(source_time, window.tz)
        bucket_index = bisect_right(bucket_starts, local_time) - 1
        if bucket_index < 0 or bucket_index >= len(buckets):
            continue

        key = _currency_key(currency)
        value = _decimal(amount)
        stats = currency_stats[key]

        if status_value == PaymentStatus.success.value:
            stats["verified_amount"] += value
            stats["verified_count"] += 1
            bucket_currency = series_stats[bucket_index][key]
            bucket_currency["verified_amount"] += value
            bucket_currency["verified_count"] += 1
            if type_value == PaymentType.subscription.value:
                stats["subscription_amount"] += value
                stats["subscription_count"] += 1
                bucket_currency["subscription_amount"] += value
            elif type_value == PaymentType.extra_charge.value:
                stats["extra_charge_amount"] += value
                stats["extra_charge_count"] += 1
                bucket_currency["extra_charge_amount"] += value
        elif status_value == PaymentStatus.pending.value:
            stats["pending_amount"] += value
            stats["pending_count"] += 1
        elif status_value == PaymentStatus.pending_verification.value:
            stats["pending_verification_amount"] += value
            stats["pending_verification_count"] += 1
        elif status_value == PaymentStatus.failed.value:
            stats["failed_count"] += 1
        elif status_value == PaymentStatus.expired.value:
            stats["expired_count"] += 1
        elif status_value == PaymentStatus.cancelled.value:
            stats["cancelled_count"] += 1

    by_currency: dict[str, dict[str, Any]] = {}
    for key, stats in currency_stats.items():
        by_currency[key] = {
            name: (_money(value) if name.endswith("_amount") else int(value))
            for name, value in stats.items()
        }

    single_currency = next(iter(by_currency)) if len(by_currency) == 1 else None

    def money_count(amount_key: str, count_key: str) -> dict[str, Any] | None:
        if single_currency is None:
            return None
        return {
            "amount": by_currency[single_currency][amount_key],
            "currency": single_currency,
            "count": by_currency[single_currency][count_key],
        }

    def combined_pending() -> dict[str, Any] | None:
        if single_currency is None:
            return None
        row = currency_stats[single_currency]
        return {
            "amount": _money(row["pending_amount"] + row["pending_verification_amount"]),
            "currency": single_currency,
            "count": int(row["pending_count"] + row["pending_verification_count"]),
        }

    payment_counts = {
        "verified": sum(row["verified_count"] for row in currency_stats.values()),
        "subscription_verified": sum(row["subscription_count"] for row in currency_stats.values()),
        "extra_charge_verified": sum(row["extra_charge_count"] for row in currency_stats.values()),
        "pending": sum(row["pending_count"] for row in currency_stats.values()),
        "pending_verification": sum(
            row["pending_verification_count"] for row in currency_stats.values()
        ),
        "failed": sum(row["failed_count"] for row in currency_stats.values()),
        "expired": sum(row["expired_count"] for row in currency_stats.values()),
        "cancelled": sum(row["cancelled_count"] for row in currency_stats.values()),
    }
    payment_counts["total"] = sum(payment_counts.values())

    series: list[dict[str, Any]] = []
    for bucket, per_currency in zip(buckets, series_stats):
        bucket_by_currency = {
            key: {
                "verified_amount": _money(stats["verified_amount"]),
                "verified_count": int(stats["verified_count"]),
                "subscription_amount": _money(stats["subscription_amount"]),
                "extra_charge_amount": _money(stats["extra_charge_amount"]),
            }
            for key, stats in per_currency.items()
        }
        total_amount = sum((stats["verified_amount"] for stats in per_currency.values()), Decimal("0"))
        series.append(
            {
                "start": bucket.start.isoformat(),
                "end": bucket.end.isoformat(),
                "label": bucket.label,
                "in_range_start": max(bucket.start, window.start_local).isoformat(),
                "in_range_end": min(bucket.end, window.end_local).isoformat(),
                "currency": next(iter(bucket_by_currency)) if len(bucket_by_currency) == 1 else None,
                "verified_amount": _money(total_amount) if len(bucket_by_currency) == 1 else None,
                "by_currency": bucket_by_currency,
            }
        )

    return {
        "reporting_range": window.as_response(),
        "granularity": normalized,
        "timezone": window.timezone_name,
        "mixed_currency": len(currency_stats) > 1,
        "currency_aggregation": "grouped_separately" if len(currency_stats) > 1 else "single_currency",
        "verified_collections": money_count("verified_amount", "verified_count"),
        "verified_subscription_collections": money_count(
            "subscription_amount", "subscription_count"
        ),
        "verified_extra_charge_collections": money_count(
            "extra_charge_amount", "extra_charge_count"
        ),
        "pending": combined_pending(),
        "not_collected": {
            "failed_count": payment_counts["failed"],
            "expired_count": payment_counts["expired"],
            "cancelled_count": payment_counts["cancelled"],
        },
        "payment_counts": payment_counts,
        "by_currency": by_currency,
        "series": series,
        "basis": "Admin-verified UPI collections from payments.amount; not bank-settled amounts.",
    }


def _parse_enum_filter(raw: str | None, enum_cls: type[Enum], field_name: str):
    if raw is None:
        return None
    parts = [part.strip().lower() for part in raw.split(",") if part.strip()]
    if not parts:
        raise _bad_request(f"{field_name} cannot be empty")
    try:
        return [enum_cls(part) for part in parts]
    except ValueError:
        raise _bad_request(f"Unknown {field_name} value")


def _validate_pagination(limit: int, offset: int) -> tuple[int, int]:
    if limit < 1 or limit > MAX_PAGE_SIZE:
        raise _bad_request(f"limit must be between 1 and {MAX_PAGE_SIZE}")
    if offset < 0:
        raise _bad_request("offset must be zero or greater")
    return limit, offset


def _record_dict(payment: Payment, username: str | None, plan_name: str | None, tz: tzinfo) -> dict[str, Any]:
    return {
        "id": payment.id,
        "txn_id": payment.txn_id,
        "user_id": payment.user_id,
        "username": username,
        "payment_type": _enum_value(payment.payment_type),
        "plan_id": payment.plan_id,
        "plan_name": plan_name,
        "related_request_id": payment.related_request_id,
        "base_amount": _money(_decimal(payment.base_amount)),
        "extra_charge": _money(_decimal(payment.extra_charge)),
        "tax_amount": _money(_decimal(payment.tax_amount)),
        "amount": _money(_decimal(payment.amount)),
        "currency": payment.currency,
        "utr_number": payment.utr_number,
        "status": _enum_value(payment.status),
        "created_at": _as_local(payment.created_at, tz) if payment.created_at else None,
        "verified_at": _as_local(payment.verified_at, tz) if payment.verified_at else None,
        "verified_by": payment.verified_by,
    }


def build_listing(
    db: Session,
    *,
    from_value: str | None = None,
    to_value: str | None = None,
    status: str | None = None,
    payment_type: str | None = None,
    user_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
    timezone_name: str = DEFAULT_REPORTING_TIMEZONE,
) -> dict[str, Any]:
    """Return a bounded, paginated payment history filtered by the reporting timestamp."""
    window = resolve_reporting_window(from_value, to_value, timezone_name)
    statuses = _parse_enum_filter(status, PaymentStatus, "status")
    types = _parse_enum_filter(payment_type, PaymentType, "payment_type")
    limit, offset = _validate_pagination(limit, offset)
    if user_id is not None and user_id <= 0:
        raise _bad_request("user_id must be a positive integer")

    reporting_time = reporting_timestamp_expression()
    query = (
        db.query(Payment, User.username, SubscriptionPlan.plan_name)
        .outerjoin(User, Payment.user_id == User.id)
        .outerjoin(SubscriptionPlan, Payment.plan_id == SubscriptionPlan.id)
        .filter(
            reporting_time >= window.db_start_utc,
            reporting_time < window.db_end_utc,
        )
    )
    if statuses:
        query = query.filter(Payment.status.in_(statuses))
    if types:
        query = query.filter(Payment.payment_type.in_(types))
    if user_id is not None:
        query = query.filter(Payment.user_id == user_id)

    total = query.count()
    rows = (
        query.order_by(reporting_time.desc(), Payment.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "items": [_record_dict(row, username, plan_name, window.tz) for row, username, plan_name in rows],
        "total": int(total),
        "limit": limit,
        "offset": offset,
        "reporting_range": window.as_response(),
        "timezone": window.timezone_name,
        "basis": (
            "Payment history filtered by the status-aware reporting timestamp "
            "(success: verified_at with created_at fallback; others: created_at); "
            "pending rows are not collections."
        ),
    }


def list_payment_records(
    db: Session,
    **kwargs: Any,
) -> tuple[list[dict[str, Any]], ReportingWindow]:
    """Listing helper for the CSV exporter; shares all filters with the API."""
    result = build_listing(db, **kwargs)
    window = resolve_reporting_window(
        kwargs.get("from_value"),
        kwargs.get("to_value"),
        kwargs.get("timezone_name", DEFAULT_REPORTING_TIMEZONE),
    )
    return result["items"], window
