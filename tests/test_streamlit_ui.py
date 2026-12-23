"""Streamlit UI tests (AppTest): the real script runs headless; its HTTP calls are routed to the FastAPI app."""

from __future__ import annotations

from pathlib import Path

import pytest
import requests
from streamlit.testing.v1 import AppTest

UI = str(Path(__file__).resolve().parents[1] / "ui" / "streamlit_app.py")


@pytest.fixture
def at(client, monkeypatch):
    def fake_request(method, url, headers=None, timeout=None, **kw):
        return client.request(method, url.replace("http://localhost:8000", ""), headers=headers, **kw)

    monkeypatch.setattr(requests, "request", fake_request)
    monkeypatch.setenv("FINTRUST_API_URL", "http://localhost:8000")
    return AppTest.from_file(UI, default_timeout=60)


def _login(at: AppTest, user: str, pw: str) -> AppTest:
    at.run()
    at.sidebar.text_input[0].set_value(user)
    at.sidebar.text_input[1].set_value(pw)
    at.sidebar.button[0].click()
    return at.run()


def test_login_page_shows_safety_banner_and_stops_before_tabs(at):
    at.run()
    assert not at.exception
    assert any("No refunds, freezes or fraud decisions" in i.value for i in at.info)
    assert len(at.tabs) == 0


def test_bad_password_shows_error(at):
    _login(at, "analyst.priya", "wrong-password")
    assert at.error and "token" not in at.session_state
    assert len(at.tabs) == 0


def test_customer_submits_dispute_and_sees_neutral_status(at):
    _login(at, "cust1024", "Customer@1024")
    assert not at.exception
    assert [t.label for t in at.tabs] == ["Submit complaint", "Cases"]
    at.button(key="FormSubmitter:complaint-Submit dispute").click()
    at.run()
    assert any(s.value == "HTTP 201" for s in at.success)
    body = at.json[0].value
    assert "recommended_route" not in body and "PENDING_HUMAN_REVIEW" in body


def test_analyst_reviews_case_through_human_gate(at, client):
    cust = client.post("/api/v1/auth/token", json={"username": "cust1024", "password": "Customer@1024"}).json()["access_token"]
    from tests.conftest import SCENARIOS

    client.post("/api/v1/cases", json=SCENARIOS["reference_unauthorized"]["complaint"], headers={"Authorization": f"Bearer {cust}"})
    _login(at, "analyst.priya", "Analyst@123")
    labels = [t.label for t in at.tabs]
    assert labels == ["Submit complaint", "Cases", "Review queue", "KPIs"]
    assert any("Human decision gate" in h.value for h in at.subheader)
    rationale = next(t for t in at.text_area if t.label.startswith("Rationale"))
    rationale.set_value("Location mismatch and unrecognised device justify priority review.")
    at.button(key="FormSubmitter:review-Record disposition").click()
    at.run()
    assert any(s.value == "HTTP 200" for s in at.success)


def test_auditor_sees_chain_verification_anchor_and_kpis(at):
    _login(at, "auditor.meera", "Auditor@123")
    assert [t.label for t in at.tabs] == ["Cases", "KPIs", "Audit"]
    assert any("Hash chain valid: True" in s.value for s in at.success)
    next(b for b in at.button if b.label.startswith("Anchor audit head")).click()
    at.run()
    assert any(s.value.startswith("Anchor #1") for s in at.success)
    assert any("External anchors valid: True" in s.value for s in at.success)
    assert any(m.label == "Automated actions taken" and m.value == "0" for m in at.metric)
