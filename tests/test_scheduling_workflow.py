"""Appointment scheduling workflow: approval, rescheduling, assignment, access control."""

from datetime import datetime, timedelta

from app.models.notification import Notification
from app.models.request_assignment import AssignmentStatus, RequestAssignment
from app.models.service_appointment import SchedulingStatus
from app.models.service_request import RequestStatus
from app.models.user import User
from app.utils.jwt_handler import create_access_token
from tests import factories as f


def bearer(user):
    return {"Authorization": f"Bearer {create_access_token({'user_id': user.id})}"}


def future_slot(days=2, hour=10, duration=60):
    start = datetime.utcnow() + timedelta(days=days)
    start = start.replace(hour=hour, minute=0, second=0, microsecond=0)
    return start, start + timedelta(minutes=duration)


def seed_request(db, *, status=RequestStatus.waiting_for_assignment, scheduling_status=None, preferred=None, confirmed=None):
    user = f.make_user(db)
    request = f.make_request(db, user, status=status)
    if scheduling_status:
        request.scheduling_status = scheduling_status.value if hasattr(scheduling_status, "value") else scheduling_status
    if preferred:
        request.preferred_slot_start, request.preferred_slot_end = preferred
    if confirmed:
        request.confirmed_slot_start, request.confirmed_slot_end = confirmed
    db.commit()
    db.refresh(request)
    return user, request


class TestCustomerScheduling:
    def test_view_own_scheduling_details(self, client, db):
        user, request = seed_request(db, scheduling_status=SchedulingStatus.slot_requested, preferred=future_slot())
        response = client.get(f"/scheduling/request/{request.id}", headers=bearer(user))
        assert response.status_code == 200
        assert response.json()["scheduling"]["scheduling_status"] == "SLOT_REQUESTED"

    def test_customer_cannot_view_another_customers_appointment(self, client, db):
        _owner, request = seed_request(db, scheduling_status=SchedulingStatus.slot_requested, preferred=future_slot())
        attacker = f.make_user(db)
        response = client.get(f"/scheduling/request/{request.id}", headers=bearer(attacker))
        assert response.status_code in (403, 404)

    def test_customer_cannot_approve_own_slot(self, client, db):
        user, request = seed_request(db, preferred=future_slot())
        response = client.post(
            f"/scheduling/admin/request/{request.id}/approve", headers=bearer(user)
        )
        assert response.status_code == 403

    def test_customer_accepts_admin_proposed_slot(self, client, db):
        user, request = seed_request(
            db,
            scheduling_status=SchedulingStatus.customer_reschedule_required,
            preferred=future_slot(1),
        )
        proposed = future_slot(3)
        request.proposed_slot_start, request.proposed_slot_end = proposed
        db.commit()
        response = client.post(
            f"/scheduling/request/{request.id}/accept-alternative", headers=bearer(user)
        )
        assert response.status_code == 200, response.text
        db.refresh(request)
        assert request.scheduling_status == SchedulingStatus.confirmed.value
        assert request.confirmed_slot_start == proposed[0]

    def test_customer_requests_another_slot(self, client, db):
        user, request = seed_request(
            db,
            scheduling_status=SchedulingStatus.customer_reschedule_required,
            preferred=future_slot(1),
        )
        new_slot = future_slot(4)
        response = client.post(
            f"/scheduling/request/{request.id}/reschedule",
            json={
                "preferred_slot_start": new_slot[0].isoformat(),
                "preferred_slot_end": new_slot[1].isoformat(),
                "note": "I am travelling that day",
            },
            headers=bearer(user),
        )
        assert response.status_code == 200, response.text
        db.refresh(request)
        assert request.scheduling_status == SchedulingStatus.reschedule_requested.value
        assert request.preferred_slot_start == new_slot[0]

    def test_invalid_past_slot_is_rejected(self, client, db):
        user, request = seed_request(
            db,
            scheduling_status=SchedulingStatus.customer_reschedule_required,
            preferred=future_slot(1),
        )
        past = datetime.utcnow() - timedelta(days=1)
        response = client.post(
            f"/scheduling/request/{request.id}/reschedule",
            json={
                "preferred_slot_start": past.isoformat(),
                "preferred_slot_end": (past + timedelta(minutes=60)).isoformat(),
            },
            headers=bearer(user),
        )
        assert response.status_code == 400


