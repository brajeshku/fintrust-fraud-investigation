"""Specialist agent logic shared by the LangGraph and Google ADK runtimes.

Each agent is a pure function over typed inputs so both orchestration frameworks execute *identical*
business logic and differ only in orchestration. No agent decides fraud, refunds or freezes.
"""

from __future__ import annotations

from datetime import datetime

from fintrust.config import get_settings
from fintrust.domain.schemas import (
    AllegationType,
    ComplaintIn,
    Indicator,
    IntakeResult,
    InvestigationReport,
    PolicyRetrieval,
    Priority,
    RationaleItem,
    ReviewRoute,
    RiskAssessment,
    ToolStatus,
    TraceStep,
    TransactionDeviceEvidence,
)
from fintrust.genai.intake import run_intake
from fintrust.tools import evidence as tools

DUPLICATE_WINDOW_SECONDS = 600


# ------------------------------------------------------------------ 1. Complaint intake
def intake_agent(complaint: ComplaintIn) -> tuple[IntakeResult, TraceStep]:
    r = run_intake(complaint)
    return r, TraceStep(agent="complaint_intake_agent", detail=f"method={r.extraction_method}; flags={r.validation_flags}")


# ------------------------------------------------------------------ 2. Transaction & device evidence
def transaction_device_agent(complaint: ComplaintIn, outages: set[str] | None = None) -> tuple[TransactionDeviceEvidence, TraceStep]:
    ev = TransactionDeviceEvidence()
    called = [tools.TRANSACTION_TOOL]
    txn = tools.get_transaction(complaint.transaction_id, complaint.customer_id, outages)
    device_id = None
    if txn.status == ToolStatus.OK:
        ev.transaction = txn.data
        ev.source_ids.append(txn.source_id or "")
        ev.evidence_ids.append(txn.evidence_id or "")
        # Card-present payments use a merchant terminal, not a customer device; recognition is not applicable.
        device_id = None if txn.data.get("card_present") else txn.data.get("device_id")
    else:
        ev.unavailable_sources.append(f"{tools.TRANSACTION_TOOL}:{txn.status.value}")

    called.append(tools.DEVICE_TOOL)
    dev = tools.get_device_auth_evidence(complaint.customer_id, complaint.transaction_id, device_id, outages)
    if dev.status == ToolStatus.OK:
        ev.device_recognized = dev.data["device_recognized"]
        ev.authentication_status = dev.data["authentication_status"]
        ev.login_events = dev.data["events"]
        ev.source_ids.append(dev.source_id or "")
        ev.evidence_ids.append(dev.evidence_id or "")
        ev.evidence_ids.extend(dev.data["event_ids"])
    else:
        ev.authentication_status = "UNAVAILABLE"
        ev.unavailable_sources.append(f"{tools.DEVICE_TOOL}:{dev.status.value}")
    status = "DEGRADED" if ev.unavailable_sources else "OK"
    return ev, TraceStep(
        agent="transaction_device_evidence_agent", tools_called=called, status=status, detail="; ".join(ev.unavailable_sources) or None
    )


