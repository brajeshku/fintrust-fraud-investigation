# Testing strategy

Run: `make test` (or `pytest --cov`). Markers: `-m scenario`, `-m security`, `-m parity`.
All tests run offline with synthetic fixtures; each test gets an isolated SQLite DB and checkpoint store.

| Suite | Covers |
|---|---|
| `test_scenarios.py` | Unauthorized reference case, duplicate payment, missing policy (abstain → `POLICY_GAP_ESCALATION`), device-service outage, all-services outage, runtime crash → `INVESTIGATION_FAILED`, prompt injection, same case on both frameworks via API |
| `test_runtimes_parity.py` | 5 fixtures × 5 outage profiles identical normalized output in LangGraph and ADK; checkpoint/interrupt; checkpoint survives restart; 5 gate-bypass attempts × 2 runtimes |
| `test_api_security.py` | AuthN, token tampering, rate limit, 422 validation, ownership, RBAC, segregation of duties, full review flow + audit events, no refund/freeze endpoints, append-only audit, hash-chain tamper detection, prod config guard |
| `test_intake_genai.py` | Structured extraction, unknown fields, PII masking, invalid/failed LLM fallback, category authority, schema rejection |
| `test_policy_rag.py` | Chunk metadata, semantic embeddings (384-d), paraphrase retrieval vs lexical, abstention on all out-of-scope queries, retrieval-quality targets (top-1 = recall@3 = 1.0, false citations = 0), lexical fallback, policy-injection quarantine |
| `test_openapi_swagger.py` | `/` → `/docs`, Swagger/ReDoc served, OAuth2 password flow + security on protected routes, examples valid, Authorize → submit → review end to end |
| `test_adk_persistence.py` | ADK sessions in SQLite: pending approval survives a restart, gate closes after decision, no replay |
| `test_async_worker.py` | Async mode: 202 + `QUEUED`, worker claims exactly once, expired claim lease requeued after a worker crash, audit chain intact, embedded worker thread |
| `test_governance_extensions.py` | Signed audit anchors detect a full chain rewrite and anchor-log tampering; hashed identity store; OIDC/JWKS (issuer, audience, role, no `system`); KPIs + SLA breach |
| `test_streamlit_ui.py` | Streamlit AppTest: login, safety banner, customer submission (neutral view), analyst human gate, auditor chain/anchors/KPIs |
| `test_evidence_tools.py` | Evidence/source IDs, ownership, outage behaviour, read-only fixtures |
| `test_llm_providers.py` | Hosted LLM JSON contract (network mocked), non-JSON rejection |
| `test_mcp_adapter.py` | FastMCP exposes exactly the 4 read-only tools |

Additional evidence: `scripts/evaluate_rag.py` (lexical vs semantic vs hybrid → `docs/RAG_EVALUATION.md`), `scripts/run_demo.py` (API end-to-end) and `scripts/compare_frameworks.py`
(120 runs → `docs/FRAMEWORK_COMPARISON_RESULTS.md`). CI (`.github/workflows/ci.yml`) runs lint, tests with
coverage + JUnit, and the framework comparison on Python 3.11 and 3.12, uploading `reports/` as an artifact.
