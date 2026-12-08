# CRM lead conversion service (ticket 2927)

One-transaction conversion of a qualified CRM lead into a member company, a
contact and an investment opportunity:

    POST /api/crm/leads/{id}/convert

Stack: Python 3.11, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16. No external
telemetry or third-party SDK that ships data outside the deployment; all
configuration is read from environment variables.

All data in this repository is fictional.

## Layout

    app/config.py            environment settings (DATABASE_URL)
    app/db.py                engine / session wiring, get_db dependency
    app/models.py            crm_company, crm_contact, crm_lead, crm_opportunity,
                             crm_interaction, crm_change_log
    app/schemas.py           request/response models and validation
    app/security.py          identity + permission adapter (S2-IAM stub)
    app/errors.py            stable error codes
    app/api/crm_leads.py     HTTP route
    app/services/lead_convert.py   the conversion service and transaction
    app/services/dedup.py    company/contact duplicate scoring
    app/services/history.py  record_change (baseline recorder + no-op stub)
    alembic/                 migration 0001_initial
    tests/                   pytest suite: real PostgreSQL 16 + offline scoring subset
    requirements-dev.txt     pinned test stack (pytest, httpx)
    scripts/demo_convert.py  end-to-end demo against a migrated database

## Configuration

| Variable | Required | Meaning |
| --- | --- | --- |
| DATABASE_URL | yes | SQLAlchemy URL, e.g. postgresql+psycopg://USER:PASSWORD@HOST:PORT/DB |
| SQL_ECHO | no | set to 1 to echo SQL |
| CRM_HISTORY_STUB | no | set to 1 to install the no-op change-history recorder |

Secrets are never stored in the repository; nothing has a built-in default host
or password.

## Migrations and run

    python -m alembic upgrade head
    python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

Health check: GET /healthz -> {"status": "ok"}. OpenAPI is served at /docs.

## Request

| Field | Type | Notes |
| --- | --- | --- |
| company | object | either existing_company_id, or name + uscc + industry_code + site_id |
| company.existing_company_id | uuid | reuse an existing company |
| company.name | string | create a company (lifecycle_status=prospect) |
| company.uscc | string(18) | unified social credit code, upper-case alphanumeric |
| company.industry_code | string | optional |
| company.site_id | uuid | optional, defaults to the lead site |
| contact | object | either existing_contact_id, or name + mobile + email + title |
| contact.existing_contact_id | uuid | reuse an existing contact |
| contact.name | string | create a contact |
| contact.mobile / email / title | string | optional for creation |
| opportunity | object | required |
| opportunity.name | string | required, 1..200 chars |
| opportunity.expected_first_year_amount_fen | int | required, >= 0, integer fen |
| opportunity.membership_tier | string | optional |
| opportunity.space_requirement | string | optional |
| opportunity.expected_close_date | date | optional, ISO date |
| opportunity.owner_user_id | uuid | optional, defaults to the lead owner |
| ignore_duplicates | bool | default false; true forces creation despite a >=95 candidate |

When company or contact is omitted (all fields null), the ids already matched on
the lead are reused; the lead company is the documented default.

Example:

    curl -X POST http://HOST:PORT/api/crm/leads/8c0c2d5e-0000-4000-8000-000000000001/convert \
      -H "Content-Type: application/json" \
      -H "X-User-Id: 11111111-1111-4111-8111-111111111111" \
      -H "X-Org-Id: 22222222-2222-4222-8222-222222222222" \
      -H "X-Permissions: crm.company.write,crm.opportunity.write" \
      -d '{
        "company": {"name": "星澜智造科技有限公司", "uscc": "91310115MA1K3XYZ12", "industry_code": "I65"},
        "contact": {"name": "陈以宁", "mobile": "13800000001", "email": "chen.yining@example-fictional.test", "title": "行政经理"},
        "opportunity": {"name": "2027 年度会员空间入驻", "expected_first_year_amount_fen": 128000000, "membership_tier": "premium", "space_requirement": "独立办公区 360 平方米，含 20 个工位", "expected_close_date": "2027-03-31"}
      }'

Response 200:

    {
      "company_id": "8de580dc-7e14-46f0-a401-d34cc8b6694a",
      "contact_id": "290f7bf7-3a07-4a31-902a-0a6f40328d25",
      "opportunity_id": "a93d3884-abd1-4893-8e92-de97c1d37480",
      "created": {"company": true, "contact": true}
    }

## Error codes

| HTTP | code | When |
| --- | --- | --- |
| 401 | CRM_UNAUTHENTICATED | X-User-Id / X-Org-Id missing or not a UUID |
| 403 | CRM_FORBIDDEN | caller is neither the lead owner nor crm.lead.assign, or lacks crm.company.write / crm.opportunity.write |
| 404 | CRM_LEAD_NOT_FOUND | lead id unknown in the caller organisation |
| 409 | CRM_LEAD_NOT_QUALIFIED | lead.status != qualified |
| 409 | CRM_CONVERT_DUPLICATE_FOUND | a company/contact candidate scores >= 95 and ignore_duplicates is false; details.candidates lists them |
| 409 | CRM_LEAD_ALREADY_CONVERTED | lead says converted but the conversion ids are missing |
| 422 | CRM_CONTACT_COMPANY_MISMATCH | selected contact belongs to another company |
| 422 | CRM_OPPORTUNITY_OWNER_REQUIRED | no opportunity owner and the lead has no owner |
| 422 | CRM_INVALID_ARGUMENT | referenced company/contact missing, or neither existing id nor new fields |
| 422 | request validation | malformed body (both existing id and name, bad uscc, negative amount) |
| 500 | INTERNAL_ERROR | unexpected failure; the transaction was rolled back |