# ------------------------------------------------------------------ 3. Risk indicators & history
def risk_history_agent(
    complaint: ComplaintIn, intake: IntakeResult, ev: TransactionDeviceEvidence, outages: set[str] | None = None
) -> tuple[RiskAssessment, TraceStep]:
    s = get_settings()
    ra = RiskAssessment()
    hist = tools.get_customer_history(complaint.customer_id, outages)
    hist_ev = hist.evidence_id if hist.status == ToolStatus.OK else None
    txn = ev.transaction or {}
    txn_ev = f"EV-TXN-{complaint.transaction_id}" if ev.transaction else None
    dev_ev = f"EV-DEV-{complaint.transaction_id}" if ev.authentication_status != "UNAVAILABLE" else None

    def add(code: str, desc: str, weight: int, ids: list[str | None]) -> None:
        ra.observed_indicators.append(Indicator(code=code, description=desc, weight=weight, evidence_ids=[i for i in ids if i]))

    claimed = intake.structured_facts.get("customer_claimed_location")
    confirmations = hist.data.get("verified_confirmations", []) if hist_ev else []
    if txn:
        txn_loc = txn.get("transaction_location")
        if claimed and txn_loc and claimed.lower() != txn_loc.lower():
            verified = any(claimed.lower() in c["detail"].lower() for c in confirmations)
            add(
                "LOCATION_MISMATCH",
                f"Customer reports {claimed}{' (verified confirmation on file)' if verified else ''}; transaction associated with {txn_loc}.",
                2,
                [txn_ev, hist_ev if verified else None],
            )
        if not txn.get("card_present", True) and txn.get("channel", "").startswith("CARD"):
            add("CARD_NOT_PRESENT", "Online card-not-present payment.", 1, [txn_ev])
        if complaint.currency == "INR" and txn.get("amount", 0) >= s.high_value_threshold_inr:
            add(
                "HIGH_VALUE",
                f"Amount INR {txn['amount']:,.0f} exceeds high-value threshold INR {s.high_value_threshold_inr:,.0f}.",
                1,
                [txn_ev],
            )
        if abs(float(txn.get("amount", 0)) - complaint.amount) > 0.01:
            ra.contradictions.append(f"Complaint amount {complaint.amount} differs from ledger amount {txn.get('amount')}.")
    if ev.device_recognized is False:
        add("UNRECOGNIZED_DEVICE", f"Device {txn.get('device_id')} is not among the customer's recognized devices.", 2, [dev_ev])
    if ev.authentication_status in {"NOT_CONFIRMED", "NOT_AVAILABLE"}:
        add("AUTH_UNCONFIRMED", f"Authentication evidence status: {ev.authentication_status}.", 1, [dev_ev])
        ra.missing_evidence.append("Confirmed authentication (OTP / 3-D Secure) result for the disputed transaction")
    if ev.authentication_status == "UNAVAILABLE":
        ra.missing_evidence.append("Device and authentication evidence (service unavailable)")
    if not ev.transaction:
        ra.missing_evidence.append("Ledger transaction record (" + ", ".join(ev.unavailable_sources) + ")")

    if hist_ev:
        ra.dispute_history = hist.data["prior_disputes"]
        if len(ra.dispute_history) >= 2:
            add(
                "REPEATED_PRIOR_DISPUTES",
                f"{len(ra.dispute_history)} prior disputes on record (context only, not evidence of fault).",
                1,
                [hist_ev],
            )
        if txn:
            t0 = datetime.fromisoformat(txn["timestamp"])
            for other in hist.data["recent_transactions"]:
                if other["transaction_id"] == txn["transaction_id"]:
                    continue
                if (
                    other["merchant_or_beneficiary"] == txn["merchant_or_beneficiary"]
                    and abs(other["amount"] - txn["amount"]) < 0.01
                    and other["currency"] == txn["currency"]
                    and abs((datetime.fromisoformat(other["timestamp"]) - t0).total_seconds()) <= DUPLICATE_WINDOW_SECONDS
                ):
                    add(
                        "DUPLICATE_PATTERN",
                        f"{other['transaction_id']} has same merchant, amount and currency within 10 minutes.",
                        3,
                        [txn_ev, f"EV-TXN-{other['transaction_id']}", hist_ev],
                    )
    else:
        ra.missing_evidence.append(f"Customer history ({hist.status.value})")

    # Contradictions between the customer's account and system evidence (surfaced, never resolved by AI)
    facts = intake.structured_facts
    if ev.authentication_status == "CONFIRMED" and ev.device_recognized and facts.get("customer_denies_transaction"):
        ra.contradictions.append("Customer denies the transaction, but it was authenticated from a recognized device.")
    if (
        complaint.allegation_type == AllegationType.DUPLICATE
        and not any(i.code == "DUPLICATE_PATTERN" for i in ra.observed_indicators)
        and hist_ev
        and txn
    ):
        ra.contradictions.append("Duplicate alleged, but no matching charge found within the duplicate window.")
    if (
        complaint.customer_reported_location
        and txn
        and claimed
        and txn.get("transaction_location")
        and claimed.lower() == txn["transaction_location"].lower()
        and complaint.allegation_type == AllegationType.UNAUTHORIZED
    ):
        ra.contradictions.append("Customer location matches the transaction location.")
    for login in ev.login_events:
        if (
            login.get("transaction_id") is None
            and login.get("result") == "SUCCESS"
            and txn
            and login.get("ip_city") != txn.get("transaction_location")
        ):
            ra.contradictions.append(
                f"Login {login['event_id']} from {login['ip_city']} on a recognized device preceded a payment associated with {txn.get('transaction_location')}."
            )
    if "PROMPT_INJECTION_SUSPECTED" in intake.validation_flags:
        ra.contradictions.append("Complaint text contains instruction-like content; treated as untrusted data.")
    ra.missing_evidence = sorted(set(ra.missing_evidence))
    return ra, TraceStep(agent="risk_indicator_history_agent", tools_called=[tools.HISTORY_TOOL], status="OK" if hist_ev else "DEGRADED")


# ------------------------------------------------------------------ 4. Policy retrieval
def build_policy_query(complaint: ComplaintIn, risk: RiskAssessment) -> str:
    codes = {i.code for i in risk.observed_indicators}
    if complaint.channel.value == "CRYPTO_GATEWAY":
        return f"{complaint.allegation_type.value} cryptocurrency exchange virtual digital asset gateway wallet payment"
    parts = []
    if complaint.allegation_type == AllegationType.DUPLICATE or "DUPLICATE_PATTERN" in codes:
        parts.append("duplicate payment charged twice same merchant same amount duplicate identification criteria review route")
    elif complaint.channel.value.startswith("CARD"):
        parts.append("unauthorized online card payment priority review risk indicators")
        if "LOCATION_MISMATCH" in codes:
            parts.append("transaction location differs from customer verified location")
        if "UNRECOGNIZED_DEVICE" in codes:
            parts.append("unrecognized device")
        if "AUTH_UNCONFIRMED" in codes:
            parts.append("authentication evidence OTP 3-D Secure not confirmed missing")
    else:
        parts.append(f"{complaint.channel.value} digital transfer UPI IMPS NEFT beneficiary dispute authentication review")
        if "REPEATED_PRIOR_DISPUTES" in codes:
            parts.append("repeated prior disputes withdrawn rejected history")
    return " ".join(parts)


