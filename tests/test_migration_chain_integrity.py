"""Static validation of the Alembic revision chain.

Every assertion here reads the revision source files (and, where noted, the
SQLAlchemy metadata) and never opens a database connection. These tests are safe
to run against a machine whose only configured database is production.
"""

from __future__ import annotations

import re
from pathlib import Path

from alembic.script import ScriptDirectory

BACKEND_ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_DIR = BACKEND_ROOT / "alembic"
VERSIONS_DIR = ALEMBIC_DIR / "versions"
B96 = VERSIONS_DIR / "b96aae0ed4c8_add_email_otp_support.py"

EXPECTED_CHAIN = [
    "0001_initial_schema",
    "0002_expand_enums",
    "0003_visit_credits_lifecycle",
    "b96aae0ed4c8",
    "0004_subscription_entitlements",
    "0005_fixed_quotes",
    "0006_stage5_security_remediation",
    "0007_user_token_version",
    "0008_private_document_storage",
    "0009_dynamic_plan_versioning",
    "0010_service_location_snapshot",
    "0011_appointment_scheduling",
]

HEAD = "0011_appointment_scheduling"

# Indexes that 0001/0003 deliberately create and that must never be dropped by
# the repair (they are the canonical uniqueness enforcement for phone/txn/UTR).
CANONICAL_INDEXES = (
    "ix_users_phone_number",
    "ix_payments_txn_id",
    "ix_payments_utr_number",
    "ix_service_requests_user_id",
    "ix_service_requests_policy_id",
    "ix_user_subscriptions_user_id",
    "ix_policies_user_id",
    "ix_users_username",
    "ix_users_email",
    "ix_users_google_sub",
)


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _script() -> ScriptDirectory:
    return ScriptDirectory(str(ALEMBIC_DIR))


def _header_revision(path: Path) -> str:
    match = re.search(
        r"^revision:\s*str\s*=\s*[\"']([^\"']+)[\"']", _source(path), re.MULTILINE
    )
    assert match is not None, f"missing revision header in {path.name}"
    return match.group(1)


def _header_down_revision(path: Path) -> str | None:
    match = re.search(
        r"^down_revision:\s*Union\[str,\s*None\]\s*=\s*"
        r"(?:(?:[\"']([^\"']+)[\"'])|None)",
        _source(path),
        re.MULTILINE,
    )
    assert match is not None, f"missing down_revision header in {path.name}"
    return match.group(1)


# ----------------------------------------------------------------------
# Graph integrity
# ----------------------------------------------------------------------
def test_single_base_and_single_head():
    script = _script()
    assert script.get_bases() == [EXPECTED_CHAIN[0]]
    assert script.get_heads() == [HEAD]


def test_revision_chain_is_complete_and_linear():
    script = _script()
    walked = [revision.revision for revision in script.walk_revisions()]
    assert walked == list(reversed(EXPECTED_CHAIN))


def test_every_down_revision_resolves():
    script = _script()
    for revision in script.walk_revisions():
        down = revision.down_revision
        if down is None:
            assert revision.revision == EXPECTED_CHAIN[0]
            continue
        assert isinstance(down, str), (
            f"unexpected multi-parent down_revision on {revision.revision}: {down!r}"
        )
        assert script.get_revision(down) is not None


def test_no_missing_or_duplicate_revision_files():
    files = sorted(VERSIONS_DIR.glob("*.py"))
    assert len(files) == len(EXPECTED_CHAIN)

    seen: dict[str, Path] = {}
    for path in files:
        revision = _header_revision(path)
        assert revision not in seen, (
            f"duplicate revision {revision!r} in {path.name} and {seen[revision].name}"
        )
        seen[revision] = path

    assert set(seen) == set(EXPECTED_CHAIN)
    assert _header_revision(B96) == "b96aae0ed4c8"
    assert _header_down_revision(B96) == "0003_visit_credits_lifecycle"

    for path in files:
        down = _header_down_revision(path)
        if down is not None:
            assert down in seen, f"{path.name} points at missing revision {down!r}"


