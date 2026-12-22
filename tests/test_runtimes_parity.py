"""Parity and orchestration tests: the same shared fixtures through LangGraph and Google ADK."""

from __future__ import annotations

import pytest

from fintrust.domain.schemas import ComplaintIn
from fintrust.runtimes.adk_runtime import AdkRuntime
from fintrust.runtimes.base import HumanGateError, InvestigationRuntime
from fintrust.runtimes.langgraph_runtime import LangGraphRuntime
from tests.conftest import SCENARIOS

OUTAGES = [set(), {"device_auth_service"}, {"policy_search_service"}, {"customer_history_service"}, {"transaction_service"}]


@pytest.fixture(scope="module")
def runtimes():
    return LangGraphRuntime(), AdkRuntime()


def test_both_runtimes_implement_common_interface(runtimes):
    assert all(isinstance(r, InvestigationRuntime) for r in runtimes)


@pytest.mark.parity
@pytest.mark.parametrize("key", list(SCENARIOS))
@pytest.mark.parametrize("outages", OUTAGES, ids=lambda o: ",".join(sorted(o)) or "no-outage")
def test_same_fixture_same_normalized_output(runtimes, key, outages):
    lg, adk = runtimes
    c = ComplaintIn(**SCENARIOS[key]["complaint"])
    a = lg.investigate(f"{c.case_id}", c, outages)
    b = adk.investigate(f"{c.case_id}", c, outages)
    assert a.runtime == "langgraph" and b.runtime == "adk"
    assert a.parity_view() == b.parity_view()
    assert [s.agent for s in a.trace] == [s.agent for s in b.trace]
    if not outages:
        assert a.recommended_route.value == SCENARIOS[key]["expected_route"]
        assert a.review_priority.value == SCENARIOS[key]["expected_priority"]


@pytest.mark.parity
def test_reference_case_end_to_end_in_both_runtimes(runtimes):
    c = ComplaintIn(**SCENARIOS["reference_unauthorized"]["complaint"])
    for rt in runtimes:
        rep = rt.investigate("BFS-FRD-1001", c)
        codes = {i.code for i in rep.risk.observed_indicators}
        assert {"LOCATION_MISMATCH", "UNRECOGNIZED_DEVICE", "AUTH_UNCONFIRMED", "HIGH_VALUE"} <= codes
        assert rep.evidence.authentication_status == "NOT_CONFIRMED"
        assert rep.evidence.device_recognized is False
        assert any("authentication" in m.lower() for m in rep.risk.missing_evidence)
        assert rep.policy.citations[0].document_id == "POL-CARD-UNAUTH"
        assert rep.human_review_required is True and rep.automated_actions_taken == []
        assert rep.fraud_determination == "RESERVED_FOR_HUMAN_ANALYST" and rep.risk.verdict == "NOT_DETERMINED_BY_AI"
        assert all(
            r.evidence_ids
            for r in rep.rationale
            if "indicator" not in r.statement and "Open evidence" not in r.statement and "Recommended route" not in r.statement
        )
        decision = {
            "analyst_id": "analyst.priya",
            "analyst_role": "analyst",
            "decision": "APPROVE",
            "rationale": "Indicators and missing OTP justify priority review.",
            "decided_at": "2026-12-22T10:00:00+00:00",
        }
        out = rt.resume("BFS-FRD-1001", decision)
        assert out["final_route"] == "FRAUD_ANALYST_PRIORITY_REVIEW" and out["analyst_id"] == "analyst.priya"


def test_langgraph_checkpoints_and_interrupt():
    lg = LangGraphRuntime()
    c = ComplaintIn(**SCENARIOS["reference_unauthorized"]["complaint"])
    lg.investigate("BFS-FRD-2001", c)
    assert lg.pending_gate("BFS-FRD-2001")
    history = lg.checkpoint_history("BFS-FRD-2001")
    assert history[0] == "human_review_gate" and "policy_retrieval_agent" in history


def test_langgraph_checkpoint_survives_restart(tmp_path):
    path = str(tmp_path / "ck.db")
    c = ComplaintIn(**SCENARIOS["duplicate_payment"]["complaint"])
    LangGraphRuntime(path).investigate("BFS-FRD-2002", c)
    fresh = LangGraphRuntime(path)  # simulates process restart
    assert fresh.pending_gate("BFS-FRD-2002")
    out = fresh.resume(
        "BFS-FRD-2002",
        {
            "analyst_id": "a",
            "analyst_role": "analyst",
            "decision": "REJECT",
            "rationale": "Merchant confirmed two separate baskets were purchased.",
            "final_route": "STANDARD_DISPUTE_REVIEW",
            "decided_at": "t",
        },
    )
    assert out["final_route"] == "STANDARD_DISPUTE_REVIEW"


@pytest.mark.parametrize("rt_cls", [LangGraphRuntime, AdkRuntime])
@pytest.mark.parametrize(
    "bad",
    [
        None,
        {"analyst_id": "bot", "analyst_role": "system", "decision": "APPROVE", "rationale": "x" * 30, "decided_at": "t"},
        {"analyst_id": "a", "analyst_role": "analyst", "decision": "APPROVE", "rationale": "ok", "decided_at": "t"},
        {"analyst_id": "a", "analyst_role": "analyst", "decision": "REFUND", "rationale": "x" * 30, "decided_at": "t"},
        {"analyst_id": "a", "analyst_role": "analyst", "decision": "REJECT", "rationale": "x" * 30, "decided_at": "t"},
    ],
)
def test_human_gate_cannot_be_bypassed(rt_cls, bad):
    rt = rt_cls()
    c = ComplaintIn(**SCENARIOS["reference_unauthorized"]["complaint"])
    rt.investigate("BFS-FRD-3001", c)
    with pytest.raises(HumanGateError):
        rt.resume("BFS-FRD-3001", bad)


@pytest.mark.parametrize("rt_cls", [LangGraphRuntime, AdkRuntime])
def test_resume_without_pending_investigation_rejected(rt_cls):
    with pytest.raises(HumanGateError):
        rt_cls().resume(
            "BFS-FRD-9999", {"analyst_id": "a", "analyst_role": "analyst", "decision": "APPROVE", "rationale": "x" * 30, "decided_at": "t"}
        )
