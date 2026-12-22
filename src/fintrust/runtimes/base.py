"""Common runtime interface: LangGraph and Google ADK are interchangeable behind this protocol."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from fintrust.domain.schemas import ComplaintIn, InvestigationReport, ReviewRoute


class HumanGateError(PermissionError):
    """Raised when a disposition is attempted without a valid, authorised human decision."""


@runtime_checkable
class InvestigationRuntime(Protocol):
    name: str

    def investigate(self, case_id: str, complaint: ComplaintIn, outages: set[str] | None = None) -> InvestigationReport:
        """Run the agent workflow up to (and pausing at) the human-review gate."""

    def resume(self, case_id: str, decision: dict[str, Any]) -> dict[str, Any]:
        """Resume after an authorised analyst decision; returns the final routing record."""


def validate_human_decision(decision: dict[str, Any] | None, recommended_route: str) -> dict[str, Any]:
    """Shared gate validation used by both runtimes. The runtime can never self-approve."""
    if not decision:
        raise HumanGateError("Human decision required: the runtime cannot close a case on its own.")
    if decision.get("analyst_role") != "analyst" or not decision.get("analyst_id"):
        raise HumanGateError("Only an authenticated fraud analyst may record a disposition.")
    if decision.get("decision") not in {"APPROVE", "REJECT"}:
        raise HumanGateError("Decision must be APPROVE or REJECT.")
    if len((decision.get("rationale") or "").strip()) < 20:
        raise HumanGateError("A written rationale (>= 20 characters) is mandatory.")
    final_route = recommended_route if decision["decision"] == "APPROVE" else decision.get("final_route")
    if final_route is None:
        raise HumanGateError("final_route is required when rejecting the recommended route.")
    return {
        "analyst_id": decision["analyst_id"],
        "decision": decision["decision"],
        "rationale": decision["rationale"].strip(),
        "recommended_route": recommended_route,
        "final_route": ReviewRoute(final_route).value,
        "decided_at": decision["decided_at"],
    }
