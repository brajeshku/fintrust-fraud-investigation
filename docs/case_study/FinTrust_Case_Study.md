FINTRUST BANK  /  UNIFIED BFS CAPSTONE 
Case Study: AI-Powered Banking Fraud Investigation and Dispute Resolution 
Problem Statement 
A fictional retail bank, FinTrust Bank, receives card-payment and digital-transfer disputes that investigators must 
reconcile against transaction details, device signals, customer history and banking policies. Manual reviews are 
time-consuming and evidence is fragmented. This case study focuses on building one explainable AI-assisted 
investigation system that organizes the evidence, recommends a review route, and requires an authorized analyst 
to make consequential decisions. 
Business Objective 
• Accelerate complaint intake, evidence gathering and analyst preparation using Generative AI. 
• Improve consistency with policy-grounded recommendations, source citations and audit logs. 
• Compare two agentic approaches—LangGraph and Google Agent Development Kit (ADK)—on the same cases. 
• Use Devin AI to build, test and maintain the supporting banking API in a controlled development workflow. 
• Keep the system secure and human-governed; no automatic refunds, freezes or final fraud decisions. 
Input Parameters (Fraud and Dispute Case Data) 
• Case ID, customer ID and transaction ID 
• Complaint text and allegation type (unauthorized, duplicate or suspicious payment) 
• Transaction amount, currency, channel, merchant/beneficiary, timestamp and status 
• Customer-reported and transaction-associated locations 
• Device recognition, login/authentication evidence and available event timestamps 
• Prior dispute history and verified customer confirmations 
• Applicable policy document, version and source reference; reviewer identity/status 
Synthetic reference case: BFS-FRD-1001 / CUST-1024 / TXN-98765 is a disputed ₹45,000 online card payment. The 
customer reports being in Bengaluru while the transaction is associated with Mumbai, and the device is 
unrecognized. Authentication evidence is not yet confirmed. All case records are fictional training data. 
Proposed Solution – GenAI and Multi-Agent Architecture 
The solution uses a case-management API, GenAI intake and policy retrieval, read-only evidence services, and an 
agentic investigation runtime. LangGraph and Google ADK implement alternative investigation workflows behind 
the same interface; they are not required to call one another. Devin AI supports software engineering outside the 
investigation runtime. 
System Architecture Components 
1. Presentation Layer 
• Banking web portal or Streamlit-based chatbot UI to submit a complaint and view case status. 
2. Microservice Layer 
• FastAPI REST endpoints validate input, authenticate/authorize users, persist cases and provide audit views. 
3. GenAI Knowledge Layer 
• Prompt-based complaint extraction, structured JSON validation, embeddings and policy RAG with 
document/section citations; abstain when evidence is missing. 
4. Orchestration Layer 
• LangGraph graph with explicit state/checkpoints and human-review interrupt, or Google ADK coordinator and 
specialized agents with an application-level approval gate. 
TRAINING USE ONLY  •  SYNTHETIC DATA  |  1 
FINTRUST BANK  /  UNIFIED BFS CAPSTONE 
5. Agent and Evidence Layer 
• Transaction, device/history, risk-indicator, policy and reporting agents use approved read-only tool APIs; MCP
compatible adapters may be used where available. 
6. Review, Audit and Engineering Layer 
• Fraud analyst approves/rejects routing with rationale; immutable audit events record evidence and actions. 
Devin assists engineering with API changes, testing and code reviews. 
Multi-Agent System Workflow 
1. Customer submits a complaint and reference data through the banking interface. 
2. FastAPI validates the request and user access, then creates a case record. 
3. GenAI extracts complaint facts and unknowns into a constrained schema. 
4. The selected LangGraph or Google ADK runtime invokes approved transaction, device, history and policy
retrieval tools. 
5. Specialist agents reconcile indicators and contradictions; policy RAG attaches versioned source passages. 
6. The runtime produces a normalized recommendation and review priority with evidence IDs, without deciding 
fraud. 
7. The case pauses in a human-review queue; the analyst makes and records the disposition. 
8. The system returns status and writes traceable audit events; the same fixtures support parity tests across 
runtimes. 
Agent Responsibilities Summary 
1. Complaint Intake / GenAI Assistant 
Output: allegation category, structured facts, summary, unknown fields and input-validation flags. 
2. Transaction and Device Evidence Agent 
Output: transaction details, device recognition, authentication evidence status and source IDs. 
3. Risk Indicator / Customer History Agent 
Output: observed indicators, disputed history, contradictions and missing evidence; no final fraud verdict. 
4. Banking Policy Retrieval Agent 
Output: retrieved synthetic policy passages with document/version/section/chunk references, or explicit 
abstention. 
5. Reporting and Recommendation Agent 
Output: normalized case report, evidence-backed review priority, recommended route and human-review flag. 
6. Human Review and Compliance Control 
Output: analyst identity, approval/rejection rationale, final case routing, timestamp and audit event IDs. 
Technology Stack 
• UI: Streamlit or banking web portal; APIs and services: Python 3.x and FastAPI 
• GenAI: approved LLM, prompt engineering, JSON schemas, embeddings and vector search/RAG 
• Agent orchestration: LangGraph and Google Agent Development Kit (alternative implementations) 
• Tool connectivity: approved API functions; optional MCP/FastMCP adapters for compatible services 
• Persistence and evaluation: case/checkpoint store, policy index, append-only audit trace, pytest 
• Engineering assistant: Devin AI for implementation, tests, debugging and reviewable code changes 
TRAINING USE ONLY  •  SYNTHETIC DATA  |  2 
FINTRUST BANK  /  UNIFIED BFS CAPSTONE 
Evaluation Criteria 
Each participant or must demonstrate: 
• An end-to-end investigation for the same synthetic case in both LangGraph and Google ADK. 
• At least three functioning approved evidence tools, policy citations and safe handling of unavailable information. 
• Explainable outputs and a mandatory, enforced human decision gate. 
• A working REST API, automated validation/security tests and an auditable case history. 
• A documented Devin engineering assignment, reviewed changes and test evidence. 
Evaluation Process 
• Technical demonstration with a live code walkthrough and evidence traces. 
• Scenario-based tests for unauthorized/duplicate payments, missing policy, outages, injection and access control. 
• Framework comparison on matching inputs, output validity, reliability and review compliance. 
• Assessment using the detailed 100-mark rubric. 
TRAINING USE ONLY  •  SYNTHETIC DATA  |  3 