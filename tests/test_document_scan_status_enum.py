"""Focused regression tests for document scan-status enum persistence.

Migration ``0008`` creates the PostgreSQL enum ``document_scan_status`` with the
uppercase labels ``PENDING``/``CLEAN``/``INFECTED``/``FAILED``.  The Python enum
members are lowercase (``pending`` ...), so the SQLAlchemy mapping must persist
the member *values*, not the member names.

These tests are database-free: they exercise the real SQLAlchemy bind/result
processors for the PostgreSQL dialect, and the document service assignment and
authorization paths through in-memory fakes.  No PostgreSQL database is
contacted and no schema is created or reset.
"""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.models.document_record import DocumentRecord, DocumentScanStatus
from app.models.user import UserRole
from app.services import document_service as ds


PERSISTED_LABEL = {
    DocumentScanStatus.pending: "PENDING",
    DocumentScanStatus.clean: "CLEAN",
    DocumentScanStatus.infected: "INFECTED",
    DocumentScanStatus.failed: "FAILED",
}

DIALECT = postgresql.dialect()
SCAN_STATUS_TYPE = DocumentRecord.__table__.c.scan_status.type
BIND = SCAN_STATUS_TYPE.bind_processor(DIALECT)
RESULT = SCAN_STATUS_TYPE.result_processor(DIALECT, None)


def _record(scan_status, *, owner_id=7, deleted_at=None, expires_at=None):
    return DocumentRecord(
        id="doc-1",
        owner_id=owner_id,
        document_type="service_proof",
        storage_provider="local",
        storage_key="documents/service_proof/7/doc-1.jpg",
        mime_type="image/jpeg",
        file_size=3,
        checksum_sha256="checksum",
        scan_status=scan_status,
        deleted_at=deleted_at,
        expires_at=expires_at,
    )


def _user(role, user_id=7):
    return SimpleNamespace(id=user_id, role=role)


class _FakeSession:
    def __init__(self, record=None):
        self._record = record
        self.added = []
        self.commits = 0
        self.flushes = 0

    def add(self, obj):
        self.added.append(obj)

    def flush(self):
        self.flushes += 1

    def refresh(self, obj):
        pass

    def rollback(self):
        pass

    def get(self, model, ident):
        return self._record

    def commit(self):
        self.commits += 1


class _FakeStorage:
    def __init__(self):
        self.puts = []

    def put(self, key, content, mime_type):
        self.puts.append((key, content, mime_type))


def test_enum_type_keeps_name_and_uppercase_labels():
    assert SCAN_STATUS_TYPE.name == "document_scan_status"
    assert list(SCAN_STATUS_TYPE.enums) == ["PENDING", "CLEAN", "INFECTED", "FAILED"]
    assert [member.value for member in DocumentScanStatus] == [
        "PENDING",
        "CLEAN",
        "INFECTED",
        "FAILED",
    ]


@pytest.mark.parametrize("member,label", list(PERSISTED_LABEL.items()))
def test_member_binds_to_uppercase_label(member, label):
    assert BIND(member) == label


@pytest.mark.parametrize("member,label", list(PERSISTED_LABEL.items()))
def test_uppercase_label_deserializes_to_member(member, label):
    assert RESULT(label) is member


@pytest.mark.parametrize("member,label", list(PERSISTED_LABEL.items()))
def test_upload_assigns_member_that_persists_as_uppercase(monkeypatch, member, label):
    storage = _FakeStorage()
    monkeypatch.setattr(
        ds.DocumentService,
        "validate_and_read_upload",
        staticmethod(lambda file: (b"\xff\xd8\xffpayload", "image/jpeg", "proof.jpg")),
    )
    monkeypatch.setattr(ds, "_scan_bytes", lambda content: (member, None))
    monkeypatch.setattr(ds, "get_storage_backend", lambda: storage)

    db = _FakeSession()
    record = ds.DocumentService.store_document(
        db,
        file=object(),
        owner_id=7,
        actor_user_id=7,
        document_type="service_proof",
    )

    assert record.scan_status is member
    assert BIND(record.scan_status) == label
    assert storage.puts  # the upload was stored
    assert db.flushes == 1


@pytest.mark.parametrize(
    "initial,updated,label",
    [
        (DocumentScanStatus.pending, DocumentScanStatus.clean, "CLEAN"),
        (DocumentScanStatus.clean, DocumentScanStatus.infected, "INFECTED"),
        (DocumentScanStatus.infected, DocumentScanStatus.failed, "FAILED"),
        (DocumentScanStatus.failed, DocumentScanStatus.pending, "PENDING"),
    ],
)
def test_status_update_persists_uppercase_value(initial, updated, label):
    record = _record(initial)
    assert BIND(record.scan_status) == PERSISTED_LABEL[initial]

    record.scan_status = updated

    assert record.scan_status is updated
    assert BIND(record.scan_status) == label
    assert RESULT(label) is updated


def test_can_access_owner_and_admin_allowed_other_denied():
    record = _record(DocumentScanStatus.clean, owner_id=7)

    assert ds.DocumentService.can_access(
        _FakeSession(), user=_user(UserRole.customer, 7), record=record
    )
    assert ds.DocumentService.can_access(
        _FakeSession(), user=_user(UserRole.admin, 99), record=record
    )
    assert not ds.DocumentService.can_access(
        _FakeSession(), user=_user(UserRole.customer, 8), record=record
    )


def test_can_access_denied_for_deleted_document_even_for_admin():
    record = _record(DocumentScanStatus.clean, deleted_at=object())

    assert not ds.DocumentService.can_access(
        _FakeSession(), user=_user(UserRole.admin, 99), record=record
    )


@pytest.mark.parametrize(
    "status",
    [
        DocumentScanStatus.pending,
        DocumentScanStatus.infected,
        DocumentScanStatus.failed,
    ],
)
def test_retrieve_blocked_when_not_clean(monkeypatch, status):
    record = _record(status)
    db = _FakeSession(record)
    monkeypatch.setattr(
        ds.DocumentService,
        "can_access",
        staticmethod(lambda db, *, user, record: True),
    )

    with pytest.raises(HTTPException) as exc_info:
        ds.DocumentService.authorize_and_get(
            db, document_id="doc-1", user=_user(UserRole.customer)
        )

    assert exc_info.value.status_code == 403
    assert db.commits == 1


def test_retrieve_allowed_when_clean(monkeypatch):
    record = _record(DocumentScanStatus.clean)
    db = _FakeSession(record)
    monkeypatch.setattr(
        ds.DocumentService,
        "can_access",
        staticmethod(lambda db, *, user, record: True),
    )

    result = ds.DocumentService.authorize_and_get(
        db, document_id="doc-1", user=_user(UserRole.customer)
    )

    assert result is record


def test_non_retrieve_action_skips_scan_gate(monkeypatch):
    record = _record(DocumentScanStatus.infected)
    db = _FakeSession(record)
    monkeypatch.setattr(
        ds.DocumentService,
        "can_access",
        staticmethod(lambda db, *, user, record: True),
    )

    result = ds.DocumentService.authorize_and_get(
        db, document_id="doc-1", user=_user(UserRole.customer), action="delete"
    )

    assert result is record
