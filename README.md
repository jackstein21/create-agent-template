# create_agent_template

[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)](https://www.python.org/downloads/)
[![langchain 1.3.14](https://img.shields.io/badge/langchain-1.3.14-1c3c3c)](https://pypi.org/project/langchain/)
[![mlflow 3.15.1](https://img.shields.io/badge/mlflow-3.15.1-0194e2)](https://pypi.org/project/mlflow/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![uv](https://img.shields.io/badge/managed%20by-uv-de5fe9)](https://docs.astral.sh/uv/)

Every `create_agent` kwarg and extension point, each with a working,
heavily-commented example — verified against the **installed** package, not
just the docs site. `uv sync`, then run any file in `examples/` and watch a
real agent loop execute.

**Why this exists:** the LangChain docs site sometimes documents behavior
ahead of what's actually released (see `CLAUDE.md`'s Gotchas list for real
examples this repo hit). Every claim here — every kwarg's behavior, every
"gotcha," every measured number — was checked against `inspect.signature()`
and `dir()` on the installed package, or run live and observed. If the
package updates and something here goes stale, that's a bug; open an issue
or see [CONTRIBUTING.md](CONTRIBUTING.md).

```
Agent = Model + Harness
```

`create_agent` returns a compiled LangGraph running the tool-calling loop:
**model → (tool calls? → tools → model → …) → done.**

## Setup

```bash
uv sync
cp .env.example .env   # add your ANTHROPIC_API_KEY
```

Run any example:

```bash
uv run examples/01_basic_agent.py
```

Examples default to `ChatAnthropic` with `claude-sonnet-5`; set
`CREATE_AGENT_MODEL` in `.env` to change all of them, and read
[docs/provider_interchange.md](docs/provider_interchange.md) before swapping
providers.

`langchain-mcp-adapters` and `mcp-server-time` are core dependencies (not an
optional extra) — `uv sync` alone is enough to run `examples/15_mcp.py`. The
time server it talks to is upstream
([`modelcontextprotocol/servers/src/time`](https://github.com/modelcontextprotocol/servers/tree/main/src/time)),
not vendored in this repo; it's launched as a local subprocess
(`sys.executable -m mcp_server_time`), so the example needs no network and no
separate install step.

## Map: kwarg → example

| create_agent kwarg | Learn it in | Also see |
|---|---|---|
| `model` | [examples/01_basic_agent.py](examples/01_basic_agent.py) | [_shared.py](examples/_shared.py) (string vs instance) |
| `tools` | [examples/02_tools.py](examples/02_tools.py) | `ToolRuntime`, error handling |
| `system_prompt` | [examples/03_system_prompt.py](examples/03_system_prompt.py) | `@dynamic_prompt` |
| `response_format` | [examples/04_structured_output.py](examples/04_structured_output.py) | `ToolStrategy` / `ProviderStrategy` / Unions |
| `checkpointer`, `store` | [examples/05_memory.py](examples/05_memory.py) | thread_id, trimming |
| `state_schema`, `context_schema` | [examples/06_state_and_context.py](examples/06_state_and_context.py) | state vs context |
| `middleware` (built-in) | [examples/07_builtin_middleware.py](examples/07_builtin_middleware.py) | catalog in docs |
| `middleware` (custom) | [examples/08_custom_middleware.py](examples/08_custom_middleware.py) | hooks, `override`, `jump_to` |
| `interrupt_before/after` + HITL | [examples/09_human_in_the_loop.py](examples/09_human_in_the_loop.py) | approve / edit / reject + `mlflow.log_feedback` on the tool-call span |
| streaming (invocation-side) | [examples/10_streaming.py](examples/10_streaming.py) | updates / messages / custom |
| async (`ainvoke`, async tools/middleware) | [examples/11_async.py](examples/11_async.py) | `ToolErrorMiddleware(aon_error=...)` |
| concurrency (fan-out, tracing, checkpointer races) | [examples/12_concurrency.py](examples/12_concurrency.py) | what's free vs. what async buys — see [docs/async_guide.md](docs/async_guide.md) |
| MCP (`tools=` from a real server) | [examples/15_mcp.py](examples/15_mcp.py) | `tool_interceptors` vs. middleware — see [docs/mcp_guide.md](docs/mcp_guide.md) |
| subagents (`@tool`-wrapped `create_agent`) | [examples/16_subagents.py](examples/16_subagents.py) | inbound `context_schema`, 3 outbound modes, nested trace — see [docs/context_management.md](docs/context_management.md) |
| context management (4-way benchmark) | [examples/17_context_strategies.py](examples/17_context_strategies.py) | `ContextEditingMiddleware` vs. `LLMToolSelectorMiddleware` vs. subagent delegation — see [docs/context_management.md](docs/context_management.md) |
| **everything at once** | [template/agent.py](template/agent.py) | the kitchen sink |

`debug`, `name`, `cache`, `transformers` are annotated inline in
[template/agent.py](template/agent.py).

## Docs

- [docs/create_agent_reference.md](docs/create_agent_reference.md) — every kwarg: type, default, when to reach for it (includes the `mlflow.genai` prompt registry: versions, aliases, `search_prompts`)
- [docs/middleware_reference.md](docs/middleware_reference.md) — hook lifecycle + full built-in catalog with params
- [docs/mlflow_tracing_reference.md](docs/mlflow_tracing_reference.md) — ⭐ the primary MLflow reference: trace anatomy, all 15 span types, manual spans, tags/sessions/`update_current_trace`, querying with `search_traces`, and a symptom → trace diagnostic table
- [docs/provider_interchange.md](docs/provider_interchange.md) — what changes when you swap ChatAnthropic for another provider
- [docs/async_guide.md](docs/async_guide.md) — where async pays, sync→async migration table, tracing/checkpointer behavior under concurrency
- [docs/mcp_guide.md](docs/mcp_guide.md) — transports, stateless vs. session-scoped calls, partial server capabilities, content blocks, `tool_interceptors` vs. middleware
- [docs/context_management.md](docs/context_management.md) — four context-management strategies, when each applies, the nested-trace teaching visual, the "not mutually exclusive" guidance

## Agent skills (vendored)

This repo ships the official
[langchain-ai/langchain-skills](https://github.com/langchain-ai/langchain-skills)
skill set — 22 skills covering LangChain, LangGraph, and Deep Agents — so a
coding agent working in this repo has the framework's own reference material
loaded, not just its training data. They were installed with
`npx skills add langchain-ai/langchain-skills --skill '*' --yes`.

| Path | What it is | In git |
|---|---|---|
| `.agents/skills/<skill>/` | the real files (agent-agnostic location) | yes |
| `.claude/skills/<skill>` | symlink → `../../.agents/skills/<skill>` | yes (rest of `.claude/` is ignored) |
| `skills-lock.json` | source + hash recorded by `npx skills` | yes |

Both trees are committed, so `git clone` alone gives you working skills — no
`npx` step. To keep them current:

```bash
scripts/sync_skills.sh check     # diff vendored tree vs upstream main (no writes)
scripts/sync_skills.sh update    # pull latest upstream, then relink
scripts/sync_skills.sh restore   # rebuild .agents/skills from skills-lock.json
scripts/sync_skills.sh link      # repair the .claude/skills symlinks
```

`npx skills` only ever writes `.agents/skills`, which is why every mutating
subcommand re-runs the symlink step.

## Tracing (MLflow, local)

Every example and the template call `mlflow.langchain.autolog()` on startup
(see `setup_tracing()` in [examples/_shared.py](examples/_shared.py)), so every
`invoke`/`stream` is traced — one span per graph node, model call, and tool
call, with inputs, outputs, latency, and token usage. Traces are stored locally
in `mlflow.db` (SQLite) at the repo root. Browse them:

```bash
uv run mlflow ui --backend-store-uri sqlite:///mlflow.db --port 5000
```

→ <http://localhost:5000> → experiment **create-agent-template** → **Traces** tab.

Disable with `MLFLOW_TRACING=0`; point at a real MLflow server with
`MLFLOW_TRACKING_URI`.

### Where each MLflow capability is covered

| MLflow capability | Where |
|---|---|
| Autolog, trace anatomy, span types | [docs/mlflow_tracing_reference.md](docs/mlflow_tracing_reference.md) |
| Manual spans, tags, `update_current_trace` | [docs/mlflow_tracing_reference.md](docs/mlflow_tracing_reference.md) §4-5 |
| Querying traces (`search_traces`, `flush=True`) | [docs/mlflow_tracing_reference.md](docs/mlflow_tracing_reference.md) §6 |
| Sessions (`session_id`/`user`) & concurrency | [docs/mlflow_tracing_reference.md](docs/mlflow_tracing_reference.md) §7, [docs/async_guide.md](docs/async_guide.md) |
| Feedback (`log_feedback`/`log_expectation`, `AssessmentSource`) | [docs/middleware_reference.md](docs/middleware_reference.md) "Feedback & evaluation records", [examples/09_human_in_the_loop.py](examples/09_human_in_the_loop.py) |
| Evaluation (`mlflow.genai.evaluate`, scorers, judges) | [docs/evaluation_reference.md](docs/evaluation_reference.md), [examples/13_evaluation.py](examples/13_evaluation.py) |
| Model logging (models-from-code) | [docs/create_agent_reference.md](docs/create_agent_reference.md) "Deploying" section, [examples/14_model_logging.py](examples/14_model_logging.py) |
| Prompt registry (versions, aliases, `search_prompts`) | [docs/create_agent_reference.md](docs/create_agent_reference.md) "Prompt registry" section, [examples/03_system_prompt.py](examples/03_system_prompt.py) |
| MCP server registry (governance, disconnected from the live client) | [docs/mcp_guide.md](docs/mcp_guide.md) §8 |

## Verify the whole template

```bash
uv run scripts/smoke_test.py        # constructs every agent graph (no API key needed)
uv run scripts/run_all_examples.py  # runs every example live (needs API key)
```

## Learning path

1. **01 → 03**: the loop, tools, prompts — the 80% case.
2. **04 → 06**: structured output, memory, state/context — production shape.
3. **07 → 09**: middleware — where all real customization lives in 1.x.
4. **10**: streaming UX.
5. **11 → 12**: async mechanics, then concurrency — what's free (tool-call
   parallelism, already automatic) vs. what async actually buys you (fan-out,
   a non-blocking event loop).
6. **template/agent.py**: everything composed.

## Roadmap

11 of 12 planned items are implemented — async, evaluation, model logging,
MCP, subagents, and context-management strategies, on top of the core
`create_agent` kwarg coverage above. See [ROADMAP.md](ROADMAP.md) for current
status and what's still open.

## Contributing

Issues and PRs welcome — a corrected gotcha, a fix for a stale example after
a package upgrade, or a new example are all useful contributions on their
own, no need to bundle them. See [CONTRIBUTING.md](CONTRIBUTING.md) for the
workflow and what "correct" means in this repo (matches the installed
package, verified, not just matches the docs site).

## License

[MIT](LICENSE)
