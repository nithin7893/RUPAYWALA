"""Phase 1B-A regression tests: Google account resolution and linking.

The confirmed pre-hijacking bug was that ``/auth/google`` matched an account by
``google_sub`` OR ``email`` and silently attached the Google subject to an
existing account.  These tests pin the safe resolution rules:

* A: subject match authenticates the existing linked account;
* B: email match with no subject is refused (no auto-link);
* C: email match with a different subject is refused (no mutation);
* D: a new account is created only for a verified Google identity whose email
  and subject are both unowned.

They also cover case-insensitive email lookup, token claim validation, suspended
accounts, duplicate subjects/emails and concurrent first-time logins.

Everything is database-free: an in-memory query/session fake implements the two
predicates the route builds, and Google token verification is monkeypatched.  No
PostgreSQL connection is made and no schema is created or reset.
"""

import inspect

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.models.user import AccountStatus, AuthProvider, User, UserRole
from app.routes import auth_routes as ar
from app.schemas.auth_schema import GoogleLoginRequest
from app.services import google_auth_service as ga
from app.services.google_auth_service import GoogleIdentity


# ----------------------------------------------------------------------
# In-memory database fakes
# ----------------------------------------------------------------------
class _FakeQuery:
    """Evaluates the only two filters the Google resolution helpers build."""

    def __init__(self, users, predicate=None):
        self._users = users
        self._predicate = predicate

    def filter(self, predicate):
        return _FakeQuery(self._users, predicate)

    def first(self):
        matches = self._matches()
        return matches[0] if matches else None

    def all(self):
        return self._matches()

    def _matches(self):
        predicate = self._predicate
        assert predicate is not None, "query executed without a filter"
        left, right = predicate.left, predicate.right
        value = right.value
        if getattr(left, "key", None) == "google_sub":
            return [user for user in self._users if user.google_sub == value]
        if getattr(left, "name", None) == "lower":
            return [
                user
                for user in self._users
                if (user.email or "").lower() == value
            ]
        raise AssertionError(f"unexpected predicate: {predicate}")


class _FakeSession:
    """In-memory session with optional first-commit IntegrityError."""

    def __init__(self, users=None, fail_first_commit=False, on_rollback=None):
        self.users = list(users or [])
        self.added = []
        self.commits = 0
        self.rollbacks = 0
        self.refreshes = 0
        self._fail_commit = fail_first_commit
        self._on_rollback = on_rollback

    def query(self, model):
        assert model is User
        return _FakeQuery(self.users)

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.commits += 1
        if self._fail_commit:
            self._fail_commit = False
            raise IntegrityError("INSERT", {}, Exception("duplicate key"))
        for obj in self.added:
            if obj not in self.users:
                if getattr(obj, "id", None) is None:
                    obj.id = len(self.users) + 1
                self.users.append(obj)
        self.added.clear()

    def rollback(self):
        self.rollbacks += 1
        self.added.clear()
        callback = self._on_rollback
        self._on_rollback = None
        if callback is not None:
            callback(self)

    def refresh(self, obj):
        self.refreshes += 1
        if getattr(obj, "id", None) is None:
            obj.id = len(self.users) + 1


def _user(**overrides):
    defaults = dict(
        id=1,
        email=None,
        phone_number="+919876543210",
        username="alice",
        google_sub=None,
        role=UserRole.customer,
        is_verified=True,
        email_verified=False,
        phone_verified=True,
        account_status=AccountStatus.active,
        auth_provider=AuthProvider.phone_otp,
        password_hash="legacy-password-hash",
        last_login_at=None,
        token_version=0,
    )
    defaults.update(overrides)
    return User(**defaults)


def _identity(sub="google-sub-1", email="user@example.com"):
    return GoogleIdentity(sub=sub, email=email, email_verified=True)


def _payload():
    return GoogleLoginRequest(id_token="x" * 20)


def _patch_google(monkeypatch, identity):
    """Patch token verification and the response builder for route tests."""
    monkeypatch.setattr(
        ar.GoogleAuthService,
        "verify_id_token",
        staticmethod(lambda token: identity),
    )
    calls = []

    def fake_build_response(db, user):
        calls.append(user)
        return ("authenticated", user)

    monkeypatch.setattr(ar, "_build_auth_response", fake_build_response)
    return calls


def _add_on_rollback(user):
    def callback(db):
        db.users.append(user)

    return callback


# ----------------------------------------------------------------------
# 6-8: new Google user
# ----------------------------------------------------------------------
def test_new_google_user_registration_succeeds(monkeypatch):
    identity = _identity(email="New.User@Example.COM")
    calls = _patch_google(monkeypatch, identity)
    db = _FakeSession()

    result = ar.google_login(_payload(), db=db)

    assert len(db.users) == 1
    created = db.users[0]
    assert result == ("authenticated", created)
    assert calls == [created]
    assert created.email == "new.user@example.com"
    assert created.google_sub == "google-sub-1"
    assert db.commits == 1
    assert db.rollbacks == 0


