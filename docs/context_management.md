# Context management — four strategies, and when each applies

`examples/16_subagents.py` covers the delegation boundary (wrapping a
compiled `create_agent` graph as a `@tool`) in depth; `examples/17_context_strategies.py`
covers the four-way benchmark. This page is the prose reference: the verified
numbers, the nested trace tree, and the MCP-specific angle.

All findings below were verified locally against `langchain 1.3.14`,
`langchain-mcp-adapters 0.3.2`, and `mlflow 3.15.1` — the real local
`mcp-server-time` subprocess, fake chat models, no network, no API key,
fully reproducible (see `specs/H_subagents_context.md` for the original
research session).

## 1. The core claim: subagents keep bulk payloads out of the parent

A compiled `create_agent` graph wrapped as a `@tool`:

```python
@tool
async def delegate(task: str) -> str:
    """Delegate a task to a subagent; returns only its conclusion."""
    sub = build_subagent()
    result = await sub.ainvoke({"messages": [{"role": "user", "content": task}]})
    return result["messages"][-1].content
```

Measured against the same 14-call `convert_time` task done inline
(`examples/17_context_strategies.py`, `run_naive` vs. `run_subagent`):

| | persisted parent tokens | messages | large payload in parent state? |
|---|---|---|---|
| Naive (inline MCP tools) | ~1846 | 30 | yes — every conversion result, forever |
| Subagent delegation | ~68 | 4 | no |

**~96% smaller persisted parent transcript.** This is not an artifact of a
tiny example — it holds at the 14-call scale exactly as it does for a single
tool call (`examples/16_subagents.py`'s smaller demo measures ~85–98%
depending on which slice you measure — see that file's own printed numbers).
The mechanism is structural, not tuned: only the `delegate` tool's `return`
value ever becomes part of the parent's checkpointed `messages` list.
Everything the subagent does internally — every MCP call, every intermediate
tool result — lives in the subagent's own, separate messages list, which is
discarded once `delegate` returns.

## 2. The delegation boundary is ONE nested trace, not two correlated ones

```
LangGraph [CHAIN]
  model [CHAIN] → ToolFake [CHAT_MODEL]
  tools [CHAIN]
    delegate [TOOL]
      LangGraph [CHAIN]              ← the subagent's ENTIRE run, nested
        model [CHAIN] → ToolFake [CHAT_MODEL]
        tools [CHAIN] → convert_time [TOOL]
        model [CHAIN] → ToolFake [CHAT_MODEL]
  model [CHAIN] → ToolFake [CHAT_MODEL]
```

Verified directly (`examples/16_subagents.py` prints this live from its own
MLflow trace, and `scripts/smoke_test.py` asserts the `delegate` `TOOL` span
has a `CHAIN` descendant). MLflow autolog doesn't need any special
configuration for this — invoking `sub.ainvoke(...)` from inside a tool that
is itself running inside an autologged `create_agent` call nests
automatically.

**Why, precisely:** this is not autolog being clever about tool bodies — the
underlying mechanism is that LangChain's callback configuration propagates
**ambiently** across separate, independently-invoked graphs when one is
called from inside another's execution, even without explicitly threading
`config=` through. Verified directly in `examples/17_context_strategies.py`:
attaching a plain `BaseCallbackHandler`-based counter to the PARENT's
`agent.ainvoke(TASK, config={"callbacks": [counter]})` and calling
`sub_agent.ainvoke(...)` from inside a `@tool` — with NO `config` passed to
that inner call at all — still counted the subagent's model calls on the
parent's counter (17 total: 2 parent + 15 subagent, not 2). The subagent's
own separately-attached counter is unaffected and correctly counts only its
own calls, so "parent-only" has to be recovered by subtraction
(`total - subagent_only`), not assumed to be what the parent's counter reports
directly. MLflow's autolog callback rides this exact same ambient
propagation — which is why the trace above nests with zero extra wiring,
but also means anything else instrumented the same way (custom callback
handlers, cost trackers, etc.) will silently see descendant-graph activity
too unless you account for it.

Everything beneath `delegate [TOOL]` is work the parent never sees in its
own messages, but it is fully visible to you as the developer in one trace.

## 3. Inbound and outbound contracts

**Inbound (fresh context + explicit typed shared state):** the subagent gets
a brand-new `{"messages": [...]}` — never the parent's history — plus
whatever facts the parent chooses to hand over through its OWN
`context_schema` (see `examples/06_state_and_context.py`):

```python
@dataclass
class DelegationContext:
    reference_time: str
    source_timezone: str

@tool
async def delegate(task: str, runtime: ToolRuntime) -> str:
    ctx: DelegationContext = runtime.context      # the PARENT's context
    sub = build_subagent()
    result = await sub.ainvoke(
        {"messages": [{"role": "user", "content": task}]},
        context=ctx,                              # forwarded explicitly
    )
    return result["messages"][-1].content
```

Verified: this requires no special threading through `create_agent` — the
subagent's own `context_schema` just needs to accept the shape you forward.
The parent's context is available inside a tool via `ToolRuntime.context`
exactly as in `06_state_and_context.py`; forwarding a SUBSET of it into a
second, independent `.ainvoke()` call is ordinary Python, not a framework
feature.

**Outbound — three modes, real tradeoffs (not just one "right" answer):**

| Mode | Returns | Tradeoff |
|---|---|---|
| Final message | subagent's last `AIMessage` | Simplest, no extra cost. Parent gets prose it must interpret; if the subagent's last turn is a tool call with no trailing text, the parent gets nothing useful. |
| Authored summary | a distilling model call before returning | Best compression, most control over what surfaces. Costs a SEPARATE model call, and can silently drop a detail the parent needed — nothing raises when this happens. |
| Structured output | typed fields via `response_format` (ties to `examples/04_structured_output.py`) | Most robust for a programmatic parent — no prose to parse. Most setup (a schema), and a rigid schema can't express "I found something unexpected." |

`examples/16_subagents.py` runs all three against the same task and prints
each mode's parent-context token count so the compression difference is
visible, not just asserted.

## 4. Failure mode: an unhandled subagent tool error crashes the PARENT too

`create_agent` does not catch tool exceptions by default (this is also true
without any subagent involved — see `docs/middleware_reference.md` and
`examples/07_builtin_middleware.py`). A subagent doesn't change this: if the
subagent's own tool raises and the subagent has no `ToolErrorMiddleware`, the
exception propagates out of `sub.ainvoke(...)`, out of the `delegate`
function's body (since `delegate` doesn't catch it either), and then — from
the PARENT's point of view, `delegate` is just an ordinary tool — the SAME
default applies again: unhandled, it propagates all the way to the caller of
`parent.ainvoke(...)`. There is no free error boundary at the delegation
point.

