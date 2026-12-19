"""appointment scheduling

Revision ID: 0011_appointment_scheduling
Revises: 0010_service_location_snapshot

Additive only:
- adds appointment scheduling fields to service_requests
- creates service_appointment_history audit table

No existing rows are modified or deleted. Legacy requests remain valid with
NULL scheduling fields.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0011_appointment_scheduling"
down_revision: Union[str, None] = "0010_service_location_snapshot"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("service_requests", sa.Column("scheduling_status", sa.String(length=60), nullable=True))
    op.add_column("service_requests", sa.Column("preferred_slot_start", sa.DateTime(), nullable=True))
    op.add_column("service_requests", sa.Column("preferred_slot_end", sa.DateTime(), nullable=True))
    op.add_column("service_requests", sa.Column("alternate_slot_start", sa.DateTime(), nullable=True))
    op.add_column("service_requests", sa.Column("alternate_slot_end", sa.DateTime(), nullable=True))
    op.add_column("service_requests", sa.Column("proposed_slot_start", sa.DateTime(), nullable=True))
    op.add_column("service_requests", sa.Column("proposed_slot_end", sa.DateTime(), nullable=True))
    op.add_column("service_requests", sa.Column("confirmed_slot_start", sa.DateTime(), nullable=True))
    op.add_column("service_requests", sa.Column("confirmed_slot_end", sa.DateTime(), nullable=True))
    op.add_column("service_requests", sa.Column("scheduling_instructions", sa.Text(), nullable=True))
    op.add_column("service_requests", sa.Column("slot_rejection_reason", sa.Text(), nullable=True))
    op.add_column("service_requests", sa.Column("slot_reschedule_reason", sa.Text(), nullable=True))
    op.add_column("service_requests", sa.Column("slot_reviewed_by", sa.Integer(), nullable=True))
    op.add_column("service_requests", sa.Column("slot_reviewed_at", sa.DateTime(), nullable=True))
    op.add_column("service_requests", sa.Column("slot_confirmed_at", sa.DateTime(), nullable=True))
    op.create_index("ix_service_requests_scheduling_status", "service_requests", ["scheduling_status"], unique=False)
    op.create_foreign_key(
        "fk_service_requests_slot_reviewed_by_users",
        "service_requests",
        "users",
        ["slot_reviewed_by"],
        ["id"],
    )

    op.create_table(
        "service_appointment_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("service_request_id", sa.Integer(), sa.ForeignKey("service_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("action", sa.String(length=60), nullable=False),
        sa.Column("from_status", sa.String(length=60), nullable=True),
        sa.Column("to_status", sa.String(length=60), nullable=True),
        sa.Column("requested_slot_start", sa.DateTime(), nullable=True),
        sa.Column("requested_slot_end", sa.DateTime(), nullable=True),
        sa.Column("proposed_slot_start", sa.DateTime(), nullable=True),
        sa.Column("proposed_slot_end", sa.DateTime(), nullable=True),
        sa.Column("confirmed_slot_start", sa.DateTime(), nullable=True),
        sa.Column("confirmed_slot_end", sa.DateTime(), nullable=True),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("actor_role", sa.String(length=30), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_service_appointment_history_id", "service_appointment_history", ["id"], unique=False)
    op.create_index("ix_service_appointment_history_service_request_id", "service_appointment_history", ["service_request_id"], unique=False)
    op.create_index(
        "idx_appointment_history_request_created",
        "service_appointment_history",
        ["service_request_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_appointment_history_request_created", table_name="service_appointment_history")
    op.drop_index("ix_service_appointment_history_service_request_id", table_name="service_appointment_history")
    op.drop_index("ix_service_appointment_history_id", table_name="service_appointment_history")
    op.drop_table("service_appointment_history")

    op.drop_constraint("fk_service_requests_slot_reviewed_by_users", "service_requests", type_="foreignkey")
    op.drop_index("ix_service_requests_scheduling_status", table_name="service_requests")
    for col in (
        "slot_confirmed_at",
        "slot_reviewed_at",
        "slot_reviewed_by",
        "slot_reschedule_reason",
        "slot_rejection_reason",
        "scheduling_instructions",
        "confirmed_slot_end",
        "confirmed_slot_start",
        "proposed_slot_end",
        "proposed_slot_start",
        "alternate_slot_end",
        "alternate_slot_start",
        "preferred_slot_end",
        "preferred_slot_start",
        "scheduling_status",
    ):
        op.drop_column("service_requests", col)
