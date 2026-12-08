"""AC2: when the opportunity step fails the transaction rolls back completely."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Company, Contact, Lead, Opportunity
from app.services import lead_convert
from tests.helpers import (
    COMPANY_USCC,
    CONTACT_MOBILE,
    auth_headers,
    convert_payload,
    seed_lead,
)


def test_ac2_opportunity_failure_rolls_back_everything(
    raw_client, db_session: Session, monkeypatch, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)
    original_follow_up = lead.follow_up_due_at

    def exploding_create_opportunity(*args, **kwargs):
        raise RuntimeError("injected failure at the opportunity creation step")

    monkeypatch.setattr(lead_convert, "create_opportunity", exploding_create_opportunity)

    response = raw_client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(),
        headers=auth_headers(user_id=owner_id, org_id=org_id),
    )
    assert response.status_code == 500, response.text
    assert response.json()["code"] == "INTERNAL_ERROR"

    db_session.expire_all()
    stored_lead = db_session.get(Lead, lead.id)

    # The company and the contact must not have been persisted.
    assert (
        db_session.scalar(
            select(func.count()).select_from(Company).where(Company.uscc == COMPANY_USCC)
        )
        == 0
    )
    assert (
        db_session.scalar(
            select(func.count()).select_from(Contact).where(Contact.mobile == CONTACT_MOBILE)
        )
        == 0
    )
    assert db_session.scalar(select(func.count()).select_from(Company)) == 0
    assert db_session.scalar(select(func.count()).select_from(Contact)) == 0
    assert db_session.scalar(select(func.count()).select_from(Opportunity)) == 0

    # The lead keeps its previous state.
    assert stored_lead is not None
    assert stored_lead.status == "qualified"
    assert stored_lead.company_id is None
    assert stored_lead.contact_id is None
    assert stored_lead.converted_opportunity_id is None
    assert stored_lead.follow_up_due_at == original_follow_up

def test_retry_after_failed_transaction_succeeds_once(
    raw_client,
    client,
    db_session: Session,
    monkeypatch,
    org_id: uuid.UUID,
    owner_id: uuid.UUID,
) -> None:
    """A failed first attempt must leave nothing behind and must not poison the retry."""

    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)
    payload = convert_payload()
    headers = auth_headers(user_id=owner_id, org_id=org_id)
    url = "/api/crm/leads/{0}/convert".format(lead.id)

    def exploding_create_opportunity(*args, **kwargs):
        raise RuntimeError("injected failure at the opportunity creation step")

    with monkeypatch.context() as patched:
        patched.setattr(lead_convert, "create_opportunity", exploding_create_opportunity)
        failed = raw_client.post(url, json=payload, headers=headers)

    assert failed.status_code == 500, failed.text
    assert failed.json()["code"] == "INTERNAL_ERROR"

    db_session.expire_all()
    stored_lead = db_session.get(Lead, lead.id)
    assert stored_lead is not None
    assert stored_lead.status == "qualified"
    assert stored_lead.converted_opportunity_id is None
    assert db_session.scalar(select(func.count()).select_from(Company)) == 0
    assert db_session.scalar(select(func.count()).select_from(Contact)) == 0
    assert db_session.scalar(select(func.count()).select_from(Opportunity)) == 0

    # Same payload, second attempt: the transaction must now commit exactly once.
    recovered = client.post(url, json=payload, headers=headers)
    assert recovered.status_code == 200, recovered.text
    body = recovered.json()

    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(Company)) == 1
    assert db_session.scalar(select(func.count()).select_from(Contact)) == 1
    assert db_session.scalar(select(func.count()).select_from(Opportunity)) == 1

    opportunities = db_session.scalars(select(Opportunity)).all()
    assert len(opportunities) == 1
    only_opportunity = opportunities[0]
    assert body["opportunity_id"] == str(only_opportunity.id)
    assert body["company_id"] == str(only_opportunity.company_id)
    assert body["contact_id"] == str(only_opportunity.contact_id)

    stored_lead = db_session.get(Lead, lead.id)
    assert stored_lead.status == "converted"
    assert str(stored_lead.converted_opportunity_id) == body["opportunity_id"]
    assert stored_lead.company_id is not None
    assert stored_lead.contact_id is not None

    # A third call replays the committed result instead of creating a second row.
    replay = client.post(url, json=payload, headers=headers)
    assert replay.status_code == 200, replay.text
    assert replay.json()["opportunity_id"] == body["opportunity_id"]

    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(Company)) == 1
    assert db_session.scalar(select(func.count()).select_from(Contact)) == 1
    assert db_session.scalar(select(func.count()).select_from(Opportunity)) == 1
