# Spec H — Subagents & context-window strategies (`16_subagents.py`, `17_context_strategies.py`) ⭐

**Status:** specced, not implemented
**Roadmap item:** H — see [ROADMAP.md](../ROADMAP.md)
**Design session:** 2026-08-07 (full Q&A)
**Depends on:** A (async), G (MCP)
**Verified against:** langchain 1.3.14, langchain-mcp-adapters 0.3.2, mlflow 3.15.1

---

## 1. What this item is

The flagship item: delegate MCP-heavy work to a subagent so large tool outputs
never enter the parent's context — and **prove** the saving with numbers rather
than asserting it.

Hand-rolled, no `deepagents` (deferred to item L). The reader sees exactly what
crosses the boundary instead of it being hidden inside a framework.

---

## 2. Research findings — all verified

### ✅ Finding 1 — hand-rolled delegation works, and the isolation is real

A compiled `create_agent` graph wrapped as a `@tool`:

```python
@tool
def delegate(task: str) -> str:
    """Delegate a task to a subagent; returns only its conclusion."""
    sub = build_subagent()
    r = sub.invoke({"messages": [{"role": "user", "content": task}]})
    return r["messages"][-1].content
```

Measured against the same work done inline:

| | parent content chars | large payload in parent context? |
|---|---|---|
| Naive (inline tool) | **1022** | ✅ yes |
| Delegated | **48** | ❌ **no** |

**95% smaller parent context**, and the bulk payload verifiably never appears.
The core claim of this item is true and demonstrable offline.

### ✅ Finding 2 — the delegation boundary is visible in ONE nested trace

```
LangGraph [CHAIN]
  model → ToolFake [CHAT_MODEL]
  tools [CHAIN]
    delegate [TOOL]
      LangGraph [CHAIN]              ← the subagent's ENTIRE run, nested
        model → ToolFake [CHAT_MODEL]
        tools → big_tool [TOOL]
        model → ToolFake [CHAT_MODEL]
  model → ToolFake [CHAT_MODEL]
```

Not two correlated traces — **one trace, correctly nested**. Everything beneath
`delegate [TOOL]` is work the parent never sees. This is the single best teaching
visual in the whole repo and should be reproduced in the docs verbatim.

### ⚠️ Finding 3 — token usage is NOT available offline

`AIMessage.usage_metadata` is `None` with fake models, and `CHAT_MODEL` spans
carry no token attributes. **A token-based benchmark cannot run in the smoke
test** using real usage data.

### ✅ Finding 4 — but approximate token counting works offline

```python
from langchain_core.messages.utils import count_tokens_approximately
count_tokens_approximately(bloated_msgs)   # 264
count_tokens_approximately(lean_msgs)      #  16
```

Deterministic, no API key. Two things make this the right choice rather than a
fallback:
- It is **the same counter** `ContextEditingMiddleware(token_count_method=
  "approximate")` uses internally, so benchmark numbers are consistent with what
  the middleware itself uses to decide when to trigger.
- It accepts `tools=`, so it can count **tool-definition overhead** — which is
  precisely the problem `LLMToolSelectorMiddleware` solves, and otherwise
  invisible.

### ✅ Finding 5 — MCP context pressure must be manufactured

The time server returns ~100 bytes per call. Realistic bloat comes from **many
repeated calls** (e.g. `convert_time` across dozens of timezones), which is honest
— it uses the real server — while producing a transcript that genuinely grows.

---

## 3. Decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | **Two files**: `16_subagents.py` (delegation), `17_context_strategies.py` (benchmark) | Each has one job |
| D2 | **Inbound: fresh context + explicit typed shared state** | Message isolation plus deliberate fact-sharing; ties to `06_state_and_context.py`. Most controllable |
| D3 | **Outbound: show all three modes with tradeoffs** — final message / subagent-authored summary / structured output | The return contract is the real design space; showing one would hide the tradeoff |
| D4 | **Bloat via many repeated MCP calls** | Uses the real server (finding 5) |
| D5 | **Measure with `count_tokens_approximately`**; real `usage_metadata` only in live runs | Forced by finding 3, vindicated by finding 4 |
| D6 | **Hand-rolled; no `deepagents`** | Decided 2026-08-07; deepagents deferred to item L |

---

## 4. Deliverables

### 4.1 `examples/16_subagents.py` — the delegation boundary

1. **The problem**, concretely: run the MCP task inline, print the transcript's
   approximate token count. This is the "before".
2. **Build the subagent** — its own model, its own tools (the MCP ones), its own
   system prompt.
3. **Wrap it as a `@tool`** — the `delegate` function. State plainly: *this is all
   a subagent is.*
