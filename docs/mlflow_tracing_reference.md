# MLflow tracing reference

> Verified against **mlflow 3.15.1** / **langchain 1.3.14** / **langgraph
> 1.2.10** by exercising the real API against throwaway SQLite tracking
> stores (not this repo's `mlflow.db`) — introspection (`inspect.signature`,
> `dir()`) plus live `create_agent` runs with `FakeMessagesListChatModel`, no
> API key needed for any of it. Findings carried over from six earlier
> design/implementation sessions (specs A, B, C, D, plus the ROADMAP backend
> spike) are cited by spec name and were spot-checked again while writing
> this page, not re-derived from scratch.

This is the standalone MLflow tracing reference for this repo — everything
about *what a trace looks like, how to shape it, and how to query it*, in one
place, independent of any single example. If you've never opened this repo's
`examples/` directory, you can still use this page.

What it deliberately does **not** cover: grading a trace (scorers, judges,
datasets — see [evaluation reference](evaluation_reference.md) once item E
lands), the MLflow prompt registry (`create_agent_reference.md`'s prompt
registry section), or the MCP server registry (`mcp_guide.md` §8). Those are
adjacent MLflow surfaces with their own docs; this page is tracing only.

## Table of contents

1. [What autolog gives you for free](#1-what-autolog-gives-you-for-free)
2. [Anatomy of an agent trace](#2-anatomy-of-an-agent-trace)
3. [Span types](#3-span-types)
4. [Adding your own spans](#4-adding-your-own-spans)
5. [Tags, metadata, and `update_current_trace`](#5-tags-metadata-and-update_current_trace)
6. [Querying traces](#6-querying-traces)
7. [Sessions and concurrency](#7-sessions-and-concurrency)
8. [Reading traces to diagnose real problems](#8-reading-traces-to-diagnose-real-problems)
9. [Production notes & boundaries](#9-production-notes--boundaries)
10. [Version-pinned truths](#10-version-pinned-truths)

---

## 1. What autolog gives you for free

One call turns on tracing for every `create_agent` invocation in the
process — this repo makes that call once, in `examples/_shared.py`:

```python
import mlflow

mlflow.set_tracking_uri(f"sqlite:///{REPO_ROOT / 'mlflow.db'}")
mlflow.set_experiment("create-agent-template")
mlflow.langchain.autolog()
```

`mlflow.langchain.autolog()` instruments **all** LangChain/LangGraph
execution process-wide, not just calls you wrap explicitly. Every
`agent.invoke()` / `.stream()` / `.ainvoke()` / `.astream()` afterward becomes
a trace with one span per graph node, model call, and tool call — inputs,
outputs, latency, and (with a real model) token usage, captured with zero
per-call code. This template's own `setup_tracing()` is called once at import
time (`examples/_shared.py`), so every example gets this by just importing
that module.

**Opting out and redirecting:**

- `MLFLOW_TRACING=0` — skip `setup_tracing()` entirely (this repo's own
  smoke test runs some checks under this flag; see `scripts/smoke_test.py`).
- `MLFLOW_TRACKING_URI` — point at a different store (a real MLflow server,
  a different SQLite file) without touching code.

**Why SQLite, not the default file store:** MLflow 3.x's `./mlruns`
file-based store raises unless you explicitly opt back into it — SQLite
(`sqlite:///mlflow.db`) is the supported default for anything beyond a
single throwaway script. Browse what's recorded with:

```bash
uv run mlflow ui --backend-store-uri sqlite:///mlflow.db --port 5000
```

→ <http://localhost:5000> → experiment **create-agent-template** → **Traces** tab.

There's also a separate, lighter-weight PyPI package, **`mlflow-tracing`**
(same version line as `mlflow` itself — `3.15.1` here) — a minimal-dependency
subset of the full `mlflow` package that only carries tracing instrumentation
and client calls, no server/UI/model-registry code. Worth knowing it exists
if a *service* only needs to emit traces and doesn't want the full `mlflow`
dependency tree; this repo uses full `mlflow` throughout since it also needs
the UI, evaluation, and model registry. See [§9](#9-production-notes--boundaries).

## 2. Anatomy of an agent trace

Verified span tree for the simplest possible case — one tool call, one
`before_model` middleware hook, `FakeMessagesListChatModel` standing in for
`ChatAnthropic` (spec B; reproduced directly while writing this page):

```
LangGraph                    [CHAIN]     ← the whole agent.invoke() call
  bm.before_model            [CHAIN]     ← a middleware hook — see below
  model                      [CHAIN]     ← the "model" graph node
    ToolFake                 [CHAT_MODEL]  ← the actual LLM call (ChatAnthropic, live)
  tools                      [CHAIN]     ← the "tools" graph node
    get_weather               [TOOL]     ← one span per tool call
  bm.before_model            [CHAIN]     ← loop repeats: hook fires again
  model                      [CHAIN]
    ToolFake                 [CHAT_MODEL]
```

Map this onto the `create_agent` loop
(`docs/create_agent_reference.md`'s mental model, **model → (tool calls? →
tools → model → …) → done**): `LangGraph [CHAIN]` is the compiled graph's
single top-level run; `model [CHAIN]` and `tools [CHAIN]` are the graph's two
nodes; `CHAT_MODEL` and `TOOL` are the actual work each node does. The loop
runs twice here because the first model turn produced a tool call.

**The thing most readers won't expect:** middleware hooks are *already*
spans — `bm.before_model` above cost zero manual instrumentation. Autolog
names hook spans `<name>.<hook>` — the middleware's function name (decorator
style, as above) or class name (`AgentMiddleware` subclass style, e.g.
`MessageCountGuardrail.before_model`) dotted with the hook that fired. See
[§4](#4-adding-your-own-spans) for what a *manual* span adds on top of this —
it is not hook visibility, which you already have.

## 3. Span types

`mlflow.entities.SpanType` has exactly 15 values, confirmed by introspection
on the installed package:

```
AGENT, CHAIN, CHAT_MODEL, EMBEDDING, EVALUATOR, GUARDRAIL, LLM, MEMORY,
PARSER, RERANKER, RETRIEVER, TASK, TOOL, UNKNOWN, WORKFLOW
```

A plain `create_agent` run only ever produces three of them under autolog:
**`CHAIN`** (the graph itself and its nodes), **`CHAT_MODEL`** (each model
call), and **`TOOL`** (each tool call). The other twelve are yours to use
for your own manual spans ([§4](#4-adding-your-own-spans)) — pick the one
that names what the code is actually doing: `GUARDRAIL` for a
validating/blocking check, `RETRIEVER` for a RAG lookup, `TASK` as the
generic fallback for anything else. The name you pick shows up verbatim in
the trace UI and in `search_traces()` filtering ([§6](#6-querying-traces)),
so it's worth being specific rather than defaulting to `TASK` everywhere.

**Two diagnostic readings worth memorizing** (both re-verified directly
while writing this page):

- **Three `TOOL` spans, each `SpanStatusCode.ERROR`, for what should be one
  tool call → a retry storm.** `ToolRetryMiddleware(max_retries=2)` around a
  tool that always raises produces exactly this: `max_retries=N` means
  `N+1` *total* attempts (spec C), and every attempt gets its own `TOOL`
  span with `ERROR` status, all under the same `tools [CHAIN]` parent. If
  you're staring at three failed `TOOL` spans for one logical call, check
  your `ToolRetryMiddleware` config and its position in the `middleware=[]`
  list — see `docs/middleware_reference.md#composition--ordering` for the
  ordering trap that changes this count to one.
- **A `CHAT_MODEL` span at ~0ms next to one at hundreds of ms for the
  identical call → a cache hit.** Verified directly: a first call's
  `CHAT_MODEL` span ran 56ms; the identical repeat, after
  `set_llm_cache(InMemoryCache())`, ran 0.5ms. The span is never *skipped*
  on a cache hit — the duration alone tells you what happened. See
  `docs/create_agent_reference.md#cache--accepted-but-inert` for why
  `create_agent(cache=...)` itself does nothing and `set_llm_cache` is what
  actually caches.

## 4. Adding your own spans

Two ways to create a manual span, both usable inside a middleware hook, a
tool, or plain application code:

```python
import mlflow
from mlflow.entities import SpanType

# Decorator — wraps a whole function call
@mlflow.trace(span_type=SpanType.GUARDRAIL)
def validate(x: str) -> bool:
    return len(x) > 0

# Context manager — wrap part of a function, and set attributes as you go
with mlflow.start_span(name="check_message_count", span_type="GUARDRAIL") as span:
    span.set_attribute("message_count", len(state["messages"]))
```

**Nesting is automatic and correct.** A manual span created anywhere inside
an already-tracing call — inside a middleware hook, inside a tool body —
nests into the trace autolog already started; it does not open a second,
competing trace. Verified directly: wrapping a helper called *from inside a
tool* with `@mlflow.trace(span_type=SpanType.GUARDRAIL)` produced

```
good_tool         [TOOL]
  validate        [GUARDRAIL]     ← nested directly under the tool span
```

in the same trace as the rest of that `invoke()` call, and the same is true
one level up: `mlflow.start_span(...)` called from inside a middleware hook
nests into the enclosing `invoke()`'s trace, not a new one (spec B) — one
`agent.invoke()` call still produces exactly one trace, regardless of how
many manual spans you add inside it.

**The honest counterweight:** you usually don't need this. Autolog already
gives you a span for every graph node, model call, tool call, *and*
middleware hook ([§2](#2-anatomy-of-an-agent-trace)) with zero manual code.
Reach for a manual span when the *reason* behind a decision matters and
autolog can't see it from the outside — a hook is just a state-in/state-out
function call to autolog; it has no visibility into what the code inside
examined or why it decided what it did. That's the gap a manual span (with
`set_attribute` calls recording what was checked) fills. Adding one to make
a hook merely *visible* is redundant — it already is.

## 5. Tags, metadata, and `update_current_trace`

`mlflow.update_current_trace(...)` mutates the trace currently being
recorded — call it from anywhere inside the run (a middleware hook, a tool,
application code invoked from either). Full parameter list, from
`inspect.signature` on the installed package:

```python
mlflow.update_current_trace(
    tags: dict[str, str] | None = None,
    metadata: dict[str, str] | None = None,
    client_request_id: str | None = None,
    request_preview: str | None = None,
    response_preview: str | None = None,
    state: TraceState | str | None = None,
    model_id: str | None = None,
    session_id: str | None = None,
    user: str | None = None,
)
```

Verified from inside a `before_model` hook:

```python
@before_model
def tag_session(state, runtime):
    mlflow.update_current_trace(tags={"my_tag": "hello"})
```

...lands on the enclosing trace — `trace.info.tags["my_tag"] == "hello"`
after the run, exactly as spec B found. `session_id` and `user` are the two
fields [§7](#7-sessions-and-concurrency) builds on.

**This is not the same mechanism as feedback.** `update_current_trace` sets
attributes *during* the run, before it's known whether the run was "good."
`mlflow.log_feedback`/`mlflow.log_expectation` attach a *judgment* to a
trace (or one specific span) *after the fact* — a human's approve/reject
decision, an LLM-judge score, ground truth. That's a separate, already-
documented mechanism: see `docs/middleware_reference.md`'s "Feedback &
evaluation records" section (`AssessmentSource`, span-level vs. trace-level
targeting, the Databricks-labeling boundary) and
`examples/09_human_in_the_loop.py`. This page only covers tagging a trace
while it's live.

**What makes a trace findable later:** tags, `session_id`, and `user` here;
`model_id` if the run came from a logged model
(`docs/create_agent_reference.md`'s "Deploying" section). All of it is
`search_traces()` filter/column material — the reason to tag at all is to
make [§6](#6-querying-traces) useful.

## 6. Querying traces

Full signature, from `inspect.signature(mlflow.search_traces)` on mlflow
3.15.1:

```python
mlflow.search_traces(
    experiment_ids: list[str] | None = None,   # DEPRECATED — use locations
    filter_string: str | None = None,
    max_results: int | None = None,
    order_by: list[str] | None = None,
    extract_fields: list[str] | None = None,   # DEPRECATED since 3.6.0
    run_id: str | None = None,
    return_type: Literal["pandas", "list"] | None = None,
    model_id: str | None = None,
    sql_warehouse_id: str | None = None,       # Databricks only
    include_spans: bool = True,
    locations: list[str] | None = None,
    flush: bool = False,
) -> "pandas.DataFrame | list[Trace]"
```

**`locations=` replaces `experiment_ids=`** — the docstring states this
explicitly (`.. Note:: Parameter experiment_ids is deprecated. Use locations
instead.`). Both still work at 3.15.1; `locations` is a list of experiment
IDs for local/OSS use (or `catalog.schema[.table_prefix]` strings on
Databricks Unity Catalog). If neither is given, the search runs over the
current active experiment.

**`flush=True`** is the replacement for the old
`mlflow.flush_trace_async_logging()` + `search_traces()` two-step. Trace
export is asynchronous — a trace may not be queryable in the store the
instant `invoke()` returns — so `search_traces(..., flush=True)` blocks
until pending async writes land before searching, in one call instead of
two. This is a **correction to a stale `CLAUDE.md` gotcha** (see
[§10](#10-version-pinned-truths) and the integration block in
`specs/_integration/I.md`) — `flush_trace_async_logging()` itself still
exists and still works (several already-implemented examples/smoke-test
code call it directly), it's just no longer the only or most ergonomic way
to get a fresh read for a script or test.

**Return shape:** `return_type="list"` gives `list[Trace]`;
the default (or `"pandas"`) gives a DataFrame. Verified columns on 3.15.1:

```
trace_id, trace, client_request_id, state, request_time, execution_duration,
request, response, trace_metadata, tags, spans, assessments
```

`spans` holds each trace's span list (same objects as `Trace.data.spans`);
`assessments` holds any `log_feedback`/`log_expectation` records attached to
that trace (see [§5](#5-tags-metadata-and-update_current_trace)'s pointer to
`docs/middleware_reference.md`).

**Worked examples**, all re-run against a scratch SQLite store while writing
this page:

```python
# Find failed runs — "status" (or "attributes.status") is a top-level
# trace attribute, not something you dig out of spans.
mlflow.search_traces(filter_string="status = 'ERROR'")

# Find traces by tag (set via update_current_trace(tags=...), §5)
mlflow.search_traces(filter_string="tags.my_tag = 'hello'")

# Find traces for one session (set via update_current_trace(session_id=...), §7)
mlflow.search_traces(filter_string="metadata.`mlflow.trace.session` = 'thread-42'")

# Order by total trace duration, most expensive first
mlflow.search_traces(order_by=["execution_time DESC"], max_results=5)

# Find slow MODEL calls specifically -- there's no filter_string grammar that
# reaches inside individual spans, so this is a Python-side pass over spans,
# not a server-side filter:
from mlflow.entities import SpanType

traces = mlflow.search_traces(return_type="list", flush=True)
slow_model_spans = [
    (t.info.trace_id, s.name, (s.end_time_ns - s.start_time_ns) / 1e6)
    for t in traces
    for s in t.data.spans
    if s.span_type == SpanType.CHAT_MODEL and (s.end_time_ns - s.start_time_ns) / 1e6 > 500
]
```

Valid top-level attribute keys for `filter_string` (from
`SearchTraceUtils.VALID_SEARCH_ATTRIBUTE_KEYS` on the installed package):
`request_id`, `timestamp`/`timestamp_ms`, `execution_time`/`execution_time_ms`,
`end_time`/`end_time_ms`, `status`, `client_request_id`, `name`, `run_id`,
`prompt`, `text` — plus `tags.<key>` and `metadata.<key>` (backtick the key
if it contains a dot, as `mlflow.trace.session` does above).

## 7. Sessions and concurrency

**Mapping:** there's no dedicated "session" concept in `create_agent` itself
— the natural mapping is `session_id = checkpointer thread_id`
(`examples/05_memory.py`'s `thread_id`), since both already mean "one
ongoing conversation." Tag it from inside a hook using the ambient
`RunnableConfig` (verified directly):

```python
from langchain_core.runnables.config import ensure_config

@before_model
def tag_session(state, runtime):
    thread_id = ensure_config().get("configurable", {}).get("thread_id")
    mlflow.update_current_trace(session_id=thread_id, user=current_user_id)
```

`session_id`/`user` land in `trace.info.trace_metadata` as
`mlflow.trace.session` / `mlflow.trace.user` — confirmed by inspection —
which is exactly what the `metadata.\`mlflow.trace.session\`` filter in
[§6](#6-querying-traces) queries. Every turn in one `thread_id` tags its
trace with the same `session_id`, so `search_traces(filter_string=...)`
against it returns the whole conversation's traces, one per turn.

**Concurrency: traces stay clean.** Running N agents concurrently
(`asyncio.gather` over separate `ainvoke()` calls) does not merge or
scramble MLflow autolog traces — each concurrent run gets its own trace ID,
with its own `CHAIN`/`CHAT_MODEL`/`TOOL` spans, exactly as a sequential run
would produce (spec A; `docs/async_guide.md` §3, `examples/12_concurrency.py`'s
`trace_check()`). Query with `search_traces(..., flush=True)`
([§6](#6-querying-traces)) once the fan-out completes.

> ⚠️ **The hazard is the checkpointer, not tracing.** Concurrent
> `ainvoke()` calls that share **one `thread_id`** silently lose
> checkpointer updates — measured: 5 concurrent runs against the same
> `thread_id`, each contributing one human + one AI message (10 expected),
> landed **6** messages in the final checkpoint, not 10. Four updates were
> dropped to a last-write-wins race, and nothing raises. Distinct
> `thread_id`s per concurrent run are unaffected (10 messages total, 2 per
> thread, correctly isolated). See `docs/async_guide.md` §3 for the full
> numbers. This is a LangGraph checkpointer issue, not an MLflow one — traces
> stay correct even while the checkpoint silently corrupts — which is
> precisely why it's easy to miss: the trace for each individual run looks
> completely fine.

## 8. Reading traces to diagnose real problems

The reason this is a resource and not an API listing — symptom to what to
look for in the trace:

| Symptom | In the trace |
|---|---|
| Agent is slow | Compare span durations: is the time in `CHAT_MODEL` spans (model latency) or `TOOL` spans (tool latency)? [§6](#6-querying-traces)'s slow-model-call snippet finds this directly. |
| Agent loops / won't stop | Count `CHAT_MODEL` spans in the trace — an unexpectedly high count means the model keeps calling tools instead of finishing. Cap it with `ModelCallLimitMiddleware` (`docs/middleware_reference.md`). |
| A tool keeps failing | Multiple `TOOL` spans for the same call, `SpanStatusCode.ERROR` — see [§3](#3-span-types)'s retry-storm reading; check `ToolRetryMiddleware` config and ordering. |
| Cost spike | Token usage on `CHAT_MODEL` spans (with a real model — `usage_metadata` and span token attributes are both `None` under `FakeMessagesListChatModel`, see `docs/context_management.md` §6). |
| Context bloat | Input token growth across turns' `CHAT_MODEL` spans — the full four-strategy treatment (`ContextEditingMiddleware`, `LLMToolSelectorMiddleware`, subagent delegation, summarization) lives in `docs/context_management.md`. |
| "Did my cache actually work?" | A `CHAT_MODEL` span at ~0ms right where you'd expect the full model latency — see [§3](#3-span-types)'s cache-hit reading and `docs/create_agent_reference.md#cache--accepted-but-inert`. |
| "Did my subagent actually run?" | Look for a nested `LangGraph [CHAIN]` directly under a `TOOL` span named after your delegating tool — `docs/context_management.md` §2 has the full nested tree. |
| "Was this call MCP or local?" | You can't tell from span shape alone — an MCP tool call traces as an ordinary `TOOL` span, indistinguishable from a local tool's (`docs/mcp_guide.md` §6). Check the tool name against what you know your MCP client exposes. |
| "Did a human review this?" | `trace.info.assessments` (or the `assessments` column from `search_traces`) — look for an `AssessmentSource` with `source_type=HUMAN`. See `docs/middleware_reference.md`'s feedback section. |

## 9. Production notes & boundaries

**A lighter SDK exists for pure instrumentation.** `mlflow-tracing` (§1) —
same version line as `mlflow`, far fewer dependencies — is the package to
reach for when a service only needs to *emit* traces (e.g. a production
agent process) rather than run the UI, evaluation, or model registry
locally.

**Sampling.** `MLFLOW_TRACE_SAMPLING_RATIO` (default `1.0`, confirmed via
`mlflow.environment_variables`) controls what fraction of traces are
actually recorded — turn it down in a high-volume production deployment
where 100% tracing is too much volume/cost, without touching application
code.

**Pointing at a real server.** `MLFLOW_TRACKING_URI` (already the override
knob `examples/_shared.py::setup_tracing()` reads) is the same lever in
production — point it at an actual MLflow tracking server instead of a
local SQLite file. `MLFLOW_TRACKING_DESTINATION`-style routing and
Databricks Unity Catalog trace destinations exist for more advanced
deployments; out of scope for this template's local-SQLite setup.

**PII: there is no automatic redaction.** Worth stating plainly since it's
easy to assume otherwise — autolog traces tool inputs/outputs and model
messages verbatim. If your tools handle sensitive data, redact it yourself
before tracing (`docs/middleware_reference.md`'s `PIIMiddleware` operates on
what the *model* sees, not on what ends up in a trace span) or use a manual
span ([§4](#4-adding-your-own-spans)) with `set_attribute` calls that record
only what's safe to keep, rather than trusting autolog to filter anything
out.

**The `mlflow.genai` Databricks boundary.** A meaningful slice of
`mlflow.genai` — the review app / labeling workflow
(`get_review_app`, `LabelingSession`, `ReviewApp`, `create_labeling_session`)
— requires the separate `databricks-agents` package and a Databricks
workspace. The trap: these symbols **exist and `hasattr()` reports them as
present** in a plain OSS install — the failure happens **at call time**, not
import time:

```python
>>> import mlflow.genai as genai
>>> hasattr(genai, "get_review_app")
True
>>> genai.get_review_app()
ImportError: The `databricks-agents` package is required to use labeling
functionality. Please install it with `pip install databricks-agents`.
```

Verified directly against mlflow 3.15.1 (confirms spec K's finding). Do not
use `hasattr()` as an availability check for anything under `mlflow.genai`
that touches labeling/review — call it (in a try/except, at setup time) or
check the docs for which half of the API needs Databricks. Everything in
this page (§1–§8) — tracing, tags, `search_traces`, feedback via
`log_feedback`/`log_expectation` — runs on open-source MLflow + SQLite, no
Databricks required, as verified throughout.

## 10. Version-pinned truths

Everything on this page was verified against:

| Package | Version |
|---|---|
| `mlflow` | 3.15.1 |
| `mlflow-tracing` | 3.15.1 |
| `langchain` | 1.3.14 |
| `langchain-core` | 1.5.3 |
| `langchain-anthropic` | 1.5.4 |
| `langgraph` | 1.2.10 |

Re-derive rather than trust this page (or the docs site) on upgrade:

```bash
uv run python -c "import inspect, mlflow; print(inspect.signature(mlflow.search_traces))"
uv run python -c "from mlflow.entities import SpanType; print([v for v in dir(SpanType) if not v.startswith('_')])"
```

Specific things worth re-checking first, since they're exactly the kind of
gap a minor release closes or a deprecation finishes:

- `search_traces`'s `experiment_ids` parameter — currently deprecated but
  present; confirm it hasn't been removed outright.
- `SpanType`'s count and members — 15 today; new span types get added as
  MLflow's GenAI surface grows.
- Whether `create_agent(cache=...)` is still inert
  (`docs/create_agent_reference.md#cache--accepted-but-inert`) — this
  changes what "a 0ms `CHAT_MODEL` span" in [§3](#3-span-types) actually
  requires to reproduce.
- Whether `mlflow.genai`'s labeling/review-app functions still fail at call
  time rather than import time ([§9](#9-production-notes--boundaries)) — a
  future release could raise the `ImportError` eagerly instead.
