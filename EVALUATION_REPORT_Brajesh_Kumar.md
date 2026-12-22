# GEN-AI Case Study – Executive Summary Report

The submission is a working implementation of the FinTrust Bank AI-powered fraud investigation and dispute-resolution system. It runs on synthetic data. **Step 1 (completeness check): passed.** Every required section is present:

- Business framing: `README.md`.
- Layered architecture: `docs/ARCHITECTURE.md`.
- LangGraph and Google ADK runtimes behind one `InvestigationRuntime` interface: `src/fintrust/runtimes/`.
- Six agents and components: `src/fintrust/agents/specialists.py` plus the gate nodes.
- Four read-only evidence tools: `src/fintrust/tools/evidence.py`.
- Policy RAG with citations and abstention: `src/fintrust/rag/policy_index.py`.
- An enforced human gate.
- A FastAPI REST API.
- Pytest suites.
- An append-only audit log.
- A Devin engineering log: `docs/DEVIN_ENGINEERING_LOG.md`.
- A framework comparison: `docs/FRAMEWORK_COMPARISON*.md`.

The same reference case (`BFS-FRD-1001 / CUST-1024 / TXN-98765`) runs end to end in both frameworks with identical normalized output. `reports/demo_trace_BFS-FRD-1001.json` records it, and `tests/test_runtimes_parity.py` checks it.

The evaluator ran these checks:

- `pytest`: 105 passed, 97% line coverage. Evidence is in `reports/test_results.txt` and `reports/junit.xml`.
- `ruff check`: clean. Evidence is in `reports/lint_results.txt`.
- `scripts/run_demo.py`: the API flow worked end to end. The audit chain verified as valid.
- `scripts/compare_frameworks.py`: 120 runs, 0 errors, and 100% normalized parity across 5 fixtures × 4 outage profiles. All 120 runs paused at the gate, and every runtime self-approval attempt was blocked.

**No critical failure was found:**

- Both frameworks are implemented.
- The human gate is enforced at four levels: schema, runtime, service and API.
- The code has no refund, freeze or fraud-verdict path. `InvestigationReport.fraud_determination` is fixed to `"RESERVED_FOR_HUMAN_ANALYST"`, and `test_no_refund_or_freeze_endpoints_exist` checks that no such endpoint exists.
- There are four functioning evidence tools.

All data is labelled synthetic. Demo credentials are synthetic and documented. No real secrets are committed: `.env` is git-ignored, and `.env.example` holds placeholders. In prod mode, the app refuses the default JWT secret.

## Details of Submission
- Participant: Brajesh Kumar
- Case Study: AI-Powered Banking Fraud Investigation and Dispute Resolution
- Date: 2026-12-22
- Overall Score: 91 (out of 100)
- Grade: Excellent
- Status: Pass

## Evaluation Summary Table

| Submission Complete (Yes/No) | Business Understanding | Architecture Quality | Agent Design Quality | Workflow & Orchestration | GenAI & Policy RAG | Explainability, Audit & Human Governance | API, Security & Testing | Devin Workflow | Implementation Readiness | Score (out of 100) | Key Remarks |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Yes | 9/10 | 14/15 | 14/15 | 14/15 | 8/10 | 14/15 | 9/10 | 4/5 | 5/5 | **91** | Both frameworks run the reference case end to end with 100% parity, and the human gate is enforced at several levels. Gaps: RAG uses lexical hashed embeddings, not a semantic model. The default intake is deterministic, and the hosted-LLM path is only tested with mocks. The ADK approval state is in memory. Devin review evidence comes from a self-written log and commits, not a PR review. |

**Dimension evidence:**

**1. Business understanding (9/10).**
- The README and `docs/AGENTS.md` state the problem: fragmented evidence and manual preparation effort.
- The objectives are covered: faster intake, policy-grounded consistency, a framework comparison, and controlled use of Devin.
- No-refund, no-freeze and no-verdict governance is explicit.
- Privacy is handled through PII masking and a status-only customer view.
- Minor gap: no measurable business KPIs, such as analyst preparation time saved or SLA targets.

**2. Architecture (14/15).**
- `docs/ARCHITECTURE.md` documents eight layers with a sequence diagram and a case state machine.
- The UI calls only the API. `CaseService` sits between the API and the `InvestigationRuntime` protocol.
- The runtimes can be swapped per request, and the factory supports `get_runtime("langgraph"|"adk")`.
- Devin is outside the runtime.
- Deduction: deployment is single-node SQLite, with no queue or worker. The investigation runs synchronously inside the API request.

**3. Agent design (14/15).**
- Five specialist functions have typed outputs: `IntakeResult`, `TransactionDeviceEvidence`, `RiskAssessment` (with `verdict="NOT_DETERMINED_BY_AI"`), `PolicyRetrieval` and `InvestigationReport`.
- A gate and finalize step records the analyst ID, rationale, final route, timestamp and audit event IDs (`ReviewOut`).
- The tool-to-agent mapping is documented. A FastMCP adapter exposes the same four read-only tools and is tested in `tests/test_mcp_adapter.py`.
- Deduction: the ADK specialists are deterministic `BaseAgent` subclasses, not `LlmAgent` or tool-calling agents. Agent "reasoning" is rule-based outside intake.

**4. Orchestration (14/15).**
- All 8 workflow steps can be traced through the API and audit events: `CASE_CREATED` → five `AGENT_STEP` events → `EVIDENCE_COLLECTED` → `RECOMMENDATION_GENERATED` → `HUMAN_REVIEW_PENDING` → `HUMAN_DECISION_RECORDED` → `CASE_ROUTED`.
- LangGraph uses a typed `StateGraph`, `interrupt()`, and a `SqliteSaver` checkpoint that survives a restart (`test_langgraph_checkpoint_survives_restart`).
- ADK uses a `SequentialAgent` coordinator with an `ApprovalGateAgent`.
- Failure handling is tested:
  - Tool outages route to `EVIDENCE_PENDING_MANUAL_REVIEW`.
  - Missing policy routes to `POLICY_GAP_ESCALATION`.
  - A runtime crash sets `INVESTIGATION_FAILED`.
