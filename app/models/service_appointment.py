"""
Service appointment scheduling.

A scheduling record captures the customer's preferred slot, any admin-proposed
alternative, the confirmed appointment, and a full audit history. The current
scheduling state is stored on the service request (one active appointment per
request) while every transition is appended to service_appointment_history.

Scheduling status is intentionally separate from the service request lifecycle
status (requested/payment_pending/.../completed). Request status remains the
source of truth for fulfilment; scheduling_status is the source of truth for
appointment negotiation.
"""

import enum
from sqlalchemy import (
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    TIMESTAMP,
    Index,
)
from sqlalchemy.sql import func

from app.database import Base


class SchedulingStatus(enum.Enum):
    slot_requested = "SLOT_REQUESTED"
    admin_approved = "ADMIN_APPROVED"
    customer_reschedule_required = "CUSTOMER_RESCHEDULE_REQUIRED"
    reschedule_requested = "RESCHEDULE_REQUESTED"
    confirmed = "CONFIRMED"
    field_member_assigned = "FIELD_MEMBER_ASSIGNED"
    in_progress = "IN_PROGRESS"
    completed = "COMPLETED"
    rejected = "REJECTED"
    cancelled = "CANCELLED"


SCHEDULING_STATUS = Enum(SchedulingStatus, name="scheduling_status")


# Allowed transitions for the scheduling state machine.
SCHEDULING_TRANSITIONS: dict[SchedulingStatus, set[SchedulingStatus]] = {
    SchedulingStatus.slot_requested: {
        SchedulingStatus.admin_approved,
        SchedulingStatus.confirmed,
        SchedulingStatus.customer_reschedule_required,
        SchedulingStatus.rejected,
        SchedulingStatus.cancelled,
    },
    SchedulingStatus.admin_approved: {
        # Admin-approved means proposed/accepted on admin side; customer still confirms
        # (or it can be confirmed directly depending on flow). We allow direct confirm.
        SchedulingStatus.confirmed,
        SchedulingStatus.customer_reschedule_required,
        SchedulingStatus.cancelled,
        SchedulingStatus.rejected,
    },
    SchedulingStatus.customer_reschedule_required: {
        SchedulingStatus.confirmed,  # customer accepts alternative
        SchedulingStatus.reschedule_requested,  # customer asks another slot
        SchedulingStatus.cancelled,
        SchedulingStatus.rejected,
    },
    SchedulingStatus.reschedule_requested: {
        SchedulingStatus.admin_approved,
        SchedulingStatus.confirmed,
        SchedulingStatus.customer_reschedule_required,
        SchedulingStatus.rejected,
        SchedulingStatus.cancelled,
    },
    SchedulingStatus.confirmed: {
        SchedulingStatus.field_member_assigned,
        SchedulingStatus.customer_reschedule_required,  # admin/customer initiated reschedule
        SchedulingStatus.reschedule_requested,
        SchedulingStatus.cancelled,
    },
    SchedulingStatus.field_member_assigned: {
        SchedulingStatus.in_progress,
        SchedulingStatus.confirmed,  # unassigned/reassigned back to confirmed
        SchedulingStatus.customer_reschedule_required,
        SchedulingStatus.reschedule_requested,
        SchedulingStatus.cancelled,
    },
    SchedulingStatus.in_progress: {
        SchedulingStatus.completed,
        SchedulingStatus.cancelled,
    },
    SchedulingStatus.completed: set(),
    SchedulingStatus.rejected: {
        SchedulingStatus.slot_requested,  # customer may submit another preferred slot
        SchedulingStatus.cancelled,
    },
    SchedulingStatus.cancelled: set(),
}


SCHEDULING_STATUS_LABELS: dict[SchedulingStatus, str] = {
    SchedulingStatus.slot_requested: "Slot Requested",
    SchedulingStatus.admin_approved: "Admin Approved",
    SchedulingStatus.customer_reschedule_required: "Reschedule Required",
    SchedulingStatus.reschedule_requested: "Reschedule Requested",
    SchedulingStatus.confirmed: "Confirmed",
    SchedulingStatus.field_member_assigned: "Field Member Assigned",
    SchedulingStatus.in_progress: "In Progress",
    SchedulingStatus.completed: "Completed",
    SchedulingStatus.rejected: "Rejected",
    SchedulingStatus.cancelled: "Cancelled",
}


class ServiceAppointmentHistory(Base):
    __tablename__ = "service_appointment_history"

    id = Column(Integer, primary_key=True, index=True)
    service_request_id = Column(
        Integer,
        ForeignKey("service_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action = Column(String(60), nullable=False)
    from_status = Column(String(60), nullable=True)
    to_status = Column(String(60), nullable=True)

    requested_slot_start = Column(DateTime, nullable=True)
    requested_slot_end = Column(DateTime, nullable=True)
    proposed_slot_start = Column(DateTime, nullable=True)
    proposed_slot_end = Column(DateTime, nullable=True)
    confirmed_slot_start = Column(DateTime, nullable=True)
    confirmed_slot_end = Column(DateTime, nullable=True)

    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_role = Column(String(30), nullable=True)
    note = Column(Text, nullable=True)

    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("idx_appointment_history_request_created", "service_request_id", "created_at"),
    )
