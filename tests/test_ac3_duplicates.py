"""AC3: a company candidate scoring >= 95 blocks the conversion with 409 unless
ignore_duplicates is true."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import CRM_CONVERT_DUPLICATE_FOUND
from app.models import Company, Contact, Lead, Opportunity
from tests.helpers import (
    COMPANY_NAME,
    COMPANY_USCC,
    auth_headers,
    convert_payload,
    new_company_payload,
    seed_company,
    seed_lead,
)


def test_ac3_high_score_company_candidate_returns_409(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    existing = seed_company(db_session, org_id=org_id, name=COMPANY_NAME, uscc=COMPANY_USCC)
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(company=new_company_payload()),
        headers=auth_headers(user_id=owner_id, org_id=org_id),
    )
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == CRM_CONVERT_DUPLICATE_FOUND

    details = body["details"]
    assert details["entity"] == "company"
    candidates = details["candidates"]
    assert candidates, "the 409 body must include the blocking candidates"
    top = candidates[0]
    assert top["id"] == str(existing.id)
    assert top["score"] >= 95
    assert top["matched_on"] in {"uscc", "name", "name_fuzzy"}
    assert "ignore_duplicates" in details["hint"]

    # Nothing was created and the lead is untouched.
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(Company)) == 1
    assert db_session.scalar(select(func.count()).select_from(Contact)) == 0
    assert db_session.scalar(select(func.count()).select_from(Opportunity)) == 0
    stored_lead = db_session.get(Lead, lead.id)
    assert stored_lead.status == "qualified"
    assert stored_lead.converted_opportunity_id is None


def test_ac3_ignore_duplicates_allows_creation(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    existing = seed_company(db_session, org_id=org_id, name=COMPANY_NAME, uscc=COMPANY_USCC)
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(ignore_duplicates=True),
        headers=auth_headers(user_id=owner_id, org_id=org_id),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"]["company"] is True
    assert body["company_id"] != str(existing.id)

    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(Company)) == 2
