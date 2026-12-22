# Business KPIs

Served by `GET /api/v1/metrics/kpis` (analyst, auditor, admin) and the Streamlit **KPIs** tab; computed from cases,
investigation runs, reviews and audit events (`src/fintrust/services/kpis.py`).

| KPI | Definition | Target |
|---|---|---|
| AI preparation time (avg, p50) | `CASE_CREATED` → `HUMAN_REVIEW_PENDING` audit timestamps | < 60 s per case |
| Analyst minutes saved per case | manual evidence-gathering baseline (`FINTRUST_MANUAL_PREP_BASELINE_MINUTES`, default 45) − AI preparation time | ≥ 40 min |
| Analyst hours saved (total) | minutes saved × prepared cases | reported monthly |
| Pending review queue / oldest / average age | cases in `PENDING_HUMAN_REVIEW` and their age | oldest within SLA |
| Open SLA breaches | pending cases older than the SLA for their AI-assigned priority | 0 |
| SLA attainment rate | decided cases where creation → analyst decision ≤ SLA | ≥ 95 % |
| Time to decision (avg) | case creation → analyst decision | HIGH < 4 h |
| Recommendation acceptance rate | analyst APPROVE / all decisions (REJECT = reroute) | monitored; sharp drops trigger model/policy review |
| Policy abstention rate | primary reports with no policy above the relevance threshold | monitored; rising rate = policy gap |
| Degraded evidence rate | reports with an unavailable evidence source | < 5 % |
| Automated actions taken | refunds/freezes/fraud decisions by the system | **always 0** |
| Cases closed without a human decision | closed cases with no review record | **always 0** |

SLA targets (hours, configurable): HIGH 4 (`FINTRUST_SLA_HOURS_HIGH`), MEDIUM 24, LOW 72.

The 45-minute manual baseline is a training assumption for an analyst collecting ledger, device/authentication,
dispute-history and policy evidence by hand; replace it with the bank's measured baseline before reporting savings.
