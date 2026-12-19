"""Appointment scheduling rules and state transitions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.request_assignment import AssignmentStatus, RequestAssignment
from app.models.service_appointment import (
    SCHEDULING_STATUS_LABELS,
    SCHEDULING_TRANSITIONS,
    SchedulingStatus,
    ServiceAppointmentHistory,
)
from app.models.service_request import RequestStatus, ServiceRequest


BUSINESS_START_HOUR = 8
BUSINESS_END_HOUR = 20
MIN_SLOT_MINUTES = 30
MAX_SLOT_MINUTES = 180


def _now() -> datetime:
    # Naive UTC to match existing codebase convention.
    return datetime.utcnow()


def _label(status: str | SchedulingStatus | None) -> str:
    if status is None:
        return "Not scheduled"
    if isinstance(status, str):
        try:
            status = SchedulingStatus(status)
        except Exception:
            return status
    return SCHEDULING_STATUS_LABELS.get(status, status.value)


def _parse_status(value: str | SchedulingStatus | None) -> SchedulingStatus | None:
    if value is None:
        return None
    if isinstance(value, SchedulingStatus):
        return value
    try:
        return SchedulingStatus(value)
    except Exception:
        # allow passing by name
        try:
            return SchedulingStatus[value]
        except Exception:
            raise HTTPException(status_code=400, detail=f"Unknown scheduling status: {value}")


def _status_value(value: str | SchedulingStatus | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, SchedulingStatus):
        return value.value
    return str(value)


class SchedulingService:
    @staticmethod
    def validate_slot(start: datetime | None, end: datetime | None, *, now: datetime | None = None) -> tuple[datetime, datetime]:
        if start is None or end is None:
            raise HTTPException(status_code=400, detail="Preferred slot start and end are required")
        if end <= start:
            raise HTTPException(status_code=400, detail="Slot end time must be after start time")
        duration = (end - start).total_seconds() / 60
        if duration < MIN_SLOT_MINUTES:
            raise HTTPException(status_code=400, detail=f"Slot must be at least {MIN_SLOT_MINUTES} minutes")
        if duration > MAX_SLOT_MINUTES:
            raise HTTPException(status_code=400, detail=f"Slot cannot be longer than {MAX_SLOT_MINUTES} minutes")
        now = now or _now()
        if start < now:
            raise HTTPException(status_code=400, detail="Preferred slot cannot be in the past")
        # Business hours check (local/naive clock as stored)
        if start.hour < BUSINESS_START_HOUR or end.hour > BUSINESS_END_HOUR or (end.hour == BUSINESS_END_HOUR and end.minute > 0):
            raise HTTPException(
                status_code=400,
                detail=f"Slots must be within business hours ({BUSINESS_START_HOUR:02d}:00-{BUSINESS_END_HOUR:02d}:00)",
            )
        if start.date() != end.date():
            raise HTTPException(status_code=400, detail="Slot must start and end on the same day")
        return start, end

    @staticmethod
    def ensure_transition(request: ServiceRequest, target: SchedulingStatus) -> None:
        current = _parse_status(request.scheduling_status)
        if current == target:
            return
        if current is None:
            # Only initial request or admin-created state can come from None.
            if target not in {SchedulingStatus.slot_requested, SchedulingStatus.confirmed}:
                raise HTTPException(status_code=409, detail="Scheduling has not been requested for this service")
            return
        allowed = SCHEDULING_TRANSITIONS.get(current, set())
        if target not in allowed:
            raise HTTPException(
                status_code=409,
                detail=f"A scheduling request that is '{_label(current)}' cannot move to '{_label(target)}'",
            )

    @staticmethod
    def log(
        db: Session,
        *,
        request: ServiceRequest,
        action: str,
        from_status: str | SchedulingStatus | None,
        to_status: str | SchedulingStatus | None,
        actor_user_id: int | None,
        actor_role: str | None,
        note: str | None = None,
        requested_start: datetime | None = None,
        requested_end: datetime | None = None,
        proposed_start: datetime | None = None,
        proposed_end: datetime | None = None,
        confirmed_start: datetime | None = None,
        confirmed_end: datetime | None = None,
    ) -> ServiceAppointmentHistory:
        row = ServiceAppointmentHistory(
            service_request_id=request.id,
            action=action,
            from_status=_status_value(from_status),
            to_status=_status_value(to_status),
            requested_slot_start=requested_start if requested_start is not None else request.preferred_slot_start,
            requested_slot_end=requested_end if requested_end is not None else request.preferred_slot_end,
            proposed_slot_start=proposed_start if proposed_start is not None else request.proposed_slot_start,
            proposed_slot_end=proposed_end if proposed_end is not None else request.proposed_slot_end,
            confirmed_slot_start=confirmed_start if confirmed_start is not None else request.confirmed_slot_start,
            confirmed_slot_end=confirmed_end if confirmed_end is not None else request.confirmed_slot_end,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            note=note,
        )
        db.add(row)
        db.flush()
        return row

    @staticmethod
    def set_status(request: ServiceRequest, target: SchedulingStatus) -> None:
        SchedulingService.ensure_transition(request, target)
        request.scheduling_status = target.value

    @staticmethod
    def sync_from_request_status(db: Session, request: ServiceRequest, actor_user_id: int | None = None, actor_role: str = "system") -> None:
        """Keep scheduling status aligned with fulfilment for terminal/active states."""
        current = _parse_status(request.scheduling_status)
        if current is None:
            return
        target = None
        if request.status == RequestStatus.in_progress:
            target = SchedulingStatus.in_progress
        elif request.status == RequestStatus.completed:
            target = SchedulingStatus.completed
        elif request.status == RequestStatus.cancelled:
            target = SchedulingStatus.cancelled
        elif request.status == RequestStatus.assigned:
            target = SchedulingStatus.field_member_assigned
        if target is None or current == target:
            return
        # allow sync even if not in normal transition table (terminal overrides)
        request.scheduling_status = target.value
        SchedulingService.log(
            db,
            request=request,
            action="sync_request_status",
            from_status=current,
            to_status=target,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            note=f"Synced from request status {request.status.value}",
        )

    @staticmethod
    def assert_no_member_conflict(
        db: Session,
        *,
        field_member_id: int,
        start: datetime,
        end: datetime,
        exclude_request_id: int | None = None,
    ) -> None:
        """Prevent overlapping confirmed appointments for the same field member."""
        q = (
            db.query(RequestAssignment)
            .join(ServiceRequest, ServiceRequest.id == RequestAssignment.request_id)
            .filter(
                RequestAssignment.field_member_id == field_member_id,
                RequestAssignment.status == AssignmentStatus.active,
                ServiceRequest.confirmed_slot_start.isnot(None),
                ServiceRequest.confirmed_slot_end.isnot(None),
                ServiceRequest.status.notin_([RequestStatus.completed, RequestStatus.cancelled]),
                ServiceRequest.confirmed_slot_start < end,
                ServiceRequest.confirmed_slot_end > start,
            )
        )
        if exclude_request_id is not None:
            q = q.filter(ServiceRequest.id != exclude_request_id)
        conflict = q.first()
        if conflict is not None:
            raise HTTPException(
                status_code=409,
                detail="This field member already has a conflicting appointment at the selected time",
            )

    @staticmethod
    def get_history(db: Session, request_id: int) -> list[ServiceAppointmentHistory]:
        return (
            db.query(ServiceAppointmentHistory)
            .filter(ServiceAppointmentHistory.service_request_id == request_id)
            .order_by(ServiceAppointmentHistory.created_at.desc(), ServiceAppointmentHistory.id.desc())
            .all()
        )