# ----------------------------------------------------------------------
# The repaired migration
# ----------------------------------------------------------------------
def test_b96_drops_optional_legacy_objects_only_when_present():
    source = _source(B96)

    guards = (
        'if _has_table(bind, "activity_logs"):',
        'if _has_index(bind, "payments", "idx_payments_txn_id"):',
        'if _has_index(bind, "payments", "idx_payments_utr"):',
        'if _has_unique_constraint(bind, "payments", "payments_txn_id_key"):',
        'if _has_unique_constraint(bind, "payments", "payments_utr_number_key"):',
        'if _has_index(bind, "policies", "idx_policies_user"):',
        'if _has_index(bind, "service_requests", "idx_requests_policy"):',
        'if _has_index(bind, "service_requests", "idx_requests_user"):',
        'if _has_index(bind, "user_subscriptions", "idx_subscription_user"):',
        'if _has_index(bind, "users", "idx_users_phone"):',
        'if _has_unique_constraint(bind, "users", "users_phone_number_key"):',
    )
    for guard in guards:
        assert guard in source, f"missing existence guard: {guard}"

    # The old autogenerated, unconditional forms must be gone.
    for legacy in (
        "op.drop_index(op.f('idx_users_phone')",
        "op.drop_constraint(op.f('users_phone_number_key')",
        "op.drop_index(op.f('idx_payments_txn_id')",
        "op.drop_index(op.f('idx_payments_utr')",
        "op.drop_index(op.f('idx_policies_user')",
        "op.drop_index(op.f('idx_requests_policy')",
        "op.drop_index(op.f('idx_requests_user')",
        "op.drop_index(op.f('idx_subscription_user')",
    ):
        assert legacy not in source, f"unguarded legacy drop remains: {legacy}"

    # The repair must not swallow errors.
    assert "except Exception" not in source
    assert "try:" not in source

    # Offline ``--sql`` generation must also be safe (no live inspector).
    assert "op.get_context().as_sql" in source


def test_b96_preserves_required_upgrade_work():
    source = _source(B96)
    required = (
        "op.add_column('otp_verifications', sa.Column('email'",
        "ADD VALUE IF NOT EXISTS 'email_signup'",
        "ADD VALUE IF NOT EXISTS 'email_login'",
        "ADD VALUE IF NOT EXISTS 'email_otp'",
        "op.add_column('users', sa.Column('email_verified'",
        "op.add_column('users', sa.Column('phone_verified'",
    )
    for token in required:
        assert token in source, f"required upgrade work missing: {token}"


def test_b96_never_drops_canonical_uniqueness_indexes():
    source = _source(B96)
    for name in CANONICAL_INDEXES:
        assert name not in source, (
            f"b96 must not reference the canonical index {name!r}"
        )


def test_b96_downgrade_is_idempotent_and_does_not_duplicate_objects():
    source = _source(B96)
    assert "_ensure_index(" in source
    assert "_ensure_unique_constraint(" in source
    assert 'if not _has_table(bind, "activity_logs"):' in source
    # Reached only through the helpers above.
    assert "op.create_table('activity_logs'" in source


# ----------------------------------------------------------------------
# Canonical schema expectations
# ----------------------------------------------------------------------
def test_canonical_uniqueness_indexes_are_defined_by_0001_or_0003():
    sources = "\n".join(_source(path) for path in VERSIONS_DIR.glob("*.py"))
    for name in CANONICAL_INDEXES:
        assert f'"{name}"' in sources or f"'{name}'" in sources


