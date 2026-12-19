"""Safety tests for admin bootstrap and development seeding.

No database connection is opened: the script-level checks read source files and
exercise the pure validation/refusal paths. The real bootstrap is never run.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import bootstrap_admin
import insert_users
import seed_users
from app.utils.security import MIN_PASSWORD_LENGTH

BACKEND_ROOT = Path(__file__).resolve().parents[1]

KNOWN_LEGACY_SECRETS = (
    "admin123",
    "customer123",
    "fieldmember123",
    "Nithin024",
    "DUMMY CREDENTIALS",
)


def _source(name: str) -> str:
    return (BACKEND_ROOT / name).read_text(encoding="utf-8")


def _request(**overrides):
    values = {
        "username": "ops_admin",
        "phone_number": "9876543210",
        "email": None,
        "password": "Strong-dev-pass-1234",
        "confirmed": True,
    }
    values.update(overrides)
    return bootstrap_admin.BootstrapRequest(**values)


# ----------------------------------------------------------------------
# Pure validation / refusal paths
# ----------------------------------------------------------------------
def test_valid_request_has_no_problems():
    assert bootstrap_admin.validate_request(_request()) == []


def test_confirmation_flag_is_mandatory():
    problems = bootstrap_admin.validate_request(_request(confirmed=False))
    assert any("--confirm-create-admin" in problem for problem in problems)


def test_an_explicit_username_or_phone_is_required():
    problems = bootstrap_admin.validate_request(
        _request(username=None, phone_number=None, email="admin@example.com")
    )
    assert any("email alone" in problem for problem in problems)


def test_weak_or_short_password_is_rejected():
    short = "a1" * max(1, (MIN_PASSWORD_LENGTH // 2) - 1)  # shorter than the minimum
    for password in (short, "onlyletters", "1234567890"):
        problems = bootstrap_admin.validate_request(_request(password=password))
        assert problems, f"weak password accepted: {password!r}"


def test_main_refuses_without_confirmation_before_touching_a_database(monkeypatch):
    monkeypatch.delenv("ADMIN_BOOTSTRAP_PASSWORD", raising=False)
    # If this reached the database layer it would require a live connection and
    # a real password, so a clean 2 proves the early refusal path.
    assert (
        bootstrap_admin.main(
            ["--username", "ops_admin", "--phone", "9876543210"]
        )
        == 2
    )


def test_main_refuses_in_test_environment(monkeypatch):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", "Strong-dev-pass-1234")
    assert (
        bootstrap_admin.main(
            [
                "--username",
                "ops_admin",
                "--phone",
                "9876543210",
                "--confirm-create-admin",
            ]
        )
        == 2
    )


def test_seed_users_requires_explicit_yes():
    assert seed_users.main([]) == 2


def test_seed_users_refuses_under_the_test_runner():
    # conftest sets TESTING=1 for the whole suite; no database is touched
    # because the guard runs before the session factory is imported.
    assert seed_users.main(["--yes"]) == 2


def test_legacy_insert_users_script_is_a_hard_refusal():
    assert insert_users.main() == 1


# ----------------------------------------------------------------------
# Source-level guarantees
# ----------------------------------------------------------------------
def test_bootstrap_uses_existing_hashing_and_never_creates_schema():
    source = _source("bootstrap_admin.py")
    assert "from app.utils.security import hash_password" in source
    assert "validate_password_strength" in source
    assert "create_all(" not in source
    assert "drop_all(" not in source


def test_bootstrap_never_prints_or_accepts_a_password_on_the_command_line():
    source = _source("bootstrap_admin.py")
    assert "--password" not in source
    assert "print(password" not in source
    assert "print(f\"{password" not in source
    # The password only travels through the environment or getpass.
    assert "ADMIN_BOOTSTRAP_PASSWORD" in source
    assert "getpass.getpass" in source


def test_bootstrap_never_auto_promotes_an_existing_account():
    source = _source("bootstrap_admin.py")
    assert "role=UserRole.admin" in source  # only on the new User(...) creation
    assert "user.role = UserRole.admin" not in source
    assert "existing.role = UserRole.admin" not in source
    assert "Refusing to continue" in source


def test_bootstrap_is_not_wired_into_application_startup():
    source = _source("app/main.py")
    assert "bootstrap_admin" not in source
    assert "seed_users" not in source
    assert "insert_users" not in source


def test_seed_scripts_contain_no_known_reusable_credentials():
    for name in ("seed_users.py", "insert_users.py", "bootstrap_admin.py"):
        source = _source(name)
        for secret in KNOWN_LEGACY_SECRETS:
            assert secret not in source, f"{name} still contains {secret!r}"


def test_seed_users_is_development_only_and_does_not_create_schema():
    source = _source("seed_users.py")
    assert "IS_PRODUCTION" in source
    assert 'ENVIRONMENT != "development"' in source
    assert "SEED_DEV_PASSWORD" in source
    assert "--yes" in source
    assert "create_all(" not in source
    assert "drop_all(" not in source
    # It must never overwrite an existing account's password.
    assert ".password_hash = hash_password(" not in source


def test_insert_users_is_disabled_and_contains_no_database_access():
    source = _source("insert_users.py")
    assert "delete(User)" not in source
    assert "psycopg2" not in source
    assert "SessionLocal" not in source
    assert "hash_password" not in source
    assert "disabled" in source.lower()


def test_bootstrap_main_is_not_executed_on_import():
    # Importing the module above must not have created an admin or connected.
    # This is a regression guard for the ``if __name__ == "__main__"`` pattern.
    source = _source("bootstrap_admin.py")
    assert 'if __name__ == "__main__":' in source
