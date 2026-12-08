"""HTTP routes for CRM lead conversion."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import ConvertRequest, ConvertResponse
from app.security import Principal, get_principal
from app.services.lead_convert import LeadConversionService

router = APIRouter(prefix="/api/crm/leads", tags=["crm"])


@router.post("/{lead_id}/convert", response_model=ConvertResponse)
def convert_lead(
    lead_id: uuid.UUID,
    payload: ConvertRequest,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_db),
) -> ConvertResponse:
    """Convert one qualified lead into company + contact + opportunity.

    The whole conversion is one transaction; see LeadConversionService.
    """

    service = LeadConversionService(session)
    result = service.convert(lead_id, payload.to_command(), principal.to_actor())
    return ConvertResponse.model_validate(result.as_body())
