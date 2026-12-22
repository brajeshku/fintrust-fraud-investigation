"""FastAPI application: FinTrust case-management and investigation API."""

from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from fintrust import __version__
from fintrust.api.routes import audit, auth, cases
from fintrust.config import get_settings
from fintrust.rag.policy_index import get_policy_index
from fintrust.services.case_service import ServiceError
from fintrust.tools.evidence import APPROVED_TOOLS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)


def create_app() -> FastAPI:
    app = FastAPI(
        title="FinTrust Bank - Fraud Investigation & Dispute Resolution API",
        version=__version__,
        description="Training system on synthetic data. AI prepares evidence and recommends a review route; "
        "an authorised analyst makes every consequential decision.",
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        resp = await call_next(request)
        resp.headers.update(
            {
                "X-Request-ID": rid,
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-store",
            }
        )
        return resp

    @app.exception_handler(ServiceError)
    async def service_error(_: Request, exc: ServiceError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        errs = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errs})

    @app.get("/health", tags=["ops"])
    def health() -> dict[str, object]:
        s = get_settings()
        return {
            "status": "ok",
            "version": __version__,
            "default_runtime": s.default_runtime,
            "runtimes": ["langgraph", "adk"],
            "llm_provider": s.llm_provider,
            "approved_tools": list(APPROVED_TOOLS),
            "policy_chunks": len(get_policy_index().chunks),
            "simulated_outages": sorted(s.outage_set),
        }

    for r in (auth.router, cases.router, audit.router):
        app.include_router(r, prefix="/api/v1")
    return app


app = create_app()
