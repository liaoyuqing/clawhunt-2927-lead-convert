"""End-to-end demo against a real PostgreSQL 16 database.

Prerequisites: DATABASE_URL points at a migrated database (alembic upgrade head).

The script seeds one fictional lead, calls the HTTP endpoint through the
FastAPI test client, prints the real request/response and then replays the same
call to show that the conversion is idempotent.
"""

from __future__ import annotations

import json
import random
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session_factory
from app.main import app
from app.models import Company, Contact, Interaction, Lead, Opportunity
from app.services.dedup import normalize_text


def main() -> None:
    org_id = uuid.uuid4()
    site_id = uuid.uuid4()
    owner_id = uuid.uuid4()
    uscc = "".join(random.choice("0123456789ABCDEFGHJKLMNPQRTUWXY") for _ in range(18))
    suffix = uuid.uuid4().hex[:6]

    session: Session = get_session_factory()()
    try:
        lead = Lead(
            org_id=org_id,
            site_id=site_id,
            name="演示线索",
            mobile="1370000" + suffix[:4],
            email="demo-" + suffix + "@example-fictional.test",
            title="招商负责人",
            status="qualified",
            owner_user_id=owner_id,
            follow_up_due_at=datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc),
            created_by=owner_id,
        )
        session.add(lead)
        session.flush()
        session.add(
            Interaction(
                org_id=org_id,
                lead_id=lead.id,
                channel="visit",
                subject="首次到访",
                occurred_at=datetime(2026, 12, 1, 10, 30, tzinfo=timezone.utc),
            )
        )
        session.commit()
        lead_id = lead.id
    finally:
        session.close()

    payload = {
        "company": {
            "name": "星澜智造科技有限公司",
            "uscc": uscc,
            "industry_code": "I65",
            "site_id": str(site_id),
        },
        "contact": {
            "name": "陈以宁",
            "mobile": "13800000001",
            "email": "chen.yining@example-fictional.test",
            "title": "行政经理",
        },
        "opportunity": {
            "name": "2027 年度会员空间入驻",
            "expected_first_year_amount_fen": 128000000,
            "membership_tier": "premium",
            "space_requirement": "独立办公区 360 平方米，含 20 个工位",
            "expected_close_date": "2027-03-31",
        },
        "ignore_duplicates": False,
    }
    headers = {
        "X-User-Id": str(owner_id),
        "X-Org-Id": str(org_id),
        "X-Permissions": "crm.company.write,crm.opportunity.write",
    }
    client = TestClient(app, raise_server_exceptions=False)
    url = "/api/crm/leads/{0}/convert".format(lead_id)

    print("POST " + url)
    print("request: " + json.dumps(payload, ensure_ascii=False))
    first = client.post(url, json=payload, headers=headers)
    print("HTTP " + str(first.status_code))
    print(json.dumps(first.json(), ensure_ascii=False, indent=2))

    second = client.post(url, json=payload, headers=headers)
    print("replay HTTP " + str(second.status_code))
    same = second.json()["opportunity_id"] == first.json()["opportunity_id"]
    print("replay opportunity_id identical: " + str(same))

    session = get_session_factory()()
    try:
        stored_lead = session.get(Lead, lead_id)
        opportunities = session.scalars(
            select(Opportunity).where(Opportunity.lead_id == lead_id)
        ).all()
        company = session.get(Company, uuid.UUID(first.json()["company_id"]))
        contact = session.get(Contact, uuid.UUID(first.json()["contact_id"]))
        print("lead.status=" + str(stored_lead.status))
        print("lead.converted_opportunity_id=" + str(stored_lead.converted_opportunity_id))
        print("lead.follow_up_due_at=" + str(stored_lead.follow_up_due_at))
        print("companies=" + str(len(session.scalars(select(Company)).all())))
        print("opportunities_for_lead=" + str(len(opportunities)))
        print("company.lifecycle_status=" + str(company.lifecycle_status))
        print("contact.company_id == company.id: " + str(contact.company_id == company.id))
    finally:
        session.close()


if __name__ == "__main__":
    main()