class TestAdminScheduling:
    def test_admin_views_pending_and_approves(self, client, db):
        user, request = seed_request(db, scheduling_status=SchedulingStatus.slot_requested, preferred=future_slot())
        admin = f.make_admin(db)
        assert client.get("/scheduling/pending", headers=bearer(admin)).status_code == 200
        response = client.post(
            f"/scheduling/admin/request/{request.id}/approve", headers=bearer(admin)
        )
        assert response.status_code == 200, response.text
        db.refresh(request)
        assert request.scheduling_status == SchedulingStatus.confirmed.value
        assert request.confirmed_slot_start is not None

    def test_duplicate_approval_is_rejected(self, client, db):
        _user, request = seed_request(db, scheduling_status=SchedulingStatus.admin_approved, preferred=future_slot())
        admin = f.make_admin(db)
        response = client.post(
            f"/scheduling/admin/request/{request.id}/approve", headers=bearer(admin)
        )
        assert response.status_code == 409

    def test_propose_alternative_requires_reason(self, client, db):
        _user, request = seed_request(db, scheduling_status=SchedulingStatus.slot_requested, preferred=future_slot())
        admin = f.make_admin(db)
        slot = future_slot(3)
        response = client.post(
            f"/scheduling/admin/request/{request.id}/propose",
            json={
                "proposed_slot_start": slot[0].isoformat(),
                "proposed_slot_end": slot[1].isoformat(),
            },
            headers=bearer(admin),
        )
        assert response.status_code == 400

    def test_reject_requires_reason(self, client, db):
        _user, request = seed_request(db, scheduling_status=SchedulingStatus.slot_requested, preferred=future_slot())
        admin = f.make_admin(db)
        assert client.post(
            f"/scheduling/admin/request/{request.id}/reject", json={"reason": ""}, headers=bearer(admin)
        ).status_code in (400, 422)

    def test_assign_only_after_confirmed(self, client, db):
        _user, request = seed_request(db, scheduling_status=SchedulingStatus.slot_requested, preferred=future_slot())
        admin = f.make_admin(db)
        member = f.make_field_member(db)
        response = client.post(
            f"/scheduling/admin/request/{request.id}/assign",
            json={"field_member_id": member.id},
            headers=bearer(admin),
        )
        assert response.status_code == 409

    def test_admin_assigns_confirmed_appointment(self, client, db):
        _user, request = seed_request(db, scheduling_status=SchedulingStatus.confirmed, confirmed=future_slot())
        admin = f.make_admin(db)
        member = f.make_field_member(db)
        response = client.post(
            f"/scheduling/admin/request/{request.id}/assign",
            json={"field_member_id": member.id},
            headers=bearer(admin),
        )
        assert response.status_code == 200, response.text
        db.refresh(request)
        assert request.scheduling_status == SchedulingStatus.field_member_assigned.value
        assignment = db.query(RequestAssignment).filter(RequestAssignment.request_id == request.id).first()
        assert assignment and assignment.field_member_id == member.id

    def test_history_is_recorded(self, client, db):
        user, request = seed_request(db, scheduling_status=SchedulingStatus.slot_requested, preferred=future_slot())
        admin = f.make_admin(db)
        client.post(f"/scheduling/admin/request/{request.id}/approve", headers=bearer(admin))
        history = client.get(f"/scheduling/request/{request.id}/history", headers=bearer(user))
        assert history.status_code == 200
        assert any(row["action"] == "admin_approved_slot" for row in history.json())


class TestFieldMemberSchedule:
    def test_member_sees_only_assigned_appointment(self, client, db):
        confirmed = future_slot()
        _user, request = seed_request(
            db,
            scheduling_status=SchedulingStatus.field_member_assigned,
            confirmed=confirmed,
            status=RequestStatus.assigned,
        )
        member = f.make_field_member(db)
        db.add(RequestAssignment(request_id=request.id, field_member_id=member.id, status=AssignmentStatus.active))
        db.commit()
        member_user = db.get(User, member.user_id)

        mine = client.get("/scheduling/field-member/appointments", headers=bearer(member_user))
        assert mine.status_code == 200
        assert any(row["id"] == request.id for row in mine.json())

        intruder = f.make_field_member(db)
        response = client.get(
            f"/scheduling/field-member/appointment/{request.id}",
            headers=bearer(db.get(User, intruder.user_id)),
        )
        assert response.status_code in (403, 404)

    def test_member_reports_availability_issue(self, client, db):
        confirmed = future_slot()
        _user, request = seed_request(
            db,
            scheduling_status=SchedulingStatus.field_member_assigned,
            confirmed=confirmed,
            status=RequestStatus.assigned,
        )
        member = f.make_field_member(db)
        f.make_admin(db)  # an admin must exist to receive the notification
        db.add(RequestAssignment(request_id=request.id, field_member_id=member.id, status=AssignmentStatus.active))
        db.commit()
        member_user = db.get(User, member.user_id)

        response = client.post(
            f"/scheduling/field-member/appointment/{request.id}/report-issue",
            json={"note": "I have a clash that day"},
            headers=bearer(member_user),
        )
        assert response.status_code == 200, response.text
        assert db.query(Notification).filter(Notification.title.ilike("%availability%")).count() >= 1


class TestFullWorkflow:
    def test_admin_proposes_customer_accepts_then_assign(self, client, db):
        user, request = seed_request(db, scheduling_status=SchedulingStatus.slot_requested, preferred=future_slot(1))
        admin = f.make_admin(db)
        proposed = future_slot(3)
        assert client.post(
            f"/scheduling/admin/request/{request.id}/propose",
            json={
                "proposed_slot_start": proposed[0].isoformat(),
                "proposed_slot_end": proposed[1].isoformat(),
                "reason": "Requested slot is full",
            },
            headers=bearer(admin),
        ).status_code == 200
        assert client.post(
            f"/scheduling/request/{request.id}/accept-alternative", headers=bearer(user)
        ).status_code == 200
        member = f.make_field_member(db)
        assert client.post(
            f"/scheduling/admin/request/{request.id}/assign",
            json={"field_member_id": member.id},
            headers=bearer(admin),
        ).status_code == 200
        db.refresh(request)
        assert request.scheduling_status == SchedulingStatus.field_member_assigned.value

    def test_customer_cannot_modify_confirmed_appointment_directly(self, client, db):
        user, request = seed_request(db, scheduling_status=SchedulingStatus.confirmed, confirmed=future_slot())
        before = request.confirmed_slot_start
        # There is no PATCH endpoint; a reschedule must create a new request.
        response = client.patch(
            f"/scheduling/request/{request.id}",
            json={"confirmed_slot_start": (before + timedelta(days=1)).isoformat()},
            headers=bearer(user),
        )
        assert response.status_code in (404, 405)
        db.refresh(request)
        assert request.confirmed_slot_start == before
