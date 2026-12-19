"""Immutable subscription-plan version history.

A version row is never updated. It stores the complete, server-authoritative
plan configuration at the moment a plan was published (or first purchased), so
a subscription can always be traced back to the exact terms it was sold under.
"""

from sqlalchemy import Column, ForeignKey, Integer, JSON, String, TIMESTAMP, Text, UniqueConstraint
from sqlalchemy.sql import func

from app.database import Base


class SubscriptionPlanVersion(Base):
    __tablename__ = "subscription_plan_versions"

    id = Column(Integer, primary_key=True, index=True)
    plan_id = Column(
        Integer,
        ForeignKey("subscription_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number = Column(Integer, nullable=False)

    #: Complete immutable snapshot of the plan, its benefits and its service
    #: entitlements. JSON keeps the history forward-compatible.
    snapshot = Column(JSON, nullable=False, default=dict)
    change_summary = Column(Text, nullable=True)

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("plan_id", "version_number", name="uq_plan_version_number"),
    )
