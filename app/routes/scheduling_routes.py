"""Appointment scheduling endpoints.

Role ownership is enforced on every route:
- customers may only act on their own requests
- admins must be authenticated with admin role
- field members may only see appointments assigned to them
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.field_member import FieldMember
from app.models.notification import NotificationCategory
from app.models.request_assignment import AssignmentStatus, RequestAssignment
from app.models.service_appointment import SchedulingStatus
from app.models.service_request import RequestStatus, ServiceRequest
from app.models.user import User, UserRole
from app.schemas.service_request_schema import (
    ProposeSlotRequest,
    RejectSlotRequest,
    RescheduleRequest,
    SchedulingHistoryItem,
    ServiceRequestResponse,
)
from app.services.assignment_service import AssignmentService
from app.services.notification_service import NotificationService
from app.services.scheduling_service import (
    SchedulingService,
    _label as scheduling_label,
    _parse_status as parse_scheduling_status,
)
from app.utils.dependencies import admin_required, customer_required, get_approved_field_member

router = APIRouter(prefix="/scheduling", tags=["Appointment Scheduling"])


def _customer_request(db: Session, request_id: int, user_id: int) -> ServiceRequest:
    request = (
        db.query(ServiceRequest)
        .filter(ServiceRequest.id == request_id, ServiceRequest.user_id == user_id)
        .with_for_update()
        .first()
    )
    if request is None:
        raise HTTPException(status_code=404, detail="Service request not found")
    return request


def _any_request(db: Session, request_id: int) -> ServiceRequest:
    request = (
        db.query(ServiceRequest)
        .filter(ServiceRequest.id == request_id)
        .with_for_update()
        .first()
    )
    if request is None:
        raise HTTPException(status_code=404, detail="Service request not found")
    return request


def _notify_customer(db: Session, request: ServiceRequest, title: str, message: str) -> None:
    NotificationService.create(
        db,
        user_id=request.user_id,
        title=title,
        message=message,
        category=NotificationCategory.service_request,
        reference_type="service_request",
        reference_id=request.id,
    )


def _notify_admins(db: Session, request: ServiceRequest, title: str, message: str) -> None:
    for (admin_id,) in db.query(User.id).filter(User.role == UserRole.admin).all():
        NotificationService.create(
            db,
            user_id=admin_id,
            title=title,
            message=message,
            category=NotificationCategory.admin,
            reference_type="service_request",
            reference_id=request.id,
        )


def _notify_member(db: Session, request: ServiceRequest, title: str, message: str) -> None:
    assignment = AssignmentService.get_active(db, request.id)
    if assignment is None:
        return
    member = db.get(FieldMember, assignment.field_member_id)
    if member is None:
        return
    NotificationService.create(
        db,
        user_id=member.user_id,
        title=title,
        message=message,
        category=NotificationCategory.assignment,
        reference_type="service_request",
        reference_id=request.id,
    )


def _response(db: Session, request: ServiceRequest) -> ServiceRequestResponse:
    from app.routes.service_routes import _build_response

    return _build_response(db, request)


# ======================================================================
# Shared / customer
# ======================================================================
@router.get("/request/{request_id}", response_model=ServiceRequestResponse)
def scheduling_detail(
    request_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(customer_required),
):
    request = _customer_request(db, request_id, current_user.id)
    return _response(db, request)


@router.get("/request/{request_id}/history", response_model=list[SchedulingHistoryItem])
def scheduling_history(
    request_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(customer_required),
):
    request = _customer_request(db, request_id, current_user.id)
    return SchedulingService.get_history(db, request.id)


@router.post("/request/{request_id}/accept-alternative", response_model=ServiceRequestResponse)
def accept_alternative(
    request_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(customer_required),
):
    """Customer accepts the admin-proposed alternative slot."""
    request = _customer_request(db, request_id, current_user.id)
    target = parse_scheduling_status(request.scheduling_status)
    if target != SchedulingStatus.customer_reschedule_required:
        raise HTTPException(status_code=409, detail="No alternative slot is awaiting your response")
    if not request.proposed_slot_start or not request.proposed_slot_end:
        raise HTTPException(status_code=409, detail="No alternative slot was proposed")

    # Revalidate proposed slot at acceptance time.
    SchedulingService.validate_slot(request.proposed_slot_start, request.proposed_slot_end)
    assignment = AssignmentService.get_active(db, request.id)
    if assignment is not None:
        SchedulingService.assert_no_member_conflict(
            db,
            field_member_id=assignment.field_member_id,
            start=request.proposed_slot_start,
            end=request.proposed_slot_end,
            exclude_request_id=request.id,
        )

    previous = request.scheduling_status
    request.confirmed_slot_start = request.proposed_slot_start
    request.confirmed_slot_end = request.proposed_slot_end
    request.slot_confirmed_at = datetime.utcnow()
    SchedulingService.set_status(request, SchedulingStatus.confirmed)
    SchedulingService.log(
        db,
        request=request,
        action="customer_accepted_alternative",
        from_status=previous,
        to_status=SchedulingStatus.confirmed,
        actor_user_id=current_user.id,
        actor_role="customer",
    )
    _notify_admins(db, request, "Customer accepted alternative slot", f"Customer accepted the proposed slot for request {request.id}.")
    _notify_member(db, request, "Appointment confirmed", "The customer accepted the proposed appointment slot.")
    db.commit()
    db.refresh(request)
    return _response(db, request)


@router.post("/request/{request_id}/reschedule", response_model=ServiceRequestResponse)
def request_another_slot(
    request_id: int,
    payload: RescheduleRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(customer_required),
):
    start, end = SchedulingService.validate_slot(payload.preferred_slot_start, payload.preferred_slot_end)
    alt_start, alt_end = None, None
    if payload.alternate_slot_start or payload.alternate_slot_end:
        alt_start, alt_end = SchedulingService.validate_slot(payload.alternate_slot_start, payload.alternate_slot_end)

    request = _customer_request(db, request_id, current_user.id)
    allowed = {
        SchedulingStatus.customer_reschedule_required,
        SchedulingStatus.confirmed,
        SchedulingStatus.rejected,
        SchedulingStatus.field_member_assigned,
    }
    if parse_scheduling_status(request.scheduling_status) not in allowed:
        raise HTTPException(status_code=409, detail="This appointment cannot be rescheduled")

    previous = request.scheduling_status
    request.preferred_slot_start = start
    request.preferred_slot_end = end
    request.alternate_slot_start = alt_start
    request.alternate_slot_end = alt_end
    request.proposed_slot_start = None
    request.proposed_slot_end = None
    request.slot_reschedule_reason = payload.note
    SchedulingService.set_status(request, SchedulingStatus.reschedule_requested)
    SchedulingService.log(
        db,
        request=request,
        action="reschedule_requested",
        from_status=previous,
        to_status=SchedulingStatus.reschedule_requested,
        actor_user_id=current_user.id,
        actor_role="customer",
        note=payload.note,
        requested_start=start,
        requested_end=end,
    )
    _notify_admins(db, request, "Customer requested another slot", f"Request {request.id} has a new preferred slot awaiting review.")
    _notify_customer(db, request, "Rescheduling requested", "Your new preferred slot was sent to the admin for review.")
    db.commit()
    db.refresh(request)
    return _response(db, request)


@router.get("/pending", response_model=list[ServiceRequestResponse])
def pending_requests(
    db: Session = Depends(get_db),
    _: User = Depends(admin_required),
):
    statuses = [
        SchedulingStatus.slot_requested.value,
        SchedulingStatus.reschedule_requested.value,
    ]
    rows = (
        db.query(ServiceRequest)
        .filter(ServiceRequest.scheduling_status.in_(statuses))
        .order_by(ServiceRequest.created_at.desc())
        .all()
    )
    return [_response(db, r) for r in rows]


@router.get("/admin/request/{request_id}", response_model=ServiceRequestResponse)
def admin_appointment_detail(
    request_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(admin_required),
):
    return _response(db, _any_request(db, request_id))


@router.get("/admin/request/{request_id}/history", response_model=list[SchedulingHistoryItem])
def admin_scheduling_history(
    request_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(admin_required),
):
    request = _any_request(db, request_id)
    return SchedulingService.get_history(db, request.id)


@router.post("/admin/request/{request_id}/approve", response_model=ServiceRequestResponse)
def approve_requested_slot(
    request_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(admin_required),
):
    request = _any_request(db, request_id)
    current = parse_scheduling_status(request.scheduling_status)
    if current not in {SchedulingStatus.slot_requested, SchedulingStatus.reschedule_requested}:
        raise HTTPException(status_code=409, detail="Only a requested slot can be approved")
    if not request.preferred_slot_start or not request.preferred_slot_end:
        raise HTTPException(status_code=409, detail="No preferred slot is available to approve")
    SchedulingService.validate_slot(request.preferred_slot_start, request.preferred_slot_end)
    previous = request.scheduling_status
    request.confirmed_slot_start = request.preferred_slot_start
    request.confirmed_slot_end = request.preferred_slot_end
    request.slot_confirmed_at = datetime.utcnow()
    request.slot_reviewed_by = admin.id
    request.slot_reviewed_at = datetime.utcnow()
    request.slot_rejection_reason = None
    SchedulingService.set_status(request, SchedulingStatus.confirmed)
    SchedulingService.log(
        db,
        request=request,
        action="admin_approved_slot",
        from_status=previous,
        to_status=SchedulingStatus.confirmed,
        actor_user_id=admin.id,
        actor_role="admin",
    )
    _notify_customer(db, request, "Preferred slot approved", "Your preferred service slot was approved. Your appointment is confirmed.")
    db.commit()
    db.refresh(request)
    return _response(db, request)


@router.post("/admin/request/{request_id}/propose", response_model=ServiceRequestResponse)
def propose_alternative_slot(
    request_id: int,
    payload: ProposeSlotRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(admin_required),
):
    start, end = SchedulingService.validate_slot(payload.proposed_slot_start, payload.proposed_slot_end)
    if not payload.reason or len(payload.reason.strip()) < 3:
        raise HTTPException(status_code=400, detail="A reason is required for an alternative slot")
    request = _any_request(db, request_id)
    current = parse_scheduling_status(request.scheduling_status)
    if current not in {
        SchedulingStatus.slot_requested,
        SchedulingStatus.admin_approved,
        SchedulingStatus.reschedule_requested,
        SchedulingStatus.confirmed,
    }:
        raise HTTPException(status_code=409, detail="An alternative cannot be proposed for this scheduling state")

    previous = request.scheduling_status
    request.proposed_slot_start = start
    request.proposed_slot_end = end
    request.slot_reviewed_by = admin.id
    request.slot_reviewed_at = datetime.utcnow()
    request.slot_reschedule_reason = payload.reason.strip()
    SchedulingService.set_status(request, SchedulingStatus.customer_reschedule_required)
    SchedulingService.log(
        db,
        request=request,
        action="admin_proposed_alternative",
        from_status=previous,
        to_status=SchedulingStatus.customer_reschedule_required,
        actor_user_id=admin.id,
        actor_role="admin",
        note=payload.reason.strip(),
        proposed_start=start,
        proposed_end=end,
    )
    _notify_customer(
        db,
        request,
        "Alternative service slot proposed",
        f"Admin proposed {start.isoformat()} - {end.isoformat()}. Reason: {payload.reason.strip()}",
    )
    db.commit()
    db.refresh(request)
    return _response(db, request)


@router.post("/admin/request/{request_id}/reject", response_model=ServiceRequestResponse)
def reject_slot(
    request_id: int,
    payload: RejectSlotRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(admin_required),
):
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(status_code=400, detail="A rejection reason is required")
    request = _any_request(db, request_id)
    current = parse_scheduling_status(request.scheduling_status)
    if current in {SchedulingStatus.rejected, SchedulingStatus.cancelled, SchedulingStatus.completed}:
        raise HTTPException(status_code=409, detail="This slot cannot be rejected")
    previous = request.scheduling_status
    request.slot_rejection_reason = reason
    request.slot_reviewed_by = admin.id
    request.slot_reviewed_at = datetime.utcnow()
    SchedulingService.set_status(request, SchedulingStatus.rejected)
    SchedulingService.log(
        db,
        request=request,
        action="admin_rejected_slot",
        from_status=previous,
        to_status=SchedulingStatus.rejected,
        actor_user_id=admin.id,
        actor_role="admin",
        note=reason,
    )
    _notify_customer(db, request, "Preferred slot rejected", reason)
    db.commit()
    db.refresh(request)
    return _response(db, request)


@router.get("/admin/field-members", response_model=list[dict])
def available_field_members(
    appointment_start: datetime | None = None,
    appointment_end: datetime | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(admin_required),
):
    """List eligible field members with conflict flags for the given slot."""
    from app.models.field_member import FieldMember, FieldMemberApprovalStatus
    from app.models.user import AccountStatus

    members = (
        db.query(FieldMember)
        .join(User, User.id == FieldMember.user_id)
        .filter(
            FieldMember.approval_status == FieldMemberApprovalStatus.approved,
            FieldMember.is_available.is_(True),
            User.account_status == AccountStatus.active,
        )
        .all()
    )
    out = []
    for m in members:
        conflict = False
        if appointment_start and appointment_end:
            try:
                SchedulingService.assert_no_member_conflict(
                    db,
                    field_member_id=m.id,
                    start=appointment_start,
                    end=appointment_end,
                )
            except HTTPException:
                conflict = True
        out.append({
            "id": m.id,
            "user_id": m.user_id,
            "full_name": m.full_name,
            "employee_code": m.employee_code,
            "region": m.region,
            "is_available": bool(m.is_available),
            "conflict": conflict,
        })
    return out


@router.post("/admin/request/{request_id}/assign", response_model=ServiceRequestResponse)
def assign_field_member(
    request_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    admin: User = Depends(admin_required),
):
    """Assign/reassign only after an appointment is confirmed."""
    field_member_id = payload.get("field_member_id")
    if not isinstance(field_member_id, int):
        raise HTTPException(status_code=400, detail="field_member_id is required")
    request = _any_request(db, request_id)
    current = parse_scheduling_status(request.scheduling_status)
    if current not in {SchedulingStatus.confirmed, SchedulingStatus.field_member_assigned}:
        raise HTTPException(status_code=409, detail="Field members can only be assigned after an appointment is confirmed")
    if not request.confirmed_slot_start or not request.confirmed_slot_end:
        raise HTTPException(status_code=409, detail="Confirmed appointment time is missing")

    SchedulingService.assert_no_member_conflict(
        db,
        field_member_id=field_member_id,
        start=request.confirmed_slot_start,
        end=request.confirmed_slot_end,
        exclude_request_id=request.id,
    )
    assignment = AssignmentService.assign(
        db,
        request_id=request.id,
        field_member_id=field_member_id,
        assigned_by_user_id=admin.id,
        notes=payload.get("notes"),
    )
    previous = request.scheduling_status
    SchedulingService.set_status(request, SchedulingStatus.field_member_assigned)
    SchedulingService.log(
        db,
        request=request,
        action="field_member_assigned",
        from_status=previous,
        to_status=SchedulingStatus.field_member_assigned,
        actor_user_id=admin.id,
        actor_role="admin",
        note=f"Assignment {assignment.id}",
    )
    from app.models.field_member import FieldMember
    member = db.get(FieldMember, field_member_id)
    if member:
        NotificationService.create(
            db,
            user_id=member.user_id,
            title="New service assignment",
            message=f"Appointment {request.confirmed_slot_start.isoformat()} for request {request.id}.",
            category=NotificationCategory.assignment,
            reference_type="service_request",
            reference_id=request.id,
        )
    _notify_customer(db, request, "Field member assigned", "A field member has been assigned to your confirmed appointment.")
    db.commit()
    db.refresh(request)
    return _response(db, request)


# ======================================================================
# Field member
# ======================================================================
@router.get("/field-member/appointments", response_model=list[ServiceRequestResponse])
def field_member_appointments(
    db: Session = Depends(get_db),
    auth=Depends(get_approved_field_member),
):
    _user, member = auth
    rows = (
        db.query(ServiceRequest)
        .join(RequestAssignment, RequestAssignment.request_id == ServiceRequest.id)
        .filter(
            RequestAssignment.field_member_id == member.id,
            RequestAssignment.status == AssignmentStatus.active,
        )
        .order_by(ServiceRequest.confirmed_slot_start)
        .all()
    )
    return [_response(db, r) for r in rows]


@router.get("/field-member/appointment/{request_id}", response_model=ServiceRequestResponse)
def field_member_appointment_detail(
    request_id: int,
    db: Session = Depends(get_db),
    auth=Depends(get_approved_field_member),
):
    _user, member = auth
    AssignmentService.require_active_assignment(db, request_id=request_id, field_member_id=member.id)
    request = db.get(ServiceRequest, request_id)
    if request is None:
        raise HTTPException(status_code=404, detail="Service request not found")
    return _response(db, request)


@router.post("/field-member/appointment/{request_id}/report-issue", response_model=ServiceRequestResponse)
def report_availability_issue(
    request_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    auth=Depends(get_approved_field_member),
):
    user, member = auth
    AssignmentService.require_active_assignment(db, request_id=request_id, field_member_id=member.id)
    request = _any_request(db, request_id)
    note = str(payload.get("note") or "").strip()
    if len(note) < 3:
        raise HTTPException(status_code=400, detail="Please describe the availability issue")
    _notify_admins(db, request, "Field member reported an availability issue", f"Member {member.id}: {note}")
    SchedulingService.log(
        db,
        request=request,
        action="field_member_availability_issue",
        from_status=request.scheduling_status,
        to_status=request.scheduling_status,
        actor_user_id=user.id,
        actor_role="field_member",
        note=note,
    )
    db.commit()
    db.refresh(request)
    return _response(db, request)
