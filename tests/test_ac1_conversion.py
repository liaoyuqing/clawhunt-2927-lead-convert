"""AC1: a new company + new contact + new opportunity conversion persists all
three records and back-fills the lead."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ChangeLog, Company, Contact, Interaction, Lead, Opportunity
from tests.helpers import (
    COMPANY_NAME,
    COMPANY_USCC,
    CONTACT_EMAIL,
    CONTACT_MOBILE,
    CONTACT_NAME,
    auth_headers,
    convert_payload,
    seed_interaction,
    seed_lead,
    seed_company,
    seed_contact,
    new_contact_payload,
    new_company_payload,
    opportunity_payload,
)


def test_ac1_conversion_creates_three_records(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)
    interaction = seed_interaction(db_session, org_id=org_id, lead_id=lead.id)

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(),
        headers=auth_headers(user_id=owner_id, org_id=org_id),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == {"company": True, "contact": True}

    db_session.expire_all()
    company = db_session.get(Company, uuid.UUID(body["company_id"]))
    contact = db_session.get(Contact, uuid.UUID(body["contact_id"]))
    opportunity = db_session.get(Opportunity, uuid.UUID(body["opportunity_id"]))
    stored_lead = db_session.get(Lead, lead.id)
    stored_interaction = db_session.get(Interaction, interaction.id)

    assert company is not None
    assert (company.name, company.uscc) == (COMPANY_NAME, COMPANY_USCC)
    assert company.lifecycle_status == "prospect"
    assert company.org_id == org_id

    assert contact is not None
    assert contact.company_id == company.id
    assert (contact.name, contact.mobile, contact.email) == (
        CONTACT_NAME,
        CONTACT_MOBILE,
        CONTACT_EMAIL,
    )

    assert opportunity is not None
    assert opportunity.lead_id == lead.id
    assert opportunity.company_id == company.id
    assert opportunity.contact_id == contact.id
    assert opportunity.stage == "discovery"
    assert opportunity.expected_first_year_amount_fen == 128000000
    assert opportunity.owner_user_id == owner_id

    assert stored_lead is not None
    assert stored_lead.status == "converted"
    assert stored_lead.company_id == company.id
    assert stored_lead.contact_id == contact.id
    assert stored_lead.converted_opportunity_id == opportunity.id
    assert stored_lead.follow_up_due_at is None

    assert stored_interaction is not None
    assert stored_interaction.opportunity_id == opportunity.id

    assert db_session.scalar(select(func.count()).select_from(Company)) == 1
    assert db_session.scalar(select(func.count()).select_from(Contact)) == 1
    assert (
        db_session.scalar(
            select(func.count()).select_from(Opportunity).where(Opportunity.lead_id == lead.id)
        )
        == 1
    )
    # record_change is called for company, contact, opportunity and lead.
    assert db_session.scalar(select(func.count()).select_from(ChangeLog)) >= 4


def test_ac1_existing_company_and_contact_are_reused(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    company = seed_company(db_session, org_id=org_id, lifecycle_status="active")
    contact = seed_contact(db_session, org_id=org_id, company_id=company.id)
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(
            company={"existing_company_id": str(company.id)},
            contact={"existing_contact_id": str(contact.id)},
        ),
        headers=auth_headers(user_id=owner_id, org_id=org_id),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["company_id"] == str(company.id)
    assert body["contact_id"] == str(contact.id)
    assert body["created"] == {"company": False, "contact": False}

    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(Company)) == 1
    assert db_session.scalar(select(func.count()).select_from(Contact)) == 1
    assert db_session.get(Company, company.id).lifecycle_status == "active"
