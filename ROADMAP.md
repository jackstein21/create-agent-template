# Roadmap

Beyond the core 10 `create_agent` kwarg examples, this repo also covers
async/concurrency, evaluation, model logging, MCP, subagents, and context
management — 11 of 12 originally planned items are implemented; the table
below is the current status.

Every item started as a design spec in [`specs/`](specs/) — API surface
re-verified against the installed package before any code was written — and
several specs turned up findings that didn't match the docs site or common
assumptions. Those are called out below and in `CLAUDE.md`'s Gotchas list.

## Implemented

| Item | Covers | Notable finding |
|---|---|---|
| A — Async | [`11_async.py`](examples/11_async.py), [`12_concurrency.py`](examples/12_concurrency.py), [async guide](docs/async_guide.md) | Sync `invoke()` already parallelizes tool calls — async's real win is fan-out across runs, not intra-turn concurrency. |
| B — Manual spans | section in [`08_custom_middleware.py`](examples/08_custom_middleware.py) | Autolog already emits a span per middleware hook; manual spans add intra-hook detail, not hook visibility. |
| C — Tool error taxonomy | sections in [`02_tools.py`](examples/02_tools.py), [`07_builtin_middleware.py`](examples/07_builtin_middleware.py) | `[ToolRetryMiddleware, ToolErrorMiddleware]` silently disables retries — order matters, and nothing warns you. |
| D — `cache` kwarg | [create_agent reference](docs/create_agent_reference.md) | `create_agent(cache=...)` is inert at the pinned langgraph version; use `set_llm_cache()` instead. |
| E — Evaluation | [`13_evaluation.py`](examples/13_evaluation.py), [evaluation reference](docs/evaluation_reference.md) | Only 3 of 24 `mlflow.genai` scorers run without an LLM judge; a custom `@scorer` grades tool calls fully offline. |
| F — Model logging | [`14_model_logging.py`](examples/14_model_logging.py), [create_agent reference](docs/create_agent_reference.md) | Logging a live agent object fails — models-from-code (a file path) is the only route. |
| F2a — Prompt registry | section in [`03_system_prompt.py`](examples/03_system_prompt.py) | Versioning, aliases, and `search_prompts` all work on the local SQLite backend, no API key. |
| G — MCP | [`15_mcp.py`](examples/15_mcp.py), [MCP guide](docs/mcp_guide.md) | MCP tool results are content blocks, not strings — a real footgun if you assume tool output is always `str`. |
| H — Subagents + context ⭐ | [`16_subagents.py`](examples/16_subagents.py), [`17_context_strategies.py`](examples/17_context_strategies.py), [context management](docs/context_management.md) | Subagent delegation cut the parent's persisted transcript by ~96% vs. naive tool use, in one nested trace — the four-way benchmark backs this up with real numbers. |
| J — MCP server registry | section in [MCP guide](docs/mcp_guide.md) | Viable on open-source MLflow, but fully disconnected from the live MCP client and from tracing — governance only. |
| K1 — Feedback | section in [`09_human_in_the_loop.py`](examples/09_human_in_the_loop.py) | `mlflow.log_feedback` can target a specific tool-call span, not just the trace as a whole. |
| I — MLflow tracing reference ⭐ | [tracing reference](docs/mlflow_tracing_reference.md) | The capstone doc tying every other item's MLflow usage together — span types, querying, sessions, tagging. |

## Not yet implemented

- **F2b — prompt optimization** (`mlflow.genai.optimize_prompt`): blocked on
  further verification against the installed package; depends on item E's
  eval scorers as the optimization target.
- **K2 — multi-turn conversation simulation** (`mlflow.genai.ConversationSimulator`):
  needs its own design session, separate from K1's feedback logging.
- **L — `deepagents` integration**: deliberately deferred. Item H's
  hand-rolled subagent delegation (and its four-way benchmark) now exists as
  the baseline — `deepagents`' `SubAgentMiddleware` is worth revisiting
  against that baseline, not instead of it.

## Design history

The full per-item rationale — verified API surfaces, open design questions,
and what each design session actually decided — lives in
[`specs/`](specs/), one file per item. The original planning narrative (the
12-item plan, what research corrected about it, and the backend-viability
spike that unblocked several items) is archived in
[`specs/DESIGN_LOG.md`](specs/DESIGN_LOG.md) for anyone who wants the "why."
Neither is required reading to use the repo — start with the
[README](README.md).
