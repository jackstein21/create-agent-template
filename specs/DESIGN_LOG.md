# Design log

> **This is the archived planning narrative**, kept for anyone who wants the
> full "why" behind items A–L: the original 12-item plan, what research
> corrected about it, the backend-viability spike, and the per-item design
> sessions. For the current, short status of what's implemented, see
> [ROADMAP.md](../ROADMAP.md) at the repo root. This file is a historical
> snapshot as of 2026-08-10 and is not kept in sync going forward — treat any
> claim below as "true when written," not as living documentation (`CLAUDE.md`
> and the per-item `specs/*.md` files are the living record).

---

Planned additions to this template, beyond the current 10 examples + kitchen-sink.
**Each item below is the kickoff brief for its own spec/design session** — it is
deliberately *not* an implementation plan. Each carries: the goal, the verified
API surface, its dependencies, and the open design questions that session has to
resolve.

## How to use this file

1. Pick an item. Read its **Open design questions** first — those are the reason
   it needs a design session rather than a straight implementation.
2. Re-verify the API surface before writing code (see *Verification baseline*).
3. Land the example + `scripts/smoke_test.py` coverage + the docs/README rows
   together, per `CLAUDE.md`.
4. Tick the item here and record what the design session actually decided.

## Verification baseline

Everything marked ✅ below was verified by introspecting the installed package on
**2026-08-07**, not read off the docs site:

| Package | Installed | Latest on PyPI | Note |
|---|---|---|---|
| `langchain` | 1.3.14 | 1.3.14 | pinned == latest |
| `langchain-core` | 1.5.3 | — | |
| `langchain-anthropic` | 1.5.4 | — | |
| `langgraph` | 1.2.10 | — | |
| `mlflow` | 3.15.1 | 3.15.1 | pinned == latest |
| `langchain-mcp-adapters` | **not installed** | 0.3.2 | needed for G, H |
| `deepagents` | **not installed** | 0.7.5 | needed for H |

> ⚠️ **The docs site is ahead of the released package.**
> `docs.langchain.com` documents `SubAgentMiddleware`, `MemoryMiddleware`,
> `SkillsMiddleware`, and `FilesystemMiddleware` as if they were part of
> `langchain.agents.middleware`. **None of the four exist in langchain 1.3.14** —
> confirmed by `dir()` on the installed module. `SubAgentMiddleware` ships in the
> separate `deepagents` package. This is exactly the trap `CLAUDE.md` warns about;
> every item below states which package actually provides each symbol.

## Specs

Each item gets a design session before implementation. Completed specs:

| Spec | Covers | Headline finding |
|---|---|---|
| [A — Async](specs/A_async.md) | `11_async.py` + `12_concurrency.py` | Sync `invoke` **already** parallelizes tool calls; async buys fan-out, not that |
| [B — Manual spans](specs/B_manual_spans.md) | section in `08` | Autolog already traces every middleware hook |
| [C — Tool errors](specs/C_tool_errors.md) | sections in `02` + `07` | ⚠️ `[retry, error]` ordering **silently disables retries** |
| [D — Cache](specs/D_cache.md) | docs + `template/agent.py` fix | ⚠️ `create_agent(cache=…)` is **inert** |
| [F2 — Prompt registry](specs/F2_prompt_registry.md) | section in `03` + docs | Registry works on SQLite; optimization unverified |
| [I — Tracing reference](specs/I_tracing_reference.md) ⭐ | `docs/mlflow_tracing_reference.md` | The primary MLflow deliverable |
| [J — MCP registry](specs/J_mcp_registry.md) | docs section | Viable on OSS MLflow, not Databricks-only |
| [K — Feedback](specs/K_feedback_monitoring.md) | section in `09` + docs | Feedback can target a single **span**; labeling is Databricks-only |
| [E — Evaluation](specs/E_evaluation.md) | `13_evaluation.py` + eval docs | A custom `@scorer` grades **tool calls offline**; only 3 of 24 built-ins run without an LLM |
| [F — Model logging](specs/F_model_logging.md) | `14_model_logging.py` | Logging a live agent object **fails**; models-from-code is the only route |
| [G — MCP](specs/G_mcp.md) | `15_mcp.py` + MCP docs | MCP tool results are **content blocks, not strings**; MCP calls trace as ordinary `TOOL` spans |
| [H — Subagents](specs/H_subagents_context.md) ⭐ | `16_subagents.py` + `17_context_strategies.py` | Delegation keeps the payload out of the parent — **95% smaller**, in **one nested trace** |

**All 12 items are specced.** Implementation order in *Suggested sequence* below.

### The repo's example-vs-docs rule (calibrated by spec E)

> **MLflow *infrastructure* → docs. MLflow *capabilities that teach a skill* → examples.**

Spec E deliberately broke the blunter earlier rule ("MLflow → docs"): evaluation
teaches you how to grade an agent, so it earns a runnable file, while manual spans
(B) and the MCP registry (J) are infrastructure and stay prose.

⚠️ **Specs C, D, F2, J, K were written under the older, blunter rule.** Their
conclusions still look right — D's kwarg is inert, J is governance, C refines
existing material — but **K2 (multi-turn simulation) is the one worth revisiting**,
since it teaches a skill and may deserve an example rather than a docs note.

> Specs C, D, F2, I, J, K were written autonomously from inferred preferences.
> Each has an **"⚠️ Assumptions made without asking"** table listing every such
> call and how to reverse it. Scan those first.

---

## Research status

How thoroughly each item's API surface has been pinned down. "Researched" means
verified against the installed package, not just read on the docs site.

