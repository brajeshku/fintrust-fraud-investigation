"""Case service: orchestrates validation/authorisation, case persistence, runtime execution,
the enforced human-review gate and audit events. This is the ONLY component allowed to close a case."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from fintrust.domain.schemas import (
    CaseCustomerView,
    CaseStatus,
    ComplaintIn,
    InvestigationReport,
    ReviewDecisionIn,
    ReviewOut,
)
from fintrust.persistence.db import AuditEvent, CaseRecord, InvestigationRun, ReviewRecord, append_audit, utcnow
from fintrust.runtimes.base import HumanGateError, InvestigationRuntime
from fintrust.security.auth import Principal, Role

log = logging.getLogger(__name__)

RuntimeResolver = Any  # Callable[[str], InvestigationRuntime]


class ServiceError(Exception):
    status_code = 400

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        if status_code:
            self.status_code = status_code


class NotFound(ServiceError):
    status_code = 404


class Forbidden(ServiceError):
    status_code = 403


class Conflict(ServiceError):
    status_code = 409


class CaseService:
    def __init__(
        self, db: Session, resolve_runtime: RuntimeResolver, default_runtime: str = "langgraph", outages: set[str] | None = None
    ) -> None:
        self.db = db
        self.resolve_runtime = resolve_runtime
        self.default_runtime = default_runtime
        self.outages = outages

    # ------------------------------------------------------------- helpers
    def _get(self, case_id: str) -> CaseRecord:
        rec = self.db.get(CaseRecord, case_id)
        if rec is None:
            raise NotFound(f"Case {case_id} not found")
        return rec

    def _authorize_view(self, rec: CaseRecord, p: Principal) -> None:
        if p.role == Role.CUSTOMER and rec.customer_id != p.customer_id:
            # Return 404 rather than 403 to avoid confirming another customer's case exists.
            raise NotFound(f"Case {rec.case_id} not found")

    def _audit(self, p: Principal, action: str, case_id: str | None, **details: Any) -> AuditEvent:
        return append_audit(self.db, actor=p.user_id, role=p.role.value, action=action, case_id=case_id, details=details)

    def _new_case_id(self) -> str:
        return f"BFS-FRD-{uuid.uuid4().int % 10**8:08d}"

    # ------------------------------------------------------------- workflow steps 1-7
    def submit(self, complaint: ComplaintIn, p: Principal, enqueue: bool = False) -> tuple[CaseRecord, InvestigationReport | None]:
        """Create the case. ``enqueue=False`` investigates inline; ``True`` queues it for the worker (async mode)."""
        if p.role == Role.CUSTOMER and complaint.customer_id != p.customer_id:
            self._audit(p, "ACCESS_DENIED", complaint.case_id, reason="customer_id mismatch on submission")
            self.db.commit()
            raise Forbidden("Customers may only raise disputes for their own customer ID")
        if p.role not in {Role.CUSTOMER, Role.ANALYST, Role.ADMIN}:
            raise Forbidden("Role not permitted to submit complaints")
        case_id = complaint.case_id or self._new_case_id()
        if self.db.get(CaseRecord, case_id) is not None:
            raise Conflict(f"Case {case_id} already exists")
        runtime_name = complaint.runtime or self.default_runtime
        rec = CaseRecord(
            case_id=case_id,
            customer_id=complaint.customer_id,
            transaction_id=complaint.transaction_id,
            allegation_type=complaint.allegation_type.value,
            status=CaseStatus.SUBMITTED.value,
            runtime=runtime_name,
            complaint=complaint.model_dump(mode="json", exclude={"runtime"}),
            created_by=p.user_id,
        )
        self.db.add(rec)
        self._audit(
            p, "CASE_CREATED", case_id, runtime=runtime_name, allegation_type=rec.allegation_type, transaction_id=rec.transaction_id
        )
        if enqueue:
            rec.status = CaseStatus.QUEUED.value
            self._audit(p, "INVESTIGATION_QUEUED", case_id, runtime=runtime_name)
            self.db.commit()
            return rec, None
        self.db.commit()
        report = self._run_investigation(rec, runtime_name, p, primary=True)
        return rec, report

    def _run_investigation(self, rec: CaseRecord, runtime_name: str, p: Principal, primary: bool) -> InvestigationReport | None:
        rt: InvestigationRuntime = self.resolve_runtime(runtime_name)
        complaint = ComplaintIn.model_validate(rec.complaint)
        if primary:
            rec.status = CaseStatus.INVESTIGATING.value
        self._audit(p, "INVESTIGATION_STARTED", rec.case_id, runtime=runtime_name, primary=primary)
        try:
            report = rt.investigate(rec.case_id, complaint, self.outages)
        except Exception as exc:
            log.exception("Investigation failed for %s", rec.case_id)
            if primary:
                rec.status = CaseStatus.INVESTIGATION_FAILED.value
            self._audit(p, "INVESTIGATION_FAILED", rec.case_id, runtime=runtime_name, error=type(exc).__name__)
            self.db.commit()
            return None
        for step in report.trace:
            self._audit(
                p,
                "AGENT_STEP",
                rec.case_id,
                runtime=runtime_name,
                agent=step.agent,
                tools_called=step.tools_called,
                status=step.status,
                detail=step.detail,
            )
        self._audit(
            p,
            "EVIDENCE_COLLECTED",
            rec.case_id,
            runtime=runtime_name,
            evidence_ids=report.evidence.evidence_ids,
            source_ids=report.evidence.source_ids,
            unavailable_sources=report.evidence.unavailable_sources,
            policy_citations=[c.chunk_id for c in report.policy.citations],
            policy_abstained=report.policy.abstained,
        )
        self.db.add(
            InvestigationRun(case_id=rec.case_id, runtime=runtime_name, is_primary=int(primary), report=report.model_dump(mode="json"))
        )
        self._audit(
            p,
            "RECOMMENDATION_GENERATED",
            rec.case_id,
            runtime=runtime_name,
            recommended_route=report.recommended_route.value,
            review_priority=report.review_priority.value,
            human_review_required=True,
            automated_actions_taken=[],
        )
        if primary:
            rec.status = CaseStatus.PENDING_HUMAN_REVIEW.value
            rec.review_priority = report.review_priority.value
            rec.recommended_route = report.recommended_route.value
            self._audit(p, "HUMAN_REVIEW_PENDING", rec.case_id, queue="fraud-analyst-review")
        self.db.commit()
        return report

    def compare_runtime(self, case_id: str, runtime_name: str, p: Principal) -> InvestigationReport:
        """Re-run the same case on another runtime for framework comparison (does not change routing)."""
        rec = self._get(case_id)
        if runtime_name == rec.runtime:
            raise Conflict("Comparison runtime must differ from the case's primary runtime")
        report = self._run_investigation(rec, runtime_name, p, primary=False)
        if report is None:
            raise ServiceError("Comparison investigation failed", 502)
        return report

    # ------------------------------------------------------------- step 7-8: human gate
    def review(self, case_id: str, body: ReviewDecisionIn, p: Principal) -> ReviewOut:
        if p.role != Role.ANALYST:
            self._audit(p, "ACCESS_DENIED", case_id, reason="non-analyst attempted disposition")
            self.db.commit()
            raise Forbidden("Only an authorised fraud analyst may record a disposition")
        rec = self._get(case_id)
        if rec.status != CaseStatus.PENDING_HUMAN_REVIEW.value:
            raise Conflict(f"Case {case_id} is not awaiting human review (status={rec.status})")
        if rec.created_by == p.user_id:
            self._audit(p, "ACCESS_DENIED", case_id, reason="segregation of duties: analyst created this case")
            self.db.commit()
            raise Forbidden("Segregation of duties: the submitting analyst cannot review the same case")
        decided_at = utcnow()
        decision = {
            "analyst_id": p.user_id,
            "analyst_role": p.role.value,
            "decision": body.decision,
            "rationale": body.rationale,
            "final_route": body.final_route.value if body.final_route else None,
            "decided_at": decided_at.isoformat(),
        }
        rt = self.resolve_runtime(rec.runtime)
        try:
            routing = rt.resume(case_id, decision)
        except HumanGateError as exc:
            raise Conflict(str(exc)) from exc
        ev1 = self._audit(
            p,
            "HUMAN_DECISION_RECORDED",
            case_id,
            decision=routing["decision"],
            rationale=routing["rationale"],
            recommended_route=routing["recommended_route"],
            final_route=routing["final_route"],
            decided_at=routing["decided_at"],
        )
        rec.status = (CaseStatus.CLOSED_APPROVED if body.decision == "APPROVE" else CaseStatus.CLOSED_REROUTED).value
        rec.final_route = routing["final_route"]
        ev2 = self._audit(
            p,
            "CASE_ROUTED",
            case_id,
            final_route=rec.final_route,
            status=rec.status,
            note="Routing only. No refund, freeze or fraud classification performed by the system.",
        )
        review = ReviewRecord(
            case_id=case_id,
            analyst_id=p.user_id,
            decision=body.decision,
            rationale=routing["rationale"],
            recommended_route=routing["recommended_route"],
            final_route=routing["final_route"],
            decided_at=decided_at,
            audit_event_ids=[ev1.event_id, ev2.event_id],
        )
        self.db.add(review)
        self.db.commit()
        return ReviewOut(
            case_id=case_id,
            analyst_id=review.analyst_id,
            decision=review.decision,
            rationale=review.rationale,
            recommended_route=review.recommended_route,
            final_route=review.final_route,
            decided_at=review.decided_at,
            audit_event_ids=review.audit_event_ids,
        )

    # ------------------------------------------------------------- read models
    def customer_view(self, rec: CaseRecord) -> CaseCustomerView:
        msgs = {
            CaseStatus.QUEUED.value: "Your dispute has been received and is being prepared for review.",
            CaseStatus.INVESTIGATING.value: "Your dispute has been received and is being prepared for review.",
            CaseStatus.PENDING_HUMAN_REVIEW.value: "Your dispute is being reviewed by a FinTrust fraud analyst.",
            CaseStatus.CLOSED_APPROVED.value: "An analyst has reviewed your dispute and routed it for resolution.",
            CaseStatus.CLOSED_REROUTED.value: "An analyst has reviewed your dispute and routed it for resolution.",
            CaseStatus.INVESTIGATION_FAILED.value: "We could not complete automated preparation; an analyst will follow up.",
        }
        return CaseCustomerView(
            case_id=rec.case_id,
            status=CaseStatus(rec.status),
            allegation_type=rec.allegation_type,
            created_at=rec.created_at,
            updated_at=rec.updated_at,
            message=msgs.get(rec.status, "Your dispute has been received."),
        )

    def get_case(self, case_id: str, p: Principal) -> dict[str, Any]:
        rec = self._get(case_id)
        self._authorize_view(rec, p)
        if p.role == Role.CUSTOMER:
            return self.customer_view(rec).model_dump(mode="json")
        self._audit(p, "CASE_VIEWED", case_id)
        self.db.commit()
        runs = (
            self.db.execute(select(InvestigationRun).where(InvestigationRun.case_id == case_id).order_by(InvestigationRun.id))
            .scalars()
            .all()
        )
        review = self.db.get(ReviewRecord, case_id)
        return {
            "case_id": rec.case_id,
            "customer_id": rec.customer_id,
            "transaction_id": rec.transaction_id,
            "allegation_type": rec.allegation_type,
            "status": rec.status,
            "runtime": rec.runtime,
            "review_priority": rec.review_priority,
            "recommended_route": rec.recommended_route,
            "final_route": rec.final_route,
            "created_by": rec.created_by,
            "created_at": rec.created_at,
            "updated_at": rec.updated_at,
            "report": next((r.report for r in runs if r.is_primary), None),
            "comparison_runs": [{"runtime": r.runtime, "created_at": r.created_at, "report": r.report} for r in runs if not r.is_primary],
            "review": None
            if review is None
            else {
                "analyst_id": review.analyst_id,
                "decision": review.decision,
                "rationale": review.rationale,
                "recommended_route": review.recommended_route,
                "final_route": review.final_route,
                "decided_at": review.decided_at,
                "audit_event_ids": review.audit_event_ids,
            },
        }

    def list_cases(self, p: Principal, status: str | None = None) -> list[dict[str, Any]]:
        q = select(CaseRecord).order_by(CaseRecord.created_at.desc())
        if p.role == Role.CUSTOMER:
            q = q.where(CaseRecord.customer_id == p.customer_id)
        if status:
            q = q.where(CaseRecord.status == status)
        rows = self.db.execute(q).scalars().all()
        if p.role == Role.CUSTOMER:
            return [self.customer_view(r).model_dump(mode="json") for r in rows]
        return [
            {
                "case_id": r.case_id,
                "customer_id": r.customer_id,
                "status": r.status,
                "runtime": r.runtime,
                "review_priority": r.review_priority,
                "recommended_route": r.recommended_route,
                "final_route": r.final_route,
                "created_at": r.created_at,
            }
            for r in rows
        ]

    def audit_for_case(self, case_id: str) -> list[AuditEvent]:
        self._get(case_id)
        return list(self.db.execute(select(AuditEvent).where(AuditEvent.case_id == case_id).order_by(AuditEvent.seq)).scalars())
