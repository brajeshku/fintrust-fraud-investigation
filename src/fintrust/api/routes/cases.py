from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response, status

from fintrust.api.deps import get_service, require_roles
from fintrust.config import get_settings
from fintrust.domain.schemas import AuditEventOut, CaseStatus, ComplaintIn, ReviewDecisionIn, ReviewOut
from fintrust.security.auth import Principal, Role
from fintrust.services.case_service import CaseService

router = APIRouter(prefix="/cases", tags=["cases"])

AUTH_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Missing or invalid bearer token"},
    403: {"description": "Role not permitted for this operation"},
}

ANY_ROLE = (Role.CUSTOMER, Role.ANALYST, Role.AUDITOR, Role.ADMIN)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Submit a dispute and run the AI investigation",
    responses={
        **AUTH_ERRORS,
        202: {"description": "Accepted and queued for the investigation worker (FINTRUST_PROCESSING_MODE=async)"},
        422: {"description": "Validation failed (strict schema)"},
    },
)
def submit_complaint(
    body: ComplaintIn,
    response: Response,
    p: Principal = Depends(require_roles(Role.CUSTOMER, Role.ANALYST, Role.ADMIN)),
    svc: CaseService = Depends(get_service),
) -> dict[str, Any]:
    """Workflow steps 1-7: validate, create the case, run the selected runtime, pause for human review.

    In async mode the case is queued (202) and the worker runs the investigation; poll `GET /cases/{case_id}`."""
    queued = get_settings().processing_mode == "async"
    rec, report = svc.submit(body, p, enqueue=queued)
    if queued:
        response.status_code = status.HTTP_202_ACCEPTED
    out: dict[str, Any] = {"case_id": rec.case_id, "status": rec.status, "runtime": rec.runtime}
    if p.role != Role.CUSTOMER and report is not None:
        out |= {"recommended_route": report.recommended_route, "review_priority": report.review_priority, "human_review_required": True}
    else:
        out["message"] = svc.customer_view(rec).message
    return out


@router.get("", summary="List cases visible to the caller (customers see only their own)", responses=AUTH_ERRORS)
def list_cases(
    status_filter: CaseStatus | None = Query(None, alias="status"),
    p: Principal = Depends(require_roles(*ANY_ROLE)),
    svc: CaseService = Depends(get_service),
) -> list[dict[str, Any]]:
    return svc.list_cases(p, status_filter.value if status_filter else None)


@router.get("/review-queue", summary="Analyst queue: cases awaiting human review", responses=AUTH_ERRORS)
def review_queue(p: Principal = Depends(require_roles(Role.ANALYST)), svc: CaseService = Depends(get_service)) -> list[dict[str, Any]]:
    rows = svc.list_cases(p, CaseStatus.PENDING_HUMAN_REVIEW.value)
    order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    return sorted(rows, key=lambda r: order.get(r["review_priority"] or "LOW", 3))


@router.get(
    "/{case_id}",
    summary="Case detail with investigation report, evidence and citations",
    responses={**AUTH_ERRORS, 404: {"description": "Case not found"}},
)
def get_case(case_id: str, p: Principal = Depends(require_roles(*ANY_ROLE)), svc: CaseService = Depends(get_service)) -> dict[str, Any]:
    return svc.get_case(case_id, p)


@router.post(
    "/{case_id}/comparisons",
    summary="Re-run the case on the other runtime (LangGraph vs Google ADK) for comparison",
    responses={**AUTH_ERRORS, 404: {"description": "Case not found"}},
)
def compare_runtime(
    case_id: str,
    runtime: Literal["langgraph", "adk"],
    p: Principal = Depends(require_roles(Role.ANALYST, Role.ADMIN)),
    svc: CaseService = Depends(get_service),
) -> dict[str, Any]:
    report = svc.compare_runtime(case_id, runtime, p)
    return {"case_id": case_id, "runtime": runtime, "report": report.model_dump(mode="json")}


@router.post(
    "/{case_id}/review",
    response_model=ReviewOut,
    summary="Human approval gate: analyst approves or rejects the recommended route",
    responses={
        **AUTH_ERRORS,
        404: {"description": "Case not found"},
        409: {"description": "Case not awaiting review, or self-review attempted"},
    },
)
def record_review(
    case_id: str, body: ReviewDecisionIn, p: Principal = Depends(require_roles(Role.ANALYST)), svc: CaseService = Depends(get_service)
) -> ReviewOut:
    """Mandatory human decision gate (step 7-8). Only analysts; rationale required."""
    return svc.review(case_id, body, p)


@router.get("/{case_id}/audit", response_model=list[AuditEventOut], summary="Append-only audit trail for a case", responses=AUTH_ERRORS)
def case_audit(
    case_id: str, p: Principal = Depends(require_roles(Role.ANALYST, Role.AUDITOR, Role.ADMIN)), svc: CaseService = Depends(get_service)
) -> list[AuditEventOut]:
    return [AuditEventOut.model_validate(e, from_attributes=True) for e in svc.audit_for_case(case_id)]
