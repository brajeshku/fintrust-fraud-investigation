"""Async processing: submit returns 202 + QUEUED; the worker claims and investigates; human gate unchanged."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fintrust.api.deps import get_database
from fintrust.config import get_settings
from fintrust.persistence.db import verify_audit_chain
from fintrust.services.worker import build_worker


@pytest.fixture
def async_client(monkeypatch):
    monkeypatch.setenv("FINTRUST_PROCESSING_MODE", "async")
    monkeypatch.setenv("FINTRUST_EMBEDDED_WORKER", "false")  # drive the worker deterministically
    get_settings.cache_clear()
    from fintrust.api.main import create_app

    return TestClient(create_app())


def _login(c: TestClient, u: str, pw: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + c.post("/api/v1/auth/token", json={"username": u, "password": pw}).json()["access_token"]}


def test_submit_is_queued_then_worker_investigates(async_client, complaint_payload):
    c = async_client
    cust = _login(c, "cust1024", "Customer@1024")
    r = c.post("/api/v1/cases", json=complaint_payload, headers=cust)
    assert r.status_code == 202 and r.json()["status"] == "QUEUED"
    cid = r.json()["case_id"]
    assert c.get(f"/api/v1/cases/{cid}", headers=cust).json()["status"] == "QUEUED"

    worker = build_worker()
    assert worker.drain() == [cid]
    assert worker.process_next() is None  # queue empty; a case is never processed twice

    analyst = _login(c, "analyst.priya", "Analyst@123")
    case = c.get(f"/api/v1/cases/{cid}", headers=analyst).json()
    assert case["status"] == "PENDING_HUMAN_REVIEW" and case["report"]["human_review_required"] is True
    actions = [e["action"] for e in c.get(f"/api/v1/cases/{cid}/audit", headers=analyst).json()]
    assert actions[:2] == ["CASE_CREATED", "INVESTIGATION_QUEUED"] and "HUMAN_REVIEW_PENDING" in actions
    with get_database().SessionLocal() as db:
        assert verify_audit_chain(db)["valid"]


def test_embedded_worker_thread_drains_queue(monkeypatch, complaint_payload):
    import time

    monkeypatch.setenv("FINTRUST_PROCESSING_MODE", "async")
    monkeypatch.setenv("FINTRUST_WORKER_POLL_SECONDS", "0.05")
    get_settings.cache_clear()
    from fintrust.api.main import create_app

    with TestClient(create_app()) as c:
        cust = _login(c, "cust1024", "Customer@1024")
        cid = c.post("/api/v1/cases", json=complaint_payload, headers=cust).json()["case_id"]
        for _ in range(200):
            if c.get(f"/api/v1/cases/{cid}", headers=cust).json()["status"] == "PENDING_HUMAN_REVIEW":
                break
            time.sleep(0.05)
        assert c.get(f"/api/v1/cases/{cid}", headers=cust).json()["status"] == "PENDING_HUMAN_REVIEW"


def test_expired_claim_is_requeued_after_worker_crash(async_client, complaint_payload):
    from datetime import timedelta

    from sqlalchemy import update

    from fintrust.persistence.db import CaseRecord, utcnow

    c = async_client
    cust = _login(c, "cust1024", "Customer@1024")
    cid = c.post("/api/v1/cases", json=complaint_payload, headers=cust).json()["case_id"]
    worker = build_worker()
    assert worker._claim() == cid  # claimed, then the worker "crashes" before investigating
    assert worker.requeue_expired() == []  # lease still valid: not stolen from a live worker
    with get_database().SessionLocal() as db:
        db.execute(update(CaseRecord).where(CaseRecord.case_id == cid).values(updated_at=utcnow() - timedelta(hours=1)))
        db.commit()
    assert worker.requeue_expired() == [cid]
    assert worker.drain() == [cid]
    analyst = _login(c, "analyst.priya", "Analyst@123")
    assert c.get(f"/api/v1/cases/{cid}", headers=analyst).json()["status"] == "PENDING_HUMAN_REVIEW"
    actions = [e["action"] for e in c.get(f"/api/v1/cases/{cid}/audit", headers=analyst).json()]
    assert "INVESTIGATION_REQUEUED" in actions
    with get_database().SessionLocal() as db:
        assert verify_audit_chain(db)["valid"]