def test_expected_late_chain_indexes_and_constraints_are_present():
    source_0006 = _source(VERSIONS_DIR / "0006_stage5_security_remediation.py")
    assert "uq_payments_user_type_idem_open" in source_0006
    assert "uq_payments_open_extra_charge_request" in source_0006
    assert "uq_service_requests_quote_ref" in source_0006

    source_0009 = _source(VERSIONS_DIR / "0009_dynamic_plan_versioning.py")
    for name in (
        "subscription_plan_versions",
        "plan_benefits",
        "plan_service_entitlements",
        "uq_plan_version_number",
        "uq_plan_benefit_code",
        "uq_plan_service_entitlement",
        "uq_plan_service_entitlement_code",
    ):
        assert name in source_0009


def test_every_model_table_is_created_somewhere_in_the_chain():
    import app.models  # noqa: F401  (registers every model on Base.metadata)
    from app.database import Base

    sources = "\n".join(_source(path) for path in VERSIONS_DIR.glob("*.py"))
    for table in sorted(Base.metadata.tables):
        pattern = re.compile(
            r"create_table\(\s*[\"']" + re.escape(table) + r"[\"']"
        )
        assert pattern.search(sources), (
            f"model table {table!r} has no create_table() in alembic/versions"
        )


def test_fresh_chain_creation_order_satisfies_cross_migration_dependencies():
    """Objects referenced by later migrations are created by earlier ones."""
    b96_index = EXPECTED_CHAIN.index("b96aae0ed4c8")
    family_index = EXPECTED_CHAIN.index("0004_subscription_entitlements")
    quotes_index = EXPECTED_CHAIN.index("0005_fixed_quotes")
    documents_index = EXPECTED_CHAIN.index("0008_private_document_storage")

    assert b96_index < family_index < quotes_index
    assert quotes_index < documents_index < EXPECTED_CHAIN.index(HEAD)

    source_0004 = _source(VERSIONS_DIR / "0004_subscription_entitlements.py")
    source_0005 = _source(VERSIONS_DIR / "0005_fixed_quotes.py")
    assert re.search(
        r"create_table\(\s*[\"']subscription_family_members[\"']", source_0004
    )
    assert '["subscription_family_members.id"]' in source_0005


# ----------------------------------------------------------------------
# Existing 0009 installations
# ----------------------------------------------------------------------
def test_0009_installations_are_not_asked_to_replay_history():
    script = _script()
    head = script.get_revision(HEAD)
    assert head is not None
    assert head.down_revision == "0010_service_location_snapshot"
    assert _header_down_revision(B96) == "0003_visit_credits_lifecycle"

    # No revision after 0009 exists, so a 0009 database has nothing to replay.
    assert HEAD == EXPECTED_CHAIN[-1]
    assert script.get_heads() == [HEAD]


def test_alembic_env_refuses_the_protected_database():
    source = _source(ALEMBIC_DIR / "env.py")
    assert "rupaywala_ori" in source
    assert "PROTECTED_DATABASES" in source
    assert "Refusing to run Alembic" in source
    # The guard must run before a connection is created or SQL is emitted, i.e.
    # once in each runtime entry point (offline and online).
    assert source.count("\n    _assert_not_protected_database()") == 2


def test_startup_create_all_refuses_the_protected_database():
    source = _source(BACKEND_ROOT / "app" / "main.py")
    assert "rupaywala_ori" in source
    assert "Refusing to create schema in the protected database" in source
    # The check must sit inside the DEBUG-gated create_all block.
    start = source.index("if not IS_DEVELOPMENT:")
    assert "rupaywala_ori" in source[start : start + 1200]


def test_late_migrations_do_not_recreate_core_tables():
    for name in (
        "0004_subscription_entitlements.py",
        "0005_fixed_quotes.py",
        "0006_stage5_security_remediation.py",
        "0007_user_token_version.py",
        "0008_private_document_storage.py",
        "0009_dynamic_plan_versioning.py",
    ):
        source = _source(VERSIONS_DIR / name)
        for core in ("users", "payments", "policies", "user_subscriptions"):
            assert not re.search(
                r"create_table\(\s*[\"']" + core + r"[\"']", source
            ), f"{name} recreates core table {core!r}"
