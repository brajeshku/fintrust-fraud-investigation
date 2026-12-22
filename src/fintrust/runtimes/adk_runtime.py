"""Google ADK implementation: a coordinator (SequentialAgent) of specialised agents and an
application-level approval gate. The ADK run always ends at the gate; closing a case requires
`resume()` with a validated analyst decision, invoked only by the case service."""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from collections.abc import AsyncGenerator, Coroutine
from typing import Any, TypeVar

from google.adk.agents import BaseAgent, SequentialAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions
from google.adk.runners import InMemoryRunner
from google.genai import types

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

APP_NAME = "fintrust_adk"
T = TypeVar("T")


def _state(ctx: InvocationContext) -> dict[str, Any]:
    return dict(ctx.session.state)


def _complaint(st: dict[str, Any]) -> ComplaintIn:
    return ComplaintIn.model_validate(st["complaint"])


def _outages(st: dict[str, Any]) -> set[str] | None:
    return set(st["outages"]) if st.get("outages") is not None else None


def _event(agent: BaseAgent, ctx: InvocationContext, text: str, delta: dict[str, Any]) -> Event:
    return Event(
        author=agent.name,
        invocation_id=ctx.invocation_id,
        content=types.Content(role="model", parts=[types.Part(text=text)]),
        actions=EventActions(state_delta=delta),
    )


class ComplaintIntakeAgent(BaseAgent):
    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        st = _state(ctx)
        r, step = sp.intake_agent(_complaint(st))
        yield _event(self, ctx, r.summary, {"intake": r.model_dump(mode="json"), "trace": [*st.get("trace", []), step.model_dump()]})


class TransactionDeviceEvidenceAgent(BaseAgent):
    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        st = _state(ctx)
        ev, step = sp.transaction_device_agent(_complaint(st), _outages(st))
        yield _event(
            self,
            ctx,
            f"auth={ev.authentication_status}",
            {"evidence": ev.model_dump(mode="json"), "trace": [*st["trace"], step.model_dump()]},
        )


class RiskIndicatorHistoryAgent(BaseAgent):
    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        st = _state(ctx)
        ra, step = sp.risk_history_agent(
            _complaint(st),
            IntakeResult.model_validate(st["intake"]),
            TransactionDeviceEvidence.model_validate(st["evidence"]),
            _outages(st),
        )
        yield _event(
            self,
            ctx,
            f"{len(ra.observed_indicators)} indicators",
            {"risk": ra.model_dump(mode="json"), "trace": [*st["trace"], step.model_dump()]},
        )


class PolicyRetrievalAgent(BaseAgent):
    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        st = _state(ctx)
        pr, step = sp.policy_agent(_complaint(st), RiskAssessment.model_validate(st["risk"]), _outages(st))
        yield _event(
            self,
            ctx,
            "abstained" if pr.abstained else "cited",
            {"policy": pr.model_dump(mode="json"), "trace": [*st["trace"], step.model_dump()]},
        )


class ReportingRecommendationAgent(BaseAgent):
    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        st = _state(ctx)
        rep = sp.reporting_agent(
            st["case_id"],
            "adk",
            _complaint(st),
            IntakeResult.model_validate(st["intake"]),
            TransactionDeviceEvidence.model_validate(st["evidence"]),
            RiskAssessment.model_validate(st["risk"]),
            PolicyRetrieval.model_validate(st["policy"]),
            [TraceStep.model_validate(t) for t in st["trace"]],
        )
        yield _event(self, ctx, rep.recommended_route.value, {"report": rep.model_dump(mode="json")})


class ApprovalGateAgent(BaseAgent):
    """Marks the case as awaiting human review and stops; it has no ability to approve."""

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        yield _event(
            self,
            ctx,
            "Awaiting authorised fraud analyst disposition.",
            {"awaiting_human_review": True, "gate": "APPLICATION_LEVEL_APPROVAL_REQUIRED"},
        )


def build_coordinator() -> SequentialAgent:
    return SequentialAgent(
        name="fintrust_investigation_coordinator",
        description="Coordinates specialist investigation agents and stops at the human approval gate.",
        sub_agents=[
            ComplaintIntakeAgent(name="complaint_intake_agent"),
            TransactionDeviceEvidenceAgent(name="transaction_device_evidence_agent"),
            RiskIndicatorHistoryAgent(name="risk_indicator_history_agent"),
            PolicyRetrievalAgent(name="policy_retrieval_agent"),
            ReportingRecommendationAgent(name="reporting_recommendation_agent"),
            ApprovalGateAgent(name="human_approval_gate"),
        ],
    )


def _run_sync(coro: Coroutine[Any, Any, T]) -> T:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(1) as ex:  # called from inside an event loop
        return ex.submit(asyncio.run, coro).result()


class AdkRuntime:
    name = "adk"

    def __init__(self) -> None:
        self.coordinator = build_coordinator()
        self._pending: dict[str, str] = {}  # case_id -> recommended route awaiting the gate
        self._events: dict[str, list[str]] = {}
        self._lock = threading.Lock()

    async def _ainvestigate(self, case_id: str, complaint: ComplaintIn, outages: set[str] | None) -> InvestigationReport:
        runner = InMemoryRunner(agent=self.coordinator, app_name=APP_NAME)
        state: dict[str, Any] = {"case_id": case_id, "complaint": complaint.model_dump(mode="json"), "trace": []}
        if outages is not None:
            state["outages"] = sorted(outages)
        session = await runner.session_service.create_session(app_name=APP_NAME, user_id="case-service", state=state)
        authors: list[str] = []
        msg = types.Content(role="user", parts=[types.Part(text=f"Investigate case {case_id}")])
        async for ev in runner.run_async(user_id="case-service", session_id=session.id, new_message=msg):
            authors.append(ev.author)
        final = await runner.session_service.get_session(app_name=APP_NAME, user_id="case-service", session_id=session.id)
        if not final or not final.state.get("awaiting_human_review"):
            raise RuntimeError("ADK coordinator did not reach the approval gate")
        self._events[case_id] = authors
        return InvestigationReport.model_validate(final.state["report"])

    def investigate(self, case_id: str, complaint: ComplaintIn, outages: set[str] | None = None) -> InvestigationReport:
        report = _run_sync(self._ainvestigate(case_id, complaint, outages))
        with self._lock:
            self._pending[case_id] = report.recommended_route.value
        return report

    def agent_events(self, case_id: str) -> list[str]:
        return self._events.get(case_id, [])

    def resume(self, case_id: str, decision: dict[str, Any], recommended_route: str | None = None) -> dict[str, Any]:
        with self._lock:
            route = self._pending.get(case_id) or recommended_route
            if route is None:
                raise HumanGateError(f"No ADK investigation for {case_id} is awaiting approval.")
            rec = validate_human_decision(decision, route)
            self._pending.pop(case_id, None)
        return {**rec, "case_id": case_id, "runtime": "adk"}