(Note: `examples/16_subagents.py` demonstrates this with a local tool that
deliberately raises, not an MCP tool call — `mcp-server-time` itself never
raises even for invalid input; per `docs/mcp_guide.md` §6 it catches
server-side errors and returns a normal `ToolMessage` describing the error
instead. To exercise the "exception actually propagates" path honestly, you
need a tool that really raises, which for this server means a local one.)

Verified fix: wrap `delegate` itself in `ToolErrorMiddleware(aon_error=...)`
on the PARENT (not the subagent). This turns the crash into a normal
`ToolMessage`, exactly as it would for any other failing tool:

```python
async def handle_delegate_error(exc: Exception, request: ToolCallRequest) -> str:
    return f"delegate failed ({type(exc).__name__}): {exc}"

parent = create_agent(
    model=model,
    tools=[delegate],
    middleware=[ToolErrorMiddleware(aon_error=handle_delegate_error)],
)
```

This is the same middleware-ordering territory as `docs/middleware_reference.md#composition--ordering`
— if you also want retries around a subagent call, put the error handler
OUTSIDE the retry middleware in the list (see that doc; the rule is
identical whether the wrapped tool calls a subagent or does anything else).

## 5. The four-way benchmark (`examples/17_context_strategies.py`)

Same 14-call `convert_time` task, four strategies, measured with
`count_tokens_approximately` throughout (see §6 for why not `usage_metadata`):

| Strategy | persisted tokens | sent-to-model tokens (last call) | messages | tool-def tokens | model calls |
|---|---|---|---|---|---|
| Naive | ~1846 | ~1833 | 30 | ~254 | 15 |
| Context editing | ~1846 | ~917 | 30 | ~254 | 15 |
| Tool selection | ~1846 | ~1833 | 30 | ~254 (of ~486 full) | **30** |
| Subagent | ~68 | ~61 | 4 | ~58 | 2 (parent) / 17 (total) |

Exact numbers vary run to run by a few tokens (message-id lengths, etc.) but
the shape is stable and was reproduced multiple times while writing this.

**Why two token columns, not one.** The naive read of "context editing
prunes tool results" is that it shrinks the parent's transcript. It doesn't.

### Gotcha: `ContextEditingMiddleware` never touches the persisted transcript

`ClearToolUsesEdit.apply()` runs on a `deepcopy` of `request.messages` inside
`wrap_model_call`, and the edited copy is used ONLY for that one model call:

