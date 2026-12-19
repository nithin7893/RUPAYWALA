"""Structured plan benefits.

``benefit_type`` is the security boundary:

* ``operational`` benefits must use a known identifier from the entitlement
  registry and may affect access, limits or presentation of live features.
* ``display`` benefits are descriptive only and can never grant service access.

No free-text feature bullet can ever be interpreted as an entitlement.
"""

from sqlalchemy import (
    Boolean,
    Column,
    ForeignKey,
    Integer,
    JSON,
    String,
    TIMESTAMP,
    Text,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from app.database import Base


class PlanBenefit(Base):
    __tablename__ = "plan_benefits"

    id = Column(Integer, primary_key=True, index=True)
    plan_id = Column(
        Integer,
        ForeignKey("subscription_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    code = Column(String(80), nullable=False)
    label = Column(String(160), nullable=False)
    description = Column(Text, nullable=True)

    #: ``operational`` or ``display``.
    benefit_type = Column(String(20), nullable=False, default="display", server_default="display")

    #: JSON scalar (boolean, integer or string) so the value keeps its type.
    value = Column(JSON, nullable=True)

    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    sort_order = Column(Integer, nullable=False, default=0, server_default="0")

    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("plan_id", "code", name="uq_plan_benefit_code"),
    )