def test_new_google_user_has_verified_email_and_no_phone_verification(monkeypatch):
    _patch_google(monkeypatch, _identity())
    db = _FakeSession()

    ar.google_login(_payload(), db=db)

    created = db.users[0]
    assert created.email_verified is True
    assert created.is_verified is True
    assert created.phone_verified is False
    assert created.auth_provider is AuthProvider.google
    assert created.role is UserRole.customer
    assert created.password_hash is None
    assert created.google_sub == "google-sub-1"


# ----------------------------------------------------------------------
# 9: existing linked account authenticates
# ----------------------------------------------------------------------
def test_existing_account_matched_by_subject_authenticates(monkeypatch):
    existing = _user(
        id=7,
        email="user@example.com",
        google_sub="google-sub-1",
        email_verified=True,
    )
    calls = _patch_google(monkeypatch, _identity())
    db = _FakeSession([existing])

    result = ar.google_login(_payload(), db=db)

    assert result == ("authenticated", existing)
    assert calls == [existing]
    assert db.added == []
    assert db.commits == 1
    assert existing.last_login_at is not None
    assert existing.email == "user@example.com"
    assert existing.google_sub == "google-sub-1"


# ----------------------------------------------------------------------
# 10-11: an email match alone never links or authenticates
# ----------------------------------------------------------------------
def test_existing_phone_account_matched_only_by_email_is_not_linked(monkeypatch):
    existing = _user(
        id=7,
        email="user@example.com",
        google_sub=None,
        auth_provider=AuthProvider.phone_otp,
    )
    _patch_google(monkeypatch, _identity())
    db = _FakeSession([existing])

    with pytest.raises(HTTPException) as exc_info:
        ar.google_login(_payload(), db=db)

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == ar.GOOGLE_LINK_REQUIRED_DETAIL
    assert existing.google_sub is None
    assert existing.last_login_at is None
    assert db.added == []
    assert db.commits == 0


def test_attacker_account_with_victim_email_cannot_capture_google_login(monkeypatch):
    # Simulates the old pre-hijack state: a phone account already carries the
    # victim's address in User.email without owning the Google subject.
    attacker_account = _user(
        id=99,
        email="victim@example.com",
        google_sub=None,
        auth_provider=AuthProvider.phone_otp,
    )
    identity = _identity(sub="victim-google-sub", email="victim@example.com")
    _patch_google(monkeypatch, identity)
    db = _FakeSession([attacker_account])

    with pytest.raises(HTTPException) as exc_info:
        ar.google_login(_payload(), db=db)

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == ar.GOOGLE_LINK_REQUIRED_DETAIL
    assert len(db.users) == 1
    assert db.users[0] is attacker_account
    assert attacker_account.google_sub is None
    assert attacker_account.last_login_at is None
    assert db.added == []


# ----------------------------------------------------------------------
# 12-13: a different existing subject is rejected without mutation
# ----------------------------------------------------------------------
def test_existing_different_google_subject_causes_rejection(monkeypatch):
    existing = _user(
        id=7,
        email="user@example.com",
        google_sub="attacker-google-sub",
        email_verified=True,
    )
    _patch_google(monkeypatch, _identity(sub="victim-google-sub"))
    db = _FakeSession([existing])

    with pytest.raises(HTTPException) as exc_info:
        ar.google_login(_payload(), db=db)

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == ar.GOOGLE_LINK_REQUIRED_DETAIL


def test_rejected_identity_mismatch_does_not_modify_existing_account(monkeypatch):
    existing = _user(
        id=7,
        email="user@example.com",
        google_sub="attacker-google-sub",
        email_verified=True,
        last_login_at=None,
    )
    _patch_google(monkeypatch, _identity(sub="victim-google-sub"))
    db = _FakeSession([existing])

    with pytest.raises(HTTPException):
        ar.google_login(_payload(), db=db)

    assert existing.email == "user@example.com"
    assert existing.google_sub == "attacker-google-sub"
    assert existing.last_login_at is None
    assert db.commits == 0
    assert db.added == []


# ----------------------------------------------------------------------
# 14: suspended accounts stay rejected
# ----------------------------------------------------------------------
def test_suspended_account_matched_by_subject_is_rejected(monkeypatch):
    suspended = _user(
        id=7,
        email="user@example.com",
        google_sub="google-sub-1",
        account_status=AccountStatus.suspended,
    )
    _patch_google(monkeypatch, _identity())
    db = _FakeSession([suspended])

    with pytest.raises(HTTPException) as exc_info:
        ar.google_login(_payload(), db=db)

    assert exc_info.value.status_code == 403
    assert "suspended" in exc_info.value.detail.lower()
    assert db.commits == 0
    assert suspended.last_login_at is None


