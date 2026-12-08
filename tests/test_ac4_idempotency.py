"""AC4: a repeated conversion of the same lead is idempotent."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Company, Contact, Lead, Opportunity
from tests.helpers import (
    auth_headers,
    convert_payload,
    new_contact_payload,
    new_company_payload,
    opportunity_payload,
    seed_lead,
)


def test_ac4_repeat_convert_returns_first_result(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)
    headers = auth_headers(user_id=owner_id, org_id=org_id)

    first = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(),
        headers=headers,
    )
    assert first.status_code == 200, first.text
    first_body = first.json()

    # A different payload on purpose: the replay must ignore it.
    second = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(
            company=new_company_payload(name="另一家虚构企业有限公司", uscc="91310115MA1K3XY099"),
            contact=new_contact_payload(name="另一位联系人", mobile="13900000009"),
            opportunity=opportunity_payload(
                name="重复调用不应创建的新商机", expected_first_year_amount_fen=1
            ),
        ),
        headers=headers,
    )
    assert second.status_code == 200, second.text
    second_body = second.json()

    assert second_body["opportunity_id"] == first_body["opportunity_id"]
    assert second_body["company_id"] == first_body["company_id"]
    assert second_body["contact_id"] == first_body["contact_id"]
    assert second_body["created"] == {"company": False, "contact": False}

    db_session.expire_all()
    stored_lead = db_session.get(Lead, lead.id)
    assert stored_lead.status == "converted"
    assert str(stored_lead.converted_opportunity_id) == first_body["opportunity_id"]

    assert (
        db_session.scalar(
            select(func.count())
            .select_from(Opportunity)
            .where(Opportunity.lead_id == lead.id)
        )
        == 1
    )
    assert db_session.scalar(select(func.count()).select_from(Opportunity)) == 1
    assert db_session.scalar(select(func.count()).select_from(Company)) == 1
    assert db_session.scalar(select(func.count()).select_from(Contact)) == 1
