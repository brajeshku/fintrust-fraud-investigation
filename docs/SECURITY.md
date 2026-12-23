# Security, privacy and threat model

| Threat | Control | Test |
|---|---|---|
| Unauthenticated access | JWT (HS256, 30-min TTL, issuer claim) on every case/audit route | `test_requires_authentication`, `test_tampered_token_rejected` |
| Brute-force login | 5 failures / 60 s per user+IP → 429; PBKDF2-SHA256 (200k) password hashes, constant-time compare | `test_wrong_password_and_rate_limit` |
| Horizontal privilege (customer A reads B) | Ownership check on submit/view; 404 for invisible cases | `test_customer_*` |
| Vertical privilege (customer/auditor closes case) | `require_roles(ANALYST)` + service check + runtime `validate_human_decision` | `test_only_analyst_can_record_disposition`, `test_human_gate_cannot_be_bypassed` |
| Self-approval / AI auto-approval | Segregation of duties (submitter ≠ reviewer); runtime rejects `analyst_role != analyst` | `test_segregation_of_duties`, comparison script self-approval check |
| Prompt injection in complaint | Pattern detection, delimiting, system prompt, category authority, no action tools exist | `test_prompt_injection_is_flagged_and_ignored` |
| Malformed / oversize input, mass assignment | Strict Pydantic models, ID regexes, `extra="forbid"`, length limits | `test_complaint_schema_*`, `test_validation_errors_return_422` |
| Hallucinated LLM output | JSON-only, schema validation, fallback + flag | `test_invalid_llm_output_*`, `test_openai_non_json_*` |
| Ungrounded policy claims | Citation-or-abstain with a calibrated semantic threshold; false-citation rate 0 on labelled out-of-scope queries | `test_abstains_on_out_of_scope_queries`, `test_retrieval_quality_meets_targets` |
| Indirect prompt injection via policy documents | Policy chunks with instruction-override text are quarantined at index time and never cited | `test_policy_chunks_with_instruction_override_are_quarantined` |
| Whole-chain audit rewrite by a DB admin | HMAC-signed, linked chain-head anchors in an external append-only log (WORM in prod); key not in DB | `test_anchor_detects_full_chain_rewrite`, `test_tampered_anchor_log_is_detected` |
| Identity spoofing / role escalation | OIDC mode verifies IdP RS256 tokens (JWKS, issuer, audience, expiry); `system` role can never be asserted by a token | `test_oidc_*`, `test_system_role_cannot_be_asserted_by_token` |
| Plaintext credentials in code | Local identity store holds PBKDF2 hashes only; unknown users get timing-equalised failure | `test_local_identity_store_holds_hashes_only` |
| Audit tampering | Append-only ORM guards + SQLite triggers + SHA-256 hash chain verification | `test_audit_log_is_append_only`, `test_audit_chain_detects_tampering` |
| Evidence service outage | Tools return `UNAVAILABLE`; route `EVIDENCE_PENDING_MANUAL_REVIEW`; no inference from missing data | `test_device_service_outage_degrades_safely` |
| PII leakage | PII masked before LLM; customers receive status-only view (no risk data) | `test_pii_is_redacted_before_llm`, `test_customer_sees_only_own_cases_and_limited_view` |
| Insecure prod config | `FINTRUST_ENV=prod` refuses default JWT secret, default anchor key and simulated outages; OIDC mode requires issuer + JWKS | `test_prod_refuses_default_jwt_secret_and_outages` |
| Clickjacking / sniffing / caching | `X-Frame-Options: DENY`, `nosniff`, `no-store`, `Referrer-Policy` | `test_security_headers` |
| Container | Non-root user (uid 10001), slim base, no secrets baked in | `Dockerfile` |

Production hardening backlog: secrets manager for JWT/anchor keys, PostgreSQL with DB-role-level append-only grants,
anchor log on object-lock storage, TLS termination, central (Redis) rate limiting, SIEM export.
