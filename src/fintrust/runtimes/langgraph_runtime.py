"""LangGraph implementation: explicit typed state, SQLite checkpoints and a human-review interrupt."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from fintrust.agents import specialists as sp
from fintrust.domain.schemas import (
    ComplaintIn,
    IntakeResult,
    InvestigationReport,
    PolicyRetrieval,
    RiskAssessment,
    TraceStep,
    TransactionDeviceEvidence,
)
from fintrust.runtimes.base import HumanGateError, validate_human_decision


class InvestigationState(TypedDict, total=False):
    case_id: str
    complaint: dict[str, Any]
    outages: list[str]
    intake: dict[str, Any]
    evidence: dict[str, Any]
    risk: dict[str, Any]
    policy: dict[str, Any]
    trace: list[dict[str, Any]]
    report: dict[str, Any]
    human_decision: dict[str, Any]
    final_routing: dict[str, Any]


def _c(state: InvestigationState) -> ComplaintIn:
    return ComplaintIn.model_validate(state["complaint"])


def _o(state: InvestigationState) -> set[str] | None:
    return set(state["outages"]) if state.get("outages") is not None else None


def _trace(state: InvestigationState, step: TraceStep) -> list[dict[str, Any]]:
    return [*state.get("trace", []), step.model_dump()]


def intake_node(state: InvestigationState) -> InvestigationState:
    r, step = sp.intake_agent(_c(state))
    return {"intake": r.model_dump(mode="json"), "trace": _trace(state, step)}


def evidence_node(state: InvestigationState) -> InvestigationState:
    ev, step = sp.transaction_device_agent(_c(state), _o(state))
    return {"evidence": ev.model_dump(mode="json"), "trace": _trace(state, step)}


def risk_node(state: InvestigationState) -> InvestigationState:
    ra, step = sp.risk_history_agent(
        _c(state), IntakeResult.model_validate(state["intake"]), TransactionDeviceEvidence.model_validate(state["evidence"]), _o(state)
    )
    return {"risk": ra.model_dump(mode="json"), "trace": _trace(state, step)}


def policy_node(state: InvestigationState) -> InvestigationState:
    pr, step = sp.policy_agent(_c(state), RiskAssessment.model_validate(state["risk"]), _o(state))
    return {"policy": pr.model_dump(mode="json"), "trace": _trace(state, step)}


def report_node(state: InvestigationState) -> InvestigationState:
    rep = sp.reporting_agent(
        state["case_id"],
        "langgraph",
        _c(state),
        IntakeResult.model_validate(state["intake"]),
        TransactionDeviceEvidence.model_validate(state["evidence"]),
        RiskAssessment.model_validate(state["risk"]),
        PolicyRetrieval.model_validate(state["policy"]),
        [TraceStep.model_validate(t) for t in state["trace"]],
    )
    return {"report": rep.model_dump(mode="json")}


def human_review_node(state: InvestigationState) -> InvestigationState:
    """Interrupts the graph. Execution only continues when resumed with an analyst decision."""
    decision = interrupt(
        {
            "case_id": state["case_id"],
            "recommended_route": state["report"]["recommended_route"],
            "review_priority": state["report"]["review_priority"],
            "message": "Awaiting authorised fraud analyst disposition.",
        }
    )
    return {"human_decision": validate_human_decision(decision, state["report"]["recommended_route"])}


def finalize_node(state: InvestigationState) -> InvestigationState:
    if not state.get("human_decision"):
        raise HumanGateError("finalize reached without a human decision")
    return {"final_routing": {**state["human_decision"], "case_id": state["case_id"], "runtime": "langgraph"}}


def build_graph(checkpointer: Any) -> Any:
    g = StateGraph(InvestigationState)
    g.add_node("complaint_intake_agent", intake_node)
    g.add_node("transaction_device_evidence_agent", evidence_node)
    g.add_node("risk_indicator_history_agent", risk_node)
    g.add_node("policy_retrieval_agent", policy_node)
    g.add_node("reporting_recommendation_agent", report_node)
    g.add_node("human_review_gate", human_review_node)
    g.add_node("finalize_routing", finalize_node)
    g.add_edge(START, "complaint_intake_agent")
    g.add_edge("complaint_intake_agent", "transaction_device_evidence_agent")
    g.add_edge("transaction_device_evidence_agent", "risk_indicator_history_agent")
    g.add_edge("risk_indicator_history_agent", "policy_retrieval_agent")
    g.add_edge("policy_retrieval_agent", "reporting_recommendation_agent")
    g.add_edge("reporting_recommendation_agent", "human_review_gate")
    g.add_edge("human_review_gate", "finalize_routing")
    g.add_edge("finalize_routing", END)
    return g.compile(checkpointer=checkpointer)


class LangGraphRuntime:
    name = "langgraph"

    def __init__(self, checkpoint_path: str | None = None) -> None:
        if checkpoint_path:
            Path(checkpoint_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(checkpoint_path, check_same_thread=False)
            self.checkpointer: Any = SqliteSaver(self._conn)
        else:
            self.checkpointer = InMemorySaver()
        self.graph = build_graph(self.checkpointer)
        self._lock = threading.Lock()

    @staticmethod
    def _cfg(case_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": f"case:{case_id}"}}

    def investigate(self, case_id: str, complaint: ComplaintIn, outages: set[str] | None = None) -> InvestigationReport:
        init: InvestigationState = {"case_id": case_id, "complaint": complaint.model_dump(mode="json"), "trace": []}
        if outages is not None:
            init["outages"] = sorted(outages)
        with self._lock:
            # A re-investigation starts a fresh thread; prior checkpoints are discarded only for this case.
            if self.graph.get_state(self._cfg(case_id)).values:
                self.checkpointer.delete_thread(f"case:{case_id}")
            self.graph.invoke(init, self._cfg(case_id))
            snap = self.graph.get_state(self._cfg(case_id))
        if snap.next != ("human_review_gate",):
            raise RuntimeError(f"Graph did not pause at the human-review gate (next={snap.next})")
        return InvestigationReport.model_validate(snap.values["report"])

    def pending_gate(self, case_id: str) -> bool:
        return self.graph.get_state(self._cfg(case_id)).next == ("human_review_gate",)

    def checkpoint_history(self, case_id: str) -> list[str]:
        return [",".join(s.next) or "END" for s in self.graph.get_state_history(self._cfg(case_id))]

    def resume(self, case_id: str, decision: dict[str, Any]) -> dict[str, Any]:
        if not self.pending_gate(case_id):
            raise HumanGateError(f"No investigation for {case_id} is paused at the human-review gate.")
        route = self.graph.get_state(self._cfg(case_id)).values["report"]["recommended_route"]
        validate_human_decision(decision, route)  # reject before touching the checkpoint
        with self._lock:
            out = self.graph.invoke(Command(resume=decision), self._cfg(case_id))
        return out["final_routing"]
