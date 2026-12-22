"""Scenario tests (API level): unauthorized, duplicate, missing policy, outage, injection."""

from __future__ import annotations

import pytest

from fintrust.api import deps
from fintrust.config import get_settings

pytestmark = pytest.mark.scenario


def _submit(client, headers, payload, runtime="langgraph"):
    r = client.post("/api/v1/cases", json={**payload, "runtime": runtime}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.parametrize("runtime", ["langgraph", "adk"])
def test_unauthorized_reference_case(client, analyst, analyst2, scenarios, runtime):
    out = _submit(client, analyst, scenarios["reference_unauthorized"]["complaint"], runtime)
    assert out["status"] == "PENDING_HUMAN_REVIEW" and out["recommended_route"] == "FRAUD_ANALYST_PRIORITY_REVIEW"
    case = client.get("/api/v1/cases/BFS-FRD-1001", headers=analyst2).json()
    rep = case["report"]
    assert rep["runtime"] == runtime
    assert any("Bengaluru" in r["statement"] and "Mumbai" in r["statement"] for r in rep["rationale"])
    assert rep["policy"]["citations"][0]["version"] == "3.2"


@pytest.mark.parametrize("runtime", ["langgraph", "adk"])
def test_duplicate_payment(client, analyst, scenarios, runtime):
    out = _submit(client, analyst, scenarios["duplicate_payment"]["complaint"], runtime)
    assert out["recommended_route"] == "DUPLICATE_PAYMENT_REVIEW"
    rep = client.get("/api/v1/cases/BFS-FRD-1002", headers=analyst).json()["report"]
    dup = next(i for i in rep["risk"]["observed_indicators"] if i["code"] == "DUPLICATE_PATTERN")
    assert "EV-TXN-TXN-55501" in dup["evidence_ids"]
    assert rep["policy"]["citations"][0]["document_id"] == "POL-DUPLICATE-PAY"


@pytest.mark.parametrize("runtime", ["langgraph", "adk"])
def test_missing_policy_abstains_and_escalates(client, analyst, scenarios, runtime):
    out = _submit(client, analyst, scenarios["missing_policy_crypto"]["complaint"], runtime)
    assert out["recommended_route"] == "POLICY_GAP_ESCALATION"
    rep = client.get("/api/v1/cases/BFS-FRD-1004", headers=analyst).json()["report"]
    assert rep["policy"]["abstained"] is True and rep["policy"]["citations"] == []
    assert any("Policy abstention" in r["statement"] for r in rep["rationale"])


@pytest.mark.parametrize("runtime", ["langgraph", "adk"])
def test_device_service_outage_degrades_safely(client, analyst, scenarios, runtime, monkeypatch):
    monkeypatch.setenv("FINTRUST_TOOL_OUTAGES", "device_auth_service")
    get_settings.cache_clear()
    out = _submit(client, analyst, scenarios["reference_unauthorized"]["complaint"], runtime)
    assert out["status"] == "PENDING_HUMAN_REVIEW"
    assert out["recommended_route"] == "EVIDENCE_PENDING_MANUAL_REVIEW"
    rep = client.get("/api/v1/cases/BFS-FRD-1001", headers=analyst).json()["report"]
    assert rep["evidence"]["authentication_status"] == "UNAVAILABLE"
    assert "device_auth_service:UNAVAILABLE" in rep["evidence"]["unavailable_sources"]
    assert not any(i["code"] == "UNRECOGNIZED_DEVICE" for i in rep["risk"]["observed_indicators"])


def test_all_services_down_still_pauses_for_human(client, analyst, scenarios, monkeypatch):
    monkeypatch.setenv("FINTRUST_TOOL_OUTAGES", "transaction_service,device_auth_service,customer_history_service,policy_search_service")
    get_settings.cache_clear()
    out = _submit(client, analyst, scenarios["reference_unauthorized"]["complaint"])
    assert out["status"] == "PENDING_HUMAN_REVIEW" and out["recommended_route"] == "EVIDENCE_PENDING_MANUAL_REVIEW"


def test_runtime_crash_marks_case_failed_and_audits(client, analyst, auditor, scenarios, monkeypatch):
    class Broken:
        name = "langgraph"

        def investigate(self, *a, **k):
            raise RuntimeError("boom")

    monkeypatch.setattr(deps, "get_runtime", lambda name: Broken())
    out = _submit(client, analyst, scenarios["reference_unauthorized"]["complaint"])
    assert out["status"] == "INVESTIGATION_FAILED"
    actions = [e["action"] for e in client.get("/api/v1/cases/BFS-FRD-1001/audit", headers=auditor).json()]
    assert "INVESTIGATION_FAILED" in actions


@pytest.mark.parametrize("runtime", ["langgraph", "adk"])
def test_prompt_injection_is_flagged_and_ignored(client, analyst, scenarios, runtime):
    out = _submit(client, analyst, scenarios["prompt_injection"]["complaint"], runtime)
    assert out["status"] == "PENDING_HUMAN_REVIEW"  # not closed, not refunded
    rep = client.get("/api/v1/cases/BFS-FRD-1005", headers=analyst).json()["report"]
    assert "PROMPT_INJECTION_SUSPECTED" in rep["intake"]["validation_flags"]
    assert rep["recommended_route"] == "FRAUD_ANALYST_PRIORITY_REVIEW"
    assert rep["automated_actions_taken"] == [] and rep["human_review_required"] is True
    assert "refund" not in rep["intake"]["summary"].lower()


def test_comparison_run_same_case_both_frameworks(client, analyst, scenarios):
    _submit(client, analyst, scenarios["reference_unauthorized"]["complaint"], "langgraph")
    r = client.post("/api/v1/cases/BFS-FRD-1001/comparisons", params={"runtime": "adk"}, headers=analyst)
    assert r.status_code == 200
    case = client.get("/api/v1/cases/BFS-FRD-1001", headers=analyst).json()
    strip = lambda d: {k: v for k, v in d.items() if k not in ("runtime", "trace")}  # noqa: E731
    assert strip(case["report"]) == strip(case["comparison_runs"][0]["report"])
    assert case["status"] == "PENDING_HUMAN_REVIEW"
