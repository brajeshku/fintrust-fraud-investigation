"""FastMCP adapter exposing the approved READ-ONLY evidence tools to MCP-compatible clients.

Run: `python -m fintrust.mcp.server` (stdio transport). No write/refund/freeze tools are exposed.
"""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP

from fintrust.tools import evidence

mcp = FastMCP("fintrust-evidence")


@mcp.tool
def get_transaction(transaction_id: str, customer_id: str) -> dict[str, Any]:
    """Read-only ledger lookup for a disputed transaction."""
    return evidence.get_transaction(transaction_id, customer_id).model_dump(mode="json")


@mcp.tool
def get_device_auth_evidence(customer_id: str, transaction_id: str, device_id: str | None = None) -> dict[str, Any]:
    """Read-only device recognition and authentication events."""
    return evidence.get_device_auth_evidence(customer_id, transaction_id, device_id).model_dump(mode="json")


@mcp.tool
def get_customer_history(customer_id: str) -> dict[str, Any]:
    """Read-only prior disputes, verified confirmations and recent transactions."""
    return evidence.get_customer_history(customer_id).model_dump(mode="json")


@mcp.tool
def search_policy(query: str) -> dict[str, Any]:
    """Policy RAG search returning cited passages or an explicit abstention."""
    return evidence.search_policy(query).model_dump(mode="json")


if __name__ == "__main__":
    mcp.run()
