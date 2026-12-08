"""Authentication and authorisation adapter (S2-IAM stub).

The IAM ticket owns identity, roles and data scope. Until it is merged this
module exposes a deliberately small seam: the gateway is expected to have
already authenticated the caller and to forward

    X-User-Id:      the caller user id (UUID)
    X-Org-Id:       the caller organisation id (UUID)
    X-Permissions:  comma separated permission codes, e.g. "crm.lead.assign,crm.company.write"

Replace get_principal() with the real token introspection when S2-IAM lands;
nothing else in the conversion flow reads headers.
"""

from __future__ import annotations

import uuid

from fastapi import Header

from app.errors import CRM_UNAUTHENTICATED, ApiError
from app.services.lead_convert import Actor


class Principal:
    """The authenticated caller."""

    def __init__(
        self,
        user_id: uuid.UUID,
        org_id: uuid.UUID,
        permissions: frozenset[str],
        display_name: str | None = None,
    ) -> None:
        self.user_id = user_id
        self.org_id = org_id
        self.permissions = permissions
        self.display_name = display_name

    def to_actor(self) -> Actor:
        return Actor(user_id=self.user_id, org_id=self.org_id, permissions=self.permissions)


def _parse_uuid(raw: str, header: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except (ValueError, AttributeError, TypeError):
        raise ApiError(
            401, CRM_UNAUTHENTICATED, "{0} must be a UUID".format(header), {"header": header}
        )


def get_principal(
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
    x_permissions: str | None = Header(default=None, alias="X-Permissions"),
    x_display_name: str | None = Header(default=None, alias="X-Display-Name"),
) -> Principal:
    """Resolve the caller from trusted gateway headers (IAM integration point)."""

    if not x_user_id or not x_org_id:
        raise ApiError(
            401,
            CRM_UNAUTHENTICATED,
            "X-User-Id and X-Org-Id headers are required",
            {"headers": ["X-User-Id", "X-Org-Id"]},
        )
    permissions = frozenset(
        part.strip() for part in (x_permissions or "").split(",") if part.strip()
    )
    return Principal(
        user_id=_parse_uuid(x_user_id, "X-User-Id"),
        org_id=_parse_uuid(x_org_id, "X-Org-Id"),
        permissions=permissions,
        display_name=x_display_name,
    )
