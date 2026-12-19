"""Development-only demo user seeder.

This script is **not** a production bootstrap mechanism. It refuses to run in
production, in staging, or under the test runner, and it requires an explicit
``--yes`` flag plus an operator-supplied password in ``SEED_DEV_PASSWORD``.

It never calls ``create_all``: the database must already be migrated with
Alembic. It never changes an existing account (including an existing admin) and
never prints a password or password hash.
"""

from __future__ import annotations

import argparse
import os
import sys

from app.utils.security import hash_password, validate_password_strength

PASSWORD_ENV = "SEED_DEV_PASSWORD"

# Identities are not secrets on their own; the password is supplied by the
# operator and is intentionally not stored in this file. Override any identity
# with the matching SEED_DEV_* environment variable.
_IDENTITIES = (
    {
        "role": "admin",
        "username_env": "SEED_DEV_ADMIN_USERNAME",
        "phone_env": "SEED_DEV_ADMIN_PHONE",
        "default_username": "dev_admin",
        "default_phone": "7654321098",
    },
    {
        "role": "field_member",
        "username_env": "SEED_DEV_FIELD_MEMBER_USERNAME",
        "phone_env": "SEED_DEV_FIELD_MEMBER_PHONE",
        "default_username": "dev_field_member",
        "default_phone": "8765432109",
    },
    {
        "role": "customer",
        "username_env": "SEED_DEV_CUSTOMER_USERNAME",
        "phone_env": "SEED_DEV_CUSTOMER_PHONE",
        "default_username": "dev_customer",
        "default_phone": "9876543210",
    },
)


def _identity(spec: dict) -> tuple[str | None, str | None]:
    username = (os.getenv(spec["username_env"]) or spec["default_username"]).strip()
    phone = (os.getenv(spec["phone_env"]) or spec["default_phone"]).strip()
    return (username or None, phone or None)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Seed development-only demo users. Never for production."
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Required acknowledgement that the development database will be written.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.yes:
        print("Refusing to seed users without --yes.", file=sys.stderr)
        return 2

    from app.config import ENVIRONMENT, IS_PRODUCTION, TESTING

    if IS_PRODUCTION or ENVIRONMENT != "development" or TESTING:
        print(
            "Refusing to seed demo users: this script is development-only and "
            "must never run in production, staging or the test runner.",
            file=sys.stderr,
        )
        return 2

    password = os.getenv(PASSWORD_ENV)
    if not password:
        print(
            f"{PASSWORD_ENV} is required. Set it to a strong, operator-chosen "
            "development password before running this script.",
            file=sys.stderr,
        )
        return 2
    strength = validate_password_strength(password)
    if strength:
        print(f"{PASSWORD_ENV} is too weak: {strength}", file=sys.stderr)
        return 2

    from sqlalchemy import func, inspect, or_

    from app.database import SessionLocal, engine
    from app.models.user import AccountStatus, AuthProvider, User, UserRole

    if not inspect(engine).has_table("users"):
        print(
            "The 'users' table does not exist. Run the Alembic migration chain "
            "first; this script never creates schema.",
            file=sys.stderr,
        )
        return 2

    db = SessionLocal()
    try:
        for spec in _IDENTITIES:
            username, phone = _identity(spec)
            filters = []
            if username:
                filters.append(func.lower(User.username) == username.lower())
            if phone:
                filters.append(User.phone_number == phone)
            existing = db.query(User).filter(or_(*filters)).first()
            if existing is not None:
                print(
                    f"[SKIP] {spec['role']}: an account already uses one of those "
                    "identities; it was not modified."
                )
                continue

            db.add(
                User(
                    username=username,
                    phone_number=phone,
                    password_hash=hash_password(password),
                    role=UserRole(spec["role"]),
                    is_verified=True,
                    phone_verified=True,
                    account_status=AccountStatus.active,
                    auth_provider=AuthProvider.phone_otp,
                )
            )
            print(
                f"[OK] {spec['role']} seeded "
                f"(username={username or '-'}, phone={phone or '-'})."
            )

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    print(
        "Development users are ready. Passwords were not printed. "
        "Use bootstrap_admin.py for a real administrator."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
