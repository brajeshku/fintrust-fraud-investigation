# FinTrust Bank – AI-Powered Fraud Investigation & Dispute Resolution

> Synthetic training data only. No real customer data, credentials or banking systems are used.

**Participant:** Brajesh Kumar · **Case study:** AI-Powered Banking Fraud Investigation and Dispute Resolution (FinTrust Bank)

FinTrust receives disputes about unauthorized card payments, duplicate charges and suspicious digital transfers.
This project is a working, explainable and **human-governed** investigation assistant that:

1. accepts a dispute complaint through a REST API or a Streamlit banking portal,
2. extracts structured complaint facts with GenAI (schema-validated JSON, prompt-injection aware),
3. collects evidence through **four approved read-only tools** (transaction, device/authentication, customer history, policy search),
4. retrieves bank policy with **RAG, citations (document / version / section / chunk) and explicit abstention**,
5. orchestrates five specialist agents in **both LangGraph and Google ADK** behind one common runtime interface,
6. produces an evidence-linked recommendation with contradictions and missing evidence surfaced,
7. **stops at a mandatory human-review gate** – only an authenticated fraud analyst can record the disposition,
8. persists cases, runs, reviews and a **hash-chained, append-only audit log** with **signed external anchors**,
9. reports **business KPIs** (analyst preparation time saved, queue age, SLA attainment, recommendation acceptance),
10. ships an interactive **Swagger UI** (`/docs`) with an OAuth2 **Authorize** button and ready-to-run examples.

The AI never refunds, freezes, or decides fraud. `InvestigationReport` enforces this at schema level
(`human_review_required: Literal[True]`, `automated_actions_taken` max length 0,
`fraud_determination: "RESERVED_FOR_HUMAN_ANALYST"`), and no refund/freeze endpoint or tool exists.

## Reference case result (`BFS-FRD-1001 / CUST-1024 / TXN-98765`, INR 45,000)

| | LangGraph | Google ADK |
|---|---|---|
| Recommended route | `FRAUD_ANALYST_PRIORITY_REVIEW` | `FRAUD_ANALYST_PRIORITY_REVIEW` |
| Priority | HIGH (indicator score 7) | HIGH (indicator score 7) |
| Indicators | location mismatch (Bengaluru vs Mumbai), card-not-present, high value, unrecognized device DEV-77X1, auth NOT_CONFIRMED | identical |
| Contradiction surfaced | Bengaluru login LOGIN-5000 on recognized device preceded Mumbai payment | identical |
| Missing evidence | confirmed OTP / 3-D Secure result | identical |
| Policy citations | POL-CARD-UNAUTH v3.2 §3, §2, §4 | identical |
| Status | `PENDING_HUMAN_REVIEW` | `PENDING_HUMAN_REVIEW` |

Full trace: [`reports/demo_trace_BFS-FRD-1001.json`](reports/demo_trace_BFS-FRD-1001.json).

## Architecture (summary)