# ----------------------------------------------------------------------
# 15-16: unverified or missing email_verified claim is rejected
# ----------------------------------------------------------------------
def _patch_claims(monkeypatch, claims):
    monkeypatch.setattr(
        ga.GoogleAuthService, "is_configured", staticmethod(lambda: True)
    )
    monkeypatch.setattr(
        ga.GoogleAuthService, "_fetch_jwks", staticmethod(lambda: {})
    )
    monkeypatch.setattr(ga.jwt, "get_unverified_header", lambda token: {"kid": "test"})
    monkeypatch.setattr(ga.jwt, "decode", lambda *args, **kwargs: claims)


def _claims(**overrides):
    base = {
        "iss": "accounts.google.com",
        "sub": "google-sub-1",
        "email": "User@Example.com",
        "email_verified": True,
    }
    base.update(overrides)
    return base


@pytest.mark.parametrize(
    "email_verified",
    [False, 0, "false", "False", None, ""],
)
def test_id_token_with_unverified_email_is_rejected(monkeypatch, email_verified):
    _patch_claims(monkeypatch, _claims(email_verified=email_verified))

    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_id_token("token")

    assert exc_info.value.status_code == 403


def test_id_token_with_missing_email_verified_claim_is_rejected(monkeypatch):
    claims = _claims()
    del claims["email_verified"]
    _patch_claims(monkeypatch, claims)

    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_id_token("token")

    assert exc_info.value.status_code == 403


def test_id_token_with_string_true_email_verified_is_accepted(monkeypatch):
    _patch_claims(
        monkeypatch,
        _claims(
            iss="https://accounts.google.com",
            sub=" google-sub-1 ",
            email=" User@Example.COM ",
            email_verified="true",
        ),
    )

    identity = ga.GoogleAuthService.verify_id_token("token")

    assert identity.sub == "google-sub-1"
    assert identity.email == "user@example.com"
    assert identity.email_verified is True


@pytest.mark.parametrize("override", [{"sub": ""}, {"email": ""}, {"email": "not-an-email"}])
def test_id_token_missing_subject_or_email_is_rejected(monkeypatch, override):
    _patch_claims(monkeypatch, _claims(**override))

    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_id_token("token")

    assert exc_info.value.status_code == 401


class _TokenInfoResponse:
    def __init__(self, data, status_code=200):
        self._data = data
        self.status_code = status_code

    def json(self):
        return self._data


@pytest.mark.parametrize("email_verified", [False, "false", None])
def test_access_token_with_unverified_or_missing_email_is_rejected(
    monkeypatch, email_verified
):
    monkeypatch.setattr(ga, "GOOGLE_CLIENT_ID", "client-id")
    monkeypatch.setattr(
        ga.GoogleAuthService, "is_configured", staticmethod(lambda: True)
    )
    data = {"aud": "client-id", "sub": "google-sub-1", "email": "user@example.com"}
    if email_verified is not None:
        data["email_verified"] = email_verified
    monkeypatch.setattr(
        ga.httpx, "get", lambda *args, **kwargs: _TokenInfoResponse(data)
    )

    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_access_token("access-token")

    assert exc_info.value.status_code == 403


# ----------------------------------------------------------------------
# 17: a duplicate subject cannot create a second account
# ----------------------------------------------------------------------
def test_existing_subject_prevents_a_second_account(monkeypatch):
    existing = _user(id=7, email="first@example.com", google_sub="google-sub-1")
    _patch_google(monkeypatch, _identity(email="second@example.com"))
    db = _FakeSession([existing])

    result = ar.google_login(_payload(), db=db)

    assert result == ("authenticated", existing)
    assert len(db.users) == 1
    assert db.added == []
    assert result[1].email == "first@example.com"


# ----------------------------------------------------------------------
# 18: a duplicate email cannot authenticate into another account
# ----------------------------------------------------------------------
def test_duplicate_email_cannot_authenticate_into_another_account(monkeypatch):
    existing = _user(
        id=7,
        email="user@example.com",
        google_sub="someone-else-google-sub",
    )
    _patch_google(monkeypatch, _identity(sub="google-sub-1"))
    db = _FakeSession([existing])

    with pytest.raises(HTTPException) as exc_info:
        ar.google_login(_payload(), db=db)

    assert exc_info.value.status_code == 409
    assert db.commits == 0
    assert db.added == []
    assert len(db.users) == 1
    assert existing.google_sub == "someone-else-google-sub"