4. **Inbound contract (D2)** — task string + a typed context object. Show that the
   subagent does **not** receive the parent's messages, and why you'd share a fact
   explicitly instead.
5. **Outbound contract (D3)** — the same delegation with three return modes:

   | Mode | Returns | Tradeoff |
   |---|---|---|
   | Final message | subagent's last `AIMessage` | Simplest; no extra cost. Parent gets prose it must interpret, and the subagent may end mid-thought |
   | Authored summary | a distilling step before returning | Best compression, most control over what surfaces. Costs an extra model call and **can drop details the parent needed** — the failure mode is silent |
   | Structured output | typed fields via `response_format` | Most robust for a programmatic parent; ties to `04`. Most setup, and a rigid schema can't express "I found something unexpected" |

   Print each mode's parent-context token count so the compression is visible.
6. **The trace (finding 2)** — the nested span tree, with the observation that the
   `delegate [TOOL]` span *is* the boundary.
7. **Failure mode** — when the subagent's MCP call errors, what does the parent
   see? Ties to spec C's ordering rules.

### 4.2 `examples/17_context_strategies.py` — the four-way benchmark

Same MCP task under four strategies, one comparison table:

| Strategy | Mechanism |
|---|---|
| Naive | no management; everything accumulates |
| Context editing | `ContextEditingMiddleware(edits=[ClearToolUsesEdit(...)])` — prune old tool results in place. Note `clear_tool_inputs` / `exclude_tools` for MCP |
| Tool selection | `LLMToolSelectorMiddleware(max_tools=…)` — attacks tool *definition* overhead, a different axis from the others |
| Subagent | delegation from `16` |

Report per strategy: approximate tokens in the parent transcript, message count,
tool-definition tokens (via `count_tokens_approximately(tools=…)`), and model
calls. **Print it as a table** — the table is the deliverable.

The honest closing note: these are **not mutually exclusive** and they attack
different problems. Tool selection reduces definitions; context editing prunes
history; subagents prevent history from existing. Summarization compresses it.
Say which to reach for when.

### 4.3 `docs/context_management.md`

The four strategies, when each applies, the verified numbers, the nested trace
tree, and the MCP-specific angle (MCP servers are the usual bloat source; many
servers × many tools is a definition-overhead problem before it's a history
problem).

### 4.4 `scripts/smoke_test.py`

Fully offline:
- Import/construct both examples.
- **Assert the bulk payload does NOT appear in the parent transcript** — the core
  claim, verified achievable (finding 1).
- Assert delegated parent tokens < naive parent tokens (finding 4). Use a
  generous margin; the measured gap was ~95%.
- Assert the trace nests: the `delegate` `TOOL` span has a `CHAIN` descendant
  (finding 2).
- Assert all four strategies run and produce a comparison row each.

### 4.5 `CLAUDE.md`

- `usage_metadata` is `None` with fake models — use `count_tokens_approximately`
  for offline context measurement.
- A subagent-as-tool nests in one trace; the `TOOL` span is the delegation boundary.

---

## 5. Open questions for implementation

- Does the typed context object (D2) pass cleanly into a subagent invoked from
  inside a tool, or does `context_schema` need threading through? **Spike first.**
- With the parent async (spec A) and `delegate` sync, does the nesting in finding 2
  still hold? Prefer an async `delegate` for consistency with G.
- Does `ClearToolUsesEdit` fire at all at the transcript sizes this example
  produces, or must `trigger` be tuned down to make the demo visible?

---

## 6. Deferred / not doing

| Item | Why |
|---|---|
| `deepagents` / `SubAgentMiddleware` | Item L, after this lands |
| Parallel subagents | Fan-out is spec A's lesson; combining both would obscure the boundary |
| Nested subagents (depth > 1) | Same mechanism recursively; a docs sentence |
| Live token measurement as the primary metric | Offline-first (D5); live run may print real `usage_metadata` as a bonus |
| Dynamic/runtime-chosen subagents | Deepagents territory (item L) |

---

## 7. Done when

- [ ] `16_subagents.py`: delegation with typed inbound state and **all three** outbound modes, each with its token count and tradeoff
- [ ] `17_context_strategies.py`: four strategies, one printed comparison table
- [ ] Smoke test asserts payload isolation, token reduction, trace nesting, all four strategies — no API key
- [ ] `docs/context_management.md` incl. the nested trace tree and the "not mutually exclusive" guidance
- [ ] `CLAUDE.md` gotchas added
- [ ] §5 spiked before writing example code
- [ ] `uv run scripts/smoke_test.py` passes without an API key
- [ ] `uv run scripts/run_all_examples.py 16` passes live