```
Presentation      Streamlit banking portal (customer / analyst / auditor)        ui/streamlit_app.py
Microservice      FastAPI + OAuth2/JWT + RBAC + validation + headers + Swagger    src/fintrust/api
Identity          local hashed user store (training) | OIDC/JWKS (bank IdP)       src/fintrust/security/auth.py
Service           CaseService: persistence, human gate, segregation of duties     src/fintrust/services
Worker            sync (201) or async (202 + durable DB queue, atomic claim)      src/fintrust/services/worker.py
Orchestration     InvestigationRuntime  ─┬─ LangGraphRuntime (StateGraph, interrupt, SQLite checkpoints)
                                         └─ AdkRuntime (SequentialAgent + gate, DatabaseSessionService)
Agents            intake · transaction/device · risk/history · policy · reporting  src/fintrust/agents
GenAI / RAG       intake prompt v1.3 + JSON schema; semantic RAG (bge-small ONNX)   src/fintrust/genai, rag
                  with citations, calibrated abstention, policy-injection quarantine
Evidence tools    4 read-only tools (+ FastMCP adapter)                            src/fintrust/tools, mcp
Persistence/Audit SQLAlchemy: cases, runs, reviews, hash-chained audit events       src/fintrust/persistence
                  + HMAC-signed head anchors in an external append-only log
Metrics           business KPIs (time saved, SLA, queue age, acceptance, safety)   src/fintrust/services/kpis.py
```

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/AGENTS.md](docs/AGENTS.md) ·
[docs/API.md](docs/API.md) · [docs/SECURITY.md](docs/SECURITY.md) · [docs/TESTING.md](docs/TESTING.md) ·
[docs/FRAMEWORK_COMPARISON.md](docs/FRAMEWORK_COMPARISON.md) · [docs/DEVIN_ENGINEERING_LOG.md](docs/DEVIN_ENGINEERING_LOG.md) ·
[docs/RUNBOOK.md](docs/RUNBOOK.md) · [docs/BUSINESS_KPIS.md](docs/BUSINESS_KPIS.md) · [docs/RAG_EVALUATION.md](docs/RAG_EVALUATION.md)

## Quick start

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env

make test        # 140+ tests: scenarios, security, parity, RAG quality, Swagger, UI (AppTest), worker, anchors
make demo        # end-to-end reference case through the API, both runtimes, human gate, audit verify
make compare     # LangGraph vs ADK: 5 fixtures x 4 outage profiles x 3 runs -> docs/FRAMEWORK_COMPARISON_RESULTS.md
make api         # Swagger UI: http://localhost:8000/docs  (/ redirects there; ReDoc at /redoc)
python scripts/evaluate_rag.py   # retrieval quality -> docs/RAG_EVALUATION.md
make ui          # http://localhost:8501
docker compose up --build   # API + UI
```

## Swagger UI (present and test the API)

1. `make api`, open http://localhost:8000/docs.
2. Click **Authorize**, enter a demo username/password below (leave client id/secret empty), click **Authorize**.
3. `POST /api/v1/cases` → **Try it out** → **Execute**: the reference case example is pre-filled.
4. Re-authorize as `analyst.priya` and call `POST /api/v1/cases/{case_id}/review` with the pre-filled decision.
5. As `auditor.meera`: `GET /api/v1/audit/verify`, `POST /api/v1/audit/anchors`, `GET /api/v1/metrics/kpis`.

Synthetic demo identities (PBKDF2 hashes only, in `data/identity/users.json`; production uses `FINTRUST_AUTH_PROVIDER=oidc`):

| Username | Password | Role |
|---|---|---|
| `cust1024` | `Customer@1024` | customer (CUST-1024) |
| `analyst.priya` / `analyst.arjun` | `Analyst@123` / `Analyst@456` | fraud analyst |
| `auditor.meera` | `Auditor@123` | auditor (read-only) |
| `admin.ops` | `Admin@123` | admin |

## Optional hosted LLM

Default `FINTRUST_LLM_PROVIDER=offline` uses a deterministic extractor so tests and parity comparisons are reproducible.
Set `gemini` + `GOOGLE_API_KEY` or `openai` + `OPENAI_API_KEY` to use a hosted model; its JSON is validated against
`IntakeResult`, the validated API category stays authoritative, and any failure falls back offline with a flag.

## Repository layout

```
src/fintrust/      application package (see architecture above)
data/identity/     synthetic user store (password hashes only)
data/eval/         labelled policy-retrieval queries (positives + out-of-scope negatives)
data/fixtures/     synthetic transactions, device/auth events, customer history, test scenarios
data/policies/     versioned synthetic policy documents (front-matter: id, title, version, effective date)
tests/             pytest suites (scenario, security, parity markers)
scripts/           run_demo.py, compare_frameworks.py, evaluate_rag.py
ui/                Streamlit portal
docs/              architecture, agents, API, security, testing, framework comparison, Devin log, runbook
reports/           generated evidence (demo trace, framework comparison JSON)
```
