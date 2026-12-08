"""Initial CRM core-object schema for lead conversion.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)


def _envelope_columns() -> list[sa.Column]:
    return [
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("org_id", UUID, nullable=False),
        sa.Column("site_id", UUID, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("created_by", UUID, nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "crm_company",
        *_envelope_columns(),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("name_normalized", sa.String(length=200), nullable=False),
        sa.Column("uscc", sa.String(length=18), nullable=True),
        sa.Column("industry_code", sa.String(length=32), nullable=True),
        sa.Column(
            "lifecycle_status", sa.String(length=24), nullable=False, server_default="prospect"
        ),
    )
    op.create_index("ix_crm_company_org_id", "crm_company", ["org_id"])
    op.create_index("ix_crm_company_org_uscc", "crm_company", ["org_id", "uscc"])
    op.create_index("ix_crm_company_org_name_norm", "crm_company", ["org_id", "name_normalized"])

    op.create_table(
        "crm_contact",
        *_envelope_columns(),
        sa.Column("company_id", UUID, nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("name_normalized", sa.String(length=120), nullable=False),
        sa.Column("mobile", sa.String(length=32), nullable=True),
        sa.Column("email", sa.String(length=200), nullable=True),
        sa.Column("title", sa.String(length=120), nullable=True),
    )
    op.create_index("ix_crm_contact_org_id", "crm_contact", ["org_id"])
    op.create_index("ix_crm_contact_org_mobile", "crm_contact", ["org_id", "mobile"])
    op.create_index("ix_crm_contact_org_email", "crm_contact", ["org_id", "email"])
    op.create_index("ix_crm_contact_company", "crm_contact", ["company_id"])

    op.create_table(
        "crm_lead",
        *_envelope_columns(),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("mobile", sa.String(length=32), nullable=True),
        sa.Column("email", sa.String(length=200), nullable=True),
        sa.Column("title", sa.String(length=120), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="new"),
        sa.Column("owner_user_id", UUID, nullable=True),
        sa.Column("company_id", UUID, nullable=True),
        sa.Column("contact_id", UUID, nullable=True),
        sa.Column("converted_opportunity_id", UUID, nullable=True),
        sa.Column("follow_up_due_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_crm_lead_org_id", "crm_lead", ["org_id"])
    op.create_index("ix_crm_lead_org_status", "crm_lead", ["org_id", "status"])
    op.create_index("ix_crm_lead_owner", "crm_lead", ["owner_user_id"])

    op.create_table(
        "crm_opportunity",
        *_envelope_columns(),
        sa.Column("lead_id", UUID, nullable=True),
        sa.Column("company_id", UUID, nullable=False),
        sa.Column("contact_id", UUID, nullable=True),
        sa.Column("owner_user_id", UUID, nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("stage", sa.String(length=24), nullable=False, server_default="discovery"),
        sa.Column(
            "expected_first_year_amount_fen",
            sa.BigInteger(),
            nullable=False,
            server_default="0",
        ),
        sa.Column("membership_tier", sa.String(length=32), nullable=True),
        sa.Column("space_requirement", sa.Text(), nullable=True),
        sa.Column("expected_close_date", sa.Date(), nullable=True),
    )
    op.create_index("ix_crm_opportunity_org_id", "crm_opportunity", ["org_id"])
    op.create_index("ix_crm_opportunity_lead", "crm_opportunity", ["lead_id"])
    op.create_index("ix_crm_opportunity_company", "crm_opportunity", ["company_id"])

    op.create_table(
        "crm_interaction",
        *_envelope_columns(),
        sa.Column("lead_id", UUID, nullable=True),
        sa.Column("company_id", UUID, nullable=True),
        sa.Column("contact_id", UUID, nullable=True),
        sa.Column("opportunity_id", UUID, nullable=True),
        sa.Column("channel", sa.String(length=32), nullable=True),
        sa.Column("subject", sa.String(length=200), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_crm_interaction_org_id", "crm_interaction", ["org_id"])
    op.create_index("ix_crm_interaction_lead", "crm_interaction", ["lead_id"])
    op.create_index("ix_crm_interaction_opportunity", "crm_interaction", ["opportunity_id"])

    op.create_table(
        "crm_change_log",
        *_envelope_columns(),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", UUID, nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("actor_user_id", UUID, nullable=True),
        sa.Column("changes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    )
    op.create_index("ix_crm_change_log_org_id", "crm_change_log", ["org_id"])
    op.create_index(
        "ix_crm_change_log_entity", "crm_change_log", ["entity_type", "entity_id"]
    )

    # Foreign keys are added after every table exists to allow the
    # lead <-> opportunity cycle (opportunity.lead_id and
    # lead.converted_opportunity_id).
    op.create_foreign_key(
        "fk_crm_contact_company", "crm_contact", "crm_company", ["company_id"], ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_crm_lead_company", "crm_lead", "crm_company", ["company_id"], ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_crm_lead_contact", "crm_lead", "crm_contact", ["contact_id"], ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_crm_opportunity_lead", "crm_opportunity", "crm_lead", ["lead_id"], ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_crm_opportunity_company", "crm_opportunity", "crm_company", ["company_id"], ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_crm_opportunity_contact", "crm_opportunity", "crm_contact", ["contact_id"], ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_crm_interaction_lead", "crm_interaction", "crm_lead", ["lead_id"], ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_crm_interaction_company", "crm_interaction", "crm_company", ["company_id"], ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_crm_interaction_contact", "crm_interaction", "crm_contact", ["contact_id"], ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_crm_interaction_opportunity",
        "crm_interaction",
        "crm_opportunity",
        ["opportunity_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_crm_lead_converted_opportunity",
        "crm_lead",
        "crm_opportunity",
        ["converted_opportunity_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_check_constraint(
        "ck_crm_company_lifecycle_status",
        "crm_company",
        "lifecycle_status IN ('prospect', 'active', 'signing', 'churned')",
    )
    op.create_check_constraint(
        "ck_crm_lead_status",
        "crm_lead",
        "status IN ('new', 'contacted', 'qualified', 'converted', 'disqualified')",
    )
    op.create_check_constraint(
        "ck_crm_opportunity_stage",
        "crm_opportunity",
        "stage IN ('discovery', 'solution', 'proposal', 'negotiation', 'won', 'lost')",
    )
    op.create_check_constraint(
        "ck_crm_opportunity_amount_non_negative",
        "crm_opportunity",
        "expected_first_year_amount_fen >= 0",
    )


def downgrade() -> None:
    for table in (
        "crm_change_log",
        "crm_interaction",
        "crm_opportunity",
        "crm_lead",
        "crm_contact",
        "crm_company",
    ):
        op.drop_table(table)
