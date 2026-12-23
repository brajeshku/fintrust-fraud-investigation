"""ADK sessions persist in SQLite: a pending approval survives a process restart (new runtime instance)."""

from __future__ import annotations

import pytest

from fintrust.domain.schemas import ComplaintIn
from fintrust.runtimes.adk_runtime import AdkRuntime
from fintrust.runtimes.base import HumanGateError
from tests.conftest import SCENARIOS

DECISION = {
    "analyst_id": "analyst.priya",
    "analyst_role": "analyst",
    "decision": "APPROVE",
    "rationale": "Evidence reviewed; recommended route is appropriate.",
    "decided_at": "2026-12-01T10:00:00+05:30",
}


def test_pending_approval_survives_restart(tmp_path):
    db = str(tmp_path / "adk.db")
    report = AdkRuntime(db).investigate("BFS-FRD-7001", ComplaintIn(**SCENARIOS["reference_unauthorized"]["complaint"]))

    restarted = AdkRuntime(db)  # simulates a new API process
    events = restarted.agent_events("BFS-FRD-7001")
    assert events[0] == "complaint_intake_agent" and events[-1] == "human_approval_gate"

    out = restarted.resume("BFS-FRD-7001", DECISION)
    assert out["decision"] == "APPROVE" and out["recommended_route"] == report.recommended_route.value
    assert AdkRuntime(db).agent_events("BFS-FRD-7001")[-1] == "human_analyst"


def test_gate_closes_after_decision_and_cannot_be_replayed(tmp_path):
    db = str(tmp_path / "adk.db")
    AdkRuntime(db).investigate("BFS-FRD-7002", ComplaintIn(**SCENARIOS["duplicate_payment"]["complaint"]))
    AdkRuntime(db).resume("BFS-FRD-7002", DECISION)
    with pytest.raises(HumanGateError):
        AdkRuntime(db).resume("BFS-FRD-7002", DECISION)


def test_unknown_case_has_no_pending_gate(tmp_path):
    with pytest.raises(HumanGateError):
        AdkRuntime(str(tmp_path / "adk.db")).resume("BFS-FRD-7999", DECISION)
