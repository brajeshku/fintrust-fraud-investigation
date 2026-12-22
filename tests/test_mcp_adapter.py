"""FastMCP adapter exposes only the approved read-only evidence tools."""

from __future__ import annotations

import asyncio
import json

from fastmcp import Client

from fintrust.mcp.server import mcp
from fintrust.tools.evidence import APPROVED_TOOLS


def test_mcp_exposes_only_read_only_tools_and_returns_evidence():
    async def run():
        async with Client(mcp) as c:
            names = {t.name for t in await c.list_tools()}
            res = await c.call_tool("get_transaction", {"transaction_id": "TXN-98765", "customer_id": "CUST-1024"})
            return names, res

    names, res = asyncio.run(run())
    assert names == {"get_transaction", "get_device_auth_evidence", "get_customer_history", "search_policy"}
    assert len(APPROVED_TOOLS) == 4
    assert not any(w in " ".join(names) for w in ("refund", "freeze", "update", "delete"))
    payload = res.structured_content or json.loads(res.content[0].text)
    payload = payload.get("result", payload)
    assert payload["status"] == "OK" and payload["evidence_id"] == "EV-TXN-TXN-98765"
