from sqlalchemy import Column, DateTime, Integer, String
from sqlalchemy.orm import relationship

from backend.app.db.database import Base


class Organization(Base):
    __tablename__ = "organizations"

    id = Column(Integer, primary_key=True, index=True)

    name = Column(String, nullable=False)

    slug = Column(String, unique=True, nullable=False)

    plan = Column(
        String,
        nullable=False,
        default="free"
    )

    trial_started_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

    trial_ends_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

    users = relationship(
        "User",
        back_populates="organization"
    )

    contacts = relationship(
        "Contact",
        back_populates="organization"
    )

    leads = relationship(
        "Lead",
        back_populates="organization"
    )

    companies = relationship(
        "Company",
        back_populates="organization"
    )

    pipelines = relationship(
        "Pipeline",
        back_populates="organization",
        cascade="all, delete-orphan",
    )
    deals = relationship(
    "Deal",
    back_populates="organization",
    )

    agents = relationship(
        "Agent",
        back_populates="organization",
    )

    agent_calls = relationship(
        "AgentCall",
        back_populates="organization",
    )

    tasks = relationship(
      "Task",
      back_populates="organization",
    )

    subscriptions = relationship(
      "Subscription",
      back_populates="organization",
      cascade="all, delete-orphan",
    )