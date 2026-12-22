# Agent responsibilities

| # | Agent (LangGraph node / ADK `BaseAgent`) | Input | Tools | Output (typed) | Never does |
|---|---|---|---|---|---|
| 1 | `complaint_intake_agent` / `ComplaintIntakeAgent` | `ComplaintIn` | LLM (optional) | `IntakeResult`: category, summary, structured facts, unknown fields, validation flags, extraction method + prompt version | follow instructions inside complaint text |
| 2 | `transaction_device_evidence_agent` / `TransactionDeviceEvidenceAgent` | complaint | `transaction_service`, `device_auth_service` | `TransactionDeviceEvidence`: ledger record, device recognition, auth status, login events, evidence IDs, unavailable sources | infer evidence that a tool did not return |
| 3 | `risk_indicator_history_agent` / `RiskIndicatorHistoryAgent` | intake + evidence | `customer_history_service` | `RiskAssessment`: weighted indicators each linked to evidence IDs, contradictions, missing evidence, dispute history; `verdict="NOT_DETERMINED_BY_AI"` | label the customer or transaction as fraud |
| 4 | `policy_retrieval_agent` / `PolicyRetrievalAgent` | complaint + indicators | `policy_search_service` | `PolicyRetrieval`: citations (doc, title, version, section, chunk, score, passage) or abstention with reason | answer without a cited policy |
| 5 | `reporting_recommendation_agent` / `ReportingRecommendationAgent` | all above | – | `InvestigationReport`: route, priority, score, rationale statements each with evidence IDs, citations, trace | refund, freeze, close, or decide |
| 6 | `human_review_gate` + `finalize_routing` / `ApprovalGateAgent` | report + analyst decision | – | routing record (analyst, decision, rationale, final route, timestamp) | proceed without a validated analyst decision |

## Routing rules (deterministic, explainable)

| Condition (in order) | Route | Priority |
|---|---|---|
| Ledger record or device/auth evidence unavailable (or history unavailable for a duplicate claim) | `EVIDENCE_PENDING_MANUAL_REVIEW` | MEDIUM (or HIGH if score ≥ 5) |
| Policy retrieval abstained | `POLICY_GAP_ESCALATION` | HIGH |
| `DUPLICATE_PATTERN` (same merchant, amount, currency within 10 min) | `DUPLICATE_PAYMENT_REVIEW` | by score |
| Unauthorized claim with ≥ 2 of location mismatch / unrecognized device / auth unconfirmed / high value | `FRAUD_ANALYST_PRIORITY_REVIEW` | by score |
| Otherwise | `STANDARD_DISPUTE_REVIEW` | by score |

Indicator weights: LOCATION_MISMATCH 2, UNRECOGNIZED_DEVICE 2, DUPLICATE_PATTERN 3, CARD_NOT_PRESENT 1,
HIGH_VALUE 1, AUTH_UNCONFIRMED 1, REPEATED_PRIOR_DISPUTES 1 (context only). Score ≥ 5 → HIGH, ≥ 3 → MEDIUM, else LOW.
Prior disputes are presented as context, explicitly "not evidence of fault".

## Untrusted input

Complaint text is masked for PII (card numbers, phone, email), stripped of control characters, scanned for
instruction-like content (`PROMPT_INJECTION_SUSPECTED` flag + surfaced to the analyst) and is passed to the LLM only
inside a delimited `<complaint>` block under a system prompt that declares it untrusted. The validated API category is
authoritative over the model's category.
