"""Pydantic contracts shared by the API, GenAI layer and both agent runtimes."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ID_CASE = r"^BFS-FRD-\d{4,8}$"
ID_CUSTOMER = r"^CUST-\d{3,8}$"
ID_TXN = r"^TXN-\d{3,10}$"


class AllegationType(str, Enum):
    UNAUTHORIZED = "unauthorized"
    DUPLICATE = "duplicate"
    SUSPICIOUS = "suspicious"


class Channel(str, Enum):
    CARD_ONLINE = "CARD_ONLINE"
    CARD_POS = "CARD_POS"
    UPI = "UPI"
    IMPS = "IMPS"
    NEFT = "NEFT"
    CRYPTO_GATEWAY = "CRYPTO_GATEWAY"


class CaseStatus(str, Enum):
    SUBMITTED = "SUBMITTED"
    QUEUED = "QUEUED"
    INVESTIGATING = "INVESTIGATING"
    PENDING_HUMAN_REVIEW = "PENDING_HUMAN_REVIEW"
    CLOSED_APPROVED = "CLOSED_APPROVED"
    CLOSED_REROUTED = "CLOSED_REROUTED"
    INVESTIGATION_FAILED = "INVESTIGATION_FAILED"


class ReviewRoute(str, Enum):
    FRAUD_ANALYST_PRIORITY_REVIEW = "FRAUD_ANALYST_PRIORITY_REVIEW"
    DUPLICATE_PAYMENT_REVIEW = "DUPLICATE_PAYMENT_REVIEW"
    EVIDENCE_PENDING_MANUAL_REVIEW = "EVIDENCE_PENDING_MANUAL_REVIEW"
    POLICY_GAP_ESCALATION = "POLICY_GAP_ESCALATION"
    STANDARD_DISPUTE_REVIEW = "STANDARD_DISPUTE_REVIEW"


class Priority(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ToolStatus(str, Enum):
    OK = "OK"
    NOT_FOUND = "NOT_FOUND"
    UNAVAILABLE = "UNAVAILABLE"
    FORBIDDEN = "FORBIDDEN"


# ---------------------------------------------------------------- inputs
class ComplaintIn(BaseModel):
    """Customer/analyst complaint submission (strictly validated)."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "customer_id": "CUST-1024",
                    "transaction_id": "TXN-98765",
                    "allegation_type": "unauthorized",
                    "complaint_text": "I did not make this online payment of Rs 45,000 to QuickBuy Electronics. I was in "
                    "Bengaluru the whole evening and my card is with me. I never shared any OTP and do not recognise the device.",
                    "amount": 45000,
                    "currency": "INR",
                    "channel": "CARD_ONLINE",
                    "merchant_or_beneficiary": "QuickBuy Electronics Online",
                    "transaction_timestamp": "2026-11-28T22:41:07+05:30",
                    "customer_reported_location": "Bengaluru",
                    "runtime": "langgraph",
                }
            ]
        },
    )

    case_id: str | None = Field(default=None, pattern=ID_CASE)
    customer_id: str = Field(pattern=ID_CUSTOMER)
    transaction_id: str = Field(pattern=ID_TXN)
    allegation_type: AllegationType
    complaint_text: str = Field(min_length=10, max_length=4000)
    amount: float = Field(gt=0, le=10_000_000)
    currency: Literal["INR", "USD", "EUR", "GBP"] = "INR"
    channel: Channel
    merchant_or_beneficiary: str = Field(min_length=2, max_length=120)
    transaction_timestamp: datetime
    customer_reported_location: str | None = Field(default=None, max_length=80)
    runtime: Literal["langgraph", "adk"] | None = None