def policy_agent(complaint: ComplaintIn, risk: RiskAssessment, outages: set[str] | None = None) -> tuple[PolicyRetrieval, TraceStep]:
    query = build_policy_query(complaint, risk)
    res = tools.search_policy(query, outages)
    if res.status != ToolStatus.OK:
        pr = PolicyRetrieval(query=query, abstained=True, abstention_reason=f"Policy service unavailable: {res.message}")
        return pr, TraceStep(
            agent="policy_retrieval_agent", tools_called=[tools.POLICY_TOOL], status="DEGRADED", detail=pr.abstention_reason
        )
    pr = PolicyRetrieval(**res.data)
    return pr, TraceStep(
        agent="policy_retrieval_agent",
        tools_called=[tools.POLICY_TOOL],
        status="ABSTAINED" if pr.abstained else "OK",
        detail=pr.abstention_reason or ", ".join(c.chunk_id for c in pr.citations),
    )


# ------------------------------------------------------------------ 5. Reporting & recommendation
def reporting_agent(
    case_id: str,
    runtime: str,
    complaint: ComplaintIn,
    intake: IntakeResult,
    ev: TransactionDeviceEvidence,
    risk: RiskAssessment,
    policy: PolicyRetrieval,
    trace: list[TraceStep],
) -> InvestigationReport:
    codes = {i.code for i in risk.observed_indicators}
    score = sum(i.weight for i in risk.observed_indicators)
    history_missing = any(m.startswith("Customer history") for m in risk.missing_evidence)
    critical_missing = (
        not ev.transaction
        or ev.authentication_status == "UNAVAILABLE"
        # duplicate detection depends on recent-transaction history
        or (complaint.allegation_type == AllegationType.DUPLICATE and history_missing)
    )

    if policy.abstained and not critical_missing:
        route = ReviewRoute.POLICY_GAP_ESCALATION
    elif critical_missing:
        route = ReviewRoute.EVIDENCE_PENDING_MANUAL_REVIEW
    elif "DUPLICATE_PATTERN" in codes:
        route = ReviewRoute.DUPLICATE_PAYMENT_REVIEW
    elif (
        complaint.allegation_type == AllegationType.UNAUTHORIZED
        and len(codes & {"LOCATION_MISMATCH", "UNRECOGNIZED_DEVICE", "AUTH_UNCONFIRMED", "HIGH_VALUE"}) >= 2
    ):
        route = ReviewRoute.FRAUD_ANALYST_PRIORITY_REVIEW
    else:
        route = ReviewRoute.STANDARD_DISPUTE_REVIEW

    if score >= 5 or route in {ReviewRoute.POLICY_GAP_ESCALATION}:
        priority = Priority.HIGH
    elif score >= 3 or route == ReviewRoute.EVIDENCE_PENDING_MANUAL_REVIEW:
        priority = Priority.MEDIUM
    else:
        priority = Priority.LOW

    rationale = [RationaleItem(statement=i.description, evidence_ids=i.evidence_ids) for i in risk.observed_indicators]
    for c in risk.contradictions:
        rationale.append(RationaleItem(statement=f"Contradiction for analyst: {c}", evidence_ids=ev.evidence_ids[:2]))
    for m in risk.missing_evidence:
        rationale.append(RationaleItem(statement=f"Open evidence item: {m}", evidence_ids=[]))
    if policy.abstained:
        rationale.append(RationaleItem(statement=f"Policy abstention: {policy.abstention_reason}", evidence_ids=["EV-POL-ABSTAIN"]))
    else:
        top = policy.citations[0]
        rationale.append(
            RationaleItem(
                statement=f"Route grounded in {top.document_id} v{top.version} '{top.section}'.",
                evidence_ids=[f"EV-POL-{c.chunk_id}" for c in policy.citations],
            )
        )
    rationale.append(
        RationaleItem(
            statement=f"Recommended route {route.value} with {priority.value} priority (indicator score {score}); final disposition reserved for an authorised analyst.",
            evidence_ids=[],
        )
    )

    return InvestigationReport(
        case_id=case_id,
        runtime=runtime,
        intake=intake,
        evidence=ev,
        risk=risk,
        policy=policy,
        review_priority=priority,
        priority_score=score,
        recommended_route=route,
        rationale=rationale,
        trace=[*trace, TraceStep(agent="reporting_recommendation_agent", detail=f"route={route.value}; priority={priority.value}")],
    )
