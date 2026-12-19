"""Dynamic plans, immutable versions, benefits and service entitlements.

Revision ID: 0009_dynamic_plan_versioning
Revises: 0008_private_document_storage

Safety
------
This migration is additive for plan, subscription, payment and visit history.
It never deletes rows and never rewrites an existing plan price, description,
feature list, validity, subscription name/price snapshot or visit balance and
ledger history.

Backfills are deliberately conservative:

* Existing active plans are published so they stay browseable/purchasable.
* Plans whose code is ``family``/``premium_family`` or whose
  ``max_family_members > 1`` are classified as family plans.
* A family plan with ``max_family_members IS NULL`` is *unconfigured*, not
  unlimited. It is left unpublished so it cannot be sold until an administrator
  sets a member limit. No limit is invented.
* Existing subscriptions keep their name/price snapshots, visit counters and
  ledger history. A missing ``entitlements_snapshot`` is reconstructed from the
  plan row that exists at migration time - the same fallback the runtime already
  uses. A non-empty snapshot is never overwritten. A ``plan_version_id`` is only
  attached when a linked payment proves it. No version row is fabricated.
* Existing pending subscription payments with no ``plan_version_id`` are left
  untouched and pending. The application refuses to verify them silently; the
  original terms must be re-quoted or the intent expired. Successful payments
  and extra-charge payments are not modified.

Reconstruction limits
---------------------
Legacy subscriptions and payments were created before immutable versions
existed, so the database cannot prove the exact terms quoted at that time. The
migration preserves the historical name/price snapshots and counters and marks
only what the stored evidence proves; it does not invent a version history.
Snapshots that the migration reconstructs carry a reserved
``snapshot_provenance`` value of ``migration_0009_reconstructed`` so operators
can tell them apart from historically captured snapshots. That key is inert
metadata: the entitlement engine resolves access only from the explicit
``service_entitlements``/``operational_benefits`` data and never grants a
capability because of it.

Downgrade
---------
Downgrade is DESTRUCTIVE. It drops the new version/benefit/entitlement tables
and the new columns, permanently losing:

* every row in ``subscription_plan_versions`` (including change summaries);
* every row in ``plan_benefits`` and ``plan_service_entitlements``;
* plan ``currency``/``plan_type``/family modes/validity/visibility flags;
* subscription ``plan_version_id``/``unlimited_visits``;
* payment ``plan_version_id``;
* family ``is_active``/``removed_at``.

Before any downgrade you MUST take a logical backup (``pg_dump``) and export the
affected tables as JSON/CSV, verify the backup restores, and stop writers. Do not
downgrade in production without that backup and an explicit change approval.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009_dynamic_plan_versioning"
down_revision: Union[str, None] = "0008_private_document_storage"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Immutable plan version history
    # ------------------------------------------------------------------
    op.create_table(
        "subscription_plan_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "plan_id",
            sa.Integer(),
            sa.ForeignKey("subscription_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column(
            "snapshot",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
        sa.Column("change_summary", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "plan_id", "version_number", name="uq_plan_version_number"
        ),
    )
    op.create_index(
        "ix_subscription_plan_versions_id",
        "subscription_plan_versions",
        ["id"],
    )
    op.create_index(
        "ix_subscription_plan_versions_plan_id",
        "subscription_plan_versions",
        ["plan_id"],
    )

    # ------------------------------------------------------------------
    # 2. Structured benefits
    # ------------------------------------------------------------------
    op.create_table(
        "plan_benefits",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "plan_id",
            sa.Integer(),
            sa.ForeignKey("subscription_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("label", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "benefit_type",
            sa.String(length=20),
            nullable=False,
            server_default="display",
        ),
        sa.Column("value", sa.JSON(), nullable=True),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "sort_order", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "code", name="uq_plan_benefit_code"),
    )
    op.create_index("ix_plan_benefits_id", "plan_benefits", ["id"])
    op.create_index("ix_plan_benefits_plan_id", "plan_benefits", ["plan_id"])

    # ------------------------------------------------------------------
    # 3. Per-plan service entitlements
    # ------------------------------------------------------------------
    op.create_table(
        "plan_service_entitlements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "plan_id",
            sa.Integer(),
            sa.ForeignKey("subscription_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "service_type_id",
            sa.Integer(),
            sa.ForeignKey("service_types.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("service_code", sa.String(length=50), nullable=False),
        sa.Column(
            "included", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "consumes_visit",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column("usage_limit", sa.Integer(), nullable=True),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "plan_id", "service_type_id", name="uq_plan_service_entitlement"
        ),
        sa.UniqueConstraint(
            "plan_id", "service_code", name="uq_plan_service_entitlement_code"
        ),
    )
    op.create_index(
        "ix_plan_service_entitlements_id", "plan_service_entitlements", ["id"]
    )
    op.create_index(
        "ix_plan_service_entitlements_plan_id",
        "plan_service_entitlements",
        ["plan_id"],
    )
    op.create_index(
        "ix_plan_service_entitlements_service_type_id",
        "plan_service_entitlements",
        ["service_type_id"],
    )
    op.create_index(
        "ix_plan_service_entitlements_service_code",
        "plan_service_entitlements",
        ["service_code"],
    )

    # ------------------------------------------------------------------
    # 4. New plan columns
    # ------------------------------------------------------------------
    plan_columns = (
        sa.Column(
            "currency",
            sa.String(length=3),
            nullable=False,
            server_default="INR",
        ),
        sa.Column(
            "plan_type",
            sa.String(length=20),
            nullable=False,
            server_default="individual",
        ),
        sa.Column(
            "family_visit_mode",
            sa.String(length=20),
            nullable=False,
            server_default="shared",
        ),
        sa.Column(
            "family_benefit_mode",
            sa.String(length=20),
            nullable=False,
            server_default="shared",
        ),
        sa.Column(
            "validity_value",
            sa.Integer(),
            nullable=False,
            server_default="365",
        ),
        sa.Column(
            "validity_unit",
            sa.String(length=10),
            nullable=False,
            server_default="days",
        ),
        sa.Column(
            "unlimited_visits",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_published",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_archived",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_seeded",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "recommended",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("current_version_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    for column in plan_columns:
        op.add_column("subscription_plans", column)

    op.create_foreign_key(
        "fk_subscription_plans_current_version_id",
        "subscription_plans",
        "subscription_plan_versions",
        ["current_version_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # ------------------------------------------------------------------
    # 5. Subscription, payment and family member columns
    # ------------------------------------------------------------------
    op.add_column(
        "user_subscriptions",
        sa.Column("plan_version_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_user_subscriptions_plan_version_id",
        "user_subscriptions",
        "subscription_plan_versions",
        ["plan_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_user_subscriptions_plan_version_id",
        "user_subscriptions",
        ["plan_version_id"],
    )
    op.add_column(
        "user_subscriptions",
        sa.Column(
            "unlimited_visits",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )

    op.add_column(
        "payments",
        sa.Column("plan_version_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_payments_plan_version_id",
        "payments",
        "subscription_plan_versions",
        ["plan_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_payments_plan_version_id", "payments", ["plan_version_id"]
    )

    op.add_column(
        "subscription_family_members",
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    op.add_column(
        "subscription_family_members",
        sa.Column("removed_at", sa.DateTime(), nullable=True),
    )

    # ------------------------------------------------------------------
    # 6. Safe backfill (data preserving)
    # ------------------------------------------------------------------
    # Existing plans keep their price/features. Active plans stay visible.
    op.execute(
        sa.text(
            """
            UPDATE subscription_plans
            SET validity_value = COALESCE(validity_days, 365),
                validity_unit = 'days',
                currency = COALESCE(currency, 'INR'),
                is_published = COALESCE(is_active, false),
                is_archived = false
            """
        )
    )
    # A plan is a family plan when its known code says so or when it already
    # allows more than the primary holder. ``premium_family`` may have a NULL
    # limit, so the code is the only reliable classification signal for it.
    op.execute(
        sa.text(
            """
            UPDATE subscription_plans
            SET plan_type = 'family'
            WHERE code IN ('family', 'premium_family')
               OR (max_family_members IS NOT NULL AND max_family_members > 1)
            """
        )
    )
    # A family plan with no configured member limit cannot be sold. NULL means
    # "unconfigured", not "unlimited"; hide it until an admin sets the limit.
    op.execute(
        sa.text(
            """
            UPDATE subscription_plans
            SET is_published = false
            WHERE plan_type = 'family' AND max_family_members IS NULL
            """
        )
    )
    # The ``is_active IS NULL`` backfill that used to live here was ineffective:
    # the column is added NOT NULL DEFAULT true, so no row can ever be NULL.

    # Attach a version reference only where a linked payment already proves the
    # exact immutable version sold. No version is invented for legacy rows.
    op.execute(
        sa.text(
            """
            UPDATE user_subscriptions AS s
            SET plan_version_id = p.plan_version_id
            FROM payments AS p
            WHERE s.payment_id = p.id
              AND s.plan_version_id IS NULL
              AND p.plan_version_id IS NOT NULL
            """
        )
    )
    # Reconstruct a missing entitlement snapshot from the plan row exactly as
    # the runtime fallback would. A non-empty snapshot is never touched, and the
    # subscription's name/price snapshots and visit counters are left alone.
    # Reconstructed rows carry an inert provenance marker so they are never
    # mistaken for historically captured terms. ``::text`` is used because the
    # ``json`` type has no equality operator.
    op.execute(
        sa.text(
            """
            UPDATE user_subscriptions AS s
            SET entitlements_snapshot = json_build_object(
                'visits_included', COALESCE(p.visits_included, 0),
                'additional_visits', p.additional_visits,
                'included_visit_distance_km', p.included_visit_distance_km,
                'max_family_members', p.max_family_members,
                'max_adult_members', p.max_adult_members,
                'max_child_members', p.max_child_members,
                'document_verification', COALESCE(p.document_verification, false),
                'online_submission', COALESCE(p.online_submission, false),
                'document_storage', COALESCE(p.document_storage, false),
                'storage_duration_days', p.storage_duration_days,
                'priority_support', COALESCE(p.priority_support, false),
                'addon_eligibility', COALESCE(p.addon_eligibility, '{}'::json),
                'currency', COALESCE(p.currency, 'INR'),
                'plan_type', COALESCE(p.plan_type, 'individual'),
                'family_visit_mode', COALESCE(p.family_visit_mode, 'shared'),
                'family_benefit_mode', COALESCE(p.family_benefit_mode, 'shared'),
                'validity_value', COALESCE(p.validity_value, p.validity_days, 365),
                'validity_unit', COALESCE(p.validity_unit, 'days'),
                'validity_days', COALESCE(p.validity_days, 365),
                'unlimited_visits', COALESCE(p.unlimited_visits, false),
                'max_policies', p.max_policies,
                'operational_benefits', '{}'::json,
                'display_benefits', '[]'::json,
                'service_entitlements', '{}'::json,
                'snapshot_provenance', 'migration_0009_reconstructed'
            )
            FROM subscription_plans AS p
            WHERE s.plan_id = p.id
              AND (
                  s.entitlements_snapshot IS NULL
                  OR s.entitlements_snapshot::text IN ('{}', 'null')
              )
            """
        )
    )


def downgrade() -> None:
    op.drop_column("subscription_family_members", "removed_at")
    op.drop_column("subscription_family_members", "is_active")

    op.drop_index("ix_payments_plan_version_id", table_name="payments")
    op.drop_constraint(
        "fk_payments_plan_version_id", "payments", type_="foreignkey"
    )
    op.drop_column("payments", "plan_version_id")

    op.drop_column("user_subscriptions", "unlimited_visits")
    op.drop_index(
        "ix_user_subscriptions_plan_version_id",
        table_name="user_subscriptions",
    )
    op.drop_constraint(
        "fk_user_subscriptions_plan_version_id",
        "user_subscriptions",
        type_="foreignkey",
    )
    op.drop_column("user_subscriptions", "plan_version_id")

    op.drop_constraint(
        "fk_subscription_plans_current_version_id",
        "subscription_plans",
        type_="foreignkey",
    )
    op.drop_column("subscription_plans", "current_version_id")

    for name in (
        "updated_at",
        "updated_by",
        "created_by",
        "recommended",
        "is_seeded",
        "is_archived",
        "is_published",
        "unlimited_visits",
        "validity_unit",
        "validity_value",
        "family_benefit_mode",
        "family_visit_mode",
        "plan_type",
        "currency",
    ):
        op.drop_column("subscription_plans", name)

    op.drop_index(
        "ix_plan_service_entitlements_service_code",
        table_name="plan_service_entitlements",
    )
    op.drop_index(
        "ix_plan_service_entitlements_service_type_id",
        table_name="plan_service_entitlements",
    )
    op.drop_index(
        "ix_plan_service_entitlements_plan_id",
        table_name="plan_service_entitlements",
    )
    op.drop_index(
        "ix_plan_service_entitlements_id",
        table_name="plan_service_entitlements",
    )
    op.drop_table("plan_service_entitlements")

    op.drop_index("ix_plan_benefits_plan_id", table_name="plan_benefits")
    op.drop_index("ix_plan_benefits_id", table_name="plan_benefits")
    op.drop_table("plan_benefits")

    op.drop_index(
        "ix_subscription_plan_versions_plan_id",
        table_name="subscription_plan_versions",
    )
    op.drop_index(
        "ix_subscription_plan_versions_id",
        table_name="subscription_plan_versions",
    )
    op.drop_table("subscription_plan_versions")
