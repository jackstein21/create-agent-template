# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

A learning/reference template for LangChain 1.x `create_agent()` (from `langchain.agents`, built on LangGraph). It is **documentation-as-code**: every kwarg of `create_agent` has a runnable, heavily-commented example, a kitchen-sink template combines all of them, and `docs/` holds the prose references. The examples double as the regression suite — correctness means "matches the installed package," not just "matches the online docs."

## Commands

```bash
uv sync                                 # install (Python pinned to 3.12)
uv run examples/01_basic_agent.py       # run one example (needs ANTHROPIC_API_KEY in .env)
uv run scripts/smoke_test.py            # full structural check — NO API key needed
uv run scripts/run_all_examples.py [N]  # run all examples live, optionally starting at number N
uv run mlflow ui --backend-store-uri sqlite:///mlflow.db --port 5000   # browse traces
scripts/sync_skills.sh check            # vendored agent skills vs upstream (also: update|restore|link)
```

There is no linter or test framework configured; `scripts/smoke_test.py` is the test suite. Run it after any change to examples/, template/, or a dependency bump. It imports every example, compiles `template/agent.py`'s graph, and runs a full agent loop with a scripted fake model (asserting middleware fire counts, transcript shape, and that an MLflow trace with CHAT_MODEL + TOOL spans was recorded) — all with a dummy API key.

## Architecture

- `examples/_shared.py` — imported by every example; its import has **side effects**: loads `.env`, and `setup_tracing()` enables `mlflow.langchain.autolog()` pointed at `sqlite:///<repo>/mlflow.db`. `make_model()` is the single place the ChatAnthropic model is constructed (`CREATE_AGENT_MODEL` env overrides the id, default `claude-opus-5`).
- `examples/NN_*.py` — one `create_agent` capability each, numbered in learning order. Each defines tools/middleware at module level (so the smoke test can import and construct them) and does live invocation only inside `main()`.
- `template/agent.py` — standalone (does NOT import `_shared`); builds one agent using all 15 kwargs at module level. The smoke test compiles it, so it must stay constructible.
- `docs/` — `create_agent_reference.md` (kwarg table), `middleware_reference.md` (built-in catalog), `provider_interchange.md` (what breaks when swapping ChatAnthropic for another provider). README's kwarg→example table links everything.
- `.agents/skills/` — the 22 official [langchain-ai/langchain-skills](https://github.com/langchain-ai/langchain-skills) skills, vendored (real files, committed). `.claude/skills/<name>` are committed symlinks into it; the rest of `.claude/` is gitignored. **Do not hand-edit these** — they are upstream copies, and `scripts/sync_skills.sh check` asserts they stay byte-identical to `main`. Repo-specific guidance belongs in this file or `docs/`, not in a skill. When a skill and this repo's examples disagree about the installed package, the examples win (they are verified against it).

## Keeping in sync with the package

Pinned truths here were verified against **langchain 1.3.14 / langchain-anthropic 1.5.4 / mlflow 3.15.1**. On upgrade, re-derive rather than trust the docs site:

```bash
uv run python -c "import inspect; from langchain.agents import create_agent; print(inspect.signature(create_agent))"
```

If the signature or `langchain.agents.middleware` exports change, update all three of: the affected example, `template/agent.py`'s docstring + body, and the `docs/` tables.

## Gotchas (learned the hard way)

- **HITL resume payload** (langchain 1.3.14): `Command(resume={"decisions": [{"type": "approve"}]})` — a dict with a `"decisions"` key, not a bare list.
- **MLflow 3.x**: the `./mlruns` file store raises unless opted in — this repo uses the SQLite backend. Trace export is **async**: call `mlflow.flush_trace_async_logging()` before `mlflow.search_traces()` or you'll see zero traces.
- Example filenames start with digits, so they can't be `import`ed normally — load via `importlib.util.spec_from_file_location` (see `scripts/smoke_test.py`).
- Current Claude models reject `temperature`/`top_p` (see `docs/provider_interchange.md`); provider-specific knobs go on the `ChatAnthropic(...)` instance, never on `create_agent`.
- `FakeMessagesListChatModel` has no `bind_tools`; the smoke test subclasses it to return `self`.
