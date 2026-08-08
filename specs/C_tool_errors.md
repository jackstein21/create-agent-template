# Spec C — Tool error taxonomy

**Status:** specced, not implemented
**Roadmap item:** C — see [ROADMAP.md](../ROADMAP.md)
**Design session:** 2026-08-07 (specced autonomously — see §3 for flagged assumptions)
**Verified against:** langchain 1.3.14, mlflow 3.15.1

---

## 1. What this item is

Not "add error middleware" — `ToolErrorMiddleware` and `ToolRetryMiddleware` are
already used in `07_builtin_middleware.py`. This item answers **what the model
actually sees** when a tool fails, and documents a middleware-ordering trap that
silently disables retries.

---

## 2. Research findings

Measured with the fake model, no API key. A tool that always raises `ValueError`:

| Configuration | Tool invoked | Result the model sees |
|---|---|---|
| **No middleware** | 1× | ⚠️ **The exception propagates out of `invoke()`.** No `ToolMessage` at all |
| `ToolRetryMiddleware(max_retries=2)` | **3×** | `ToolMessage(status='error')`: *"Tool 'flaky' failed after 3 attempts with ValueError: boom #3"* |
| `ToolErrorMiddleware(on_error=fn)` | 1× | `ToolMessage(status='error')` with the custom string |
| `[ToolRetryMiddleware, ToolErrorMiddleware]` | **1×** ⚠️ | Error handler's message — **retry never fired** |
| `[ToolErrorMiddleware, ToolRetryMiddleware]` | **3×** ✅ | Retry's message — retry fired as intended |

### Finding 1 — a raising tool propagates by default

With no middleware, the exception escapes `agent.invoke()`. It does **not** become
a `ToolMessage(status="error")`. Anyone who has read the LangChain MCP page may
expect otherwise — that page's "errors return as tool messages with
`status='error'`, set `handle_tool_errors=False` to raise" describes the **MCP
adapter's** behavior, not plain `create_agent`. Worth stating explicitly, because
the two look interchangeable and are not.

### Finding 2 — ⚠️ middleware order is the reverse of reading order

**The last middleware in the list is the innermost** (closest to the tool).

```python
# ❌ Looks right, silently disables retries. Tool runs ONCE.
middleware=[ToolRetryMiddleware(max_retries=2), ToolErrorMiddleware(on_error=fn)]

# ✅ Retries 3x, then the error handler formats the final failure.
middleware=[ToolErrorMiddleware(on_error=fn), ToolRetryMiddleware(max_retries=2)]
```

In the first arrangement `ToolErrorMiddleware` sits closer to the tool, catches
the exception, and returns a `ToolMessage` — so `ToolRetryMiddleware` never sees a
failure to retry. It fails **silently and successfully**: no error, no warning, a
plausible-looking message, and zero retries. This is the single most valuable
thing in item C.

### Finding 3 — `max_retries=N` means N+1 attempts

`max_retries=2` → 3 tool invocations. Off-by-one worth stating.

### Finding 4 — retries are visible in traces

A 3-attempt retry produces **3 separate `TOOL` spans**, each with
`SpanStatusCode.ERROR`. Retries are not collapsed. Good for the tracing story:
trace span count is how you'd notice a retry storm in production.

---

## 3. ⚠️ Assumptions made without asking

Flagged per the autonomous-spec agreement. Reverse any of these freely.

| # | Assumption | Basis | If wrong |
|---|---|---|---|
| A1 | **No new example.** Findings split across `02_tools.py` (baseline) and `07_builtin_middleware.py` (ordering) | Inferred rule: this is a refinement of existing material, and both middleware already live in `07` | Give C its own `13_tool_errors.py` |
| A2 | **The ordering trap goes in `CLAUDE.md`** | Matches how the checkpointer race was handled in spec A | Keep it in docs only |
| A3 | **Baseline propagation belongs in `02`, ordering in `07`** | `02` is about tools, `07` about middleware | Put everything in `07` |
| A4 | **No `handle_tool_errors` coverage** | Not a `create_agent` kwarg; it's MCP-adapter surface. Belongs to item G | Cover it here |

---

## 4. Deliverables

### 4.1 `examples/02_tools.py` — baseline behavior

Short section: a tool that raises, showing the exception propagates out of
`invoke()` (finding 1). One sentence that this is *not* the same as the MCP
adapter's default, with a pointer to `07` for the middleware that changes it.

### 4.2 `examples/07_builtin_middleware.py` — the ordering trap

The substantive addition:
1. Both orderings, side by side, with the measured invocation counts as comments.
2. The rule stated plainly: **last in the list = innermost = runs first**.
3. Why the wrong order fails silently — no exception, plausible message, no retries.
4. `max_retries=N` → N+1 attempts (finding 3).

### 4.3 `docs/middleware_reference.md`

An **ordering** subsection. This generalizes beyond tool errors — any two
middleware that both wrap the same hook compose innermost-last. Currently the doc
catalogs middleware individually and says nothing about composition; that's the
real gap.

### 4.4 `CLAUDE.md`

New gotcha (A2): `[ToolRetryMiddleware, ToolErrorMiddleware]` silently disables
retries; the error handler must be listed **first** to sit outside the retry loop.

### 4.5 `scripts/smoke_test.py`

Deterministic and API-key-free — assert the invocation counts that prove ordering:
- `[error, retry]` → tool invoked exactly 3×
- `[retry, error]` → tool invoked exactly 1×

That second assertion is the regression guard. If a future langchain reverses
composition order, this catches it; nothing else in the suite would.

---

## 5. Deferred / not doing

| Item | Why |
|---|---|
| `handle_tool_errors` | MCP-adapter surface → item G (A4) |
| `aon_error` async variant | Spec A covers it in `11_async.py` |
| Retry/backoff tuning guidance | `ToolRetryMiddleware`'s kwargs are self-documenting; no example needed |
| `on_failure='raise'` mode | Mention in docs; not worth example code |

---

## 6. Done when

- [ ] `02_tools.py` shows a raising tool propagates, with the MCP contrast noted
- [ ] `07_builtin_middleware.py` demonstrates both orderings with counts
- [ ] `docs/middleware_reference.md` has a composition/ordering subsection
- [ ] `CLAUDE.md` gotcha added
- [ ] Smoke test asserts 3× and 1× invocation counts
- [ ] `uv run scripts/smoke_test.py` passes without an API key
