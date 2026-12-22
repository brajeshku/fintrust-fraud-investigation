"""Approved, read-only evidence tools.

Each tool returns a `ToolResult` with an evidence ID and source ID. Tools never mutate data. Outages
can be simulated through `FINTRUST_TOOL_OUTAGES` (or per-call `outages`) to test safe degradation.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from functools import lru_cache
from typing import Any

from fintrust.config import get_settings
from fintrust.domain.schemas import ToolResult, ToolStatus
from fintrust.rag.policy_index import get_policy_index

TRANSACTION_TOOL = "transaction_service"
DEVICE_TOOL = "device_auth_service"
HISTORY_TOOL = "customer_history_service"
POLICY_TOOL = "policy_search_service"
APPROVED_TOOLS = (TRANSACTION_TOOL, DEVICE_TOOL, HISTORY_TOOL, POLICY_TOOL)


class ToolUnavailableError(RuntimeError):
    pass


@lru_cache
def _load(name: str) -> dict[str, Any]:
    return json.loads((get_settings().fixtures_dir / name).read_text(encoding="utf-8"))


def _check(tool: str, outages: set[str] | None) -> None:
    if tool in (outages if outages is not None else get_settings().outage_set):
        raise ToolUnavailableError(f"{tool} is unavailable (simulated outage)")


def _guarded(tool: str, fn: Callable[[], ToolResult], outages: set[str] | None) -> ToolResult:
    try:
        _check(tool, outages)
        return fn()
    except ToolUnavailableError as exc:
        return ToolResult(tool=tool, status=ToolStatus.UNAVAILABLE, message=str(exc))


def get_transaction(transaction_id: str, customer_id: str, outages: set[str] | None = None) -> ToolResult:
    def _run() -> ToolResult:
        txn = next((t for t in _load("transactions.json")["transactions"] if t["transaction_id"] == transaction_id), None)
        if txn is None:
            return ToolResult(tool=TRANSACTION_TOOL, status=ToolStatus.NOT_FOUND, message="Transaction not found")
        if txn["customer_id"] != customer_id:
            return ToolResult(
                tool=TRANSACTION_TOOL, status=ToolStatus.FORBIDDEN, message="Transaction does not belong to the stated customer"
            )
        return ToolResult(
            tool=TRANSACTION_TOOL, status=ToolStatus.OK, evidence_id=f"EV-TXN-{transaction_id}", source_id=txn["source_id"], data=dict(txn)
        )

    return _guarded(TRANSACTION_TOOL, _run, outages)


def get_device_auth_evidence(customer_id: str, transaction_id: str, device_id: str | None, outages: set[str] | None = None) -> ToolResult:
    def _run() -> ToolResult:
        d = _load("devices.json")
        known = [x for x in d["devices"] if x["customer_id"] == customer_id]
        events = [e for e in d["authentication_events"] if e["customer_id"] == customer_id]
        txn_auth = [e for e in events if e["transaction_id"] == transaction_id]
        recognized = None if device_id is None else any(x["device_id"] == device_id for x in known)
        if not txn_auth:
            auth_status = "NOT_AVAILABLE"
        elif any(e["result"] == "SUCCESS" for e in txn_auth):
            auth_status = "CONFIRMED"
        else:
            auth_status = "NOT_CONFIRMED"
        return ToolResult(
            tool=DEVICE_TOOL,
            status=ToolStatus.OK,
            evidence_id=f"EV-DEV-{transaction_id}",
            source_id=f"DEVICE-INTEL/{customer_id}",
            data={
                "transaction_device_id": device_id,
                "device_recognized": recognized,
                "known_devices": [x["device_id"] for x in known],
                "authentication_status": auth_status,
                "events": sorted(events, key=lambda e: e["timestamp"]),
                "event_ids": [e["event_id"] for e in sorted(events, key=lambda e: e["timestamp"])],
            },
        )

    return _guarded(DEVICE_TOOL, _run, outages)


def get_customer_history(customer_id: str, outages: set[str] | None = None) -> ToolResult:
    def _run() -> ToolResult:
        cust = next((c for c in _load("customers.json")["customers"] if c["customer_id"] == customer_id), None)
        if cust is None:
            return ToolResult(tool=HISTORY_TOOL, status=ToolStatus.NOT_FOUND, message="Customer not found")
        txns = sorted(
            (t for t in _load("transactions.json")["transactions"] if t["customer_id"] == customer_id), key=lambda t: t["timestamp"]
        )
        return ToolResult(
            tool=HISTORY_TOOL,
            status=ToolStatus.OK,
            evidence_id=f"EV-HIST-{customer_id}",
            source_id=f"CRM/{customer_id}",
            data={
                "home_city": cust["home_city"],
                "kyc_status": cust["kyc_status"],
                "prior_disputes": cust["prior_disputes"],
                "verified_confirmations": cust["verified_confirmations"],
                "recent_transactions": [
                    {k: t[k] for k in ("transaction_id", "amount", "currency", "merchant_or_beneficiary", "timestamp", "status")}
                    for t in txns
                ],
            },
        )

    return _guarded(HISTORY_TOOL, _run, outages)


def search_policy(query: str, outages: set[str] | None = None) -> ToolResult:
    def _run() -> ToolResult:
        s = get_settings()
        r = get_policy_index().search(query, s.rag_top_k, s.rag_min_score)
        return ToolResult(
            tool=POLICY_TOOL,
            status=ToolStatus.OK,
            evidence_id="EV-POL-" + ("ABSTAIN" if r.abstained else r.citations[0].chunk_id),
            source_id="POLICY-INDEX",
            data=r.model_dump(),
        )

    return _guarded(POLICY_TOOL, _run, outages)


def parse_ts(ts: str) -> datetime:
    return datetime.fromisoformat(ts)
