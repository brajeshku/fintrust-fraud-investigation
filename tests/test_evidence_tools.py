from __future__ import annotations

from fintrust.domain.schemas import ToolStatus
from fintrust.tools import evidence as t


def test_transaction_tool_returns_source_and_evidence_ids():
    r = t.get_transaction("TXN-98765", "CUST-1024")
    assert r.status == ToolStatus.OK and r.evidence_id == "EV-TXN-TXN-98765" and r.source_id
    assert r.data["transaction_location"] == "Mumbai" and r.data["amount"] == 45000


def test_transaction_tool_enforces_customer_ownership():
    assert t.get_transaction("TXN-98765", "CUST-2048").status == ToolStatus.FORBIDDEN
    assert t.get_transaction("TXN-00000", "CUST-1024").status == ToolStatus.NOT_FOUND


def test_device_tool_reports_unrecognized_device_and_unconfirmed_auth():
    r = t.get_device_auth_evidence("CUST-1024", "TXN-98765", "DEV-77X1")
    assert r.data["device_recognized"] is False
    assert r.data["authentication_status"] == "NOT_CONFIRMED"
    assert "AUTH-5001" in r.data["event_ids"]


def test_history_tool():
    r = t.get_customer_history("CUST-3072")
    assert r.status == ToolStatus.OK and len(r.data["prior_disputes"]) == 2


def test_simulated_outage_returns_unavailable_not_exception():
    for fn in (
        lambda o: t.get_transaction("TXN-98765", "CUST-1024", o),
        lambda o: t.get_device_auth_evidence("CUST-1024", "TXN-98765", "DEV-77X1", o),
        lambda o: t.get_customer_history("CUST-1024", o),
        lambda o: t.search_policy("card", o),
    ):
        assert fn(set(t.APPROVED_TOOLS)).status == ToolStatus.UNAVAILABLE


def test_tools_are_read_only():
    before = t._load("transactions.json")
    t.get_transaction("TXN-98765", "CUST-1024").data["amount"] = 0
    assert t._load("transactions.json")["transactions"][0]["amount"] == 45000 and before is t._load("transactions.json")
