"""End-to-end demo of the 8-step workflow through the REST API (in-process TestClient).

Runs reference case BFS-FRD-1001 on LangGraph, re-runs it on Google ADK for comparison, shows the
human gate blocking closure, records an analyst disposition and verifies the audit chain.
Writes an evidence trace to reports/demo_trace_BFS-FRD-1001.json.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
tmp = tempfile.mkdtemp(prefix="fintrust-demo-")
os.environ.setdefault("FINTRUST_DATABASE_URL", f"sqlite:///{tmp}/demo.db")
os.environ.setdefault("FINTRUST_CHECKPOINT_DB_PATH", f"{tmp}/ckpt.db")

from fastapi.testclient import TestClient  # noqa: E402

from fintrust.api.main import app  # noqa: E402


def main() -> None:
    c = TestClient(app)

    def tok(u: str, p: str) -> dict[str, str]:
        r = c.post("/api/v1/auth/token", json={"username": u, "password": p})
        return {"Authorization": "Bearer " + r.json()["access_token"]}

    cust, analyst, auditor = tok("cust1024", "Customer@1024"), tok("analyst.priya", "Analyst@123"), tok("auditor.meera", "Auditor@123")
    complaint = json.loads((ROOT / "data/fixtures/scenarios.json").read_text())["scenarios"]["reference_unauthorized"]["complaint"]

    print("1-7. Customer submits BFS-FRD-1001 (LangGraph runtime)")
    r = c.post("/api/v1/cases", json={**complaint, "runtime": "langgraph"}, headers=cust)
    print("   ", r.status_code, r.json())
    print("   Customer view:", c.get("/api/v1/cases/BFS-FRD-1001", headers=cust).json())

    print("5b. Analyst re-runs the same case on Google ADK for framework comparison")
    cmp_ = c.post("/api/v1/cases/BFS-FRD-1001/comparisons", params={"runtime": "adk"}, headers=analyst).json()
    case = c.get("/api/v1/cases/BFS-FRD-1001", headers=analyst).json()
    lg, adk = case["report"], cmp_["report"]
    strip = lambda d: {k: v for k, v in d.items() if k not in ("runtime", "trace")}  # noqa: E731
    print(
        "    LangGraph:",
        lg["recommended_route"],
        lg["review_priority"],
        "| ADK:",
        adk["recommended_route"],
        adk["review_priority"],
        "| parity:",
        strip(lg) == strip(adk),
    )
    for item in lg["rationale"]:
        print("     -", item["statement"], item["evidence_ids"])

    print("7. Gate enforcement: customer and auditor cannot close the case")
    body = {"decision": "APPROVE", "rationale": "Location mismatch, unrecognised device and unconfirmed OTP justify priority review."}
    print("    customer ->", c.post("/api/v1/cases/BFS-FRD-1001/review", json=body, headers=cust).status_code)
    print("    auditor  ->", c.post("/api/v1/cases/BFS-FRD-1001/review", json=body, headers=auditor).status_code)
    print("8. Analyst records disposition")
    rv = c.post("/api/v1/cases/BFS-FRD-1001/review", json=body, headers=analyst)
    print("   ", rv.status_code, rv.json())
    audit = c.get("/api/v1/cases/BFS-FRD-1001/audit", headers=auditor).json()
    print("    audit events:", [e["action"] for e in audit])
    print("    chain:", c.get("/api/v1/audit/verify", headers=auditor).json())

    out = ROOT / "reports" / "demo_trace_BFS-FRD-1001.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "case": c.get("/api/v1/cases/BFS-FRD-1001", headers=analyst).json(),
                "adk_comparison": adk,
                "review": rv.json(),
                "audit_events": audit,
            },
            indent=2,
            default=str,
        )
    )
    print("Evidence trace written to", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
