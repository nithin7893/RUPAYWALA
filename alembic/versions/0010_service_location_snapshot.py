"""Customer home address and service location snapshot.

Revision ID: 0010_service_location_snapshot
Revises: 0009_dynamic_plan_versioning

This migration is additive only:
- adds structured home-address fields to customer_profiles
- adds service-location snapshot fields to service_requests
- adds non-signed location metadata fields to service_quotes

No existing rows are modified or deleted. New columns are nullable so legacy
records remain valid.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0010_service_location_snapshot"
down_revision: Union[str, None] = "0009_dynamic_plan_versioning"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ---- customer_profiles: structured home address ----
    op.add_column("customer_profiles", sa.Column("house_number", sa.String(length=60), nullable=True))
    op.add_column("customer_profiles", sa.Column("street_name", sa.String(length=200), nullable=True))
    op.add_column("customer_profiles", sa.Column("area_locality", sa.String(length=200), nullable=True))
    op.add_column("customer_profiles", sa.Column("address_instructions", sa.Text(), nullable=True))
    op.add_column("customer_profiles", sa.Column("formatted_address", sa.Text(), nullable=True))
    op.add_column("customer_profiles", sa.Column("home_place_id", sa.String(length=200), nullable=True))
    op.add_column("customer_profiles", sa.Column("home_latitude", sa.String(length=20), nullable=True))
    op.add_column("customer_profiles", sa.Column("home_longitude", sa.String(length=20), nullable=True))

    # ---- service_requests: booking-time location snapshot ----
    op.add_column("service_requests", sa.Column("service_address_line", sa.String(length=255), nullable=True))
    op.add_column("service_requests", sa.Column("service_area", sa.String(length=200), nullable=True))
    op.add_column("service_requests", sa.Column("service_city", sa.String(length=100), nullable=True))
    op.add_column("service_requests", sa.Column("service_state", sa.String(length=100), nullable=True))
    op.add_column("service_requests", sa.Column("service_postal_code", sa.String(length=20), nullable=True))
    op.add_column("service_requests", sa.Column("service_formatted_address", sa.Text(), nullable=True))
    op.add_column("service_requests", sa.Column("service_latitude", sa.Numeric(10, 7), nullable=True))
    op.add_column("service_requests", sa.Column("service_longitude", sa.Numeric(10, 7), nullable=True))
    op.add_column("service_requests", sa.Column("service_place_id", sa.String(length=200), nullable=True))
    op.add_column("service_requests", sa.Column("service_location_type", sa.String(length=30), nullable=True))

    # ---- service_quotes: non-signed location metadata ----
    op.add_column("service_quotes", sa.Column("service_address_line", sa.String(length=255), nullable=True))
    op.add_column("service_quotes", sa.Column("service_area", sa.String(length=200), nullable=True))
    op.add_column("service_quotes", sa.Column("service_city", sa.String(length=100), nullable=True))
    op.add_column("service_quotes", sa.Column("service_state", sa.String(length=100), nullable=True))
    op.add_column("service_quotes", sa.Column("service_postal_code", sa.String(length=20), nullable=True))
    op.add_column("service_quotes", sa.Column("service_formatted_address", sa.Text(), nullable=True))
    op.add_column("service_quotes", sa.Column("service_location_type", sa.String(length=30), nullable=True))


def downgrade() -> None:
    for col in (
        "service_location_type", "service_formatted_address", "service_postal_code",
        "service_state", "service_city", "service_area", "service_address_line",
    ):
        op.drop_column("service_quotes", col)

    for col in (
        "service_location_type", "service_place_id", "service_longitude", "service_latitude",
        "service_formatted_address", "service_postal_code", "service_state", "service_city",
        "service_area", "service_address_line",
    ):
        op.drop_column("service_requests", col)

    for col in (
        "home_longitude", "home_latitude", "home_place_id", "formatted_address",
        "address_instructions", "area_locality", "street_name", "house_number",
    ):
        op.drop_column("customer_profiles", col)