- Deduction: ADK pending-approval state is held in memory. After a restart it is rebuilt from the case DB rather than ADK persistent sessions.

**5. GenAI & policy RAG (8/10).**
- The intake prompt is versioned (`intake-v1.3`), and its JSON schema is validated with Pydantic.
- Invalid or failed LLM output falls back to the offline extractor and is flagged.
- The validated API category overrides the model's category.
- Citations carry document, title, version, section, chunk ID and score. The system abstains below a threshold (`test_abstains_when_no_relevant_policy`).
- Prompt injection is detected and delimited, and no action tools exist.
- Deductions:
  - The embeddings are deterministic hashed bag-of-words, not a semantic embedding model or vector DB.
  - The live Gemini/OpenAI path is only tested with mocks.
  - Retrieved policy content is not scanned for injection.

**6. Explainability, audit & governance (14/15).**
- Every rationale statement lists evidence IDs, for example `EV-TXN-TXN-98765` and `EV-DEV-TXN-98765`, plus policy chunk IDs.
- The report surfaces the Bengaluru/Mumbai contradiction and the missing OTP / 3-D Secure evidence.
- The audit log is SHA-256 hash-chained. ORM and SQLite triggers block updates and deletes.
- `/api/v1/audit/verify` detects tampering, which `test_audit_chain_detects_tampering` checks.
- The gate cannot be bypassed: 10 bypass tests cover both runtimes. Separation of duties is enforced, and denials are audited.
- Deduction: immutability is enforced by the application and SQLite. There is no WORM or external anchoring.

**7. API, security & testing (9/10).**
- There are 11 endpoints, using JWT and RBAC across 4 roles. Other controls:
  - Ownership checks and `extra="forbid"` validation.
  - A login rate limit and security headers.
  - A non-root container.
- Scenario tests cover the six required cases: unauthorized, duplicate, missing policy, outage, prompt injection and access control.
- Parity is checked across 25 fixture×outage combinations.
- Test evidence is attached, and CI runs on Python 3.11 and 3.12.
- Deduction: the Streamlit UI has no automated tests, and demo users are hard-coded rather than coming from an identity provider.

**8. Devin workflow (4/5).**
- `docs/DEVIN_ENGINEERING_LOG.md` records the assignment, scope and constraints, a work breakdown, and seven review findings with fixes.
- Seven scoped commits show the change history, and tests back the changes.
- Deduction: there is no PR or independent code-review record such as PR comments or Devin Review, because no remote repository was available.

**9. Stack & readiness (5/5).**
- The stack is Python 3.11, FastAPI, Streamlit, Pydantic, LangGraph with SQLite checkpoints, Google ADK, FastMCP, SQLAlchemy, pytest, ruff, Docker and GitHub Actions.
- Each component maps to a documented responsibility.
- `make test`, `make demo`, `make compare`, `make api` and `make ui` support a live walkthrough, and `docs/RUNBOOK.md` gives the steps.

## Final Recommendations for Participant
- **Strengths to Highlight**
  - Both frameworks are implemented behind one interface over shared specialist logic. They show 100% normalized parity across 20 scenario/outage combinations, measured over 120 runs.
  - Governance is defence-in-depth. The schema-level `Literal[True]` human review flag works together with the LangGraph interrupt, ADK approval gate, service-level separation of duties and API RBAC. There is no action surface for refunds or freezes.
  - The audit trail is tamper-evident through a hash chain with database triggers and a verification endpoint, and tests prove it.
  - Degradation is safe and explicit: outages, missing policy and LLM failures are each routed to humans, not guessed.
  - Engineering hygiene is strong: 105 tests, 97% coverage, lint-clean code, CI, Docker and thorough docs.
- **Areas for Improvement**
  - Replace the hashed embeddings with a semantic embedding model and a vector store such as Chroma, FAISS or pgvector. Add retrieval-quality metrics, for example recall@k on labelled queries.
  - Run and record at least one live Gemini or OpenAI intake evaluation, including accuracy against the fixtures, and keep the offline mode for CI.
  - Persist ADK sessions with `DatabaseSessionService` so the ADK approval state survives restarts as natively as the LangGraph checkpoints do.
  - Move investigations to an async worker or queue. Use PostgreSQL with DB-role append-only grants or WORM storage for the audit log, and an OIDC identity provider instead of demo users.
  - Add UI tests (Streamlit AppTest or Playwright), and scan retrieved policy text for injected instructions.
  - Push the repository to a remote and route changes through PRs with review comments to strengthen the Devin review evidence.
- **Learning Outcomes Demonstrated**
  - Designing human-in-the-loop agentic workflows with enforceable approval gates in LangGraph and Google ADK.
  - Grounded GenAI: schema-constrained extraction, citation-or-abstain RAG, and prompt-injection mitigation.
  - Secure API design for regulated domains: authentication and authorization, separation of duties, validation and audit immutability.
  - Framework evaluation through parity, reliability and latency measurement on shared fixtures.
  - Using an AI engineering assistant inside a reviewed, tested workflow kept separate from the runtime.
- **Final Verdict on Solution Quality**
  - **Excellent (91/100, Pass).** The solution is complete, technically sound and walkthrough-ready, and it meets every mandatory requirement with no critical failures. The remaining gaps concern production depth: semantic embeddings, live LLM evaluation, durable ADK sessions, scaling, and a formal PR review trail. They do not affect correctness or governance.
