# create_agent_template

A documented, runnable template for **LangChain 1.x `create_agent()`** — the
agent framework built on LangGraph. The goal: see *everything that's possible*
with `create_agent` (every kwarg, every extension point), each with a working,
heavily-commented example, all in sync with the
[official docs](https://docs.langchain.com/oss/python/langchain/agents) and
verified against the installed package (`langchain 1.3.14`).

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

Examples default to `ChatAnthropic` with `claude-opus-5`; set
`CREATE_AGENT_MODEL` in `.env` to change all of them, and read
[docs/provider_interchange.md](docs/provider_interchange.md) before swapping
providers.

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
| `interrupt_before/after` + HITL | [examples/09_human_in_the_loop.py](examples/09_human_in_the_loop.py) | approve / edit / reject |
| streaming (invocation-side) | [examples/10_streaming.py](examples/10_streaming.py) | updates / messages / custom |
| **everything at once** | [template/agent.py](template/agent.py) | the kitchen sink |

`debug`, `name`, `cache`, `transformers` are annotated inline in
[template/agent.py](template/agent.py).

## Docs

- [docs/create_agent_reference.md](docs/create_agent_reference.md) — every kwarg: type, default, when to reach for it
- [docs/middleware_reference.md](docs/middleware_reference.md) — hook lifecycle + full built-in catalog with params
- [docs/provider_interchange.md](docs/provider_interchange.md) — what changes when you swap ChatAnthropic for another provider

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

## Verify the whole template

```bash
uv run scripts/smoke_test.py        # constructs every agent graph (no API key needed)
uv run scripts/run_all_examples.py  # runs every example live (needs API key)
```

## Learning path

1. **01 → 03**: the loop, tools, prompts — the 80% case.
2. **04 → 06**: structured output, memory, state/context — production shape.
3. **07 → 09**: middleware — where all real customization lives in 1.x.
4. **10 + template/agent.py**: streaming UX, then everything composed.
