"""
Admin-only, read-only financial reporting endpoints.

All data comes from the existing ``payments`` ledger through
``FinanceService``. No writes, migrations, settlement claims or refund
calculations are performed here.
"""

import csv
import io
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.schemas.finance_schema import (
    FinancePaymentListResponse,
    FinanceSummaryResponse,
)
from app.services.finance_service import (
    DEFAULT_REPORTING_TIMEZONE,
    MAX_PAGE_SIZE,
    build_listing,
    build_summary,
    list_payment_records,
)
from app.utils import rate_limit
from app.utils.dependencies import admin_required

router = APIRouter(prefix="/admin/finance", tags=["Admin - Finance"])

CSV_HEADERS = [
    "id",
    "txn_id",
    "user_id",
    "username",
    "payment_type",
    "plan_id",
    "plan_name",
    "related_request_id",
    "base_amount",
    "extra_charge",
    "tax_amount",
    "amount",
    "currency",
    "utr_number",
    "status",
    "created_at",
    "verified_at",
    "verified_by",
]

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value: Any) -> str:
    """Neutralize spreadsheet formula injection in user-controlled text."""
    if value is None:
        return ""
    text = str(value)
    if text.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + text
    return text


def _csv_cell(record: dict[str, Any], field: str, *, text: bool = False) -> str:
    value = record.get(field)
    if text:
        return _csv_safe(value)
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


@router.get("/summary", response_model=FinanceSummaryResponse)
def finance_summary(
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = None,
    granularity: str = "day",
    timezone: str = DEFAULT_REPORTING_TIMEZONE,
    db: Session = Depends(get_db),
    _: User = Depends(admin_required),
):
    return build_summary(
        db,
        from_value=from_,
        to_value=to,
        granularity=granularity,
        timezone_name=timezone,
    )


@router.get("/payments", response_model=FinancePaymentListResponse)
def finance_payments(
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = None,
    status: str | None = None,
    payment_type: str | None = None,
    user_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
    timezone: str = DEFAULT_REPORTING_TIMEZONE,
    db: Session = Depends(get_db),
    _: User = Depends(admin_required),
):
    return build_listing(
        db,
        from_value=from_,
        to_value=to,
        status=status,
        payment_type=payment_type,
        user_id=user_id,
        limit=limit,
        offset=offset,
        timezone_name=timezone,
    )


@router.get(
    "/export",
    dependencies=[Depends(rate_limit.rate_limit(60, 60, "finance-export"))],
)
def finance_export(
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = None,
    status: str | None = None,
    payment_type: str | None = None,
    user_id: int | None = None,
    limit: int = MAX_PAGE_SIZE,
    offset: int = 0,
    timezone: str = DEFAULT_REPORTING_TIMEZONE,
    db: Session = Depends(get_db),
    _: User = Depends(admin_required),
):
    """CSV download of the same filtered dataset as ``/admin/finance/payments``."""
    records, window = list_payment_records(
        db,
        from_value=from_,
        to_value=to,
        status=status,
        payment_type=payment_type,
        user_id=user_id,
        limit=limit,
        offset=offset,
        timezone_name=timezone,
    )

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(CSV_HEADERS)
    for record in records:
        writer.writerow(
            [
                _csv_cell(record, "id"),
                _csv_cell(record, "txn_id", text=True),
                _csv_cell(record, "user_id"),
                _csv_cell(record, "username", text=True),
                _csv_cell(record, "payment_type", text=True),
                _csv_cell(record, "plan_id"),
                _csv_cell(record, "plan_name", text=True),
                _csv_cell(record, "related_request_id"),
                _csv_cell(record, "base_amount"),
                _csv_cell(record, "extra_charge"),
                _csv_cell(record, "tax_amount"),
                _csv_cell(record, "amount"),
                _csv_cell(record, "currency", text=True),
                _csv_cell(record, "utr_number", text=True),
                _csv_cell(record, "status", text=True),
                _csv_cell(record, "created_at"),
                _csv_cell(record, "verified_at"),
                _csv_cell(record, "verified_by"),
            ]
        )

    filename = (
        f"rupaywala-verified-collections-"
        f"{window.from_date.isoformat()}-to-{window.to_date.isoformat()}.csv"
    )
    return Response(
        content=buffer.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
