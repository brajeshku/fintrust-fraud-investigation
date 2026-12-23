"""FinTrust Bank - Streamlit presentation layer.

Customers submit disputes and view status; analysts work the human-review queue, inspect explainable
reports (evidence IDs, policy citations, agent trace), compare runtimes and record dispositions;
auditors view and verify the tamper-evident audit trail. All calls go through the FastAPI layer.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import requests
import streamlit as st

API = os.environ.get("FINTRUST_API_URL", "http://localhost:8000").rstrip("/")
SCENARIOS = json.loads((Path(__file__).resolve().parents[1] / "data" / "fixtures" / "scenarios.json").read_text())["scenarios"]
ROUTES = [
    "FRAUD_ANALYST_PRIORITY_REVIEW",
    "DUPLICATE_PAYMENT_REVIEW",
    "EVIDENCE_PENDING_MANUAL_REVIEW",
    "POLICY_GAP_ESCALATION",
    "STANDARD_DISPUTE_REVIEW",
]

st.set_page_config(page_title="FinTrust Fraud Investigation", page_icon=":bank:", layout="wide")


def api(method: str, path: str, **kw):  # type: ignore[no-untyped-def]
    headers = {"Authorization": f"Bearer {st.session_state['token']}"} if st.session_state.get("token") else {}
    try:
        r = requests.request(method, f"{API}{path}", headers=headers, timeout=60, **kw)
    except requests.RequestException as exc:
        st.error(f"API unreachable at {API}: {exc}")
        return None, None
    try:
        body = r.json()
    except ValueError:
        body = r.text
    return r.status_code, body


# ------------------------------------------------------------------ login
with st.sidebar:
    st.title("FinTrust Bank")
    st.caption("Training system · synthetic data only")
    if not st.session_state.get("token"):
        with st.form("login"):
            u = st.text_input("Username", value="analyst.priya")
            pw = st.text_input("Password", type="password", value="Analyst@123")
            if st.form_submit_button("Sign in"):
                code, body = api("POST", "/api/v1/auth/token", json={"username": u, "password": pw})
                if code == 200:
                    st.session_state.update(token=body["access_token"], role=body["role"], user=u, customer_id=body.get("customer_id"))
                    st.rerun()
                else:
                    st.error(body.get("detail") if isinstance(body, dict) else body)
        st.markdown(
            "**Demo users**  \n`cust1024 / Customer@1024`  \n`analyst.priya / Analyst@123`  \n"
            "`analyst.arjun / Analyst@456`  \n`auditor.meera / Auditor@123`"
        )
    else:
        st.success(f"{st.session_state['user']} ({st.session_state['role']})")
        if st.button("Sign out"):
            st.session_state.clear()
            st.rerun()

st.header("AI-Assisted Fraud Investigation & Dispute Resolution")
st.info(
    "AI prepares evidence and recommends a review route only. No refunds, freezes or fraud decisions are made "
    "automatically — an authorised analyst records every disposition."
)

if not st.session_state.get("token"):
    st.stop()

role = st.session_state["role"]
tabs = []
if role in {"customer", "analyst", "admin"}:
    tabs.append("Submit complaint")
tabs.append("Cases")
if role == "analyst":
    tabs.append("Review queue")
if role in {"analyst", "auditor", "admin"}:
    tabs.append("KPIs")
if role in {"auditor", "admin"}:
    tabs.append("Audit")
tab_objs = dict(zip(tabs, st.tabs(tabs), strict=True))


# ------------------------------------------------------------------ submit
if "Submit complaint" in tab_objs:
    with tab_objs["Submit complaint"]:
        preset_key = st.selectbox("Load synthetic scenario", list(SCENARIOS), format_func=lambda k: f"{k} — {SCENARIOS[k]['description']}")
        preset = SCENARIOS[preset_key]["complaint"]
        with st.form("complaint"):
            c1, c2, c3 = st.columns(3)
            case_id = c1.text_input("Case ID (optional)", value=preset["case_id"])
            customer_id = c2.text_input("Customer ID", value=st.session_state.get("customer_id") or preset["customer_id"])
            txn_id = c3.text_input("Transaction ID", value=preset["transaction_id"])
            allegation = c1.selectbox(
                "Allegation type",
                ["unauthorized", "duplicate", "suspicious"],
                index=["unauthorized", "duplicate", "suspicious"].index(preset["allegation_type"]),
            )
            amount = c2.number_input("Amount", value=float(preset["amount"]), min_value=0.01)
            currency = c3.selectbox("Currency", ["INR", "USD", "EUR", "GBP"])
            channels = ["CARD_ONLINE", "CARD_POS", "UPI", "IMPS", "NEFT", "CRYPTO_GATEWAY"]
            channel = c1.selectbox("Channel", channels, index=channels.index(preset["channel"]))
            merchant = c2.text_input("Merchant / beneficiary", value=preset["merchant_or_beneficiary"])
            ts = c3.text_input("Transaction timestamp (ISO-8601)", value=preset["transaction_timestamp"])
            loc = c1.text_input("Your location at the time", value=preset.get("customer_reported_location") or "")
            runtime = c2.radio("Investigation runtime", ["langgraph", "adk"], horizontal=True)
            text = st.text_area("Describe what happened", value=preset["complaint_text"], height=120)
            if st.form_submit_button("Submit dispute"):
                payload = {
                    "customer_id": customer_id,
                    "transaction_id": txn_id,
                    "allegation_type": allegation,
                    "complaint_text": text,
                    "amount": amount,
                    "currency": currency,
                    "channel": channel,
                    "merchant_or_beneficiary": merchant,
                    "transaction_timestamp": ts,
                    "customer_reported_location": loc or None,
                    "runtime": runtime,
                }
                if case_id:
                    payload["case_id"] = case_id
                code, body = api("POST", "/api/v1/cases", json=payload)
                (st.success if code in (201, 202) else st.error)(f"HTTP {code}")
                st.json(body)


# ------------------------------------------------------------------ case detail renderer
def render_report(rep: dict) -> None:
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Recommended route", rep["recommended_route"].replace("_", " ").title())
    m2.metric("Review priority", rep["review_priority"])
    m3.metric("Indicator score", rep["priority_score"])
    m4.metric("Fraud determination", "Analyst only")
    st.caption(rep["disclaimer"])
    st.subheader("Explainable rationale")
    for r in rep["rationale"]:
        ids = ", ".join(f"`{i}`" for i in r["evidence_ids"]) or "—"
        st.markdown(f"- {r['statement']}  \n  evidence: {ids}")
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Intake (GenAI)")
        st.write(rep["intake"]["summary"])
        st.json(
            {
                "flags": rep["intake"]["validation_flags"],
                "unknown_fields": rep["intake"]["unknown_fields"],
                "facts": rep["intake"]["structured_facts"],
                "method": rep["intake"]["extraction_method"],
            },
            expanded=False,
        )
        st.subheader("Risk indicators")
        st.dataframe(
            [{k: i[k] for k in ("code", "weight", "description")} for i in rep["risk"]["observed_indicators"]], use_container_width=True
        )
        st.markdown("**Contradictions**: " + ("; ".join(rep["risk"]["contradictions"]) or "none"))
        st.markdown("**Missing evidence**: " + ("; ".join(rep["risk"]["missing_evidence"]) or "none"))
    with c2:
        st.subheader("Policy citations")
        if rep["policy"]["abstained"]:
            st.warning(f"Abstained: {rep['policy']['abstention_reason']}")
        for c in rep["policy"]["citations"]:
            with st.expander(f"{c['document_id']} v{c['version']} · {c['section']} · {c['chunk_id']} (score {c['score']})"):
                st.write(c["passage"])
        st.subheader("Agent trace")
        st.dataframe(rep["trace"], use_container_width=True)


def case_detail(case_id: str) -> None:
    code, body = api("GET", f"/api/v1/cases/{case_id}")
    if code != 200:
        st.error(body)
        return
    if role == "customer":
        st.json(body)
        return
    st.markdown(f"**{body['case_id']}** · status `{body['status']}` · runtime `{body['runtime']}` · created by `{body['created_by']}`")
    if body.get("report"):
        render_report(body["report"])
    for run in body.get("comparison_runs", []):
        with st.expander(f"Comparison run · {run['runtime']}"):
            same = {k: run["report"][k] == body["report"][k] for k in ("recommended_route", "review_priority", "priority_score")}
            st.write("Matches primary runtime:", same)
            render_report(run["report"])
    if body.get("review"):
        st.success("Human disposition recorded")
        st.json(body["review"])


# ------------------------------------------------------------------ cases
with tab_objs["Cases"]:
    code, rows = api("GET", "/api/v1/cases")
    if code == 200 and rows:
        st.dataframe(rows, use_container_width=True)
        sel = st.selectbox("Open case", [r["case_id"] for r in rows])
        if sel:
            case_detail(sel)
    else:
        st.write("No cases yet.")


# ------------------------------------------------------------------ review queue (human gate)
if "Review queue" in tab_objs:
    with tab_objs["Review queue"]:
        code, rows = api("GET", "/api/v1/cases/review-queue")
        if code == 200 and rows:
            st.dataframe(rows, use_container_width=True)
            sel = st.selectbox("Case to review", [r["case_id"] for r in rows], key="rq")
            case_detail(sel)
            cur = next(r for r in rows if r["case_id"] == sel)
            other = "adk" if cur["runtime"] == "langgraph" else "langgraph"
            if st.button(f"Run comparison on {other}"):
                c, b = api("POST", f"/api/v1/cases/{sel}/comparisons", params={"runtime": other})
                (st.success if c == 200 else st.error)(f"HTTP {c}")
                st.rerun()
            with st.form("review"):
                st.subheader("Human decision gate")
                decision = st.radio("Decision on recommended route", ["APPROVE", "REJECT"], horizontal=True)
                final_route = st.selectbox("Final route (required if rejecting)", ["—", *ROUTES])
                rationale = st.text_area("Rationale (min 20 characters, recorded in audit log)")
                if st.form_submit_button("Record disposition"):
                    payload = {"decision": decision, "rationale": rationale}
                    if final_route != "—":
                        payload["final_route"] = final_route
                    c, b = api("POST", f"/api/v1/cases/{sel}/review", json=payload)
                    (st.success if c == 200 else st.error)(f"HTTP {c}")
                    st.json(b)
        else:
            st.write("Review queue is empty.")


# ------------------------------------------------------------------ audit
if "Audit" in tab_objs:
    with tab_objs["Audit"]:
        c, v = api("GET", "/api/v1/audit/verify")
        if c == 200:
            (st.success if v["valid"] else st.error)(f"Hash chain valid: {v['valid']} · events checked: {v['events_checked']}")
        if st.button("Anchor audit head (signed, external log)"):
            c, a = api("POST", "/api/v1/audit/anchors")
            (st.success if c == 201 else st.error)(f"Anchor #{a.get('anchor_no')} at seq {a.get('seq')}" if c == 201 else f"HTTP {c}")
        c, av = api("GET", "/api/v1/audit/anchors/verify")
        if c == 200:
            (st.success if av["valid"] else st.error)(f"External anchors valid: {av['valid']} · anchors checked: {av['anchors_checked']}")
        c, events = api("GET", "/api/v1/audit/events", params={"limit": 200})
        if c == 200:
            st.dataframe([{**e, "details": json.dumps(e["details"])[:160]} for e in events], use_container_width=True)
        st.caption(f"Rendered {datetime.now():%Y-%m-%d %H:%M:%S}")


# ------------------------------------------------------------------ KPIs
if "KPIs" in tab_objs:
    with tab_objs["KPIs"]:
        c, k = api("GET", "/api/v1/metrics/kpis")
        if c == 200:
            eff, q, d, qs = k["efficiency"], k["queue"], k["decisions"], k["quality_and_safety"]
            cols = st.columns(4)
            cols[0].metric("Cases", k["volume"]["cases_total"])
            cols[1].metric("Pending human review", q["pending_human_review"])
            cols[2].metric("Open SLA breaches", q["open_sla_breaches"])
            cols[3].metric("Analyst minutes saved / case", eff["analyst_minutes_saved_per_case"])
            cols = st.columns(4)
            cols[0].metric("AI preparation (s, avg)", eff["ai_preparation_seconds_avg"])
            cols[1].metric("SLA attainment", d["sla_attainment_rate"])
            cols[2].metric("Recommendation acceptance", d["recommendation_acceptance_rate"])
            cols[3].metric("Automated actions taken", qs["automated_actions_taken"])
            st.json(k)
        else:
            st.error(f"HTTP {c}")