```python
edited_messages = deepcopy(list(request.messages))
for edit in self.edits:
    edit.apply(edited_messages, count_tokens=count_tokens)
return handler(request.override(messages=edited_messages))
```

It never writes back into the graph's checkpointed state. Verified directly:
running the identical task with and without `ContextEditingMiddleware`
produces IDENTICAL `len(result["messages"])` (30 in both rows above) and
IDENTICAL `count_tokens_approximately(result["messages"])` (~1846 in both).
What actually shrinks is what gets sent to the model on the NEXT call —
captured above with a `wrap_model_call` spy placed innermost (see
`make_spy()` in `examples/17_context_strategies.py`) — from ~1833 down to
~917 tokens on the final turn in this run. If you only ever look at
`result["messages"]` after the fact, context editing looks like it did
nothing; it did something, just not there.

### Gotcha: `LLMToolSelectorMiddleware` re-selects on EVERY turn

Its `wrap_model_call` hook fires before every model call, which means every
turn costs an EXTRA model call (the selection call itself) — not a one-time
filtering step at the start of the conversation. Verified: the 15-turn task
above makes 30 total model calls under tool selection, exactly double the
other three strategies. This is a real, non-obvious cost — budget for it
before reaching for this middleware purely to save tokens; it also spends
them.

### What tool selection actually buys you

It attacks a DIFFERENT axis than the other three: tool-DEFINITION tokens
(what `count_tokens_approximately(tools=...)` measures), not conversation
history. In this benchmark, `LLMToolSelectorMiddleware(max_tools=1,
always_include=["convert_time"])` cut the tools bound to each model call from
6 definitions (~486 tokens) to 2 (~254 tokens) — a ~48% reduction that is
completely invisible to a history-based strategy, because the two MCP tools
here are cheap; the point generalizes to an agent with dozens of tools across
several MCP servers, where definition overhead can dwarf a short
conversation's own tokens.

## 6. Why `count_tokens_approximately`, not `usage_metadata`

`AIMessage.usage_metadata` is `None` when the model is a
`FakeMessagesListChatModel` (verified), and MLflow's `CHAT_MODEL` spans
carry no token attributes for a fake model either — a token-based benchmark
cannot run in `scripts/smoke_test.py` (no API key, no real model) using real
usage data. `count_tokens_approximately` (from `langchain_core.messages.utils`)
is deterministic and needs no API key, and — this is the reason it's the
right choice rather than a fallback — it is the SAME counter
`ContextEditingMiddleware(token_count_method="approximate")` uses internally
to decide when `ClearToolUsesEdit.trigger` fires, so the numbers in this
document are consistent with what the middleware itself is reacting to. It
also accepts `tools=`, which is the only way to see tool-definition overhead
— exactly the axis `LLMToolSelectorMiddleware` attacks and that
`usage_metadata` would never separate out even with a real model.

## 7. MCP-specific angle: bloat is usually MANY calls, not one big one

The time server returns only ~100s of bytes per call
(`docs/mcp_guide.md` §4). A realistic-looking bloated transcript therefore
comes from many repeated calls (14 `convert_time` calls across timezones
here), not one huge payload — which is also the honest way to demonstrate
this using the real server rather than a fabricated large response. The
practical implication: with several MCP servers bound at once, tool
DEFINITION overhead (many servers × many tools each) can become a problem
before conversation HISTORY does — reach for `LLMToolSelectorMiddleware` (or
`always_include` to keep the servers you know you need) before reaching for
history-pruning, if the bulk of your token budget is going to definitions
rather than tool RESULTS.

## 8. Not mutually exclusive — pick by what's actually growing

- **Tool selection** — many tools/servers bound at once; the definitions
  themselves are the cost. Remember it doubles model calls (§5).
- **Context editing** — one long-running conversation whose tool RESULTS
  accumulate; reduces what's sent to the model on later turns, not the
  stored transcript.
- **Subagent delegation** — a whole sub-task is bulky and self-contained
  (e.g. "gather and digest N things"); prevents the bulk from ever entering
  the parent, at the cost of a real design boundary (inbound/outbound
  contracts, §3) and an error-handling seam (§4).
- **Summarization** (`SummarizationMiddleware`, not benchmarked here) —
  compresses history that already exists, complementary to all three above.

Combine them: a subagent that itself uses `LLMToolSelectorMiddleware` across
many MCP servers, whose parent also runs `ContextEditingMiddleware` for its
own unrelated long conversation, is a normal, composable configuration —
nothing here forces a single choice.
