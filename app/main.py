"""FastAPI application factory for the lead conversion service."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.crm_leads import router as crm_router
from app.errors import ApiError

logger = logging.getLogger("clawhunt.crm")


def create_app() -> FastAPI:
    app = FastAPI(
        title="CRM lead conversion",
        version="1.0.0",
        description="POST /api/crm/leads/{id}/convert - one-transaction lead conversion",
    )
    app.include_router(crm_router)

    @app.exception_handler(ApiError)
    async def _handle_api_error(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.to_body())

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "code": "INTERNAL_ERROR",
                "message": "Unexpected error; the transaction was rolled back",
                "details": {},
            },
        )

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
