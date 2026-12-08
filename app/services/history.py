"""Change-history recording.

Every object mutated by the conversion is reported through record_change().
The baseline implementation appends to crm_change_log so that the behaviour is
observable and testable today. When the shared CRM change-history service is
merged, call set_recorder() with its adapter; setting CRM_HISTORY_STUB=1 (or
calling set_recorder(null_recorder)) installs the no-op stub requested while
that dependency is missing.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from app.models import ChangeLog

Recorder = Callable[..., None]


def record_change(
    session: Session,
    *,
    org_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID,
    action: str,
    actor_user_id: uuid.UUID | None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    """Persist one change-history row inside the caller transaction."""

    session.add(
        ChangeLog(
            org_id=org_id,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            actor_user_id=actor_user_id,
            changes={"before": before or {}, "after": after or {}},
        )
    )
    session.flush()


def null_recorder(
    session: Session,
    *,
    org_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID,
    action: str,
    actor_user_id: uuid.UUID | None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    """No-op stub used until the change-history dependency is merged."""

    return None


_recorder: Recorder = null_recorder if os.environ.get("CRM_HISTORY_STUB") == "1" else record_change


def get_recorder() -> Recorder:
    return _recorder


def set_recorder(recorder: Recorder) -> None:
    global _recorder
    _recorder = recorder
