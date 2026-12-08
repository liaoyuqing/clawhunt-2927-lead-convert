"""Request/response schemas for the conversion endpoint."""

from __future__ import annotations

import re
import uuid
from datetime import date

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.lead_convert import (
    CompanySpec,
    ContactSpec,
    ConvertCommand,
    OpportunitySpec,
)

_USCC_PATTERN = re.compile(r"^[0-9A-Z]{18}$")


class CompanyInput(BaseModel):
    """Either an existing company id, or the fields of a new company."""

    model_config = ConfigDict(extra="forbid")

    existing_company_id: uuid.UUID | None = None
    name: str | None = Field(default=None, max_length=200)
    uscc: str | None = Field(default=None, max_length=18)
    industry_code: str | None = Field(default=None, max_length=32)
    site_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _check(self) -> "CompanyInput":
        if self.existing_company_id is not None and self.name is not None:
            raise ValueError(
                "provide either existing_company_id or the new company fields, not both"
            )
        if self.uscc is not None:
            cleaned = self.uscc.strip().upper()
            if not _USCC_PATTERN.fullmatch(cleaned):
                raise ValueError("uscc must be 18 upper-case alphanumeric characters")
            self.uscc = cleaned
        return self

    def to_spec(self) -> CompanySpec:
        return CompanySpec(
            existing_company_id=self.existing_company_id,
            name=self.name,
            uscc=self.uscc,
            industry_code=self.industry_code,
            site_id=self.site_id,
        )


class ContactInput(BaseModel):
    """Either an existing contact id, or the fields of a new contact."""

    model_config = ConfigDict(extra="forbid")

    existing_contact_id: uuid.UUID | None = None
    name: str | None = Field(default=None, max_length=120)
    mobile: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=200)
    title: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _check(self) -> "ContactInput":
        if self.existing_contact_id is not None and self.name is not None:
            raise ValueError(
                "provide either existing_contact_id or the new contact fields, not both"
            )
        return self

    def to_spec(self) -> ContactSpec:
        return ContactSpec(
            existing_contact_id=self.existing_contact_id,
            name=self.name,
            mobile=self.mobile,
            email=self.email,
            title=self.title,
        )


class OpportunityInput(BaseModel):
    """The investment opportunity created by the conversion."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    expected_first_year_amount_fen: int = Field(ge=0)
    membership_tier: str | None = Field(default=None, max_length=32)
    space_requirement: str | None = None
    expected_close_date: date | None = None
    owner_user_id: uuid.UUID | None = None

    def to_spec(self) -> OpportunitySpec:
        return OpportunitySpec(
            name=self.name,
            expected_first_year_amount_fen=self.expected_first_year_amount_fen,
            membership_tier=self.membership_tier,
            space_requirement=self.space_requirement,
            expected_close_date=self.expected_close_date,
            owner_user_id=self.owner_user_id,
        )


class ConvertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: CompanyInput
    contact: ContactInput
    opportunity: OpportunityInput
    ignore_duplicates: bool = False

    def to_command(self) -> ConvertCommand:
        return ConvertCommand(
            company=self.company.to_spec(),
            contact=self.contact.to_spec(),
            opportunity=self.opportunity.to_spec(),
            ignore_duplicates=self.ignore_duplicates,
        )


class CreatedFlags(BaseModel):
    company: bool
    contact: bool


class ConvertResponse(BaseModel):
    company_id: uuid.UUID
    contact_id: uuid.UUID
    opportunity_id: uuid.UUID
    created: CreatedFlags
