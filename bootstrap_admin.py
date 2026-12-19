"""Explicit, one-time administrator bootstrap.

This is the only supported way to create the *first* administrator without
granting the role through the public API. It is deliberately a standalone
script: nothing in ``app.main`` imports or executes it during startup.

Safety properties
-----------------
* No default, hard-coded or printed password. The password comes from
  ``ADMIN_BOOTSTRAP_PASSWORD`` or an interactive ``getpass`` prompt.
* An explicit ``--confirm-create-admin`` flag is required. Running the module
  by accident is therefore a no-op.
* The account must be identified by a username and/or phone number, because
  ``/auth/login`` accepts those identifiers. Email alone is not enough.
* The application's existing ``validate_password_strength`` and
  ``hash_password`` helpers are used.
* The schema is never created or altered. If ``users`` is missing, the script
  refuses and tells the operator to run Alembic first.
* Re-running the command is safe: an existing administrator is reported and
  left untouched. An existing *non-admin* account is never promoted and no
  account is modified.
* It refuses to run under ``TESTING=1`` or ``ENVIRONMENT=test`` so the test
  suite cannot accidentally create a privileged account.

Usage (PowerShell)
------------------
    $env:ADMIN_BOOTSTRAP_PASSWORD = Read-Host -AsSecureString |
        ForEach-Object { [Runtime.InteropServices.Marshal]::PtrToStringAuto(
            [Runtime.InteropServices.Marshal]::SecureStringToBSTR($_)) }
    python bootstrap_admin.py --username admin --phone 9876543210 --confirm-create-admin
    Remove-Item Env:ADMIN_BOOTSTRAP_PASSWORD

If ``ADMIN_BOOTSTRAP_PASSWORD`` is unset, the script prompts twice without
echoing the value. The password is never written to stdout/stderr or a log.
"""

from __future__ import annotations

import argparse
import getpass
import os
import re
import sys
from dataclasses import dataclass

from app.utils.security import hash_password, validate_password_strength

CONFIRM_FLAG = "--confirm-create-admin"
PASSWORD_ENV = "ADMIN_BOOTSTRAP_PASSWORD"

_USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,49}$")


class BootstrapError(RuntimeError):
    """A safe, operator-facing bootstrap failure (never contains secrets)."""


@dataclass(frozen=True)
class BootstrapRequest:
    username: str | None
    phone_number: str | None
    email: str | None
    password: str
    confirmed: bool


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def validate_request(request: BootstrapRequest) -> list[str]:
    """Return a list of operator-facing problems; never includes the password."""
    problems: list[str] = []

    if not request.confirmed:
        problems.append(
            f"Refusing to create an administrator without {CONFIRM_FLAG}."
        )

    username = _clean_optional(request.username)
    phone_number = _clean_optional(request.phone_number)
    email = _clean_optional(request.email)

    if username is None and phone_number is None:
        problems.append(
            "An explicit --username and/or --phone is required: "
            "email alone cannot be used to sign in with a password."
        )

    if username is not None and not _USERNAME_RE.fullmatch(username.lower()):
        problems.append(
            "--username must be 3-50 characters: lowercase letters, digits, "
            "dot, dash or underscore, starting with a letter or digit."
        )

    if phone_number is not None and not phone_number.isdigit():
        problems.append("--phone must contain digits only.")
    elif phone_number is not None and len(phone_number) != 10:
        problems.append("--phone must be a 10-digit mobile number.")

    if email is not None and ("@" not in email or " " in email):
        problems.append("--email is not a valid address.")

    if not request.password:
        problems.append("A password is required.")
    else:
        strength = validate_password_strength(request.password)
        if strength:
            problems.append(strength)

    return problems


