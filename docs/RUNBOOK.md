# Runbook / live walkthrough

1. `make test` – show suites passing (scenario, security, parity).
2. `make api` and `make ui`; log in as `cust1024` and submit the reference scenario (`BFS-FRD-1001`).
3. Log in as `analyst.priya` – open the review queue, show rationale with evidence IDs, citations
   (POL-CARD-UNAUTH v3.2), contradiction, missing OTP evidence; click **Run comparison on adk** – identical route/priority.
4. Try to review as `auditor.meera` → 403. Review as analyst with rationale → case `CLOSED_APPROVED`.
5. Log in as `auditor.meera` – verify audit chain (valid) and inspect events.
6. Outage drill: `FINTRUST_TOOL_OUTAGES=device_auth_service make api` → `EVIDENCE_PENDING_MANUAL_REVIEW`.
7. `make compare` – regenerate framework comparison; `python scripts/evaluate_rag.py` – retrieval quality.
8. Swagger demo: open `/docs`, **Authorize**, run the pre-filled `POST /cases`, then `/review`, `/audit/anchors`, `/metrics/kpis`.
9. Async mode: `FINTRUST_PROCESSING_MODE=async make api` → `202 QUEUED`, the embedded worker moves it to `PENDING_HUMAN_REVIEW`.
   Scale out with `FINTRUST_EMBEDDED_WORKER=false` and separate `python -m fintrust.services.worker` processes.

Ops notes: SQLite files live in `var/` (`FINTRUST_DATABASE_URL`, `FINTRUST_CHECKPOINT_DB_PATH`,
`FINTRUST_ADK_SESSION_DB_PATH`); audit anchors in `FINTRUST_AUDIT_ANCHOR_PATH` (WORM bucket in production); the embedding
model is cached in `var/models`; health at `/health`;
application logs via Python `logging`; a runtime exception marks the case `INVESTIGATION_FAILED` and is audited.
