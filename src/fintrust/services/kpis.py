"""Business KPIs for the fraud-operations function, computed from cases, runs, reviews and audit events.

Definitions are documented in docs/BUSINESS_KPIS.md.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from statistics import mean, median
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from fintrust.config import get_settings
from fintrust.domain.schemas import CaseStatus
from fintrust.persistence.db import AuditEvent, CaseRecord, InvestigationRun, ReviewRecord, utcnow


def _naive(dt: datetime) -> datetime:
    return dt.replace(tzinfo=None)


def _hours(a: datetime, b: datetime) -> float:
    return (_naive(b) - _naive(a)).total_seconds() / 3600


def _r(x: float | None, n: int = 2) -> float | None:
    return None if x is None else round(x, n)


def compute_kpis(db: Session, now: datetime | None = None) -> dict[str, Any]:
    s = get_settings()
    now = now or utcnow()
    sla = {"HIGH": s.sla_hours_high, "MEDIUM": s.sla_hours_medium, "LOW": s.sla_hours_low}
    cases = db.execute(select(CaseRecord)).scalars().all()
    reviews = {r.case_id: r for r in db.execute(select(ReviewRecord)).scalars()}
    primary = {r.case_id: r.report for r in db.execute(select(InvestigationRun).where(InvestigationRun.is_primary == 1)).scalars()}
    marks: dict[str, dict[str, datetime]] = {}
    for ev in db.execute(
        select(AuditEvent).where(AuditEvent.action.in_(["CASE_CREATED", "HUMAN_REVIEW_PENDING"])).order_by(AuditEvent.seq)
    ).scalars():
        marks.setdefault(ev.case_id or "", {}).setdefault(ev.action, ev.created_at)

    prep_seconds = [
        (_naive(m["HUMAN_REVIEW_PENDING"]) - _naive(m["CASE_CREATED"])).total_seconds()
        for m in marks.values()
        if "CASE_CREATED" in m and "HUMAN_REVIEW_PENDING" in m
    ]
    pending = [c for c in cases if c.status == CaseStatus.PENDING_HUMAN_REVIEW.value]
    ages = [_hours(c.created_at, now) for c in pending]
    breaches_open = sum(1 for c in pending if _hours(c.created_at, now) > sla.get(c.review_priority or "LOW", s.sla_hours_low))
    decided = [(c, reviews[c.case_id]) for c in cases if c.case_id in reviews]
    decision_hours = [_hours(c.created_at, r.decided_at) for c, r in decided]
    within_sla = [h <= sla.get(c.review_priority or "LOW", s.sla_hours_low) for (c, _), h in zip(decided, decision_hours, strict=True)]
    approved = sum(1 for _, r in decided if r.decision == "APPROVE")
    reports = list(primary.values())
    abstained = sum(1 for r in reports if r.get("policy", {}).get("abstained"))
    degraded = sum(1 for r in reports if r.get("evidence", {}).get("unavailable_sources"))
    avg_prep_min = mean(prep_seconds) / 60 if prep_seconds else None
    saved_per_case = s.manual_prep_baseline_minutes - (avg_prep_min or 0) if prep_seconds else None

    return {
        "generated_at": now.isoformat(),
        "volume": {
            "cases_total": len(cases),
            "by_status": dict(Counter(c.status for c in cases)),
            "by_priority": dict(Counter(c.review_priority for c in cases if c.review_priority)),
            "by_route_recommended": dict(Counter(c.recommended_route for c in cases if c.recommended_route)),
        },
        "efficiency": {
            "ai_preparation_seconds_avg": _r(mean(prep_seconds)) if prep_seconds else None,
            "ai_preparation_seconds_p50": _r(median(prep_seconds)) if prep_seconds else None,
            "manual_preparation_baseline_minutes": s.manual_prep_baseline_minutes,
            "analyst_minutes_saved_per_case": _r(saved_per_case, 1),
            "analyst_hours_saved_total": _r((saved_per_case or 0) * len(prep_seconds) / 60, 1),
        },
        "queue": {
            "pending_human_review": len(pending),
            "oldest_pending_hours": _r(max(ages)) if ages else None,
            "avg_pending_age_hours": _r(mean(ages)) if ages else None,
            "open_sla_breaches": breaches_open,
            "queued_for_worker": sum(1 for c in cases if c.status == CaseStatus.QUEUED.value),
        },
        "decisions": {
            "decided_total": len(decided),
            "avg_time_to_decision_hours": _r(mean(decision_hours)) if decision_hours else None,
            "sla_attainment_rate": _r(sum(within_sla) / len(within_sla), 3) if within_sla else None,
            "recommendation_acceptance_rate": _r(approved / len(decided), 3) if decided else None,
            "analyst_reroute_rate": _r((len(decided) - approved) / len(decided), 3) if decided else None,
        },
        "quality_and_safety": {
            "policy_abstention_rate": _r(abstained / len(reports), 3) if reports else None,
            "degraded_evidence_rate": _r(degraded / len(reports), 3) if reports else None,
            "investigation_failures": sum(1 for c in cases if c.status == CaseStatus.INVESTIGATION_FAILED.value),
            "automated_actions_taken": 0,
            "cases_closed_without_human_decision": sum(1 for c in cases if c.status.startswith("CLOSED") and c.case_id not in reviews),
        },
        "sla_targets_hours": sla,
    }