All 11 attempted items (A, B, C, D, E, F, F2a, G, H, J, K1) are **✅ IMPLEMENTED**
and merged — `scripts/smoke_test.py` passes 30/30 with no API key. F2b and K2
remain **🔒 blocked** (unverified `optimize_prompt` / needs its own design
session, respectively) and were not attempted. L (`deepagents`) stays
**🔒 deferred**.

| Item | Status | What implementation actually found |
|---|---|---|
| A. Async | ✅ **IMPLEMENTED** → [specs/A_async.md](specs/A_async.md), `examples/11_async.py` + `examples/12_concurrency.py` + `docs/async_guide.md` | Confirmed exactly as specced: sync `invoke()` already parallelizes tool calls (threadpool); async's real win is fan-out across runs, not intra-turn parallelism. Confirmed the checkpointer race (5 concurrent runs on 1 `thread_id` → 6 messages, not 10). |
| B. Manual spans | ✅ **IMPLEMENTED** → [specs/B_manual_spans.md](specs/B_manual_spans.md), folded into `examples/08_custom_middleware.py` | Confirmed as specced: manual spans nest into the same trace (1 trace, not 2); autolog already emits a span per middleware hook, so manual spans add intra-hook detail only. |
| C. Tool errors | ✅ **IMPLEMENTED** → [specs/C_tool_errors.md](specs/C_tool_errors.md), sections in `02_tools.py` + `07_builtin_middleware.py` | Confirmed the middleware-ordering trap exactly: `[ToolRetryMiddleware, ToolErrorMiddleware]` → 1 invocation (retries silently disabled); reversed order → 3. `max_retries=N` → N+1 total attempts, confirmed. |
| D. Cache | ✅ **IMPLEMENTED** → [specs/D_cache.md](specs/D_cache.md), `template/agent.py` + `docs/create_agent_reference.md` | Confirmed `cache=` is inert (`cache_policy is None`, 0 cache entries after 2 identical invokes). `set_llm_cache()` measured several-hundred-to-~1500x speedup on a hit; a cache hit still emits a `CHAT_MODEL` span at near-zero duration rather than skipping it. |
| E. Eval | ✅ **IMPLEMENTED** → [specs/E_evaluation.md](specs/E_evaluation.md), `examples/13_evaluation.py`, `docs/evaluation_reference.md` | Confirmed the 3-vs-21 deterministic/judge split exactly. **New finding beyond spec:** judge-model URIs use `"<provider>:/<model-id>"` (slash after colon) — different from LangChain's `init_chat_model()` format (no slash). `evaluate()` makes an extra up-front `predict_fn` validation call that can desync a stateful fake-model queue. |
| F. Model logging | ✅ **IMPLEMENTED** → [specs/F_model_logging.md](specs/F_model_logging.md), `examples/14_model_logging.py` | Confirmed models-from-code is the only route (logging a live object raises). **Spec's literal "invoke `template/agent.py` fully offline" claim did not hold** — a real `ChatAnthropic` instance means invoke needs the network even with a dummy key (401, not an offline-safe failure); the smoke-test check was split into a log/load check against the real file and a separate fake-model round trip. **New findings beyond spec:** `log_model()`/`load_model()` execute the target file in-process, so a file with its own `mlflow.set_tracking_uri()` bootstrap (like `template/agent.py`) clobbers the global tracking URI mid-operation — worked around with `MLFLOW_TRACING=0`. `set_active_model()` also leaves a process-global active-model id set after the tracking URI is restored, which broke a *later* `mlflow.genai.evaluate()` call with a SQLite `FOREIGN KEY` error until `mlflow.clear_active_model()` was added — found and fixed during Wave 2 integration, not by either spec F or E individually. |
| F2a. Prompt registry | ✅ **IMPLEMENTED** (section 4.1 only) → [specs/F2_prompt_registry.md](specs/F2_prompt_registry.md), section in `examples/03_system_prompt.py` + `docs/create_agent_reference.md` | Confirmed the full registry surface works on SQLite, no API key. **New finding:** `mlflow.genai` has no top-level `delete_prompt(name)` — full cleanup needs `MlflowClient().delete_prompt_version()` then `.delete_prompt()`, sharper than the spec's own flagged asymmetry. F2b (`optimize_prompt`) remains blocked, not attempted. |
| G. MCP direct | ✅ **IMPLEMENTED** → [specs/G_mcp.md](specs/G_mcp.md), `examples/15_mcp.py`, `docs/mcp_guide.md` | Confirmed content-blocks-not-strings, async-only client, and MCP tool calls tracing as ordinary `TOOL` spans. **Sharper than spec's prose:** `get_prompt()`/`get_resources()` against a server without those capabilities raises a *nested* `ExceptionGroup` wrapping `McpError`, not a bare `McpError`. A failing MCP call surfaces as `ToolMessage(status="error")`, not a raised exception (MCP-adapter-specific behavior, doesn't contradict C's finding for plain tools). |
| H. Subagents + context | ✅ **IMPLEMENTED** ⭐ → [specs/H_subagents_context.md](specs/H_subagents_context.md), `examples/16_subagents.py` + `examples/17_context_strategies.py` + `docs/context_management.md` | **The four-way benchmark supports the spec's thesis**: subagent delegation reduced persisted parent-transcript tokens by ~96% vs. naive inline tool use (spec claimed ~95%), in one nested trace (`delegate` `TOOL` span with the subagent's `LangGraph CHAIN` run nested directly underneath, zero extra config). **Two spec framings did not survive contact with the code:** `ContextEditingMiddleware` never shrinks the *persisted* transcript — `ClearToolUsesEdit` edits a throwaway copy used for one model call only, never written back to checkpointed state; it only affects what's *sent* on the next call. `LLMToolSelectorMiddleware` re-selects on *every* turn, not once — doubling model calls (30 calls for a 15-turn task, not 15). **New finding:** callback config (e.g. a call counter) propagates ambiently across nested `.ainvoke()` calls even with no explicit `config=` forwarded — the same mechanism that makes subagent traces nest automatically. |
| L. `deepagents` | 🔒 deferred | Future work; H's hand-rolled delegation + benchmark now exist as the comparison baseline, per the original plan. |
| I. Tracing docs | ✅ **IMPLEMENTED** ⭐ → [specs/I_tracing_reference.md](specs/I_tracing_reference.md), `docs/mlflow_tracing_reference.md` | All prior waves' findings reproduced independently on a scratch SQLite store as the capstone doc was written. **New finding:** `langgraph.runtime.Runtime` has no `.config` attribute at langgraph 1.2.10 — reading the ambient `thread_id` inside a hook (for session tagging) needs `langchain_core.runnables.config.ensure_config()` instead, or it raises `AttributeError`. Also fixed the stale `CLAUDE.md` gotcha: `search_traces(..., flush=True)` replaces the two-step `flush_trace_async_logging()` + `search_traces()` dance (the old call still works, just isn't the only way anymore). |
| J. MCP registry | ✅ **IMPLEMENTED** (docs-only) → [specs/J_mcp_registry.md](specs/J_mcp_registry.md), section in `docs/mcp_guide.md` | Viable on OSS/SQLite, confirmed. **Spec's own assumption A3 was wrong and reversed:** the registry's `server_json` (MCP catalog schema: name/version/description/remotes/packages) is a *different schema* from G's `SERVERS` connection config (transport/command/args/url/headers) — they don't merge into "one source of truth" as the spec assumed. **New finding:** for a purely local/stdio server (no `remotes`), `refresh_mcp_server_version_tools` *raises* rather than soft-failing. Confirmed zero code path connects the registry to tracing or to the live `MultiServerMCPClient` — fully disconnected in both directions. |
| K1. Feedback | ✅ **IMPLEMENTED** (section 4.1 only) → [specs/K_feedback_monitoring.md](specs/K_feedback_monitoring.md), section in `examples/09_human_in_the_loop.py` + `docs/middleware_reference.md` | Confirmed span-level and trace-level feedback both work, `AssessmentSource` provenance, and the Databricks boundary (`get_review_app` etc. raise `ImportError` at *call* time — `hasattr` lies about their presence). **Sharpened, not contradicted:** the spec's "feedback targets a span" claim only holds for approve/edit — a `reject` decision means the tool never ran, so no `TOOL` span exists, and feedback falls back to trace-level (`span_id=None`). K2 (multi-turn simulation) remains blocked, not attempted. |

