"""Phase 1B-A regression tests: profile email is contact data, not identity.

A profile email is unverified.  It must be stored on ``CustomerProfile`` for
display and contact purposes only, and must never be copied into ``User.email``
(the unique account-identity column).  Otherwise an attacker could reserve a
victim's address on a phone-based account and later capture the victim's
Google sign-in.

These tests are database-free.  They call the real route functions with an
in-memory fake session and a fake current user.  No PostgreSQL database is
contacted and no schema is created, reset or dropped.
"""

import inspect

from app.models.customer_profile import CustomerProfile
from app.routes import auth_routes as ar
from app.routes import profile_routes as pr
from app.schemas.profile_schema import ProfileCreate, ProfileUpdate


class _ProfileQuery:
    def __init__(self, profile):
        self._profile = profile

    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return self._profile


class _ProfileSession:
    """Smallest session surface used by the profile routes."""

    def __init__(self, profile=None):
        self.profile = profile
        self.added = []
        self.commits = 0
        self.refreshes = 0

    def query(self, model):
        assert model is CustomerProfile
        return _ProfileQuery(self.profile)

    def add(self, obj):
        self.added.append(obj)
        self.profile = obj

    def commit(self):
        self.commits += 1
        # Simulate DB primary key assignment on insert.
        if getattr(self.profile, "id", None) is None:
            self.profile.id = 1

    def refresh(self, obj):
        self.refreshes += 1
        if getattr(obj, "id", None) is None:
            obj.id = 1


def _user(email=None, phone="+919876543210", user_id=1):
    return type(
        "FakeUser",
        (),
        {"id": user_id, "email": email, "phone_number": phone},
    )()


# ----------------------------------------------------------------------
# 1-4: profile writes must never become account identity writes
# ----------------------------------------------------------------------
def test_profile_creation_with_email_does_not_populate_user_email():
    user = _user(email=None)
    db = _ProfileSession()

    profile = pr.create_profile(
        ProfileCreate(full_name="Asha Rao", email="Asha@Example.com"),
        db=db,
        current_user=user,
    )

    assert user.email is None
    assert profile.email == "asha@example.com"
    assert db.commits == 1
    assert len(db.added) == 1
    assert db.added[0].email == "asha@example.com"


def test_profile_update_with_email_does_not_populate_user_email():
    user = _user(email=None)
    existing = CustomerProfile(
        user_id=user.id,
        full_name="Asha Rao",
        phone_number=user.phone_number,
    )
    db = _ProfileSession(existing)

    profile = pr.update_profile(
        ProfileUpdate(full_name="Asha Rao", email="New@Example.com"),
        db=db,
        current_user=user,
    )

    assert user.email is None
    assert profile.email == "new@example.com"
    assert db.commits == 1


def test_existing_verified_user_email_is_not_overwritten_by_profile_update():
    user = _user(email="verified@example.com")
    existing = CustomerProfile(
        user_id=user.id,
        full_name="Asha Rao",
        phone_number=user.phone_number,
    )
    db = _ProfileSession(existing)

    profile = pr.update_profile(
        ProfileUpdate(full_name="Asha Rao", email="attacker@example.com"),
        db=db,
        current_user=user,
    )

    assert user.email == "verified@example.com"
    assert profile.email == "attacker@example.com"


def test_profile_email_remains_available_as_contact_information():
    user = _user(email=None)
    db = _ProfileSession()

    profile = pr.create_profile(
        ProfileCreate(full_name="Asha Rao", email="Contact@Example.com"),
        db=db,
        current_user=user,
    )

    assert profile.email == "contact@example.com"
    # The same contact address is still returned by the profile read path.
    assert pr.my_profile(db=db, current_user=user).email == "contact@example.com"


# ----------------------------------------------------------------------
# 5: unverified profile email must not block real email registration
# ----------------------------------------------------------------------
def test_unverified_profile_email_does_not_enter_registration_lookup():
    user = _user(email=None)
    db = _ProfileSession()

    pr.create_profile(
        ProfileCreate(full_name="Asha Rao", email="future@example.com"),
        db=db,
        current_user=user,
    )
    pr.update_profile(
        ProfileUpdate(full_name="Asha Rao", email="future2@example.com"),
        db=db,
        current_user=user,
    )

    # The account-identity column is still empty, so an email-OTP registration
    # for either address is not blocked by the profile contact data.
    assert user.email is None

    registration_source = inspect.getsource(ar.register_email)
    assert "func.lower(User.email) == email" in registration_source
    assert "CustomerProfile" not in registration_source


# ----------------------------------------------------------------------
# Static guardrails for the fixed profile routes
# ----------------------------------------------------------------------
def test_profile_update_never_assigns_account_email():
    source = inspect.getsource(pr.update_profile)
    assert "current_user.email =" not in source
    assert "User.email =" not in source


def test_profile_creation_never_assigns_account_email():
    source = inspect.getsource(pr.create_profile)
    assert "current_user.email =" not in source
    assert "User.email =" not in source
