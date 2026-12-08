"""SQLAlchemy models for the CRM core objects touched by lead conversion.

Every business table carries the platform-wide envelope: id (UUID), org_id,
site_id, created_at, created_by, updated_at, deleted_at (soft delete).
Money is stored as integer fen (expected_first_year_amount_fen).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base shared by the application and Alembic autogenerate."""


class EnvelopeMixin:
    """Common columns required on every business table."""

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


LEAD_STATUSES = ("new", "contacted", "qualified", "converted", "disqualified")
LIFECYCLE_STATUSES = ("prospect", "active", "signing", "churned")
OPPORTUNITY_STAGES = ("discovery", "solution", "proposal", "negotiation", "won", "lost")


class Company(EnvelopeMixin, Base):
    """A member enterprise."""

    __tablename__ = "crm_company"
    __table_args__ = (
        CheckConstraint(
            "lifecycle_status IN ('prospect', 'active', 'signing', 'churned')",
            name="ck_crm_company_lifecycle_status",
        ),
        Index("ix_crm_company_org_uscc", "org_id", "uscc"),
        Index("ix_crm_company_org_name_norm", "org_id", "name_normalized"),
    )

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # Lower-cased, punctuation-stripped name used by the duplicate checker.
    name_normalized: Mapped[str] = mapped_column(String(200), nullable=False)
    uscc: Mapped[str | None] = mapped_column(String(18), nullable=True)
    industry_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    lifecycle_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="prospect", server_default="prospect"
    )


class Contact(EnvelopeMixin, Base):
    """A person at a member enterprise."""

    __tablename__ = "crm_contact"
    __table_args__ = (
        Index("ix_crm_contact_org_mobile", "org_id", "mobile"),
        Index("ix_crm_contact_org_email", "org_id", "email"),
        Index("ix_crm_contact_company", "company_id"),
    )

    company_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("crm_company.id", ondelete="RESTRICT"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    name_normalized: Mapped[str] = mapped_column(String(120), nullable=False)
    mobile: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)


class Opportunity(EnvelopeMixin, Base):
    """A member-space leasing/investment opportunity."""

    __tablename__ = "crm_opportunity"
    __table_args__ = (
        CheckConstraint(
            "stage IN ('discovery', 'solution', 'proposal', 'negotiation', 'won', 'lost')",
            name="ck_crm_opportunity_stage",
        ),
        Index("ix_crm_opportunity_lead", "lead_id"),
        Index("ix_crm_opportunity_company", "company_id"),
        CheckConstraint(
            "expected_first_year_amount_fen >= 0",
            name="ck_crm_opportunity_amount_non_negative",
        ),
    )

    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("crm_lead.id", ondelete="SET NULL"), nullable=True
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("crm_company.id", ondelete="RESTRICT"), nullable=False
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("crm_contact.id", ondelete="SET NULL"), nullable=True
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    stage: Mapped[str] = mapped_column(
        String(24), nullable=False, default="discovery", server_default="discovery"
    )
    expected_first_year_amount_fen: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    membership_tier: Mapped[str | None] = mapped_column(String(32), nullable=True)
    space_requirement: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_close_date: Mapped[date | None] = mapped_column(Date, nullable=True)


class Lead(EnvelopeMixin, Base):
    """An inbound lead that can be converted into company + contact + opportunity."""

    __tablename__ = "crm_lead"
    __table_args__ = (
        CheckConstraint(
            "status IN ('new', 'contacted', 'qualified', 'converted', 'disqualified')",
            name="ck_crm_lead_status",
        ),
        Index("ix_crm_lead_org_status", "org_id", "status"),
        Index("ix_crm_lead_owner", "owner_user_id"),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    mobile: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="new", server_default="new"
    )
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("crm_company.id", ondelete="SET NULL"), nullable=True
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("crm_contact.id", ondelete="SET NULL"), nullable=True
    )
    converted_opportunity_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "crm_opportunity.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_crm_lead_converted_opportunity",
        ),
        nullable=True,
    )
    follow_up_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Interaction(EnvelopeMixin, Base):
    """A recorded touch point, optionally attached to an opportunity."""

    __tablename__ = "crm_interaction"
    __table_args__ = (
        Index("ix_crm_interaction_lead", "lead_id"),
        Index("ix_crm_interaction_opportunity", "opportunity_id"),
    )

    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("crm_lead.id", ondelete="CASCADE"), nullable=True
    )
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("crm_company.id", ondelete="SET NULL"), nullable=True
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("crm_contact.id", ondelete="SET NULL"), nullable=True
    )
    opportunity_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("crm_opportunity.id", ondelete="SET NULL"), nullable=True
    )
    channel: Mapped[str | None] = mapped_column(String(32), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(200), nullable=True)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ChangeLog(EnvelopeMixin, Base):
    """Append-only change history written through record_change()."""

    __tablename__ = "crm_change_log"
    __table_args__ = (Index("ix_crm_change_log_entity", "entity_type", "entity_id"),)

    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    changes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
