"""FastAPI application: FinTrust case-management and investigation API."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse

from fintrust import __version__
from fintrust.api.routes import audit, auth, cases, metrics
from fintrust.config import get_settings
from fintrust.rag.policy_index import get_policy_index
from fintrust.services.case_service import ServiceError
from fintrust.tools.evidence import APPROVED_TOOLS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)


API_DESCRIPTION = """
AI-assisted fraud investigation and dispute resolution for **FinTrust Bank** (training system, synthetic data only).

AI agents extract complaint facts, gather read-only evidence, retrieve cited policy and **recommend** a review route.
**An authorised fraud analyst makes every consequential decision**; the system never refunds, freezes or decides fraud.

### Try it in Swagger
1. Click **Authorize** and log in with a demo user (client id/secret are not needed):

| Role | Username | Password |
|---|---|---|
| Customer | `cust1024` | `Customer@1024` |
| Fraud analyst | `analyst.priya` | `Analyst@123` |
| Second analyst | `analyst.arjun` | `Analyst@456` |
| Auditor | `auditor.meera` | `Auditor@123` |

2. `POST /api/v1/cases` with the pre-filled example (reference case: Rs 45,000 card payment, TXN-98765).
3. `GET /api/v1/cases/{case_id}` to read the report, evidence and policy citations.
4. As an analyst, `POST /api/v1/cases/{case_id}/review` to approve or reject the recommended route.
5. As the auditor, `GET /api/v1/audit/verify` to check the tamper-evident audit chain, and `POST /api/v1/audit/anchors` to anchor it.
6. `GET /api/v1/metrics/kpis` for business KPIs (time saved, queue age, SLA attainment).
"""

OPENAPI_TAGS = [
    {"name": "auth", "description": "JWT login. `/auth/oauth2/token` is the OAuth2 password flow used by the Authorize button."},
    {
        "name": "cases",
        "description": "Dispute intake, AI investigation (LangGraph or Google ADK), runtime comparison and the human approval gate.",
    },
    {"name": "audit", "description": "Append-only, hash-chained audit events, chain verification and signed external anchors."},
    {"name": "metrics", "description": "Business KPIs for fraud operations (analyst, auditor, admin)."},
    {"name": "ops", "description": "Health and operational probes."},
]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    worker = None
    if s.processing_mode == "async" and s.embedded_worker:
        from fintrust.services.worker import build_worker

        worker = build_worker()
        worker.start(s.worker_poll_seconds)
    yield
    if worker:
        worker.stop()


def create_app() -> FastAPI:
    app = FastAPI(
        lifespan=lifespan,
        title="FinTrust Bank - Fraud Investigation & Dispute Resolution API",
        version=__version__,
        description=API_DESCRIPTION,
        openapi_tags=OPENAPI_TAGS,
        contact={"name": "Brajesh Kumar", "url": "https://github.com/brajeshku/fintrust-fraud-investigation"},
        license_info={"name": "Training use - synthetic data only"},
        swagger_ui_parameters={
            "persistAuthorization": True,
            "displayRequestDuration": True,
            "tryItOutEnabled": True,
            "docExpansion": "list",
        },
    )

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/docs")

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

    @app.get("/health", tags=["ops"], summary="Liveness and configuration probe (no auth)")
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
            "processing_mode": s.processing_mode,
            "policy_retrieval": get_policy_index().method,
        }

    for r in (auth.router, cases.router, audit.router, metrics.router):
        app.include_router(r, prefix="/api/v1")
    return app


app = create_app()