---

## Gap review — what the original 9-item plan got wrong

Researching the plan changed it. Five corrections, before the items themselves:

1. **Tool error handling is mostly already done.** The original plan listed it as
   a fresh example. In fact `ToolErrorMiddleware` and `ToolRetryMiddleware` are
   already exercised in `examples/07_builtin_middleware.py` and catalogued in
   `docs/middleware_reference.md`. Rescoped to a narrower item (**C**) about the
   *error taxonomy* — what the model actually sees — not the middleware.

2. **Context management has a native primitive the plan ignored.**
   `ContextEditingMiddleware` + `ClearToolUsesEdit(trigger, clear_at_least, keep,
   clear_tool_inputs, exclude_tools, placeholder)` ✅ is first-party context-window
   management. The MCP subagent item (**H**) must be designed *against* it — and
   ideally benchmarked against it — rather than pretending delegation is the only
   strategy. `exclude_tools` and `clear_tool_inputs` matter a lot for MCP.

3. **Subagents are not a langchain feature at this version.** They're a
   `deepagents` feature. That turns "wrap an agent as a tool" from an
   implementation detail into a **dependency decision** for item H.

4. **MLflow 3.15.1 is much bigger than "tracing + evaluate".** The plan covered
   maybe half of it. Introspection turned up whole subsystems the plan never
   mentioned: an **MCP server registry** (`register_mcp_server`,
   `mcp_tool_discovery`, `create_mcp_access_endpoint`), **LLM judges**
   (`make_judge`), a **prompt registry** (`register_prompt`, `load_prompt`,
   `optimize_prompt`), **human feedback / labeling** (`log_feedback`,
   `LabelingSession`, `ReviewApp`), **scheduled scorers** for production
   monitoring, and **multi-turn simulation** (`ConversationSimulator`,
   `test_agent`). Split into items **E**, **F2**, **J**, **K**.

5. **MLflow and MCP are not independent tracks.** The plan treated them as
   separate phases. `mlflow.genai.register_mcp_server` means the MCP work and the
   MLflow work meet. Noted as a cross-link on G/H/J.

