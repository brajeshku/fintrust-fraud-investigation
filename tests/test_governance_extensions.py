"""Audit anchoring, identity providers (local store + OIDC/JWKS) and business KPIs."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import jwt
import pytest
import sqlalchemy
from cryptography.hazmat.primitives.asymmetric import rsa

from fintrust.api.deps import get_database
from fintrust.config import get_settings
from fintrust.persistence.anchor import anchor_audit_head, verify_anchors
from fintrust.persistence.db import GENESIS, AuditEvent, _event_hash, verify_audit_chain
from fintrust.security import auth
from fintrust.security.auth import Role, authenticate, decode_token

REVIEW = {"decision": "APPROVE", "rationale": "Evidence reviewed; the recommended route is appropriate."}


def _submit_and_review(client, customer, analyst, payload):
    cid = client.post("/api/v1/cases", json=payload, headers=customer).json()["case_id"]
    assert client.post(f"/api/v1/cases/{cid}/review", json=REVIEW, headers=analyst).status_code == 200
    return cid


# ------------------------------------------------------------------ audit anchoring
def test_anchor_api_and_verification(client, customer, analyst, auditor, complaint_payload):
    _submit_and_review(client, customer, analyst, complaint_payload)
    a = client.post("/api/v1/audit/anchors", headers=auditor)
    assert a.status_code == 201 and len(a.json()["signature"]) == 64 and a.json()["anchor_no"] == 1
    v = client.get("/api/v1/audit/anchors/verify", headers=auditor).json()
    assert v["valid"] and v["anchors_checked"] == 1
    assert client.post("/api/v1/audit/anchors", headers=customer).status_code == 403


def test_anchor_detects_full_chain_rewrite(client, customer, analyst, complaint_payload):
    """An attacker with DB access drops the triggers and re-hashes the whole chain: the internal check
    passes, but the external anchor no longer matches."""
    _submit_and_review(client, customer, analyst, complaint_payload)
    db = get_database()
    with db.SessionLocal() as s:
        anchor_audit_head(s)
    with db.engine.begin() as conn:
        conn.execute(sqlalchemy.text("DROP TRIGGER audit_no_update"))
        rows = conn.execute(sqlalchemy.text("SELECT seq FROM audit_events ORDER BY seq")).all()
        conn.execute(sqlalchemy.text("UPDATE audit_events SET actor='mallory' WHERE seq=:s"), {"s": rows[1][0]})
    with db.SessionLocal() as s:  # rebuild hashes so the in-DB chain looks valid again
        prev = GENESIS
        for ev in s.execute(sqlalchemy.select(AuditEvent).order_by(AuditEvent.seq)).scalars():
            h = _event_hash(prev, ev.event_id, ev.case_id, ev.actor, ev.actor_role, ev.action, ev.details, ev.created_at)
            s.execute(sqlalchemy.text("UPDATE audit_events SET prev_hash=:p, hash=:h WHERE seq=:s"), {"p": prev, "h": h, "s": ev.seq})
            prev = h
        s.commit()
    with db.SessionLocal() as s:
        assert verify_audit_chain(s)["valid"] is True  # in-DB check alone is fooled
        res = verify_anchors(s)
    assert res["valid"] is False and "no longer matches" in res["problem"]


def test_tampered_anchor_log_is_detected(client, customer, analyst, complaint_payload):
    _submit_and_review(client, customer, analyst, complaint_payload)
    with get_database().SessionLocal() as s:
        anchor_audit_head(s)
        path = get_settings().audit_anchor_path
        rec = json.loads(path.read_text())
        rec["head_hash"] = "f" * 64
        path.write_text(json.dumps(rec) + "\n")
        assert verify_anchors(s)["problem"] == "anchor signature or linkage invalid"


# ------------------------------------------------------------------ identity
def test_local_identity_store_holds_hashes_only():
    raw = get_settings().identity_store_path.read_text()
    assert "Analyst@123" not in raw and "Customer@1024" not in raw
    p = authenticate("analyst.priya", "Analyst@123")
    assert p and p.role == Role.ANALYST
    assert authenticate("ghost.user", "whatever123") is None


def test_system_role_cannot_be_asserted_by_token():
    s = get_settings()
    now = datetime.now(UTC)
    tok = jwt.encode(
        {"sub": "x", "role": "system", "iat": now, "exp": now + timedelta(minutes=5), "iss": "fintrust-case-api"}, s.jwt_secret, "HS256"
    )
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(tok)


@pytest.fixture
def oidc(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setenv("FINTRUST_AUTH_PROVIDER", "oidc")
    monkeypatch.setenv("FINTRUST_OIDC_ISSUER", "https://login.fintrust.example/")
    monkeypatch.setenv("FINTRUST_OIDC_JWKS_URL", "https://login.fintrust.example/jwks")
    get_settings.cache_clear()

    class _Client:
        def get_signing_key_from_jwt(self, _t):
            return type("K", (), {"key": key.public_key()})()

    monkeypatch.setattr(auth, "_jwks_client", lambda _url: _Client())

    def issue(**claims):
        now = datetime.now(UTC)
        base = {"iss": "https://login.fintrust.example/", "aud": "fintrust-case-api", "iat": now, "exp": now + timedelta(minutes=5)}
        return jwt.encode({**base, **claims}, key, algorithm="RS256", headers={"kid": "k1"})

    return issue


def test_oidc_tokens_verified_against_idp_keys(oidc, client):
    tok = oidc(sub="priya@fintrust.example", fintrust_role="analyst")
    assert decode_token(tok).role == Role.ANALYST
    r = client.get("/api/v1/cases/review-queue", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200
    assert authenticate("analyst.priya", "Analyst@123") is None  # no local passwords in OIDC mode


@pytest.mark.parametrize(
    "claims",
    [
        {"sub": "a", "fintrust_role": "analyst", "aud": "other-app"},
        {"sub": "a", "fintrust_role": "analyst", "iss": "https://evil.example/"},
        {"sub": "a"},
        {"sub": "a", "fintrust_role": "system"},
    ],
)
def test_oidc_rejects_wrong_audience_issuer_or_role(oidc, claims):
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(oidc(**claims))


# ------------------------------------------------------------------ KPIs
def test_kpis_reflect_operations(client, customer, analyst, analyst2, auditor, scenarios):
    _submit_and_review(client, customer, analyst, dict(scenarios["reference_unauthorized"]["complaint"]))
    dup = dict(scenarios["duplicate_payment"]["complaint"])
    client.post("/api/v1/cases", json=dup, headers=_cust_for(client, dup["customer_id"]))
    k = client.get("/api/v1/metrics/kpis", headers=auditor)
    assert k.status_code == 200
    k = k.json()
    assert k["volume"]["cases_total"] == 2
    assert k["queue"]["pending_human_review"] == 1 and k["queue"]["open_sla_breaches"] == 0
    assert k["decisions"]["decided_total"] == 1 and k["decisions"]["recommendation_acceptance_rate"] == 1.0
    assert k["decisions"]["sla_attainment_rate"] == 1.0
    assert k["efficiency"]["analyst_minutes_saved_per_case"] > 40
    assert k["quality_and_safety"]["automated_actions_taken"] == 0
    assert k["quality_and_safety"]["cases_closed_without_human_decision"] == 0
    assert client.get("/api/v1/metrics/kpis", headers=customer).status_code == 403


def test_kpis_flag_sla_breach_for_aged_case(client, customer, auditor, complaint_payload):
    from fintrust.services.kpis import compute_kpis

    client.post("/api/v1/cases", json=complaint_payload, headers=customer)
    with get_database().SessionLocal() as s:
        k = compute_kpis(s, now=datetime.now(UTC) + timedelta(hours=10))
    assert k["queue"]["open_sla_breaches"] == 1 and k["queue"]["oldest_pending_hours"] >= 10


def _cust_for(client, customer_id):
    users = {
        "CUST-1024": ("cust1024", "Customer@1024"),
        "CUST-2048": ("cust2048", "Customer@2048"),
        "CUST-3072": ("cust3072", "Customer@3072"),
        "CUST-4096": ("cust4096", "Customer@4096"),
    }
    u, pw = users[customer_id]
    return {"Authorization": "Bearer " + client.post("/api/v1/auth/token", json={"username": u, "password": pw}).json()["access_token"]}
