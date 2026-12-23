"""API, authentication, access control, human gate enforcement and audit integrity."""

from __future__ import annotations

import pytest
import sqlalchemy

from fintrust.api.deps import get_database
from fintrust.persistence.db import AuditEvent, AuditImmutableError

pytestmark = pytest.mark.security

REVIEW = {"decision": "APPROVE", "rationale": "Location mismatch and unrecognised device justify priority review."}


def _create(client, headers, payload, runtime="langgraph"):
    r = client.post("/api/v1/cases", json={**payload, "runtime": runtime}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and len(body["approved_tools"]) >= 3 and set(body["runtimes"]) == {"langgraph", "adk"}


def test_security_headers(client):
    h = client.get("/health").headers
    assert h["X-Content-Type-Options"] == "nosniff" and h["X-Frame-Options"] == "DENY"


def test_requires_authentication(client, complaint_payload):
    assert client.post("/api/v1/cases", json=complaint_payload).status_code == 401
    assert client.get("/api/v1/cases", headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401


def test_tampered_token_rejected(client, customer):
    tok = customer["Authorization"].split()[1]
    bad = tok[:-4] + ("AAAA" if tok[-4:] != "AAAA" else "BBBB")
    assert client.get("/api/v1/cases", headers={"Authorization": f"Bearer {bad}"}).status_code == 401


def test_wrong_password_and_rate_limit(client):
    for _ in range(5):
        assert client.post("/api/v1/auth/token", json={"username": "analyst.priya", "password": "wrong-pass"}).status_code == 401
    assert client.post("/api/v1/auth/token", json={"username": "analyst.priya", "password": "wrong-pass"}).status_code == 429


def test_validation_errors_return_422(client, customer, complaint_payload):
    complaint_payload["amount"] = -1
    assert client.post("/api/v1/cases", json=complaint_payload, headers=customer).status_code == 422
    complaint_payload["amount"] = 10
    complaint_payload["auto_refund"] = True
    assert client.post("/api/v1/cases", json=complaint_payload, headers=customer).status_code == 422


def test_customer_cannot_file_for_another_customer(client, other_customer, complaint_payload):
    assert client.post("/api/v1/cases", json=complaint_payload, headers=other_customer).status_code == 403


def test_customer_sees_only_own_cases_and_limited_view(client, customer, other_customer, complaint_payload):
    out = _create(client, customer, complaint_payload)
    assert "recommended_route" not in out
    own = client.get("/api/v1/cases/BFS-FRD-1001", headers=customer).json()
    assert own["status"] == "PENDING_HUMAN_REVIEW" and "report" not in own
    assert client.get("/api/v1/cases/BFS-FRD-1001", headers=other_customer).status_code == 404
    assert client.get("/api/v1/cases", headers=other_customer).json() == []


def test_duplicate_case_id_conflict(client, analyst, complaint_payload):
    _create(client, analyst, complaint_payload)
    assert client.post("/api/v1/cases", json=complaint_payload, headers=analyst).status_code == 409


@pytest.mark.parametrize("who", ["customer", "auditor", "admin"])
def test_only_analyst_can_record_disposition(client, request, analyst, complaint_payload, who):
    _create(client, analyst, complaint_payload)
    assert client.post("/api/v1/cases/BFS-FRD-1001/review", json=REVIEW, headers=request.getfixturevalue(who)).status_code == 403


def test_segregation_of_duties(client, analyst, complaint_payload):
    _create(client, analyst, complaint_payload)
    assert client.post("/api/v1/cases/BFS-FRD-1001/review", json=REVIEW, headers=analyst).status_code == 403


def test_review_requires_rationale_and_route_on_reject(client, customer, analyst, complaint_payload):
    _create(client, customer, complaint_payload)
    assert (
        client.post("/api/v1/cases/BFS-FRD-1001/review", json={"decision": "APPROVE", "rationale": "ok"}, headers=analyst).status_code
        == 422
    )
    assert (
        client.post("/api/v1/cases/BFS-FRD-1001/review", json={"decision": "REJECT", "rationale": "x" * 30}, headers=analyst).status_code
        == 422
    )
    assert (
        client.post("/api/v1/cases/BFS-FRD-1001/review", json={"decision": "REFUND", "rationale": "x" * 30}, headers=analyst).status_code
        == 422
    )


@pytest.mark.parametrize("runtime", ["langgraph", "adk"])
def test_full_human_gate_flow_and_audit(client, customer, analyst, auditor, complaint_payload, runtime):
    _create(client, customer, complaint_payload, runtime)
    queue = client.get("/api/v1/cases/review-queue", headers=analyst).json()
    assert [q["case_id"] for q in queue] == ["BFS-FRD-1001"]
    r = client.post(
        "/api/v1/cases/BFS-FRD-1001/review",
        json={
            "decision": "REJECT",
            "rationale": "OTP later confirmed by issuer; route as standard dispute.",
            "final_route": "STANDARD_DISPUTE_REVIEW",
        },
        headers=analyst,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["analyst_id"] == "analyst.priya" and body["final_route"] == "STANDARD_DISPUTE_REVIEW"
    assert body["recommended_route"] == "FRAUD_ANALYST_PRIORITY_REVIEW" and len(body["audit_event_ids"]) == 2 and body["decided_at"]
    case = client.get("/api/v1/cases/BFS-FRD-1001", headers=analyst).json()
    assert case["status"] == "CLOSED_REROUTED" and case["review"]["rationale"].startswith("OTP")
    # second decision rejected - case already closed
    assert client.post("/api/v1/cases/BFS-FRD-1001/review", json=REVIEW, headers=analyst).status_code == 409
    events = client.get("/api/v1/cases/BFS-FRD-1001/audit", headers=auditor).json()
    actions = [e["action"] for e in events]
    for a in (
        "CASE_CREATED",
        "AGENT_STEP",
        "EVIDENCE_COLLECTED",
        "RECOMMENDATION_GENERATED",
        "HUMAN_REVIEW_PENDING",
        "HUMAN_DECISION_RECORDED",
        "CASE_ROUTED",
    ):
        assert a in actions
    assert set(body["audit_event_ids"]) <= {e["event_id"] for e in events}
    assert client.get("/api/v1/audit/verify", headers=auditor).json()["valid"] is True
    assert client.get("/api/v1/cases/review-queue", headers=analyst).json() == []


def test_customer_cannot_view_audit_or_queue(client, customer, complaint_payload):
    _create(client, customer, complaint_payload)
    assert client.get("/api/v1/cases/BFS-FRD-1001/audit", headers=customer).status_code == 403
    assert client.get("/api/v1/audit/events", headers=customer).status_code == 403
    assert client.get("/api/v1/cases/review-queue", headers=customer).status_code == 403


def test_no_refund_or_freeze_endpoints_exist(client):
    paths = " ".join(client.app.openapi()["paths"]).lower()
    for word in ("refund", "freeze", "block", "chargeback"):
        assert word not in paths


def test_audit_log_is_append_only(client, customer, complaint_payload):
    _create(client, customer, complaint_payload)
    db = get_database()
    with db.SessionLocal() as s:
        ev = s.query(AuditEvent).first()
        ev.action = "TAMPERED"
        with pytest.raises(AuditImmutableError):
            s.flush()
        s.rollback()
        with pytest.raises(AuditImmutableError):
            s.delete(s.query(AuditEvent).first())
            s.flush()
    with db.engine.begin() as conn, pytest.raises(sqlalchemy.exc.DatabaseError):
        conn.execute(sqlalchemy.text("UPDATE audit_events SET action='X'"))
    with db.engine.begin() as conn, pytest.raises(sqlalchemy.exc.DatabaseError):
        conn.execute(sqlalchemy.text("DELETE FROM audit_events"))


def test_audit_chain_detects_tampering(client, customer, auditor, complaint_payload):
    _create(client, customer, complaint_payload)
    db = get_database()
    with db.engine.begin() as conn:
        conn.execute(sqlalchemy.text("DROP TRIGGER audit_no_update"))
        conn.execute(sqlalchemy.text("UPDATE audit_events SET actor='mallory' WHERE seq=2"))
    v = client.get("/api/v1/audit/verify", headers=auditor).json()
    assert v["valid"] is False and v["broken_at"]


def test_prod_refuses_default_jwt_secret_and_outages(monkeypatch):
    from fintrust.config import Settings

    monkeypatch.setenv("FINTRUST_ENV", "prod")
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(_env_file=None)
    monkeypatch.setenv("FINTRUST_JWT_SECRET", "x" * 40)
    with pytest.raises(ValueError, match="AUDIT_ANCHOR_KEY"):
        Settings(_env_file=None)
    monkeypatch.setenv("FINTRUST_AUDIT_ANCHOR_KEY", "y" * 40)
    monkeypatch.setenv("FINTRUST_TOOL_OUTAGES", "device_auth_service")
    with pytest.raises(ValueError, match="outages"):
        Settings(_env_file=None)


def test_oidc_mode_requires_issuer_and_jwks(monkeypatch):
    from fintrust.config import Settings

    monkeypatch.setenv("FINTRUST_AUTH_PROVIDER", "oidc")
    with pytest.raises(ValueError, match="OIDC"):
        Settings()