## Rules implemented

* only status=qualified can be converted; converted leads replay idempotently;
* company/contact duplicate checks run before any insert; candidates at or above
  score 95 block the call with 409 unless ignore_duplicates=true
  (uscc exact = 100, normalised name exact = 98, name similarity >= 0.95 = 95..99;
  contact mobile exact = 100, email exact = 100, same name in the same company = 96);
* a reused contact must belong to the target company, otherwise 422;
* a new company is created with lifecycle_status=prospect; a reused company that
  is churned moves to signing, every other lifecycle status is left untouched;
* the opportunity gets lead_id, stage=discovery and the lead owner by default;
* the lead is updated to status=converted with company_id, contact_id,
  converted_opportunity_id and follow_up_due_at=NULL; existing interactions of the
  lead get opportunity_id back-filled;
* every mutation is reported through record_change().

## Transaction and idempotency

The entire conversion - lead lock, duplicate checks, company/contact creation,
opportunity creation, interaction back-fill and lead update - runs inside one
SQLAlchemy Session.begin() block. Any exception rolls the whole block back, so a
failure at the opportunity step leaves no company, no contact and an unchanged
lead (covered by tests/test_ac2_rollback.py).

The lead row is selected with FOR UPDATE. A converted lead short-circuits before
any write and returns the ids stored on the lead, so repeated or concurrent calls
produce exactly one opportunity (tests/test_ac4_idempotency.py).

## Integration points (mock / stub until the dependency tickets merge)

| Dependency | Current implementation | Where to swap |
| --- | --- | --- |
| S2-IAM identity, roles, data scope | app/security.py reads X-User-Id / X-Org-Id / X-Permissions from the trusted gateway | replace get_principal() with token introspection |
| CRM de-duplication service | app/services/dedup.py scores candidates locally | replace find_company_candidates / find_contact_candidates |
| CRM change history | app/services/history.py appends to crm_change_log, or the no-op stub when CRM_HISTORY_STUB=1 | call set_recorder() |
| Opportunity creation | module function create_opportunity() in app/services/lead_convert.py | replace it with the shared opportunity service adapter |

## Tests

Test stack: pytest 9.2.0 and httpx 0.29.0 (pinned in requirements-dev.txt, which
also pulls requirements.txt; the application itself needs no test dependency at
runtime).

The database suite runs against a real PostgreSQL 16 server; it creates the
database named by TEST_DB_NAME (default clawhunt_2927_test), applies alembic
upgrade head and truncates all tables before each test. There is deliberately no
SQLite fallback: transaction and row-locking behaviour must be exercised on
PostgreSQL.

    export TEST_DATABASE_URL="postgresql+psycopg://USER:PASSWORD@HOST:PORT/postgres"
    python -m pytest -q

A database named by TEST_DB_NAME is dropped and recreated by the suite, so point
TEST_DATABASE_URL at a disposable server or at a role allowed to create databases.

Offline subset (no PostgreSQL, no TEST_DATABASE_URL): tests/test_dedup_scoring.py
exercises only the pure scoring functions in app/services/dedup.py - uscc/name
scores, mobile/email scores, the 94-vs-95 threshold boundary and the 409
candidate payload shape.

    python -m pytest -q tests/test_dedup_scoring.py

Measured on the delivered tree: 12 passed in 0.04s (also passes when
TEST_DATABASE_URL points at an unreachable host, which proves the subset opens no
connection). The full suite is 30 passed (18 database + 12 offline).

Coverage:

* tests/test_ac1_conversion.py - three records exist, lead back-filled, interactions linked, reuse path;
* tests/test_ac2_rollback.py - failure injected in the opportunity step: company/contact absent, lead unchanged;
  retry with the same payload commits exactly one company/contact/opportunity and replays the same opportunity_id;
* tests/test_ac3_duplicates.py - 409 with candidate details at score >= 95, ignore_duplicates override;
* tests/test_ac4_idempotency.py - repeated call returns the same opportunity_id, one opportunity row;
* tests/test_convert_rules.py - qualified-only, 404, contact/company mismatch 422, permissions 403,
  churned -> signing, lead company default, contact duplicate, payload validation;
* tests/test_dedup_scoring.py - offline subset: scoring of uscc/name/mobile/email,
  threshold boundary 94 vs 95, candidate detail shape (no database).

## Known gaps / risks

* The IAM adapter trusts gateway headers; until S2-IAM is merged, the API must not
  be exposed without a gateway that strips and re-sets those headers.
* Duplicate scoring is local and deliberately simple (no phonetic or pinyin
  matching, no external registry lookup). The shared service may therefore return
  different scores; the 409 contract stays the same.
* Permission caching, audit retention and data-scope filtering beyond org_id are
  owned by the IAM and change-history tickets.
* Concurrency protection relies on SELECT ... FOR UPDATE on the lead row; a
  caller that writes the lead status through another path could still race.
