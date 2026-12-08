"""Contract rules of POST /api/crm/leads/{id}/convert beyond the four ACs."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import (
    CRM_CONTACT_COMPANY_MISMATCH,
    CRM_FORBIDDEN,
    CRM_LEAD_NOT_FOUND,
    CRM_LEAD_NOT_QUALIFIED,
)
from app.models import Company, Opportunity
from tests.helpers import (
    auth_headers,
    convert_payload,
    new_company_payload,
    new_contact_payload,
    seed_company,
    seed_contact,
    seed_lead,
)


def test_only_qualified_lead_can_be_converted(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id, status="contacted")

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(),
        headers=auth_headers(user_id=owner_id, org_id=org_id),
    )
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == CRM_LEAD_NOT_QUALIFIED
    assert body["details"]["status"] == "contacted"
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(Company)) == 0
    assert db_session.scalar(select(func.count()).select_from(Opportunity)) == 0


def test_unknown_lead_returns_404(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    response = client.post(
        "/api/crm/leads/{0}/convert".format(uuid.uuid4()),
        json=convert_payload(),
        headers=auth_headers(user_id=owner_id, org_id=org_id),
    )
    assert response.status_code == 404
    assert response.json()["code"] == CRM_LEAD_NOT_FOUND


def test_existing_contact_of_another_company_returns_422(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    company = seed_company(db_session, org_id=org_id, name="目标企业有限公司", uscc="91310115MA1K3XY111")
    other = seed_company(db_session, org_id=org_id, name="另一家企业有限公司", uscc="91310115MA1K3XY222")
    foreign_contact = seed_contact(db_session, org_id=org_id, company_id=other.id)
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(
            company={"existing_company_id": str(company.id)},
            contact={"existing_contact_id": str(foreign_contact.id)},
        ),
        headers=auth_headers(user_id=owner_id, org_id=org_id),
    )
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == CRM_CONTACT_COMPANY_MISMATCH
    assert body["details"]["contact_company_id"] == str(other.id)
    assert body["details"]["target_company_id"] == str(company.id)
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(Opportunity)) == 0


def test_owner_without_write_permissions_is_forbidden(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(),
        headers=auth_headers(
            user_id=owner_id, org_id=org_id, permissions=("crm.company.write",)
        ),
    )
    assert response.status_code == 403, response.text
    body = response.json()
    assert body["code"] == CRM_FORBIDDEN
    assert body["details"]["missing_permissions"] == ["crm.opportunity.write"]


def test_non_owner_without_assign_permission_is_forbidden(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(),
        headers=auth_headers(user_id=uuid.uuid4(), org_id=org_id),
    )
    assert response.status_code == 403
    assert response.json()["code"] == CRM_FORBIDDEN


def test_assign_permission_allows_conversion(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)
    assignee = uuid.uuid4()

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(),
        headers=auth_headers(
            user_id=assignee,
            org_id=org_id,
            permissions=(
                "crm.lead.assign",
                "crm.company.write",
                "crm.opportunity.write",
            ),
        ),
    )
    assert response.status_code == 200, response.text


def test_churned_company_moves_to_signing(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    churned = seed_company(
        db_session, org_id=org_id, name="沉睡企业有限公司", uscc="91310115MA1K3XY333",
        lifecycle_status="churned",
    )
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(company={"existing_company_id": str(churned.id)}),
        headers=auth_headers(user_id=owner_id, org_id=org_id),
    )
    assert response.status_code == 200, response.text
    db_session.expire_all()
    assert db_session.get(Company, churned.id).lifecycle_status == "signing"


def test_lead_company_is_used_when_no_company_is_supplied(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    matched = seed_company(
        db_session, org_id=org_id, name="已匹配企业有限公司", uscc="91310115MA1K3XY444"
    )
    lead = seed_lead(
        db_session, org_id=org_id, owner_user_id=owner_id, company_id=matched.id
    )

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(company={}, contact=new_contact_payload()),
        headers=auth_headers(user_id=owner_id, org_id=org_id),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["company_id"] == str(matched.id)
    assert body["created"]["company"] is False


def test_contact_duplicate_returns_409_with_candidate(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    company = seed_company(
        db_session, org_id=org_id, name="目标企业有限公司", uscc="91310115MA1K3XY555"
    )
    existing_contact = seed_contact(db_session, org_id=org_id, company_id=company.id)
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(
            company={"existing_company_id": str(company.id)},
            contact=new_contact_payload(name="另一姓名", mobile="13800000001"),
        ),
        headers=auth_headers(user_id=owner_id, org_id=org_id),
    )
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "CRM_CONVERT_DUPLICATE_FOUND"
    assert body["details"]["entity"] == "contact"
    assert body["details"]["candidates"][0]["id"] == str(existing_contact.id)


def test_new_company_requires_name_or_existing_id(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(company={}),
        headers=auth_headers(user_id=owner_id, org_id=org_id),
    )
    assert response.status_code == 422, response.text


def test_uscc_format_is_validated(
    client, db_session: Session, org_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    lead = seed_lead(db_session, org_id=org_id, owner_user_id=owner_id)

    response = client.post(
        "/api/crm/leads/{0}/convert".format(lead.id),
        json=convert_payload(company=new_company_payload(uscc="too-short")),
        headers=auth_headers(user_id=owner_id, org_id=org_id),
    )
    assert response.status_code == 422, response.text