Also corrected: **an existing repo gotcha is now stale.** `CLAUDE.md` says to call
`mlflow.flush_trace_async_logging()` before `mlflow.search_traces()`.
`search_traces` now accepts `flush: bool = False` ✅ (verified working against this
repo's `mlflow.db`), so `search_traces(..., flush=True)` replaces the two-step
dance. Worth fixing in `CLAUDE.md` while doing item I.

---

## Phase 0 — foundational (unblock everything else)

### A. Async — ✅ SPECCED → [specs/A_async.md](specs/A_async.md)

**Goal:** `ainvoke`, async tools, async middleware hooks — plus an honest account
of what async does and doesn't buy you.

**Why first:** `MultiServerMCPClient.get_tools()` is `await`-only, so G and H are
far cleaner built on an async foundation than bridged sync-over-async.

**Outcome of the design session:** split into **`11_async.py`** (async mechanics)
and **`12_concurrency.py`** (throughput), because measurement showed they are two
different lessons. Headline finding: **intra-turn tool calls already run
concurrently under plain sync `invoke`** (3 × 0.5s tools → 0.51s, threadpool), so
the common claim that async parallelizes tool calls is false. Async's real wins
are fan-out across runs (5 runs → 0.66s vs ~2.5s) and not blocking the event loop.
Also found: **concurrent runs sharing a `thread_id` silently lose checkpointer
updates** (5 runs → 6 of 10 messages survived).

Full decisions, deliverables, and done-when list in the spec.

> ⚠️ **Numbering shift:** examples 11 and 12 are now taken. MCP work (G, H) lands
> at 13+.

---

### B. Manual spans & trace metadata — ✅ SPECCED → [specs/B_manual_spans.md](specs/B_manual_spans.md)

> **No longer Phase 0.** The design session removed B from the critical path —
> item H will bring its own tracing instrumentation, so B blocks nothing and can
> land whenever. Kept in this section for continuity of lettering.

**Goal:** go beyond what autolog gives you for free.

**Outcome of the design session:** deliberately kept **small** — folded into
`08_custom_middleware.py` as one section, no new example, no changes to
`_shared.py`, sessions deferred, querying left to item I. Verified that manual
spans nest correctly inside the autolog trace (1 trace, not 2) and that
`update_current_trace(tags=…)` from inside a hook reaches the enclosing trace.

Headline finding: **autolog already emits a span per middleware hook**
(`traced_mw.before_model [CHAIN]`), so manual spans add *intra-hook detail*, not
hook visibility — the section is framed around that to avoid teaching busywork.

**Repo stance set here: _lean examples, deep docs_.** The "great MLflow resource"
goal is served by prose, which **promotes item I to the primary MLflow
deliverable** rather than a capstone afterthought.

**Verified surface** ✅ — all present on `mlflow` 3.15.1:
`mlflow.trace` (decorator), `mlflow.start_span` (context manager),
`mlflow.update_current_trace` (tags/metadata on the live trace),
`mlflow.search_traces(filter_string=…, extract_fields=…, flush=True)`,
`mlflow.get_trace`, `mlflow.log_feedback`, `mlflow.log_expectation`,
`mlflow.set_active_model`.

**Span types** ✅ (`mlflow.entities.SpanType`): `AGENT`, `CHAIN`, `CHAT_MODEL`,
`EMBEDDING`, `EVALUATOR`, `GUARDRAIL`, `LLM`, `MEMORY`, `PARSER`, `RERANKER`,
`RETRIEVER`, `TASK`, `TOOL`, `UNKNOWN`, `WORKFLOW`. The repo's smoke test
currently only asserts `CHAT_MODEL` + `TOOL`.

**Why early:** H needs a way to *show* the parent/subagent context boundary in a
trace. Tagging spans is that mechanism, so B should land before H.

**Open design questions**
- Its own example, or folded into `08_custom_middleware.py` (custom middleware is
  the natural place a hand-rolled span appears)?
- Which span type should custom middleware use — `TASK`, `CHAIN`, or `GUARDRAIL`?
- Should `setup_tracing()` in `_shared.py` start tagging every run (git SHA,
  model id, example number) so traces become searchable across examples? That's a
  change to shared infrastructure — decide deliberately.
- Sessions: MLflow supports grouping traces into sessions. Does one example = one
  session, or one conversation thread = one session (ties to `05_memory.py`'s
  `thread_id`)?

---

## Phase 1 — independent, any order

### C. Tool error taxonomy *(rescoped — smaller than originally planned)*

**Goal:** not "add error middleware" (already covered in `07`), but: **what does
the model actually see** for each failure mode, and how do the layers interact?

**Verified surface** ✅:
`ToolErrorMiddleware(on_error=None, *, aon_error=None, tools=None)` and
`ToolRetryMiddleware(*, max_retries=2, tools=None, retry_on=(Exception,),
on_failure='continue', backoff_factor=2.0, initial_delay=1.0, max_delay=60.0,
jitter=True)`. Per LangChain docs, tool errors return as tool messages with
`status="error"` by default; `handle_tool_errors=False` raises instead.

**Open design questions**
- Extend `02_tools.py`, or a new example? (Leaning: extend, given `07` overlap.)
- Ordering semantics when `ToolRetryMiddleware` and `ToolErrorMiddleware` are both
  present — which wraps which? **Must be verified empirically, not assumed.**
- Does a retried/failed tool call show up as one span or several in MLflow? Does
  the span get error status? (Cross-links B.)

---

### D. `cache` kwarg

**Goal:** real hit/miss, its effect on latency and on the trace.

**Verified surface** ✅: `cache: BaseCache[Any] | None` from
`langgraph.cache.base`. `langgraph.cache.memory.InMemoryCache(*, serde=None)`
exists. **`langgraph.cache.sqlite` does NOT exist** in langgraph 1.2.10 — so a
persistent-cache demo needs another backend or a custom `BaseCache`.

**Open design questions**
- In-memory only, or implement a small persistent `BaseCache` to show the interface?
- Cache keys at node level — what actually gets cached in an agent loop, and does
  a cache hit skip the model span entirely in MLflow? (A cached run that shows no
  `CHAT_MODEL` span is a *great* teaching visual — confirm it behaves that way.)
- Does caching interact badly with `checkpointer` (`05`)? Worth an explicit note.

---

### E. MLflow eval — scorers + judges

**Goal:** grade traced runs, not just watch them.

**Verified surface** ✅:
`mlflow.genai.evaluate(data, scorers, predict_fn=None, model_id=None)`.
Built-in scorers include agent-specific ones the plan never mentioned:
`ToolCallCorrectness`, `ToolCallEfficiency`, `ConversationalToolCallEfficiency`,
plus `Correctness`, `Guidelines`, `ExpectationsGuidelines`, `Safety`,
`RelevanceToQuery`, `Completeness`, `Equivalence`, `Fluency`, `RegexMatch`,
`ResponseLength`, `PIIDetection`, `KnowledgeRetention`, `Summarization`,
`UserFrustration`, `RetrievalGroundedness`/`Relevance`/`Sufficiency`, and a
`@scorer` decorator for custom ones.
Custom LLM judges: `mlflow.genai.make_judge(name, instructions, model=…,
feedback_value_type=…, …)`.

**Already resolved by the backend spike:** `evaluate` runs **fully offline** with
deterministic scorers (verified with `RegexMatch`) — no API key, no extra
dependency, no tracking server. `create_dataset` works on SQLite. So eval can go
in `scripts/smoke_test.py`.

**Open design questions**
- Split point: deterministic scorers in the smoke test, LLM-judge scorers in the
  live run. Where exactly does the example draw that line so it's runnable both ways?
- Judge model: reuse `make_model()` / `CREATE_AGENT_MODEL`, or pin the judge
  separately? (Using the agent's own model as its judge is worth calling out as a
  methodological caveat.)
- Eval dataset: checked-in JSONL vs. `mlflow.genai.create_dataset` (both viable —
  now a taste question, not a constraint).
- `ToolCallCorrectness` is the single most on-theme scorer for this repo. Should
  it anchor the example?

---

### F. Log the agent as an MLflow model

**Goal:** `mlflow.langchain.log_model` → register → load back → predict.

**Already resolved by the backend spike:** the registry works on SQLite
(`MlflowClient.create_registered_model` ✅) and `mlflow.langchain.log_model` is
present, taking `lc_model`, `code_paths`, `loader_fn`, `persist_dir`,
`registered_model_name`. No tracking server needed.

**Open design questions**
- A `create_agent` graph holds a live `ChatAnthropic` client and possibly a
  checkpointer. What actually serializes? Is `models-from-code` logging (via
  `lc_model` as a path + `code_paths`) the only viable route? **The presence of
  `loader_fn`/`persist_dir` hints pickling won't cut it — test early.**
- Scope boundary: registry mechanics only, or all the way to `mlflow models serve`?
- Ties to `set_active_model` / `model_id` in `search_traces` and `evaluate` —
  linking traces to a model version is the real payoff. Show that.

---

### F2. Prompt registry & optimization *(new — missing from original plan)*

**Goal:** version prompts as first-class artifacts instead of Python string literals.

**Verified surface** ✅: `mlflow.genai.register_prompt`, `load_prompt`,
`search_prompts`, `set_prompt_alias`, `set_prompt_model_config`,
`optimize_prompt`, `optimize_prompts`.

**Why it belongs:** the repo's `system_prompt` example (`03`) hardcodes strings.
The registry is the production answer, and it pairs naturally with eval (E) —
optimize against scorers.

**Open design questions**
- Does this fold into `03_system_prompt.py`, or is prompt-versioning a separate
  lifecycle concern deserving its own example?
- `optimize_prompt` presumably needs an eval dataset + scorers → hard dependency
  on E. Sequence accordingly.
- Registry backend requirements (same SQLite question as F).

---

## Phase 2 — MCP (depends on A)

### G. Direct MCP integration

**Goal:** wire `create_agent(tools=…)` to real MCP servers.

**Verified surface** (from official LangChain MCP docs + PyPI):
```python
from langchain_mcp_adapters.client import MultiServerMCPClient

client = MultiServerMCPClient({
    "math": {"transport": "stdio", "command": "python", "args": ["math_server.py"]},
    "weather": {"transport": "http", "url": "http://localhost:8000/mcp",
                "headers": {...}, "auth": ...},
})
tools = await client.get_tools()          # async-only → depends on A
agent = create_agent(model, tools)
```
- Package: `langchain-mcp-adapters` 0.3.2 (**not currently a dependency**).
- Transports: `stdio`, `http`/`streamable-http`, `sse` (deprecated).
- **Stateless by default** — each tool call opens a fresh `ClientSession`, runs,
  tears down. Stateful work needs `async with client.session(name) as session:`
  plus `load_mcp_tools(session)`.
- Also available: `client.get_prompt()`, `client.get_resources()` /
  `load_mcp_resources`, `tool_interceptors=[…]` middleware, and `Callbacks(...)`
  for `on_progress`, `on_logging_message`, `on_elicitation`.

**Open design questions**
- **Which server to demo against?** Ship a tiny local stdio MCP server in-repo
  (hermetic, no network, smoke-testable) vs. point at a public one (realistic,
  fragile). Strong lean: ship our own.
- Dependency placement: `langchain-mcp-adapters` is **approved for the tutorial**
  (2026-08-07) — remaining call is core `pyproject.toml` vs. an optional extra,
  since it pulls `mcp` into the base install and changes "clone and run" slightly.
- Stateless vs. session-scoped — show both, or pick one and document the other?
- `tool_interceptors` overlaps conceptually with `create_agent` middleware. The
  docs should explain **which layer to reach for** — that's a genuine teaching
  point, and nothing online explains it well.
- How do MCP tool calls appear in MLflow traces — `TOOL` spans like any other, or
  does the transport hop show up? (**Verify; cross-links B.**)

---

### H. Subagents + MCP as a context-window strategy ⭐

**Goal:** a lead agent delegates MCP-heavy work to a subagent, so large MCP tool
outputs never enter the parent's context — only a distilled result returns.

**This is the hardest item and the most valuable.** It is a genuine architecture
design session, not an example-writing session.

**Verified surface:**
- `SubAgentMiddleware` is in **`deepagents` 0.7.5**, *not* langchain 1.3.14 ✅
  (confirmed absent). It adds a `task` tool the parent calls to invoke subagents.
  Per LangChain's docs: each subagent gets an **isolated context window**, its own
  model/tools/system prompt; its internal history is **discarded**, only the final
  output returns; parent state keys are **filtered** on invocation to prevent leakage.
- The first-party alternative: `ContextEditingMiddleware` +
  `ClearToolUsesEdit(trigger, clear_at_least, keep, clear_tool_inputs,
  exclude_tools, placeholder)` ✅ — prunes old tool results *in place* instead of
  isolating them. `clear_tool_inputs` and `exclude_tools` are especially relevant
  when the noisy tools are MCP ones.
- Third alternative: `LLMToolSelectorMiddleware(*, model=None, system_prompt=…,
  max_tools=None, always_include=None)` ✅ — attacks the *other* MCP context
  problem: too many tool **definitions**, before any tool is even called.
- `SummarizationMiddleware` ✅ — compress rather than isolate or prune.

**✅ Dependency decision (2026-08-07): hand-rolled, no `deepagents`.**
H wraps a compiled `create_agent` graph as a `@tool` and implements the delegation
boundary explicitly. This keeps the repo's "pure `create_agent`" thesis intact and
is more instructive — the reader sees exactly what crosses the boundary instead of
it being hidden inside a framework. **`deepagents` remains on the roadmap as future
work** (see *Future / deferred* below), not a current scope item.

**Open design questions (the meaty ones)**
- Since delegation is hand-rolled, what is the minimum viable `task`-style tool?
  What signature does the parent call, and what does the subagent return?
- **What crosses the boundary, each direction?** Does the subagent get a fresh
  context, a scoped slice, or the full history? What returns — raw output or a
  summary? This is the entire design.
- **Make it provable, not vibes.** Where do we measure token/context usage so the
  claim "this saves context" is demonstrated with numbers? Proposal: run the same
  MCP task under all four strategies (naive / context-editing / tool-selector /
  subagent) and put the token counts in a table. **That comparison is the example.**
- **Trace shape:** one trace with nested parent/child spans, or two correlated
  traces? Which is more legible in the MLflow UI? (Depends on B.)
- Failure mode: a subagent's MCP call errors — does it surface to the parent as a
  tool error, get retried inside, or bubble up? (Cross-links C.)
- Does the subagent need its own checkpointer/thread, or is it stateless per call?

---

## Phase 3 — production & capstone

### J. MLflow MCP server registry *(new — the MCP ↔ MLflow bridge)*

**Goal:** register MCP servers as governed, versioned artifacts.

**Verified surface** ✅: `mlflow.genai.register_mcp_server`,
`register_mcp_server_from_url`, `search_mcp_servers`, `get_mcp_server_version`,
`set_mcp_server_alias`, `refresh_mcp_server_version_tools`, `mcp_tool_discovery`,
`create_mcp_access_endpoint`, `mcp_servers`.

**Why it exists:** the original plan assumed MCP and MLflow were unrelated tracks.
They aren't. This is the answer to "which MCP tools is my agent allowed to use,
and which version?"

**Already resolved by the backend spike:** `search_mcp_servers()` runs against
open-source MLflow on the SQLite backend ✅ — **J is viable**, it is not
Databricks-gated. (Contrast with the review app in K, which *is*.)

**Open design questions**
- Does it belong in this template at all, or is it beyond "learn `create_agent`"?
  Viability is settled; *relevance* is the real question for this session.
- `refresh_mcp_server_version_tools` implies MLflow caches a server's tool list.
  How does that interact with G's live `client.get_tools()` — competing sources of
  truth, or complementary (registry governs, client executes)?
- Does registering a server change how its tool calls appear in traces?

---

### K. Feedback & production monitoring *(new — rescoped after spike)*

**Goal:** close the loop — attach judgments to traces and monitor continuously.

**Viable on open-source MLflow** ✅: `mlflow.log_feedback`,
`mlflow.log_expectation`, `scheduled_scorers` / `ScorerScheduleConfig`,
`ConversationSimulator`, `test_agent` / `agent_tester`.

**NOT viable — Databricks-only** ❌: `mlflow.genai.get_review_app` raises
`ImportError: The 'databricks-agents' package is required to use labeling
functionality`. That takes `LabelingSession`, `ReviewApp`,
`create_labeling_session`, and `label_schemas` off the table for this repo.
Demote to a docs note in I rather than an example.

**Why it belongs:** `09_human_in_the_loop.py` covers human-in-the-loop *at
runtime*. This is human-in-the-loop *on the evaluation record* — the natural
sequel, and a nice symmetry to point out.

**Open design questions**
- Does `log_feedback` on a trace pair naturally with the HITL example (approve /
  edit / reject → feedback record on the trace)? That would be an elegant tie-in
  and reuses an example that already exists.
- `ConversationSimulator` + `test_agent` would give the repo real **multi-turn**
  testing, which the smoke test lacks entirely. Own item, or part of K? (It is
  arguably more valuable than the feedback half — the design session should feel
  free to invert the emphasis.)
- Do scheduled scorers make sense at all in a local template, or are they
  inherently a deployed-service concern?

---

### I. `docs/mlflow_tracing_reference.md` — ⭐ **PROMOTED: the primary MLflow deliverable**

> **Reprioritized 2026-08-07 by spec B.** The repo's stance is now *lean examples,
> deep docs*: the "great resource for all things MLflow tracing" goal is served by
> this document, not by more runnable files. It is no longer a capstone
> afterthought — it is where the MLflow value actually lands, and it should be
> specced ambitiously.

**Goal:** the MLflow counterpart to `docs/middleware_reference.md` — span types,
autolog knobs, `search_traces` filters, tagging, sessions, and how B/E/F/F2/J/K
fit together.

**Absorbed from other items' design sessions:**
- **Querying** (`search_traces`) — spec B made this docs-only, no runnable script.
- **Sessions** (`session_id`, `user` on `update_current_trace`) — deferred out of
  B. Semantically right mapping: `session_id = checkpointer thread_id`.
- **Verified span tree + nesting behavior** from spec B — reuse it, don't re-derive.
- **Trace separation under concurrency** from spec A (N runs → N distinct traces).

**Why still late in the order:** it should document *implemented, verified*
behavior, not aspirational API — the discipline that makes the existing docs
trustworthy. But it can start absorbing verified findings now.

**Must also do:** fix the stale `flush_trace_async_logging()` gotcha in
`CLAUDE.md` (see Gap review, item 5).

**Open design questions**
- One reference doc, or split tracing vs. evaluation? (Leaning: split once E/K
  land — "tracing" and "evaluation" are different mental models.)
- Should the README grow a second table (MLflow feature → example) mirroring the
  kwarg table?
- Given the promotion — does this doc need runnable snippets a reader can paste,
  and if so, are they tested anywhere?

---

## Future / deferred

Real items, deliberately out of current scope. Kept here so they aren't lost.

### L. `deepagents` integration *(deferred 2026-08-07)*

Once H's hand-rolled delegation exists and the four context strategies are
benchmarked, revisit `deepagents` 0.7.5 as the "what you'd actually reach for in
production" follow-up — `SubAgentMiddleware`, its `task` tool, its state-key
filtering, and dynamic subagents.

**Why deferred:** it pulls a second agent framework into a template whose whole
premise is `create_agent`. The teaching value is highest *after* a reader has seen
delegation built by hand, not instead of it.

**Revisit when:** H has landed and the benchmark table exists. At that point the
question becomes "does deepagents change these numbers?" — a much sharper framing
than adopting it up front.

---

## Suggested sequence

Updated after specs A and B. **B left the critical path** (H brings its own
tracing), so the only strict chain is `A → G → H`.

```
A ─→ G ─→ H ─────────────┐
                         ├─→ I ⭐
B   (independent, anytime)│
C, D, E, F  (parallel)   │
E ─→ F2 ─────────────────┤
G ─→ J   (viable ✅)      │
E ─→ K ──────────────────┘
                    L (deepagents) — deferred, after H
```

**Order:** `A` → (`B`,`C`,`D`,`E`,`F` in parallel) → `F2` → `G` → `H` → (`J`,`K`) → `I` ⭐.

### Example numbering (allocated by the specs)

| # | File | Spec |
|---|---|---|
| 11 | `11_async.py` | A |
| 12 | `12_concurrency.py` | A |
| 13 | `13_evaluation.py` | E |
| 14 | `14_model_logging.py` | F |
| 15 | `15_mcp.py` | G |
| 16 | `16_subagents.py` | H |
| 17 | `17_context_strategies.py` | H |

Items B, C, D, F2, K1 add sections to **existing** examples; D, I, J are
docs-only.

Only `A` is truly blocking now — it establishes the async idiom that `G`/`H` need.
`B` through `F` are all parallelizable. `G`→`H` is the one strict chain, and `H`
is where the real design work is. `I` is last but **highest value** (see its
promotion note); everything upstream should hand it verified findings rather than
leaving it to re-derive them.

## Risks to resolve early

| Risk | Blocks | Status |
|---|---|---|
| MLflow registry/datasets/prompts may need a tracking server, not SQLite | E, F, F2 | ✅ **Resolved — all work on SQLite.** See spike below |
| Labeling / review app availability | K | ❌ **Resolved — Databricks-only.** Rescope K |
| MLflow MCP registry may be Databricks-only | J | ✅ **Resolved — works on OSS.** J is viable |
| `langchain-mcp-adapters` + `mcp` as core deps changes the clone-and-run story | G, H | ✅ **Approved** (2026-08-07) — `langchain-mcp-adapters` may be added as a tutorial dependency. Core-vs-extra placement still G's call |
| `deepagents` pulls a second agent framework into a `create_agent` template | H | 🔒 **Out of scope for now** (2026-08-07) — stays on the roadmap as future work. H proceeds hand-rolled |
| Docs site describes middleware not in 1.3.14 | all | Standing hazard — always `dir()` the installed module first |

### Backend viability spike (run 2026-08-07, `sqlite:///mlflow.db`)

Probed directly against this repo's backend, so the items above don't have to
guess:

| API | Result |
|---|---|
| `mlflow.genai.create_dataset` | ✅ works |
| `mlflow.genai.register_prompt` | ✅ works |
| `mlflow.genai.make_judge` | ✅ constructs |
| `mlflow.genai.search_mcp_servers` | ✅ works — **J is viable on open-source MLflow** |
| `mlflow.genai.evaluate` + `RegexMatch` | ✅ **runs fully offline, no API key** |
| `mlflow.langchain.log_model` | ✅ present (`lc_model`, `code_paths`, `loader_fn`, `registered_model_name`, …) |
| `MlflowClient.create_registered_model` | ✅ works on SQLite |
| `mlflow.genai.get_review_app` | ❌ `ImportError` — requires `databricks-agents` |

**Three design answers fall straight out of this:**

1. **E is smoke-testable.** `mlflow.genai.evaluate` with deterministic scorers
   (`RegexMatch`, `ResponseLength`) needs no API key, so eval can join
   `scripts/smoke_test.py` rather than being live-only. Split the example:
   deterministic scorers in the smoke test, LLM-judge scorers behind the live run.
2. **F and F2 need no infrastructure.** Registry, prompts, and datasets all work
   on the existing SQLite file — no tracking server, no new setup step in the README.
3. **K must be rescoped.** Labeling sessions and the review app are Databricks-only.
   The *open-source* half of K still stands: `mlflow.log_feedback`,
   `log_expectation`, `scheduled_scorers`, and `ConversationSimulator` all import
   fine. Rebuild K around those and demote labeling/review-app to a docs note
   saying it needs Databricks.

> Housekeeping: that spike wrote a `roadmap-spike` experiment plus a scratch
> dataset/prompt/registered-model into `mlflow.db`; they were deleted afterwards.
> Re-running any probe recreates them.

### New gotchas found while researching (candidates for `CLAUDE.md`)

In the spirit of the repo's existing "learned the hard way" list:

- **`search_traces(flush=True)` replaces the manual flush.** `CLAUDE.md` currently
  says to call `mlflow.flush_trace_async_logging()` before `search_traces()`.
  `search_traces` now takes `flush: bool = False` ✅ (verified). Update the gotcha.
- **`mlflow.genai` dataset APIs are asymmetric.** `create_dataset(name=...)` works
  on OSS/SQLite, but `delete_dataset(name=...)` raises
  `ValueError: Parameter 'name' is only supported in Databricks environments` —
  deletion requires `dataset_id`. Anything that creates a dataset must track its
  id to clean up.
- **`databricks-agents` is a hidden gate.** Parts of `mlflow.genai` import fine and
  only fail at call time with an `ImportError` naming a Databricks package. Probe
  by *calling*, not by `hasattr` — `hasattr` will lie to you here.
- **The langchain docs site documents unreleased middleware** (`SubAgentMiddleware`,
  `MemoryMiddleware`, `SkillsMiddleware`, `FilesystemMiddleware`) with no version
  marker. `dir(langchain.agents.middleware)` is the only trustworthy source.
- **Concurrent runs sharing a `thread_id` silently lose checkpointer updates.**
  5 concurrent `ainvoke`s on one thread produced 6 messages where 10 were
  expected — no error, no warning. Use distinct `thread_id`s; they isolate
  correctly (verified). Slated for `CLAUDE.md` by spec A.
- **Async does not make tool calls parallel — they already are.** 3 tool calls in
  one turn take ~0.5s under *sync* `invoke` (threadpool), same as async. Async
  buys fan-out across runs and a non-blocking loop, nothing more. Do not repeat
  the usual claim.
- **`search_traces(experiment_ids=…)` is deprecated** in favor of `locations=`.
  Emits a `FutureWarning` on mlflow 3.15.1.
- **Autolog already traces every middleware hook.** A hook shows up as its own
  `CHAIN` span (e.g. `traced_mw.before_model`) with no manual instrumentation.
  Hand-rolled spans add detail *inside* a hook — they are not how you make
  middleware visible. Verified in spec B.
- **Manual spans nest, they don't split the trace.** `mlflow.start_span()` inside
  a middleware hook, and `@mlflow.trace` on a helper called by a tool, both attach
  to the active autolog trace — one trace, correct parentage. Verified in spec B.
- **⚠️ Middleware compose innermost-last, so `[ToolRetryMiddleware,
  ToolErrorMiddleware]` silently disables retries.** The error handler ends up
  closer to the tool, catches the exception first, and retry never fires — no
  error, no warning, plausible-looking output, tool invoked once instead of three
  times. List the error handler **first**. Verified in spec C.
- **A raising tool propagates out of `invoke()` by default** — it does *not*
  become a `ToolMessage(status="error")`. That behavior belongs to the MCP
  adapter, not plain `create_agent`. Verified in spec C.
- **`create_agent(cache=…)` is inert.** Accepted, plumbed to the graph, and does
  nothing: every node has `cache_policy=None` and the cache stays empty. Use
  `set_llm_cache()` for model-level caching (measured 150× on a hit). Verified in
  spec D; re-check on upgrade.
- **You cannot log a live agent object.** `mlflow.langchain.log_model(lc_model=agent)`
  raises — *"LangChain v1 onward only supports models-from-code"*. Pass a **path**
  to a standalone module ending in `mlflow.models.set_model(agent)`. That call is
  inert outside a logging context, so it's safe to leave in. Verified in spec F.
- **MCP tool results are content blocks, not strings.** A local tool returns
  `"Sunny in SF"`; an MCP tool returns `[{'type': 'text', 'text': '…'}]`. Anything
  parsing tool output breaks on this. Verified in spec G.
- **MCP servers implement only the sub-protocols they choose.** The upstream time
  server raises `McpError: Method not found` for `list_prompts`/`list_resources`
  and reports `capabilities = None`. Don't assume a server does prompts or
  resources. Verified in spec G.
- **`usage_metadata` is `None` with fake models**, and `CHAT_MODEL` spans carry no
  token attributes — so token-based assertions can't run offline. Use
  `count_tokens_approximately()` from `langchain_core.messages.utils`; it's the
  same counter `ContextEditingMiddleware` uses, and it accepts `tools=` to measure
  tool-definition overhead. Verified in spec H.
- **A subagent-as-tool nests in ONE trace.** The subagent's entire `LangGraph` run
  appears beneath the parent's `delegate [TOOL]` span — not a second correlated
  trace. That span *is* the delegation boundary. Verified in spec H.
