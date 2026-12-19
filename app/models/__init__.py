"""Model package.

Importing this package registers every table on ``app.database.Base.metadata``.
Alembic, ``create_all`` and the test-suite all rely on that, so the imports are
kept explicit here instead of relying on every caller to remember the list.
"""

from app.models.branch import Branch
from app.models.customer_profile import CustomerProfile
from app.models.distance_rate_config import DistanceRateConfig
from app.models.document_audit_log import DocumentAuditLog
from app.models.document_record import DocumentRecord, DocumentScanStatus, DocumentStorageProvider
from app.models.family_member import FamilyMember
from app.models.field_member import FieldMember, FieldMemberApprovalStatus
from app.models.notification import Notification, NotificationCategory
from app.models.otp_verification import OTPPurpose, OTPVerification
from app.models.payment import Payment, PaymentStatus, PaymentType
from app.models.plan_benefit import PlanBenefit
from app.models.plan_service_entitlement import PlanServiceEntitlement
from app.models.plan_version import SubscriptionPlanVersion
from app.models.policy import Policy
from app.models.policy_member import PolicyMember
from app.models.request_assignment import AssignmentStatus, RequestAssignment
from app.models.service_quote import QuoteStatus, ServiceQuote
from app.models.service_request import RequestStatus, ServiceRequest
from app.models.service_appointment import (
    SCHEDULING_STATUS,
    SchedulingStatus,
    ServiceAppointmentHistory,
)
from app.models.service_type import ServiceType
from app.models.subscription_plan import SubscriptionPlan
from app.models.subscription_family_member import SubscriptionFamilyMember
from app.models.user import AccountStatus, AuthProvider, User, UserRole
from app.models.user_subscription import SubscriptionStatus, UserSubscription
from app.models.visit_ledger import VisitEntryType, VisitLedgerEntry

__all__ = [
    "AccountStatus",
    "AssignmentStatus",
    "AuthProvider",
    "Branch",
    "CustomerProfile",
    "DistanceRateConfig",
    "DocumentAuditLog",
    "DocumentRecord",
    "DocumentScanStatus",
    "DocumentStorageProvider",
    "FamilyMember",
    "FieldMember",
    "FieldMemberApprovalStatus",
    "Notification",
    "NotificationCategory",
    "OTPPurpose",
    "OTPVerification",
    "Payment",
    "PaymentStatus",
    "PaymentType",
    "PlanBenefit",
    "PlanServiceEntitlement",
    "Policy",
    "PolicyMember",
    "QuoteStatus",
    "RequestAssignment",
    "RequestStatus",
    "SCHEDULING_STATUS",
    "SchedulingStatus",
    "ServiceAppointmentHistory",
    "ServiceQuote",
    "ServiceRequest",
    "ServiceType",
    "SubscriptionPlan",
    "SubscriptionPlanVersion",
    "SubscriptionFamilyMember",
    "SubscriptionStatus",
    "User",
    "UserRole",
    "UserSubscription",
    "VisitEntryType",
    "VisitLedgerEntry",
]