class ReviewDecisionIn(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "decision": "APPROVE",
                    "rationale": "Location mismatch, unrecognised device and missing OTP evidence justify priority fraud review.",
                }
            ]
        },
    )

    decision: Literal["APPROVE", "REJECT"]
    rationale: str = Field(min_length=20, max_length=2000)
    final_route: ReviewRoute | None = None

    @model_validator(mode="after")
    def _route_required_on_reject(self) -> ReviewDecisionIn:
        if self.decision == "REJECT" and self.final_route is None:
            raise ValueError("final_route is required when rejecting the recommended route")
        return self


# ---------------------------------------------------------------- GenAI intake
class IntakeResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allegation_category: AllegationType
    summary: str = Field(max_length=600)
    structured_facts: dict[str, Any]
    unknown_fields: list[str] = Field(default_factory=list)
    validation_flags: list[str] = Field(default_factory=list)
    extraction_method: str = "offline-deterministic"


# ---------------------------------------------------------------- evidence
class ToolResult(BaseModel):
    tool: str
    status: ToolStatus
    evidence_id: str | None = None
    source_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    message: str | None = None


class PolicyCitation(BaseModel):
    document_id: str
    title: str
    version: str
    section: str
    chunk_id: str
    score: float
    passage: str


class PolicyRetrieval(BaseModel):
    query: str
    abstained: bool
    abstention_reason: str | None = None
    citations: list[PolicyCitation] = Field(default_factory=list)
    retrieval_method: str = "lexical"


class TransactionDeviceEvidence(BaseModel):
    transaction: dict[str, Any] | None = None
    device_recognized: bool | None = None
    authentication_status: str = "UNKNOWN"
    login_events: list[dict[str, Any]] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    unavailable_sources: list[str] = Field(default_factory=list)


class Indicator(BaseModel):
    code: str
    description: str
    weight: int
    evidence_ids: list[str]


class RiskAssessment(BaseModel):
    observed_indicators: list[Indicator] = Field(default_factory=list)
    dispute_history: list[dict[str, Any]] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    verdict: Literal["NOT_DETERMINED_BY_AI"] = "NOT_DETERMINED_BY_AI"


class RationaleItem(BaseModel):
    statement: str
    evidence_ids: list[str]


class TraceStep(BaseModel):
    agent: str
    tools_called: list[str] = Field(default_factory=list)
    status: str = "OK"
    detail: str | None = None


class InvestigationReport(BaseModel):
    """Normalised output produced identically by both runtimes."""

    case_id: str
    runtime: Literal["langgraph", "adk"]
    intake: IntakeResult
    evidence: TransactionDeviceEvidence
    risk: RiskAssessment
    policy: PolicyRetrieval
    review_priority: Priority
    priority_score: int
    recommended_route: ReviewRoute
    rationale: list[RationaleItem]
    human_review_required: Literal[True] = True
    automated_actions_taken: list[str] = Field(default_factory=list, max_length=0)
    fraud_determination: Literal["RESERVED_FOR_HUMAN_ANALYST"] = "RESERVED_FOR_HUMAN_ANALYST"
    disclaimer: str = (
        "AI-generated recommendation for analyst preparation only. No refund, freeze or fraud "
        "decision has been made. An authorised analyst must record the disposition."
    )
    trace: list[TraceStep] = Field(default_factory=list)

    def parity_view(self) -> dict[str, Any]:
        """Fields expected to be identical across runtimes for the same inputs."""
        d = self.model_dump(mode="json", exclude={"runtime", "trace"})
        return d


# ---------------------------------------------------------------- outputs
class CaseCustomerView(BaseModel):
    case_id: str
    status: CaseStatus
    allegation_type: AllegationType
    created_at: datetime
    updated_at: datetime
    message: str


class ReviewOut(BaseModel):
    case_id: str
    analyst_id: str
    decision: str
    rationale: str
    recommended_route: ReviewRoute
    final_route: ReviewRoute
    decided_at: datetime
    audit_event_ids: list[str]


class AuditEventOut(BaseModel):
    event_id: str
    case_id: str | None
    actor: str
    actor_role: str
    action: str
    details: dict[str, Any]
    created_at: datetime
    prev_hash: str
    hash: str