def _read_password() -> str:
    value = os.getenv(PASSWORD_ENV)
    if value:
        return value
    if not sys.stdin.isatty():
        raise BootstrapError(
            f"{PASSWORD_ENV} is not set and no interactive terminal is available."
        )
    first = getpass.getpass("Admin password (input hidden): ")
    second = getpass.getpass("Confirm admin password (input hidden): ")
    if first != second:
        raise BootstrapError("The two password entries did not match.")
    return first


def _refuse_for_test_environment() -> None:
    testing = (os.getenv("TESTING") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    environment = (os.getenv("ENVIRONMENT") or "development").strip().lower()
    if testing or environment == "test":
        raise BootstrapError(
            "Refusing to create an administrator while the process is configured "
            "as a test environment."
        )


def _create_admin(request: BootstrapRequest) -> int:
    """Create the admin using an already-migrated schema. Returns an exit code."""
    # Imported lazily so this module can be imported by unit tests without a
    # configured DATABASE_URL/.env file.
    from sqlalchemy import func, inspect, or_

    from app.database import SessionLocal, engine
    from app.models.user import AccountStatus, AuthProvider, User, UserRole

    if not inspect(engine).has_table("users"):
        raise BootstrapError(
            "The 'users' table does not exist. Run the Alembic migration chain "
            "before bootstrapping an administrator; this script never creates "
            "schema."
        )

    username = _clean_optional(request.username)
    phone_number = _clean_optional(request.phone_number)
    email = _clean_optional(request.email)

    if username is not None:
        username = username.lower()
    if email is not None:
        email = email.lower()

    filters = []
    if username is not None:
        filters.append(func.lower(User.username) == username)
    if phone_number is not None:
        filters.append(User.phone_number == phone_number)
    if email is not None:
        filters.append(func.lower(User.email) == email)

    db = SessionLocal()
    try:
        matches = db.query(User).filter(or_(*filters)).all()
        if matches:
            if len(matches) == 1 and matches[0].role == UserRole.admin:
                print(
                    "An administrator with that identity already exists. "
                    "No changes were made."
                )
                return 0
            print(
                "Refusing to continue: one or more supplied identities already "
                "belong to an existing account. No account was modified and no "
                "role was granted.",
                file=sys.stderr,
            )
            return 1

        admin = User(
            username=username,
            phone_number=phone_number,
            email=email,
            password_hash=hash_password(request.password),
            role=UserRole.admin,
            is_verified=True,
            phone_verified=phone_number is not None,
            email_verified=email is not None,
            account_status=AccountStatus.active,
            auth_provider=(
                AuthProvider.phone_otp
                if phone_number is not None
                else AuthProvider.email_otp
            ),
        )
        db.add(admin)
        db.commit()
        print(
            "Administrator created. "
            f"username={username or '-'} phone={phone_number or '-'}. "
            "The password was not printed."
        )
        return 0
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Create the first administrator. This never runs on application "
            "startup and never creates schema."
        )
    )
    parser.add_argument("--username", help="Admin username used to sign in")
    parser.add_argument("--phone", help="10-digit admin mobile number")
    parser.add_argument("--email", help="Optional admin email address")
    parser.add_argument(
        CONFIRM_FLAG,
        dest="confirmed",
        action="store_true",
        help="Required explicit acknowledgement that an admin will be created.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    # Check the cheap, explicit gate before reading a password or importing any
    # database/application configuration.
    if not args.confirmed:
        print(
            f"Refusing to create an administrator without {CONFIRM_FLAG}.",
            file=sys.stderr,
        )
        return 2

    try:
        _refuse_for_test_environment()
    except BootstrapError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    try:
        password = _read_password()
    except BootstrapError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    request = BootstrapRequest(
        username=args.username,
        phone_number=args.phone,
        email=args.email,
        password=password,
        confirmed=True,
    )
    problems = validate_request(request)
    if problems:
        for problem in problems:
            print(f"- {problem}", file=sys.stderr)
        return 2

    try:
        return _create_admin(request)
    except BootstrapError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        # Deliberately do not include the password or connection string.
        print(f"Administrator bootstrap failed: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
