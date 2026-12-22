# LangGraph vs Google ADK

Both implement the identical 5-agent workflow + human gate over the same specialist functions, so differences are in
orchestration only. Measured results: [FRAMEWORK_COMPARISON_RESULTS.md](FRAMEWORK_COMPARISON_RESULTS.md)
(5 fixtures × 4 outage profiles × 3 runs each; 100% normalized output parity; 0 errors; every run paused at the gate;
every runtime self-approval attempt blocked).

| Dimension | LangGraph | Google ADK |
|---|---|---|
| Workflow model | Explicit `StateGraph` with typed `InvestigationState`, nodes and edges | `SequentialAgent` coordinating custom `BaseAgent` specialists sharing session state |
| Human-in-the-loop | Native `interrupt()` + `Command(resume=...)`; paused state persisted | No native pause in this pattern: `ApprovalGateAgent` ends the run with `awaiting_human_review`; closure is an application-level `resume()` |
| State / persistence | `SqliteSaver` checkpoints per case thread; survives restart (tested); full checkpoint history | `InMemorySessionService` events; durable state comes from the case DB (`recommended_route` passed on resume) |
| Observability | `get_state_history` shows each super-step | ADK event stream per agent (`agent_events`) |
| Determinism / testability | High – pure node functions | High – custom agents (no LLM agent used for control flow) |
| LLM-native features | Model-agnostic; LLM used only inside the intake agent | Strong fit for Gemini `LlmAgent`, tools and A2A if extended |
| Latency (p50, offline) | ~5 ms | ~4 ms (first run includes runner warm-up) |
| Best fit here | Primary runtime: auditable state machine with a durable, enforceable approval pause | Comparison runtime; attractive for Gemini/Vertex-native multi-agent extensions |

**Decision:** LangGraph is the default (`FINTRUST_DEFAULT_RUNTIME=langgraph`) because the regulated human gate is a
first-class, checkpointed interrupt. ADK is fully supported (`runtime: "adk"` per request or comparison endpoint).
