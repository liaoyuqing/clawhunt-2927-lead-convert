"""Offline subset: scoring logic of app/services/dedup.py.

Every assertion below calls a pure function or a plain value object. No
TEST_DATABASE_URL, no engine, no session: this file runs without PostgreSQL.

    python -m pytest -q tests/test_dedup_scoring.py
"""

from __future__ import annotations

import uuid

import pytest

from app.errors import CRM_CONVERT_DUPLICATE_FOUND, ApiError
from app.models import Company, Contact
from app.services import dedup

pytestmark = pytest.mark.offline

ORG_ID = uuid.uuid4()
COMPANY_ID = uuid.uuid4()
OTHER_COMPANY_ID = uuid.uuid4()


def company(*, name: str = "星澜智造科技有限公司", uscc: str | None = None) -> Company:
    return Company(
        id=uuid.uuid4(),
        org_id=ORG_ID,
        name=name,
        name_normalized=dedup.normalize_text(name),
        uscc=uscc,
    )


def contact(
    *,
    name: str = "陈以宁",
    mobile: str | None = None,
    email: str | None = None,
    company_id: uuid.UUID = COMPANY_ID,
) -> Contact:
    return Contact(
        id=uuid.uuid4(),
        org_id=ORG_ID,
        company_id=company_id,
        name=name,
        name_normalized=dedup.normalize_text(name),
        mobile=mobile,
        email=email,
    )


def test_normalize_text_strips_case_and_punctuation() -> None:
    assert dedup.normalize_text("  星澜智造 (科技) 有限公司 ") == "星澜智造科技有限公司"
    assert dedup.normalize_text("ACME Industries, Ltd.") == "acmeindustriesltd"
    assert dedup.normalize_text(None) == ""
    assert dedup.normalize_mobile("138-0000-0001") == "13800000001"
    assert dedup.normalize_mobile(None) == ""


def test_company_uscc_exact_match_scores_100() -> None:
    candidate = company(uscc="91310115MA1K3XYZ12")

    scored = dedup.score_company(
        name="完全不同名称有限公司", uscc=" 91310115ma1k3xyz12 ", candidate=candidate
    )

    assert scored is not None
    assert scored.score == 100
    assert scored.matched_on == "uscc"
    assert scored.entity == "company"
    assert scored.id == candidate.id


def test_company_normalized_name_match_scores_98() -> None:
    candidate = company(name="星澜智造科技有限公司")

    scored = dedup.score_company(
        name="星澜智造（科技）有限公司", uscc=None, candidate=candidate
    )

    assert scored is not None
    assert scored.score == 98
    assert scored.matched_on == "name"


def test_company_fuzzy_name_in_threshold_band() -> None:
    candidate = company(name="星澜智造科技有限公司")

    scored = dedup.score_company(
        name="星澜智造科技有限公司A", uscc=None, candidate=candidate
    )

    assert scored is not None
    assert scored.matched_on == "name_fuzzy"
    assert 95 <= scored.score < 100


def test_company_unrelated_name_returns_none() -> None:
    candidate = company(name="星澜智造科技有限公司")

    assert dedup.score_company(name="海川物流有限公司", uscc=None, candidate=candidate) is None


def test_company_empty_fields_never_match() -> None:
    candidate = company(name="星澜智造科技有限公司")
    candidate.uscc = None

    assert dedup.score_company(name=None, uscc=None, candidate=candidate) is None
    assert dedup.score_company(name="   ", uscc="   ", candidate=candidate) is None

    blank = company(name="", uscc="")
    assert dedup.score_company(name="", uscc="", candidate=blank) is None


def test_contact_mobile_exact_match_scores_100() -> None:
    candidate = contact(mobile="13800000001")

    scored = dedup.score_contact(
        name="别的名字",
        mobile="138 0000 0001",
        email=None,
        company_id=OTHER_COMPANY_ID,
        candidate=candidate,
    )

    assert scored is not None
    assert scored.score == 100
    assert scored.matched_on == "mobile"
    assert scored.entity == "contact"


def test_contact_email_exact_match_scores_100() -> None:
    candidate = contact(email="chen.yining@example-fictional.test")

    scored = dedup.score_contact(
        name=None,
        mobile=None,
        email="Chen.Yining@Example-Fictional.Test",
        company_id=OTHER_COMPANY_ID,
        candidate=candidate,
    )

    assert scored is not None
    assert scored.score == 100
    assert scored.matched_on == "email"


def test_contact_same_name_in_same_company_scores_96() -> None:
    candidate = contact(name="陈以宁", company_id=COMPANY_ID)

    same_company = dedup.score_contact(
        name="  陈以宁  ",
        mobile=None,
        email=None,
        company_id=COMPANY_ID,
        candidate=candidate,
    )
    other_company = dedup.score_contact(
        name="  陈以宁  ",
        mobile=None,
        email=None,
        company_id=OTHER_COMPANY_ID,
        candidate=candidate,
    )

    assert same_company is not None
    assert same_company.score == 96
    assert same_company.matched_on == "name_in_company"
    assert other_company is None


def test_contact_empty_fields_never_match() -> None:
    candidate = contact(name="陈以宁", mobile=None, email=None)

    assert (
        dedup.score_contact(
            name=None, mobile=None, email=None, company_id=COMPANY_ID, candidate=candidate
        )
        is None
    )
    assert (
        dedup.score_contact(
            name="陈以宁", mobile=None, email=None, company_id=COMPANY_ID, candidate=candidate
        )
        is not None
    )


def test_threshold_boundary_94_is_not_a_duplicate_95_is() -> None:
    assert dedup.DUPLICATE_THRESHOLD == 95
    assert dedup.is_duplicate(0) is False
    assert dedup.is_duplicate(94) is False
    assert dedup.is_duplicate(95) is True
    assert dedup.is_duplicate(96) is True
    assert dedup.is_duplicate(100) is True


def test_candidate_details_have_stable_shape() -> None:
    candidate = dedup.DuplicateCandidate(
        entity="company",
        id=uuid.uuid4(),
        name="星澜智造科技有限公司",
        score=96,
        matched_on="name_fuzzy",
    )

    details = dedup.build_duplicate_details("company", [candidate])

    assert details["entity"] == "company"
    assert details["threshold"] == 95
    assert "ignore_duplicates" in details["hint"]
    assert len(details["candidates"]) == 1
    first = details["candidates"][0]
    assert set(first) == {"entity", "id", "name", "score", "matched_on"}
    assert first["entity"] == "company"
    assert first["id"] == str(candidate.id)
    assert first["score"] == 96
    assert first["matched_on"] == "name_fuzzy"

    with pytest.raises(ApiError) as caught:
        dedup._raise_duplicate("company", [candidate])
    assert caught.value.status_code == 409
    assert caught.value.code == CRM_CONVERT_DUPLICATE_FOUND
    assert caught.value.details == details
