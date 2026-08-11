# Async — where it pays, how to migrate, and what changes under the hood

This template is otherwise 100% synchronous. `examples/11_async.py` covers
async mechanics (async tools, `ainvoke`, async middleware hooks) and
`examples/12_concurrency.py` covers throughput (what's free vs. what async
buys). This page is the prose reference for both: the rule for reaching for
async, the sync→async API migration table, and what changes for tracing and
the checkpointer once you run concurrently. Concurrency *patterns* (fan-out,
interleaved streaming) live in `examples/12_concurrency.py`, not here.

All numbers below were measured locally against `langchain 1.3.14` /
`langgraph 1.2.10` / `mlflow 3.15.1` with `FakeMessagesListChatModel` — no API
key, fully reproducible, and re-verified at implementation time
(see `specs/A_async.md` for the original research session).

## 1. The "where it pays" rule

Reach for `async`/`ainvoke`/`astream` when:

- **Tools are I/O-bound** — network calls, disk, subprocesses. Async lets the
  event loop do other work while a tool awaits; a sync tool blocks its thread
  for the duration (LangGraph runs sync tool calls in a threadpool, which
  hides this in-process but still ties up a thread).
- **You're fanning out across independent runs** — batch-processing many
  conversations/documents, or serving many users at once. This is where async
  has a real, measured win (§ below).
- **You're already inside an event-loop host** — FastAPI, a Jupyter async
  context, any ASGI server. Calling sync `.invoke()` there blocks the loop for
  every other in-flight request.
- **You're using MCP** — `MultiServerMCPClient.get_tools()` and MCP tool
  execution are `await`-only in `langchain-mcp-adapters`. There is no sync
  path; async is not optional there.

Sync is fine everywhere else — including, importantly, the case people expect
async to help with most:

> ⚠️ **Async is not how you get parallel tool calls — you already have them.**
> When a model returns multiple tool calls in one `AIMessage` (e.g. "check
> stock for widget, gadget, and gizmo" → three `tool_calls`), LangGraph's
> `ToolNode` executes them concurrently regardless of whether you called
> `.invoke()` or `.ainvoke()`. Measured with 3 tool calls that each sleep 0.5s:
>
> | Call | Elapsed | vs. 3× sequential (1.5s) |
> |---|---|---|
> | `agent.invoke(...)` (sync tools, threadpool) | **0.51s** | 2.9× faster |
> | `await agent.ainvoke(...)` (async tools) | **0.51s** | 2.9× faster |
>
> Identical. Sync `.invoke()` already runs those three tool calls in a
> threadpool; `ainvoke` runs them as async tasks on the event loop. Neither is
> faster than the other for this — the concurrency was never gated on
> `async`/`await`. What IS gated on it: overlapping *separate* `invoke`/
> `ainvoke` calls (fan-out, § below) and not blocking a host event loop.

## 2. Sync → async migration table

| Sync | Async | Notes |
|---|---|---|
| `agent.invoke(...)` | `await agent.ainvoke(...)` | Identical transcript shape; see `examples/11_async.py`. |
| `agent.stream(...)` | `async for ... in agent.astream(...)` | Same `stream_mode` values; see `examples/10_streaming.py`. |
| `agent.stream(..., stream_mode="messages")` / `.get_stream_writer()` | `agent.astream_events(...)` (v3 event schema) | `astream_events` is the token/event-level API; owned by `examples/10_streaming.py`, not duplicated here. |
| `def foo(...): ...` decorated with `@tool` | `async def foo(...): ...` decorated with `@tool` | Same decorator, same schema; body does the awaiting. |
| `ToolErrorMiddleware(on_error=fn)` | `ToolErrorMiddleware(aon_error=async_fn)` | **Not inferred from `ainvoke`** — a separate constructor kwarg. `on_error` is used on the sync execution path; `aon_error` (if given) is used on the async path, falling back to `on_error` if `aon_error` is omitted. A middleware built with `aon_error` alone raises on `.invoke()` (no sync fallback for an async handler). Verified via `inspect.signature(ToolErrorMiddleware.__init__)` on `langchain 1.3.14`. |
| `MultiServerMCPClient(...).get_tools()` (n/a — sync path doesn't exist) | `await MultiServerMCPClient(...).get_tools()` | `langchain-mcp-adapters` is async-only; there is no sync client method. |

Middleware hooks defined with the plain decorators (`@before_model`,
`@after_model`, `@wrap_model_call`, `@wrap_tool_call`, …) do **not** need an
async-specific decorator variant — pass an `async def` function and LangChain
detects and awaits it on the async execution path. `ToolErrorMiddleware` is
the one built-in middleware in this catalog with an explicitly separate async
constructor argument (`aon_error`), which is why it gets called out here.

## 3. Async + tracing/checkpointer interactions

### Tracing stays separate under concurrency

Running N agents concurrently (`asyncio.gather`) does not merge or scramble
MLflow autolog traces. Measured with 6 concurrent `ainvoke()` calls, each one
model call + one tool call:

- **6 concurrent runs → 6 distinct trace IDs.**
- Each trace carries its own `CHAIN` / `CHAT_MODEL` / `TOOL` spans, same as a
  sequential run would produce.

Query with `mlflow.search_traces(..., flush=True)` — the `flush` kwarg
(present on `mlflow` 3.15.1's `search_traces`) replaces the older two-step
`mlflow.flush_trace_async_logging()` + `search_traces()` dance, since trace
export is async and traces may not be queryable immediately after a run
returns. `examples/12_concurrency.py` demonstrates this against a live run.

### The checkpointer race (real hazard)

> ⚠️ **Concurrent runs sharing one `thread_id` silently lose checkpointer
> updates.** This is a genuine race, not a documentation nitpick.

Measured: 5 concurrent `agent.ainvoke(...)` calls against the **same**
`thread_id`, each sending one human message and receiving one AI response (10
messages total expected — 5 human + 5 AI):

| Setup | Runs | Messages in final checkpoint | Expected |
|---|---|---|---|
| Same `thread_id`, concurrent | 5 | **6** | 10 |
| Distinct `thread_id` per run, concurrent | 5 | 2 each (10 total) | 10 total |

Four updates were silently lost — concurrent writers to one checkpoint overlap
their read-modify-write cycles and the last write wins, dropping the others.
Nothing raises; the run "succeeds" with a quietly incomplete conversation.

**The fix:** give each concurrent run its own `thread_id`. If runs genuinely
need to share one thread's history, serialize them (`await` one at a time, or
queue) instead of firing them concurrently. `examples/12_concurrency.py`
states this hazard but does not demonstrate the race live — it is
timing-dependent and not something a regression suite should assert on.
`scripts/smoke_test.py` instead asserts the *safe* path: distinct `thread_id`s
under concurrency produce exactly the expected message count each.
