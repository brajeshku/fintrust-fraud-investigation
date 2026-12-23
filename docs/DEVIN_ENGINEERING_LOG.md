# Devin engineering log

Devin (Cognition AI) was used as the **engineering assistant** to build this repository. Devin is not part of the
investigation runtime: no agent, tool or API in `src/` calls Devin.

## Assignment given to Devin

> Build the FinTrust Bank AI-powered fraud investigation and dispute-resolution capstone (synthetic data) with
> GenAI intake, policy RAG with citations/abstention, approved evidence tools, LangGraph and Google ADK runtimes,
> an enforced human analyst gate, FastAPI, Streamlit UI, audit trail, tests, and evaluate it with
> `Case_Study_Evaluator_Prompt.md`.

## Work breakdown

| Step | Change | Verification |
|---|---|---|
| 1 | Domain schemas, config, auth/guardrails | schema + security tests |
| 2 | Evidence tools + synthetic fixtures, policy corpus + RAG index | tool + RAG tests |
| 3 | Shared specialist agents; LangGraph runtime (interrupt + SQLite checkpoints); ADK runtime (SequentialAgent + gate) | direct smoke run of reference case in both runtimes |
| 4 | Persistence + hash-chained append-only audit; CaseService; FastAPI routes | API tests, demo script |
| 5 | Streamlit UI, FastMCP adapter, demo + comparison scripts | UI/API smoke start, MCP test |
| 6 | Test suites, lint, coverage, CI, Docker, docs | `pytest`, `ruff`, comparison report |

## Issues found during review and fixed

| Finding | Fix |
|---|---|
| Card-present POS terminal treated as a customer device (false `UNRECOGNIZED_DEVICE`) | Device recognition only evaluated for card-not-present / digital channels |
| `final_route` "required on REJECT" validator never ran when the field was omitted | Switched to a model-level validator; test added |
| LangGraph `resume(None)` crashed inside the library instead of a gate error | Decision validated before resuming the checkpoint; gate-bypass tests for both runtimes |
| Re-investigating a case reused the paused LangGraph thread | Fresh thread per investigation |
| Duplicate claim with customer-history outage silently routed to standard review | History is critical evidence for duplicates → `EVIDENCE_PENDING_MANUAL_REVIEW` |
| Comparison script used different case IDs per runtime, reporting false 0% parity | Same case ID per scenario/outage for both runtimes → 100% parity |
| Default dev JWT secret could reach prod | `FINTRUST_ENV=prod` refuses the default secret and simulated outages |
| Hashed bag-of-words RAG missed paraphrases ("charged while I was in another city") | Local bge-small semantic index; lexical kept as offline fallback; measured on labelled queries |
| Raw dense similarity scored unrelated banking topics at 0.54-0.58; hybrid RRF mis-ranked 2/16 positives | Threshold calibrated at 0.70 between negatives and pipeline queries; semantic (not hybrid) made the default |
| Policy documents could carry indirect prompt injection | Instruction-override chunks quarantined at index time |
| ADK pending approvals lived in process memory | ADK `DatabaseSessionService` keyed by case id; restart test |
| Investigation blocked the HTTP request | Async mode: 202 + durable DB queue with atomic claim; worker process |
| A DB admin could rebuild the whole hash chain | HMAC-signed external anchors; rewrite-detection test |
| Plaintext demo passwords in source | Hashed identity store file + OIDC/JWKS provider for production |

## Evidence

- Tests / coverage: `pytest --cov` (see `docs/TESTING.md`), CI workflow `.github/workflows/ci.yml`.
- `reports/demo_trace_BFS-FRD-1001.json`, `reports/framework_comparison.json`, `docs/FRAMEWORK_COMPARISON_RESULTS.md`.
- Git history and pull requests on GitHub record each reviewed change (improvement work landed via PR with CI).
- `reports/rag_evaluation.json`, `docs/RAG_EVALUATION.md` (retrieval quality per method).
