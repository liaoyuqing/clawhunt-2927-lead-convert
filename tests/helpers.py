"""Shared fixtures and builders for the conversion tests."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import Company, Contact, Interaction, Lead
from app.services.dedup import normalize_text

DEFAULT_PERMISSIONS = ("crm.company.write", "crm.opportunity.write")

COMPANY_NAME = "星澜智造科技有限公司"
COMPANY_USCC = "91310115MA1K3XYZ12"
CONTACT_NAME = "陈以宁"
CONTACT_MOBILE = "13800000001"
CONTACT_EMAIL = "chen.yining@example-fictional.test"


def auth_headers(
    *,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    permissions: tuple[str, ...] | list[str] = DEFAULT_PERMISSIONS,
) -> dict[str, str]:
    return {
        "X-User-Id": str(user_id),
        "X-Org-Id": str(org_id),
        "X-Permissions": ",".join(permissions),
    }


def seed_lead(
    session: Session,
    *,
    org_id: uuid.UUID,
    owner_user_id: uuid.UUID | None,
    status: str = "qualified",
    company_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    follow_up_due_at: datetime | None = None,
    site_id: uuid.UUID | None = None,
) -> Lead:
    lead = Lead(
        org_id=org_id,
        site_id=site_id,
        name="林知远",
        mobile="13700000002",
        email="lin.zhiyuan@example-fictional.test",
        title="招商负责人",
        source="campaign",
        status=status,
        owner_user_id=owner_user_id,
        company_id=company_id,
        contact_id=contact_id,
        follow_up_due_at=follow_up_due_at
        or datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc),
        created_by=owner_user_id,
    )
    session.add(lead)
    session.commit()
    return lead


def seed_company(
    session: Session,
    *,
    org_id: uuid.UUID,
    name: str = COMPANY_NAME,
    uscc: str | None = COMPANY_USCC,
    lifecycle_status: str = "prospect",
) -> Company:
    company = Company(
        org_id=org_id,
        name=name,
        name_normalized=normalize_text(name),
        uscc=uscc,
        industry_code="I65",
        lifecycle_status=lifecycle_status,
    )
    session.add(company)
    session.commit()
    return company


def seed_contact(
    session: Session,
    *,
    org_id: uuid.UUID,
    company_id: uuid.UUID | None,
    name: str = CONTACT_NAME,
    mobile: str | None = CONTACT_MOBILE,
    email: str | None = CONTACT_EMAIL,
) -> Contact:
    contact = Contact(
        org_id=org_id,
        company_id=company_id,
        name=name,
        name_normalized=normalize_text(name),
        mobile=mobile,
        email=email,
        title="行政经理",
    )
    session.add(contact)
    session.commit()
    return contact


def seed_interaction(
    session: Session, *, org_id: uuid.UUID, lead_id: uuid.UUID, subject: str = "首次到访"
) -> Interaction:
    interaction = Interaction(
        org_id=org_id,
        lead_id=lead_id,
        channel="visit",
        subject=subject,
        occurred_at=datetime(2026, 12, 1, 10, 30, tzinfo=timezone.utc),
    )
    session.add(interaction)
    session.commit()
    return interaction


def new_company_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": COMPANY_NAME,
        "uscc": COMPANY_USCC,
        "industry_code": "I65",
    }
    payload.update(overrides)
    return payload


def new_contact_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": CONTACT_NAME,
        "mobile": CONTACT_MOBILE,
        "email": CONTACT_EMAIL,
        "title": "行政经理",
    }
    payload.update(overrides)
    return payload


def opportunity_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": "2027 年度会员空间入驻",
        "expected_first_year_amount_fen": 128000000,
        "membership_tier": "premium",
        "space_requirement": "独立办公区 360 平方米，含 20 个工位",
        "expected_close_date": "2027-03-31",
    }
    payload.update(overrides)
    return payload


def convert_payload(
    *,
    company: dict[str, object] | None = None,
    contact: dict[str, object] | None = None,
    opportunity: dict[str, object] | None = None,
    ignore_duplicates: bool = False,
) -> dict[str, object]:
    return {
        "company": company if company is not None else new_company_payload(),
        "contact": contact if contact is not None else new_contact_payload(),
        "opportunity": opportunity if opportunity is not None else opportunity_payload(),
        "ignore_duplicates": ignore_duplicates,
    }
