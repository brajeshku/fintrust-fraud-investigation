# Architecture

## Layers

| Layer | Responsibility | Implementation |
|---|---|---|
| Presentation | Customer complaint form, analyst queue + review gate, KPI dashboard, auditor chain/anchor view | `ui/streamlit_app.py` (talks only to the REST API; AppTest-tested) |
| Microservice | Validation, OAuth2/JWT auth, RBAC, case lifecycle, review, audit views, KPIs, security headers, login rate limit, Swagger UI | `src/fintrust/api` (FastAPI) |
| Identity | `local` hashed synthetic user store or `oidc` (bank IdP tokens verified against JWKS, issuer, audience, role claim) | `src/fintrust/security/auth.py` |
| Service | Case persistence, runtime invocation, audit emission, human gate, segregation of duties, customer-safe views, KPIs | `src/fintrust/services/case_service.py`, `kpis.py` |
| Worker | `sync`: investigate inside the request (201). `async`: persist + `QUEUED` (202); workers claim cases with an atomic conditional `UPDATE` so each case is processed once | `src/fintrust/services/worker.py` |
| Orchestration | Same 5-agent workflow + human gate in two frameworks behind `InvestigationRuntime` | `runtimes/langgraph_runtime.py`, `runtimes/adk_runtime.py`, `runtimes/base.py` |
| Agents | Framework-independent specialist logic (pure functions returning typed models + trace steps) | `src/fintrust/agents/specialists.py` |
| GenAI knowledge | Intake prompt (versioned) + JSON schema validation; semantic policy RAG (local bge-small ONNX; hybrid/lexical modes) with citations, calibrated abstention and injection quarantine | `src/fintrust/genai`, `src/fintrust/rag` |
| Evidence | Four approved read-only tools; FastMCP adapter exposing the same tools | `src/fintrust/tools/evidence.py`, `src/fintrust/mcp/server.py` |
| Persistence / audit | Cases, investigation runs, reviews, hash-chained append-only audit events; LangGraph checkpoints and ADK sessions in SQLite; HMAC-signed chain-head anchors in an external append-only log | `src/fintrust/persistence/db.py`, `anchor.py` |

## End-to-end flow

```mermaid
sequenceDiagram
    actor C as Customer
    participant API as FastAPI
    participant S as CaseService
    participant R as Runtime (LangGraph | ADK)
    participant T as Evidence tools
    participant DB as Case DB + Audit
    actor A as Fraud analyst
    C->>API: POST /api/v1/cases (JWT, validated ComplaintIn)
    API->>S: submit()
    S->>DB: CASE_CREATED, INVESTIGATION_STARTED
    S->>R: investigate(case_id, complaint)
    R->>R: complaint_intake_agent (GenAI JSON + validation)
    R->>T: transaction_service, device_auth_service
    R->>T: customer_history_service
    R->>T: policy_search_service (RAG, citations / abstain)
    R->>R: reporting_recommendation_agent
    R-->>S: InvestigationReport (paused at human_review_gate)
    S->>DB: AGENT_STEP x5, EVIDENCE_COLLECTED, RECOMMENDATION_GENERATED, HUMAN_REVIEW_PENDING
    A->>API: POST /cases/{id}/review (decision, rationale, final_route)
    API->>S: review() – role, SoD, status checks
    S->>R: resume(case_id, decision) – validate_human_decision
    S->>DB: HUMAN_DECISION_RECORDED, CASE_ROUTED (routing only)
```

## Case state machine

`SUBMITTED → INVESTIGATING → PENDING_HUMAN_REVIEW → CLOSED_APPROVED | CLOSED_REROUTED`;
`INVESTIGATING → INVESTIGATION_FAILED` on an unexpected runtime error (audited, never auto-closed).
Only `CaseService.review()` – callable only by an `analyst` who did not submit the case – leaves `PENDING_HUMAN_REVIEW`.

## Common runtime interface

```python
class InvestigationRuntime(Protocol):
    name: str

    def investigate(self, case_id, complaint, outages=None) -> InvestigationReport: ...
    def resume(self, case_id, decision) -> dict: ...  # raises HumanGateError unless a valid analyst decision
```

Both runtimes call the same specialist functions with the same inputs, so outputs are comparable field by field
(`InvestigationReport.parity_view()` excludes only `runtime` and `trace`).

## Human gate – defence in depth

1. **Schema** – `InvestigationReport.human_review_required` is `Literal[True]`; `automated_actions_taken` must be empty.
2. **Runtime** – LangGraph pauses with `interrupt()` in `human_review_gate` (checkpointed in SQLite, survives restart);
   ADK's `ApprovalGateAgent` ends the sequence with `awaiting_human_review=True`, persisted by ADK's
   `DatabaseSessionService` (session id = case id), so a pending approval also survives a restart. Both `resume()` paths run
   `validate_human_decision` (analyst role, decision ∈ {APPROVE, REJECT}, rationale ≥ 20 chars, route on reject).
3. **Service** – role check, status check, segregation of duties, every denial audited.
4. **API** – `require_roles(Role.ANALYST)`; no refund / freeze / chargeback endpoints or tools exist.

## Data

All data is synthetic: `data/fixtures/*.json` (transactions, device/auth events, customer history, scenarios) and
`data/policies/*.md` (versioned policy documents with front-matter).

## Deployment topology

| Concern | Training build (this repo) | Production target |
|---|---|---|
| API | 1 uvicorn process, `processing_mode=sync` | N stateless API pods behind TLS ingress, `processing_mode=async`, `embedded_worker=false` |
| Investigation | inline or embedded worker thread | separate worker deployment polling the queue (or the same claim contract on SQS/Pub/Sub) |
| Case DB, checkpoints, ADK sessions | SQLite files in `var/` | PostgreSQL (`FINTRUST_DATABASE_URL`), append-only grants on `audit_events` |
| Audit anchors | JSON-lines file, HMAC key from env | object-lock (WORM) bucket, key in a secrets manager / HSM |
| Identity | hashed synthetic user store | `FINTRUST_AUTH_PROVIDER=oidc` against the bank IdP |
| Embeddings | `BAAI/bge-small-en-v1.5` ONNX, cached in `var/models`, CPU | same model baked into the image (no runtime download) |
