"""Per-plan service entitlement mapping.

The mapping is the sole authority for whether a plan includes a service and
whether using that service consumes a doorstep visit. Unmapped services are not
included for plans that define mappings; legacy plans without any mappings keep
the historical fallback until they are next published or purchased.
"""

from sqlalchemy import (
    Boolean,
    Column,
    ForeignKey,
    Integer,
    String,
    TIMESTAMP,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base


class PlanServiceEntitlement(Base):
    __tablename__ = "plan_service_entitlements"

    id = Column(Integer, primary_key=True, index=True)
    plan_id = Column(
        Integer,
        ForeignKey("subscription_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    service_type_id = Column(
        Integer,
        ForeignKey("service_types.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    #: Stable service code copied from the service catalogue. Kept on the row so
    #: historical snapshots stay readable even if the catalogue is edited.
    service_code = Column(String(50), nullable=False, index=True)

    included = Column(Boolean, nullable=False, default=True, server_default="true")
    consumes_visit = Column(Boolean, nullable=False, default=True, server_default="true")
    #: Maximum non-cancelled requests per subscription (or per family member
    #: when the plan uses individual benefit allocation). NULL means unlimited.
    usage_limit = Column(Integer, nullable=True)

    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    notes = Column(Text, nullable=True)

    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now(), nullable=False)

    service_type = relationship("ServiceType", lazy="selectin")

    __table_args__ = (
        UniqueConstraint(
            "plan_id", "service_type_id", name="uq_plan_service_entitlement"
        ),
        UniqueConstraint(
            "plan_id", "service_code", name="uq_plan_service_entitlement_code"
        ),
    )
