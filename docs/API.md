# REST API (`/api/v1`) – Swagger UI at `/docs`, ReDoc at `/redoc`, schema at `/openapi.json`

Swagger UI: click **Authorize** (OAuth2 password flow against `/api/v1/auth/oauth2/token`), then **Try it out** on any
endpoint; request bodies are pre-filled with valid synthetic examples, and authorization persists across reloads.

| Method | Path | Roles | Purpose |
|---|---|---|---|
| POST | `/auth/token` | public | JSON login → JWT for a synthetic user (5 failed attempts / 60 s → 429) |
| POST | `/auth/oauth2/token` | public | Same, OAuth2 password form (used by Swagger **Authorize**) |
| POST | `/cases` | customer (own `customer_id` only), analyst, admin | Submit complaint; `201` after inline investigation (sync mode) or `202` + `QUEUED` (async mode, worker investigates) |
| GET | `/cases` | all | List cases (customers: own only) |
| GET | `/cases/review-queue` | analyst | Cases in `PENDING_HUMAN_REVIEW` with route/priority |
| GET | `/cases/{case_id}` | all (customer: own, limited view) | Case, report, comparison runs, review |
| POST | `/cases/{case_id}/comparisons?runtime=adk` | analyst, admin | Re-run the same case on the other framework (does not change status) |
| POST | `/cases/{case_id}/review` | analyst (not the submitter) | Record APPROVE / REJECT + rationale (+ `final_route` on reject) |
| GET | `/cases/{case_id}/audit` | analyst, auditor, admin | Case audit trail |
| GET | `/audit/events` | auditor, admin | Global audit log |
| GET | `/audit/verify` | auditor, admin | Verify SHA-256 hash chain |
| POST | `/audit/anchors` | auditor, admin | Sign the chain head (HMAC-SHA256) and append it to the external anchor log |
| GET | `/audit/anchors/verify` | auditor, admin | Verify anchor signatures/linkage and that anchored heads still match the DB |
| GET | `/metrics/kpis` | analyst, auditor, admin | Business KPIs (see BUSINESS_KPIS.md) |
| GET | `/health` | public | Runtimes, LLM mode, approved tools, policy chunk count |

## Example

```bash
TOKEN=$(curl -s localhost:8000/api/v1/auth/token -H 'content-type: application/json' \
  -d '{"username":"cust1024","password":"Customer@1024"}' | jq -r .access_token)

curl -s localhost:8000/api/v1/cases -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' -d '{
  "case_id":"BFS-FRD-1001","customer_id":"CUST-1024","transaction_id":"TXN-98765",
  "allegation_type":"unauthorized","amount":45000,"currency":"INR","channel":"CARD_ONLINE",
  "merchant_or_beneficiary":"QuickBuy Electronics Online","customer_reported_location":"Bengaluru",
  "complaint_text":"I did not make this online payment. I was in Bengaluru and the payment shows Mumbai. I never shared my OTP."}'
# -> 201 {"case_id":"BFS-FRD-1001","status":"PENDING_HUMAN_REVIEW", ...}
```

Errors: 401 unauthenticated / bad token, 403 role or ownership or segregation-of-duties, 404 not visible,
409 duplicate case or not awaiting review, 422 schema validation (unknown fields are rejected), 429 login throttled.
