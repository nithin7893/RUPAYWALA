"""Response contracts for the read-only admin finance reporting APIs."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class ReportingRangeResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    start_date: str = Field(alias="from")
    end_date: str = Field(alias="to")
    timezone: str
    start_inclusive: str
    end_exclusive: str


class MoneyCountResponse(BaseModel):
    amount: float
    currency: str
    count: int


class CurrencyTotalsResponse(BaseModel):
    verified_amount: float
    verified_count: int
    subscription_amount: float
    subscription_count: int
    extra_charge_amount: float
    extra_charge_count: int
    pending_amount: float
    pending_count: int
    pending_verification_amount: float
    pending_verification_count: int
    failed_count: int
    expired_count: int
    cancelled_count: int


class SeriesCurrencyResponse(BaseModel):
    verified_amount: float
    verified_count: int
    subscription_amount: float
    extra_charge_amount: float


class SeriesBucketResponse(BaseModel):
    start: str
    end: str
    label: str
    in_range_start: str
    in_range_end: str
    currency: Optional[str] = None
    verified_amount: Optional[float] = None
    by_currency: dict[str, SeriesCurrencyResponse]


class NotCollectedResponse(BaseModel):
    failed_count: int
    expired_count: int
    cancelled_count: int


class PaymentCountsResponse(BaseModel):
    verified: int
    subscription_verified: int
    extra_charge_verified: int
    pending: int
    pending_verification: int
    failed: int
    expired: int
    cancelled: int
    total: int


class FinanceSummaryResponse(BaseModel):
    reporting_range: ReportingRangeResponse
    granularity: str
    timezone: str
    mixed_currency: bool
    currency_aggregation: str
    verified_collections: Optional[MoneyCountResponse] = None
    verified_subscription_collections: Optional[MoneyCountResponse] = None
    verified_extra_charge_collections: Optional[MoneyCountResponse] = None
    pending: Optional[MoneyCountResponse] = None
    not_collected: NotCollectedResponse
    payment_counts: PaymentCountsResponse
    by_currency: dict[str, CurrencyTotalsResponse]
    series: list[SeriesBucketResponse]
    basis: str


class FinancePaymentRecordResponse(BaseModel):
    id: int
    txn_id: str
    user_id: int
    username: Optional[str] = None
    payment_type: str
    plan_id: Optional[int] = None
    plan_name: Optional[str] = None
    related_request_id: Optional[int] = None
    base_amount: float
    extra_charge: float
    tax_amount: float
    amount: float
    currency: str
    utr_number: Optional[str] = None
    status: str
    created_at: Optional[datetime] = None
    verified_at: Optional[datetime] = None
    verified_by: Optional[int] = None


class FinancePaymentListResponse(BaseModel):
    items: list[FinancePaymentRecordResponse]
    total: int
    limit: int
    offset: int
    reporting_range: ReportingRangeResponse
    timezone: str
    basis: str
