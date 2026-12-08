"""Domain errors shared by the HTTP layer and the conversion service."""

from __future__ import annotations

from typing import Any


class ApiError(Exception):
    """An error that maps to a stable JSON body and HTTP status code."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}

    def to_body(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


# Stable machine-readable codes agreed with the acceptance criteria.
CRM_LEAD_NOT_FOUND = "CRM_LEAD_NOT_FOUND"
CRM_LEAD_NOT_QUALIFIED = "CRM_LEAD_NOT_QUALIFIED"
CRM_LEAD_ALREADY_CONVERTED = "CRM_LEAD_ALREADY_CONVERTED"
CRM_CONVERT_DUPLICATE_FOUND = "CRM_CONVERT_DUPLICATE_FOUND"
CRM_CONTACT_COMPANY_MISMATCH = "CRM_CONTACT_COMPANY_MISMATCH"
CRM_OPPORTUNITY_OWNER_REQUIRED = "CRM_OPPORTUNITY_OWNER_REQUIRED"
CRM_FORBIDDEN = "CRM_FORBIDDEN"
CRM_UNAUTHENTICATED = "CRM_UNAUTHENTICATED"
CRM_INVALID_ARGUMENT = "CRM_INVALID_ARGUMENT"
