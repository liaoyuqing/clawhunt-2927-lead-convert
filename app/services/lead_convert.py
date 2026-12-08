"""Lead conversion service.

POST /api/crm/leads/{id}/convert turns one qualified lead into a company, a
contact and an investment opportunity inside a single database transaction.

Transaction boundary: the whole body of convert() runs inside one
Session.begin() block. Any exception leaves the block, rolls the transaction
back and propagates, so no partially converted lead can ever be observed.

Idempotency: a lead that is already converted returns the identifiers stored on
the lead (converted_opportunity_id, company_id, contact_id) and creates nothing.
The lead row is locked with SELECT ... FOR UPDATE, so two concurrent calls
serialise and the second one observes status=converted.

Extension points:
  * create_opportunity() is a module-level function on purpose: the shared
    opportunity service or an integration override can replace it, and rollback
    tests fail the opportunity step through it.
  * history recording goes through app.services.history.get_recorder().

Integration point (S2-IAM): the caller identity and permission set are supplied
by app.security, a stub that reads trusted gateway headers. Replace
get_principal() with the real token introspection of the IAM ticket.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.errors import (
    CRM_CONTACT_COMPANY_MISMATCH,
    CRM_FORBIDDEN,
    CRM_INVALID_ARGUMENT,
    CRM_LEAD_ALREADY_CONVERTED,
    CRM_LEAD_NOT_FOUND,
    CRM_LEAD_NOT_QUALIFIED,
    CRM_OPPORTUNITY_OWNER_REQUIRED,
    ApiError,
)
from app.models import Company, Contact, Interaction, Lead, Opportunity
from app.services.dedup import (
    ensure_company_not_duplicated,
    ensure_contact_not_duplicated,
    normalize_text,
)
from app.services.history import Recorder, get_recorder

REQUIRED_PERMISSIONS = frozenset({"crm.company.write", "crm.opportunity.write"})
ASSIGN_PERMISSION = "crm.lead.assign"


@dataclass(frozen=True)
class Actor:
    """The authenticated caller resolved by the IAM adapter."""

    user_id: uuid.UUID
    org_id: uuid.UUID
    permissions: frozenset[str] = field(default_factory=frozenset)

    def has(self, permission: str) -> bool:
        return permission in self.permissions or "*" in self.permissions


@dataclass(frozen=True)
class CompanySpec:
    existing_company_id: uuid.UUID | None = None
    name: str | None = None
    uscc: str | None = None
    industry_code: str | None = None
    site_id: uuid.UUID | None = None


@dataclass(frozen=True)
class ContactSpec:
    existing_contact_id: uuid.UUID | None = None
    name: str | None = None
    mobile: str | None = None
    email: str | None = None
    title: str | None = None


@dataclass(frozen=True)
class OpportunitySpec:
    name: str
    expected_first_year_amount_fen: int
    membership_tier: str | None = None
    space_requirement: str | None = None
    expected_close_date: date | None = None
    owner_user_id: uuid.UUID | None = None


@dataclass(frozen=True)
class ConvertCommand:
    company: CompanySpec
    contact: ContactSpec
    opportunity: OpportunitySpec
    ignore_duplicates: bool = False


@dataclass(frozen=True)
class ConvertResult:
    company_id: uuid.UUID
    contact_id: uuid.UUID
    opportunity_id: uuid.UUID
    created_company: bool
    created_contact: bool

    def as_body(self) -> dict[str, object]:
        return {
            "company_id": str(self.company_id),
            "contact_id": str(self.contact_id),
            "opportunity_id": str(self.opportunity_id),
            "created": {"company": self.created_company, "contact": self.created_contact},
        }


def create_opportunity(
    session: Session,
    *,
    lead: Lead,
    company: Company,
    contact: Contact,
    spec: OpportunitySpec,
    owner_user_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
) -> Opportunity:
    """Insert the opportunity row for a conversion. Replaceable extension point."""

    opportunity = Opportunity(
        org_id=lead.org_id,
        site_id=company.site_id or lead.site_id,
        lead_id=lead.id,
        company_id=company.id,
        contact_id=contact.id,
        owner_user_id=owner_user_id,
        name=spec.name,
        stage="discovery",
        expected_first_year_amount_fen=spec.expected_first_year_amount_fen,
        membership_tier=spec.membership_tier,
        space_requirement=spec.space_requirement,
        expected_close_date=spec.expected_close_date,
        created_by=actor_user_id,
    )
    session.add(opportunity)
    session.flush()
    return opportunity


class LeadConversionService:
    """Application service for one lead conversion."""

    def __init__(self, session: Session, recorder: Recorder | None = None) -> None:
        self._session = session
        self._recorder = recorder or get_recorder()

    def convert(
        self, lead_id: uuid.UUID, command: ConvertCommand, actor: Actor
    ) -> ConvertResult:
        with self._session.begin():
            return self._convert(lead_id, command, actor)

    # -- internals ---------------------------------------------------------

    def _convert(
        self, lead_id: uuid.UUID, command: ConvertCommand, actor: Actor
    ) -> ConvertResult:
        lead = self._session.execute(
            select(Lead)
            .where(
                Lead.id == lead_id,
                Lead.org_id == actor.org_id,
                Lead.deleted_at.is_(None),
            )
            .with_for_update()
        ).scalar_one_or_none()
        if lead is None:
            raise ApiError(
                404, CRM_LEAD_NOT_FOUND, "Lead not found", {"lead_id": str(lead_id)}
            )

        self._authorize(lead, actor)

        if lead.status == "converted":
            if (
                lead.converted_opportunity_id is None
                or lead.company_id is None
                or lead.contact_id is None
            ):
                raise ApiError(
                    409,
                    CRM_LEAD_ALREADY_CONVERTED,
                    "Lead is marked converted but is missing conversion identifiers",
                    {"lead_id": str(lead.id)},
                )
            return ConvertResult(
                company_id=lead.company_id,
                contact_id=lead.contact_id,
                opportunity_id=lead.converted_opportunity_id,
                created_company=False,
                created_contact=False,
            )

        if lead.status != "qualified":
            raise ApiError(
                409,
                CRM_LEAD_NOT_QUALIFIED,
                "Only a qualified lead can be converted",
                {"lead_id": str(lead.id), "status": lead.status},
            )

        owner_user_id = command.opportunity.owner_user_id or lead.owner_user_id
        if owner_user_id is None:
            raise ApiError(
                422,
                CRM_OPPORTUNITY_OWNER_REQUIRED,
                "opportunity.owner_user_id is required when the lead has no owner",
                {"lead_id": str(lead.id)},
            )

        company, created_company = self._resolve_company(
            lead, command.company, actor, command.ignore_duplicates
        )
        contact, created_contact = self._resolve_contact(
            lead, command.contact, company, actor, command.ignore_duplicates
        )

        opportunity = create_opportunity(
            self._session,
            lead=lead,
            company=company,
            contact=contact,
            spec=command.opportunity,
            owner_user_id=owner_user_id,
            actor_user_id=actor.user_id,
        )
        self._recorder(
            self._session,
            org_id=lead.org_id,
            entity_type="opportunity",
            entity_id=opportunity.id,
            action="create",
            actor_user_id=actor.user_id,
            after={
                "name": opportunity.name,
                "stage": opportunity.stage,
                "lead_id": str(lead.id),
                "company_id": str(company.id),
                "contact_id": str(contact.id),
                "expected_first_year_amount_fen": opportunity.expected_first_year_amount_fen,
            },
        )

        interactions = self._session.execute(
            update(Interaction)
            .where(
                Interaction.org_id == lead.org_id,
                Interaction.lead_id == lead.id,
                Interaction.opportunity_id.is_(None),
            )
            .values(opportunity_id=opportunity.id, updated_at=func.now())
        ).rowcount

        lead.status = "converted"
        lead.company_id = company.id
        lead.contact_id = contact.id
        lead.converted_opportunity_id = opportunity.id
        lead.follow_up_due_at = None
        lead.updated_at = datetime.now(timezone.utc)
        self._session.flush()

        self._recorder(
            self._session,
            org_id=lead.org_id,
            entity_type="lead",
            entity_id=lead.id,
            action="convert",
            actor_user_id=actor.user_id,
            before={"status": "qualified"},
            after={
                "status": "converted",
                "company_id": str(company.id),
                "contact_id": str(contact.id),
                "converted_opportunity_id": str(opportunity.id),
                "follow_up_due_at": None,
                "interactions_linked": interactions,
            },
        )

        return ConvertResult(
            company_id=company.id,
            contact_id=contact.id,
            opportunity_id=opportunity.id,
            created_company=created_company,
            created_contact=created_contact,
        )

    def _authorize(self, lead: Lead, actor: Actor) -> None:
        is_owner = lead.owner_user_id is not None and lead.owner_user_id == actor.user_id
        if not is_owner and not actor.has(ASSIGN_PERMISSION):
            raise ApiError(
                403,
                CRM_FORBIDDEN,
                "Only the current lead owner or a holder of crm.lead.assign may convert it",
                {"required": ["lead owner", ASSIGN_PERMISSION]},
            )
        missing = sorted(
            permission for permission in REQUIRED_PERMISSIONS if not actor.has(permission)
        )
        if missing:
            raise ApiError(
                403,
                CRM_FORBIDDEN,
                "Caller lacks permissions required to write company and opportunity records",
                {"missing_permissions": missing},
            )

    def _resolve_company(
        self, lead: Lead, spec: CompanySpec, actor: Actor, ignore_duplicates: bool
    ) -> tuple[Company, bool]:
        existing_id = spec.existing_company_id
        if existing_id is None and spec.name is None:
            existing_id = lead.company_id

        if existing_id is not None:
            company = self._load_company(existing_id, lead.org_id)
            if company.lifecycle_status == "churned":
                company.lifecycle_status = "signing"
                self._recorder(
                    self._session,
                    org_id=lead.org_id,
                    entity_type="company",
                    entity_id=company.id,
                    action="transition",
                    actor_user_id=actor.user_id,
                    before={"lifecycle_status": "churned"},
                    after={"lifecycle_status": "signing"},
                )
            return company, False

        if spec.name is None:
            raise ApiError(
                422,
                CRM_INVALID_ARGUMENT,
                "Provide company.existing_company_id or the new company fields",
                {"lead_id": str(lead.id)},
            )

        ensure_company_not_duplicated(
            self._session,
            org_id=lead.org_id,
            name=spec.name,
            uscc=spec.uscc,
            ignore_duplicates=ignore_duplicates,
        )

        company = Company(
            org_id=lead.org_id,
            site_id=spec.site_id or lead.site_id,
            name=spec.name,
            name_normalized=normalize_text(spec.name),
            uscc=spec.uscc.strip().upper() if spec.uscc else None,
            industry_code=spec.industry_code,
            lifecycle_status="prospect",
            created_by=actor.user_id,
        )
        self._session.add(company)
        self._session.flush()
        self._recorder(
            self._session,
            org_id=lead.org_id,
            entity_type="company",
            entity_id=company.id,
            action="create",
            actor_user_id=actor.user_id,
            after={
                "name": company.name,
                "uscc": company.uscc,
                "industry_code": company.industry_code,
                "lifecycle_status": company.lifecycle_status,
            },
        )
        return company, True

    def _resolve_contact(
        self,
        lead: Lead,
        spec: ContactSpec,
        company: Company,
        actor: Actor,
        ignore_duplicates: bool,
    ) -> tuple[Contact, bool]:
        existing_id = spec.existing_contact_id
        if existing_id is None and spec.name is None and lead.contact_id is not None:
            # Fall back to the contact already matched on the lead, mirroring the
            # company default, but only when no explicit contact was requested.
            candidate = self._load_contact(lead.contact_id, lead.org_id)
            if candidate.company_id == company.id:
                return candidate, False

        if existing_id is not None:
            contact = self._load_contact(existing_id, lead.org_id)
            if contact.company_id != company.id:
                raise ApiError(
                    422,
                    CRM_CONTACT_COMPANY_MISMATCH,
                    "The selected contact does not belong to the target company",
                    {
                        "contact_id": str(contact.id),
                        "contact_company_id": (
                            str(contact.company_id) if contact.company_id else None
                        ),
                        "target_company_id": str(company.id),
                    },
                )
            return contact, False

        if spec.name is None:
            raise ApiError(
                422,
                CRM_INVALID_ARGUMENT,
                "Provide contact.existing_contact_id or the new contact fields",
                {"lead_id": str(lead.id)},
            )

        ensure_contact_not_duplicated(
            self._session,
            org_id=lead.org_id,
            name=spec.name,
            mobile=spec.mobile,
            email=spec.email,
            company_id=company.id,
            ignore_duplicates=ignore_duplicates,
        )

        contact = Contact(
            org_id=lead.org_id,
            site_id=company.site_id or lead.site_id,
            company_id=company.id,
            name=spec.name,
            name_normalized=normalize_text(spec.name),
            mobile=spec.mobile,
            email=spec.email.strip().lower() if spec.email else None,
            title=spec.title,
            created_by=actor.user_id,
        )
        self._session.add(contact)
        self._session.flush()
        self._recorder(
            self._session,
            org_id=lead.org_id,
            entity_type="contact",
            entity_id=contact.id,
            action="create",
            actor_user_id=actor.user_id,
            after={
                "name": contact.name,
                "company_id": str(company.id),
                "mobile": contact.mobile,
                "email": contact.email,
                "title": contact.title,
            },
        )
        return contact, True

    def _load_company(self, company_id: uuid.UUID, org_id: uuid.UUID) -> Company:
        company = self._session.execute(
            select(Company).where(
                Company.id == company_id,
                Company.org_id == org_id,
                Company.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if company is None:
            raise ApiError(
                422,
                CRM_INVALID_ARGUMENT,
                "Company not found in this organisation",
                {"company_id": str(company_id)},
            )
        return company

    def _load_contact(self, contact_id: uuid.UUID, org_id: uuid.UUID) -> Contact:
        contact = self._session.execute(
            select(Contact).where(
                Contact.id == contact_id,
                Contact.org_id == org_id,
                Contact.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if contact is None:
            raise ApiError(
                422,
                CRM_INVALID_ARGUMENT,
                "Contact not found in this organisation",
                {"contact_id": str(contact_id)},
            )
        return contact
