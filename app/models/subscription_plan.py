from sqlalchemy import (
    Boolean,
    Column,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    TIMESTAMP,
    Text,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base


class SubscriptionPlan(Base):
    __tablename__ = "subscription_plans"

    id = Column(Integer, primary_key=True, index=True)

    code = Column(String(50), unique=True, nullable=True, index=True)
    plan_name = Column(String(100), nullable=False)
    plan_description = Column(Text)
    features = Column(JSON, nullable=True)  # list[str] display bullets only

    price = Column(Numeric(10, 2), nullable=False)
    currency = Column(String(3), nullable=False, default="INR", server_default="INR")

    # Entitlements are snapshotted onto each purchased subscription.
    visits_included = Column(Integer, nullable=False, default=0, server_default="0")
    additional_visits = Column(Integer, nullable=True)
    included_visit_distance_km = Column(Numeric(6, 2), nullable=True)
    document_verification = Column(Boolean, nullable=False, default=False, server_default="false")
    online_submission = Column(Boolean, nullable=False, default=False, server_default="false")
    document_storage = Column(Boolean, nullable=False, default=False, server_default="false")
    storage_duration_days = Column(Integer, nullable=True)
    priority_support = Column(Boolean, nullable=False, default=False, server_default="false")
    addon_eligibility = Column(JSON, nullable=False, default=dict, server_default="{}")

    max_policies = Column(Integer)
    max_family_members = Column(Integer)
    max_adult_members = Column(Integer, nullable=True)
    max_child_members = Column(Integer, nullable=True)

    #: ``individual`` or ``family``.
    plan_type = Column(String(20), nullable=False, default="individual", server_default="individual")
    #: Family visits are always shared by the current visit ledger. The value is
    #: kept explicit so an unsafe "individual" allocation can be rejected.
    family_visit_mode = Column(String(20), nullable=False, default="shared", server_default="shared")
    #: ``shared`` benefits are counted once per subscription; ``individual``
    #: usage limits are counted per family member.
    family_benefit_mode = Column(String(20), nullable=False, default="shared", server_default="shared")

    #: Validity is stored as a value + unit so month/year arithmetic is exact.
    #: ``validity_days`` remains for legacy compatibility and is kept in sync.
    validity_value = Column(Integer, nullable=False, default=365, server_default="365")
    validity_unit = Column(String(10), nullable=False, default="days", server_default="days")
    validity_days = Column(Integer, nullable=False, default=365, server_default="365")

    #: Explicit unlimited-visit plans never fall back to a sentinel number.
    unlimited_visits = Column(Boolean, nullable=False, default=False, server_default="false")

    #: Lifecycle. A plan is customer-visible only when active, published and not
    #: archived. Deactivation never invalidates existing subscriptions.
    is_active = Column(Boolean, default=True, nullable=False, server_default="true")
    is_published = Column(Boolean, nullable=False, default=False, server_default="false")
    is_archived = Column(Boolean, nullable=False, default=False, server_default="false")
    is_seeded = Column(Boolean, nullable=False, default=False, server_default="false")
    recommended = Column(Boolean, nullable=False, default=False, server_default="false")
    sort_order = Column(Integer, default=0, nullable=False, server_default="0")

    #: Points at the immutable version sold to new purchases. Legacy plans get
    #: version 1 lazily on first publish, edit or purchase.
    current_version_id = Column(
        Integer,
        ForeignKey(
            "subscription_plan_versions.id",
            use_alter=True,
            name="fk_subscription_plans_current_version_id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    current_version = relationship(
        "SubscriptionPlanVersion",
        foreign_keys=[current_version_id],
        lazy="selectin",
        post_update=True,
    )

    created_at = Column(TIMESTAMP, server_default=func.now())
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now())