# ----------------------------------------------------------------------
# 19: mixed-case stored emails cannot bypass identity checks
# ----------------------------------------------------------------------
def test_mixed_case_stored_email_cannot_bypass_identity_checks(monkeypatch):
    existing = _user(
        id=7,
        email="User@Example.COM",
        google_sub="attacker-google-sub",
    )
    _patch_google(monkeypatch, _identity(sub="victim-google-sub"))
    db = _FakeSession([existing])

    with pytest.raises(HTTPException) as exc_info:
        ar.google_login(_payload(), db=db)

    assert exc_info.value.status_code == 409
    assert existing.google_sub == "attacker-google-sub"
    assert existing.email == "User@Example.COM"
    assert db.commits == 0


def test_ambiguous_mixed_case_email_matches_are_rejected(monkeypatch):
    first = _user(id=7, email="User@Example.com", google_sub=None)
    second = _user(id=8, email="user@example.COM", google_sub=None)
    _patch_google(monkeypatch, _identity(email="USER@example.com"))
    db = _FakeSession([first, second])

    with pytest.raises(HTTPException) as exc_info:
        ar.google_login(_payload(), db=db)

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == ar.GOOGLE_LINK_REQUIRED_DETAIL
    assert first.last_login_at is None
    assert second.last_login_at is None
    assert db.commits == 0


class _CapturingQuery:
    def __init__(self, store):
        self._store = store

    def filter(self, predicate):
        self._store["predicate"] = predicate
        return self

    def first(self):
        return None

    def all(self):
        return []


class _CapturingSession:
    def __init__(self):
        self.store = {}

    def query(self, model):
        return _CapturingQuery(self.store)


def test_subject_lookup_uses_google_sub_only():
    session = _CapturingSession()

    assert ar._find_user_by_google_sub(session, "google-sub-1") is None

    predicate = session.store["predicate"]
    assert getattr(predicate.left, "key", None) == "google_sub"
    assert predicate.right.value == "google-sub-1"


def test_email_lookup_uses_lower_sql_and_normalises_input():
    session = _CapturingSession()

    assert ar._find_users_by_email(session, "  MiXeD@Example.COM ") == []

    predicate = session.store["predicate"]
    assert getattr(predicate.left, "name", None) == "lower"
    assert predicate.right.value == "mixed@example.com"


# ----------------------------------------------------------------------
# 20: concurrent first-time logins are safe
# ----------------------------------------------------------------------
def test_concurrent_same_subject_logins_create_one_account(monkeypatch):
    identity = _identity(sub="google-sub-1", email="user@example.com")
    concurrent_user = _user(
        id=42,
        email="user@example.com",
        google_sub="google-sub-1",
        email_verified=True,
    )
    _patch_google(monkeypatch, identity)
    db = _FakeSession(
        fail_first_commit=True,
        on_rollback=_add_on_rollback(concurrent_user),
    )

    result = ar.google_login(_payload(), db=db)

    assert result == ("authenticated", concurrent_user)
    assert db.rollbacks == 1
    assert db.commits == 2
    assert len(db.users) == 1
    assert db.users[0] is concurrent_user
    assert db.added == []
    assert concurrent_user.last_login_at is not None


def test_concurrent_email_collision_does_not_authenticate_the_other_account(monkeypatch):
    identity = _identity(sub="victim-google-sub", email="victim@example.com")
    # This account appears only after the first commit fails: another request
    # claimed the same email with a different Google subject.
    other_account = _user(
        id=7,
        email="victim@example.com",
        google_sub="attacker-google-sub",
    )
    _patch_google(monkeypatch, identity)
    db = _FakeSession(
        fail_first_commit=True,
        on_rollback=_add_on_rollback(other_account),
    )

    with pytest.raises(HTTPException) as exc_info:
        ar.google_login(_payload(), db=db)

    assert exc_info.value.status_code == 409
    assert db.rollbacks == 1
    assert db.commits == 1
    assert len(db.users) == 1
    assert db.users[0] is other_account
    assert other_account.google_sub == "attacker-google-sub"
    assert other_account.last_login_at is None


# ----------------------------------------------------------------------
# Static guardrails for the rewritten flow
# ----------------------------------------------------------------------
def test_google_login_never_auto_links_by_email():
    source = inspect.getsource(ar.google_login)

    assert "existing.google_sub =" not in source
    assert "linked_user.google_sub =" not in source
    assert "existing.email =" not in source
    assert "linked_user.email =" not in source
    assert "or_(" not in source
    assert "GOOGLE_LINK_REQUIRED_DETAIL" in source


def test_google_login_does_not_fall_back_to_email_authentication():
    source = inspect.getsource(ar.google_login)

    # Email matches may only raise the safe link-required error; they must
    # never be passed to the response builder or mutated.
    assert "return _build_auth_response(db, existing)" not in source
    assert "return _build_auth_response(db, email_match" not in source
