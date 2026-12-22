# GEN-AI Case Study – Executive Summary Report

The submission is a working implementation of the FinTrust Bank AI-powered fraud investigation and dispute-resolution system on synthetic data. This is the **second evaluation**: it re-applies `Case_Study_Evaluator_Prompt.md` after the improvement work in [PR #1](https://github.com/brajeshku/fintrust-fraud-investigation/pull/1), which targeted every deduction from the first evaluation (91/100).

**Step 1 (completeness check): passed.** Every required section is present:

- Business framing and KPIs: `README.md`, `docs/BUSINESS_KPIS.md`, `GET /api/v1/metrics/kpis`.
- Layered architecture and deployment topology: `docs/ARCHITECTURE.md`.
- LangGraph and Google ADK runtimes behind one `InvestigationRuntime` interface: `src/fintrust/runtimes/`.
- Six agents and components: `src/fintrust/agents/specialists.py` plus the gate nodes.
- Four read-only evidence tools: `src/fintrust/tools/evidence.py` (FastMCP adapter in `src/fintrust/mcp/server.py`).
- Semantic policy RAG with citations, abstention and injection quarantine: `src/fintrust/rag/policy_index.py`.
- An enforced human gate, a FastAPI REST API with Swagger UI, pytest suites, an append-only audit log with external anchors.
- A Devin engineering log (`docs/DEVIN_ENGINEERING_LOG.md`), a PR with review notes, and a framework comparison (`docs/FRAMEWORK_COMPARISON*.md`).

The reference case (`BFS-FRD-1001 / CUST-1024 / TXN-98765`) runs end to end in both frameworks with identical normalized output (`reports/demo_trace_BFS-FRD-1001.json`, `tests/test_runtimes_parity.py`).

The evaluator ran these checks:

- `pytest`: **145 passed, 96% line coverage** (`reports/test_results.txt`, `reports/junit.xml`).
- `ruff check src tests scripts ui`: clean (`reports/lint_results.txt`).
- `scripts/compare_frameworks.py`: 120 runs, 0 errors, 100% normalized LangGraph/ADK parity over 5 fixtures × 4 outage profiles; all 120 runs paused at the gate and every runtime self-approval attempt was blocked.
- `scripts/evaluate_rag.py` on 22 labelled queries: semantic retrieval top-1 1.0, recall@3 1.0, MRR 1.0, false citations 0 (`docs/RAG_EVALUATION.md`).
- Live API: `/` → `/docs` (307), Swagger UI 200, `/health` reports `policy_retrieval: semantic:BAAI/bge-small-en-v1.5`; OAuth2 form login → `POST /cases` with the Swagger example (201) → analyst review (200) → `POST /audit/anchors` (201) → anchors verify valid → KPIs.
- GitHub Actions on PR #1: Python 3.11 and 3.12 (lint, tests, framework comparison, RAG evaluation) — run [51123037814](https://github.com/brajeshku/fintrust-fraud-investigation/actions/runs/51123037814) passed.

**No critical failure was found:** both frameworks are implemented; the human gate is enforced at schema, runtime (LangGraph `interrupt()` + ADK persisted gate), service and API levels; there is no refund, freeze or fraud-verdict path (`fraud_determination = "RESERVED_FOR_HUMAN_ANALYST"`, `automated_actions_taken` max length 0, KPI `automated_actions_taken` = 0); four evidence tools work.

All data is synthetic. The identity store holds PBKDF2 hashes only. No secrets are committed; in prod mode the app refuses the default JWT secret and the default audit-anchor key.

## Details of Submission
- Participant: Brajesh Kumar
- Case Study: AI-Powered Banking Fraud Investigation and Dispute Resolution
- Date: 2026-12-22
- Overall Score: 98 (out of 100)
- Grade: Excellent
- Status: Pass

## Evaluation Summary Table

| Submission Complete (Yes/No) | Business Understanding | Architecture Quality | Agent Design Quality | Workflow & Orchestration | GenAI & Policy RAG | Explainability, Audit & Human Governance | API, Security & Testing | Devin Workflow | Implementation Readiness | Score (out of 100) | Key Remarks |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Yes | 10/10 | 15/15 | 14/15 | 15/15 | 9/10 | 15/15 | 10/10 | 5/5 | 5/5 | **98** | Both frameworks run the reference case end to end with 100% parity; the human gate is enforced and restart-safe in both runtimes; semantic RAG is measured on labelled queries; audit chain is externally anchored; Swagger UI with OAuth2 makes the API testable. Remaining gaps: ADK specialists are deterministic `BaseAgent`s rather than LLM agents, and the hosted Gemini/OpenAI intake path is only tested with mocks. |

**Dimension evidence:**

**1. Business understanding (10/10).**
- The problem (fragmented evidence, manual preparation) and objectives are stated in the README and `docs/AGENTS.md`; no-refund/no-freeze/no-verdict governance is explicit.
- Measurable KPIs are now defined and computed: AI preparation time (avg/p50), analyst minutes saved per case against a stated 45-minute manual baseline, pending-queue age, open SLA breaches, SLA attainment (HIGH 4 h / MEDIUM 24 h / LOW 72 h), recommendation acceptance and reroute rates, policy-abstention and degraded-evidence rates, and the safety KPIs "automated actions = 0" and "closed without human decision = 0" (`src/fintrust/services/kpis.py`, `docs/BUSINESS_KPIS.md`, tested in `test_kpis_*`).
- Privacy: PII masking before the LLM and a status-only customer view. The manual baseline is flagged as a training assumption to be replaced by a measured value.

**2. Architecture (15/15).**
- Layers (presentation, microservice, identity, service, worker, orchestration, agents, GenAI/RAG, evidence, persistence/audit) are documented with a sequence diagram, case state machine and a training-vs-production deployment table (`docs/ARCHITECTURE.md`).
- The UI calls only the API; runtimes are swappable per request through `get_runtime("langgraph"|"adk")`; Devin is outside the runtime.
- The previous deduction (synchronous, single-node) is addressed: `FINTRUST_PROCESSING_MODE=async` returns `202 QUEUED`; `InvestigationWorker` claims cases with an atomic conditional `UPDATE`, holds a lease and requeues cases from crashed workers (`test_async_worker.py`). The worker can run embedded or as separate processes; PostgreSQL/WORM/OIDC production targets are documented.

**3. Agent design (14/15).**
- Five specialists with typed outputs (`IntakeResult`, `TransactionDeviceEvidence`, `RiskAssessment` with `verdict="NOT_DETERMINED_BY_AI"`, `PolicyRetrieval` with `retrieval_method`, `InvestigationReport`) and a gate/finalize step recording analyst ID, rationale, final route, timestamp and audit event IDs.
- The tool-to-agent mapping is documented, and a FastMCP adapter exposes exactly the four read-only tools.
- Deduction (unchanged): ADK specialists are deterministic `BaseAgent` subclasses rather than `LlmAgent`/tool-calling agents; reasoning outside intake and retrieval is rule-based. This is a deliberate choice for parity and auditability, but it limits the "agentic" depth.

**4. Orchestration (15/15).**
- All 8 workflow steps are traceable through audit events (`CASE_CREATED` [→ `INVESTIGATION_QUEUED`] → five `AGENT_STEP` → `EVIDENCE_COLLECTED` → `RECOMMENDATION_GENERATED` → `HUMAN_REVIEW_PENDING` → `HUMAN_DECISION_RECORDED` → `CASE_ROUTED`).
- LangGraph: typed `StateGraph`, `interrupt()`, `SqliteSaver` checkpoints that survive restart.
- ADK: `SequentialAgent` coordinator with `ApprovalGateAgent`; sessions are now persisted with ADK's `DatabaseSessionService` keyed by case ID, so a pending approval survives a process restart and cannot be replayed (`test_adk_persistence.py`) — the previous deduction is resolved.
- Failure handling is tested: outages → `EVIDENCE_PENDING_MANUAL_REVIEW`, missing policy → `POLICY_GAP_ESCALATION`, runtime crash → `INVESTIGATION_FAILED`, worker crash → lease requeue.

**5. GenAI & policy RAG (9/10).**
- Versioned intake prompt (`intake-v1.3`) with Pydantic-validated JSON; invalid/failed LLM output falls back offline and is flagged; the validated API category is authoritative.
- Retrieval now uses a real semantic embedding model (`BAAI/bge-small-en-v1.5`, 384-d, local ONNX via fastembed) with hybrid (BM25 + dense, RRF) and lexical modes. Citations carry document, title, version, section, chunk ID and score; abstention uses a calibrated 0.70 threshold.
- Retrieval quality is measured on 22 labelled queries (`docs/RAG_EVALUATION.md`): semantic top-1 1.0, recall@3 1.0, MRR 1.0, wrong citations 0, false citations on out-of-scope queries 0 (lexical baseline: top-1 0.875, wrong citations 0.125).
- Prompt injection is mitigated in complaint text (detection, delimiting, no action tools) and now in retrieved content (policy chunks with instruction-override text are quarantined, `test_policy_chunks_with_instruction_override_are_quarantined`).
- Deductions: the hosted Gemini/OpenAI intake path is still only tested with mocks (no live accuracy run); the conservative threshold answers 62.5% of in-scope paraphrases (the rest abstain safely to a human).

**6. Explainability, audit & governance (15/15).**
- Rationale statements cite evidence IDs (e.g. `EV-TXN-TXN-98765`, `EV-DEV-TXN-98765`) and policy chunk IDs; the Bengaluru/Mumbai contradiction and missing OTP / 3-D Secure evidence are surfaced.
- SHA-256 hash-chained audit log with ORM and trigger guards and `/api/v1/audit/verify`.
- The previous deduction is resolved: HMAC-signed, linked chain-head anchors are written to an external append-only log (`POST /api/v1/audit/anchors`, `GET /api/v1/audit/anchors/verify`); a full chain rewrite that the in-DB check accepts is detected by the anchors, as is anchor-log tampering (`test_anchor_detects_full_chain_rewrite`, `test_tampered_anchor_log_is_detected`). WORM storage is the documented production target.
- The gate cannot be bypassed (10 bypass tests across both runtimes), segregation of duties is enforced, and denials are audited.

**7. API, security & testing (10/10).**
- 15 OpenAPI operations with an interactive Swagger UI: OAuth2 password flow behind the **Authorize** button, persisted authorization, tags, summaries and pre-filled synthetic examples; `/` redirects to `/docs` (`test_openapi_swagger.py`, including Authorize → submit → review end to end).
- JWT + RBAC across 4 roles, ownership checks, `extra="forbid"` validation, login rate limit, security headers, non-root container.
- Identity provider abstraction resolves the previous deduction: hashed synthetic user store (`data/identity/users.json`) or OIDC tokens verified against JWKS, issuer, audience and role claim; the internal `system` role can never be asserted by a token (`test_oidc_*`).
- The Streamlit UI now has automated AppTest coverage: login, safety banner, customer submission with neutral view, analyst human gate, auditor chain/anchor/KPI views (`test_streamlit_ui.py`).
- Required scenario tests (unauthorized, duplicate, missing policy, outage, prompt injection, access control) and cross-framework parity tests are present; CI runs on Python 3.11 and 3.12.

**8. Devin workflow (5/5).**
- `docs/DEVIN_ENGINEERING_LOG.md` records the assignment, scope, constraints, work breakdown and 15 review findings with fixes.
- Changes were delivered as scoped commits in [PR #1](https://github.com/brajeshku/fintrust-fraud-investigation/pull/1) with CI and a recorded review (worker-lease defect found in review and fixed with a test). Devin is used for engineering only, never in the decision path.
- Note: the PR review notes are author-side; an independent human or Devin Review pass was not available because the repository is not connected to the Workspace integration.

**9. Stack & readiness (5/5).**
- Python 3.11/3.12, FastAPI + Swagger UI, Streamlit, Pydantic, LangGraph (SQLite checkpoints), Google ADK (`DatabaseSessionService`), FastMCP, SQLAlchemy, fastembed (bge-small ONNX), pytest + Streamlit AppTest, ruff, Docker, GitHub Actions — each mapped to a responsibility.
- `make test|demo|compare|api|ui` and `scripts/evaluate_rag.py` support a live walkthrough; `docs/RUNBOOK.md` covers the Swagger demo, async mode and outage drills.

## Final Recommendations for Participant
- **Strengths to Highlight**
  - Two frameworks behind one interface with 100% normalized parity over 120 runs, and a human gate that is persisted and restart-safe in both.
  - Defence-in-depth governance: schema-level `Literal[True]`, runtime gates, service-level segregation of duties, API RBAC, no action surface, and KPIs that continuously assert zero automated actions.
  - Measured GenAI quality: semantic RAG evaluated on labelled queries with zero false citations, plus quarantine of injected policy text.
  - Tamper evidence beyond the database: signed external anchors detect a full audit-chain rewrite.
  - Presentable, testable API: Swagger UI with OAuth2 Authorize and ready-to-run examples.
  - Engineering hygiene: 145 tests, 96% coverage, UI tests, lint-clean, CI on two Python versions, PR with review notes.
- **Areas for Improvement**
  - Run and record a live Gemini/OpenAI intake evaluation (accuracy vs fixtures, latency, cost), keeping offline mode for CI.
  - Consider `LlmAgent`-based specialists (with the same typed outputs and parity harness) for richer agentic reasoning, at least for narrative summarisation.
  - Raise the in-scope answer rate (62.5%) with query expansion or a cross-encoder re-ranker while keeping false citations at 0.
  - Move SQLite to PostgreSQL and the anchor log to object-lock storage in a deployed environment; obtain an independent reviewer on PRs.
- **Learning Outcomes Demonstrated**
  - Human-in-the-loop agentic workflows with enforceable, durable approval gates in LangGraph and Google ADK.
  - Grounded GenAI: schema-constrained extraction, measured citation-or-abstain RAG, direct and indirect prompt-injection mitigation.
  - Secure API design for regulated domains: OAuth2/OIDC, RBAC, segregation of duties, validation, tamper-evident and externally anchored audit.
  - Operational design: async processing with durable queues and leases, KPIs and SLAs for analyst operations.
  - Using an AI engineering assistant in a reviewed, tested PR workflow kept outside the runtime.
- **Final Verdict on Solution Quality**
  - **Excellent (98/100, Pass).** Complete, technically sound and walkthrough-ready, with no critical failures. All deductions from the first evaluation were addressed except the two noted above (deterministic ADK specialists and an unexercised live LLM path), which affect depth rather than correctness or governance.

_Self-evaluation: the project and this report were produced in the same Devin session using the supplied evaluator prompt; treat the score as a self-assessment._
