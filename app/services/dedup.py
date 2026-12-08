"""Duplicate detection for companies and contacts.

The conversion endpoint must call a de-duplication function for every entity it
is about to create. This module is the baseline implementation: it scores
candidates inside the caller organisation and blocks creation when a candidate
reaches DUPLICATE_THRESHOLD (95) unless the caller passed ignore_duplicates.

Integration point: when the shared CRM de-duplication service (a separate
ticket in the same CRM core-object module) is merged, replace the two find_*
functions below; the conversion service only depends on the returned
DuplicateCandidate objects and on the 409 error code, so no other code changes.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from difflib import SequenceMatcher

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.errors import CRM_CONVERT_DUPLICATE_FOUND, ApiError
from app.models import Company, Contact

DUPLICATE_THRESHOLD = 95

_NON_WORD = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")


def normalize_text(value: str | None) -> str:
    """Lower-case and strip everything that is not a digit, latin letter or CJK char."""

    if not value:
        return ""
    return _NON_WORD.sub("", value.strip().lower())


def normalize_mobile(value: str | None) -> str:
    """Keep digits only so that '+86 138-0000-0000' and '13800000000' collide."""

    if not value:
        return ""
    return re.sub(r"\D", "", value)


@dataclass(frozen=True)
class DuplicateCandidate:
    """One scored candidate returned to the caller inside the 409 body."""

    entity: str
    id: uuid.UUID
    name: str
    score: int
    matched_on: str

    def as_dict(self) -> dict[str, object]:
        return {
            "entity": self.entity,
            "id": str(self.id),
            "name": self.name,
            "score": self.score,
            "matched_on": self.matched_on,
        }


def _name_ratio(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def score_company(
    *, name: str | None, uscc: str | None, candidate: Company
) -> DuplicateCandidate | None:
    """Score one existing company against the company about to be created."""

    clean_uscc = (uscc or "").strip().upper()
    if clean_uscc and (candidate.uscc or "").strip().upper() == clean_uscc:
        return DuplicateCandidate("company", candidate.id, candidate.name, 100, "uscc")

    normalized = normalize_text(name)
    if normalized and candidate.name_normalized == normalized:
        return DuplicateCandidate("company", candidate.id, candidate.name, 98, "name")

    ratio = _name_ratio(normalized, candidate.name_normalized or "")
    if ratio >= 0.95:
        return DuplicateCandidate(
            "company", candidate.id, candidate.name, int(round(ratio * 100)), "name_fuzzy"
        )
    return None


def score_contact(
    *,
    name: str | None,
    mobile: str | None,
    email: str | None,
    company_id: uuid.UUID,
    candidate: Contact,
) -> DuplicateCandidate | None:
    """Score one existing contact against the contact about to be created."""

    clean_mobile = normalize_mobile(mobile)
    if clean_mobile and normalize_mobile(candidate.mobile) == clean_mobile:
        return DuplicateCandidate("contact", candidate.id, candidate.name, 100, "mobile")

    clean_email = (email or "").strip().lower()
    if clean_email and (candidate.email or "").strip().lower() == clean_email:
        return DuplicateCandidate("contact", candidate.id, candidate.name, 100, "email")

    normalized = normalize_text(name)
    if (
        normalized
        and candidate.name_normalized == normalized
        and candidate.company_id == company_id
    ):
        return DuplicateCandidate("contact", candidate.id, candidate.name, 96, "name_in_company")
    return None


def find_company_candidates(
    session: Session, *, org_id: uuid.UUID, name: str | None, uscc: str | None
) -> list[DuplicateCandidate]:
    """Return scored company candidates, highest score first."""

    normalized = normalize_text(name)
    conditions = []
    if uscc:
        conditions.append(func.upper(func.coalesce(Company.uscc, "")) == uscc.strip().upper())
    if normalized:
        conditions.append(Company.name_normalized == normalized)
        conditions.append(Company.name_normalized.like(normalized[:6] + "%"))
    if not conditions:
        return []

    rows = (
        session.execute(
            select(Company)
            .where(
                Company.org_id == org_id,
                Company.deleted_at.is_(None),
                or_(*conditions),
            )
            .limit(50)
        )
        .scalars()
        .all()
    )
    scored = [score_company(name=name, uscc=uscc, candidate=row) for row in rows]
    return sorted(
        [item for item in scored if item is not None], key=lambda item: item.score, reverse=True
    )


def find_contact_candidates(
    session: Session,
    *,
    org_id: uuid.UUID,
    name: str | None,
    mobile: str | None,
    email: str | None,
    company_id: uuid.UUID,
) -> list[DuplicateCandidate]:
    """Return scored contact candidates, highest score first."""

    normalized = normalize_text(name)
    clean_mobile = normalize_mobile(mobile)
    clean_email = (email or "").strip().lower()
    conditions = []
    if clean_mobile:
        conditions.append(func.regexp_replace(func.coalesce(Contact.mobile, ""), r"\D", "", "g") == clean_mobile)
    if clean_email:
        conditions.append(func.lower(func.coalesce(Contact.email, "")) == clean_email)
    if normalized:
        conditions.append(Contact.name_normalized == normalized)
    if not conditions:
        return []

    rows = (
        session.execute(
            select(Contact)
            .where(
                Contact.org_id == org_id,
                Contact.deleted_at.is_(None),
                or_(*conditions),
            )
            .limit(50)
        )
        .scalars()
        .all()
    )
    scored = [
        score_contact(
            name=name, mobile=mobile, email=email, company_id=company_id, candidate=row
        )
        for row in rows
    ]
    return sorted(
        [item for item in scored if item is not None], key=lambda item: item.score, reverse=True
    )


def is_duplicate(score: int) -> bool:
    """True when a score reaches the blocking threshold (>= 95)."""

    return score >= DUPLICATE_THRESHOLD


def build_duplicate_details(
    entity: str, candidates: list[DuplicateCandidate]
) -> dict[str, object]:
    """Build the stable details payload of the 409 response."""

    return {
        "entity": entity,
        "threshold": DUPLICATE_THRESHOLD,
        "candidates": [candidate.as_dict() for candidate in candidates],
        "hint": "Pass the existing record id, or set ignore_duplicates=true to force creation",
    }


def _raise_duplicate(entity: str, candidates: list[DuplicateCandidate]) -> None:
    raise ApiError(
        409,
        CRM_CONVERT_DUPLICATE_FOUND,
        "A very similar {0} already exists; reuse it or pass ignore_duplicates=true".format(entity),
        details=build_duplicate_details(entity, candidates),
    )


def ensure_company_not_duplicated(
    session: Session,
    *,
    org_id: uuid.UUID,
    name: str | None,
    uscc: str | None,
    ignore_duplicates: bool,
) -> None:
    """Raise 409 CRM_CONVERT_DUPLICATE_FOUND when a >=95 company exists."""

    candidates = find_company_candidates(session, org_id=org_id, name=name, uscc=uscc)
    blocking = [item for item in candidates if is_duplicate(item.score)]
    if blocking and not ignore_duplicates:
        _raise_duplicate("company", blocking)


def ensure_contact_not_duplicated(
    session: Session,
    *,
    org_id: uuid.UUID,
    name: str | None,
    mobile: str | None,
    email: str | None,
    company_id: uuid.UUID,
    ignore_duplicates: bool,
) -> None:
    """Raise 409 CRM_CONVERT_DUPLICATE_FOUND when a >=95 contact exists."""

    candidates = find_contact_candidates(
        session, org_id=org_id, name=name, mobile=mobile, email=email, company_id=company_id
    )
    blocking = [item for item in candidates if is_duplicate(item.score)]
    if blocking and not ignore_duplicates:
        _raise_duplicate("contact", blocking)
