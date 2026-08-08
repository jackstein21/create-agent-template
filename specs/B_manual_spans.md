# Spec B — Manual spans & trace metadata (in `08_custom_middleware.py`)

**Status:** specced, not implemented
**Roadmap item:** B — see [ROADMAP.md](../ROADMAP.md)
**Design session:** 2026-08-07
**Verified against:** langchain 1.3.14, mlflow 3.15.1

---

## 1. What this item is

Teach the reader to add their *own* spans and metadata on top of what
`mlflow.langchain.autolog()` already produces — and, just as importantly, to know
when they don't need to.

The design session deliberately kept this **small**. B was originally scoped as a
Phase 0 foundational item with its own example, shared-infrastructure tagging, and
session mapping. All three were cut. See §3.

---

## 2. Research findings

Measured locally with the fake model (no API key). The whole spec rests on these.

| # | Finding | Result |
|---|---|---|
| 1 | `mlflow.start_span()` inside a middleware hook **nests into the autolog trace** | ✅ 1 trace, not 2 — `my_guardrail [GUARDRAIL]` appears as a child of the hook's span |
| 2 | `@mlflow.trace` on a helper called by a tool **nests under the `TOOL` span** | ✅ `enrich_city [TASK]` under `get_weather [TOOL]` |
| 3 | `update_current_trace(tags=…)` from inside middleware **tags the enclosing autolog trace** | ✅ tags landed on the agent's trace |
| 4 | **Autolog already emits a span per middleware hook** | `traced_mw.before_model [CHAIN]` appears without any manual instrumentation |
| 5 | `search_traces(locations=[…])` is the non-deprecated form | `experiment_ids=` emits a `FutureWarning` |

Observed span tree (verbatim):

```
LangGraph [CHAIN]
  traced_mw.before_model [CHAIN]
    my_guardrail [GUARDRAIL]        <-- manual
  model [CHAIN]
    ToolFake [CHAT_MODEL]
  tools [CHAIN]
    get_weather [TOOL]
      enrich_city [TASK]            <-- manual
  traced_mw.before_model [CHAIN]
    my_guardrail [GUARDRAIL]        <-- manual
  model [CHAIN]
    ToolFake [CHAT_MODEL]
```

**Finding 4 sets the framing.** The naive pitch for this section would be "add a
span so you can see your middleware in the trace" — but autolog *already* shows
every hook. The honest lesson is narrower and more useful: manual spans add
**detail inside a hook** (what the middleware examined, why it decided what it
did), not the hook itself. The section must say this, or it teaches busywork.

---

## 3. Decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | **Fold into `08_custom_middleware.py`. No new example.** | Custom middleware is where a hand-rolled span naturally appears. Keeps example count down |
| D2 | **Tagging demonstrated in 08**, next to the manual span | Both are "annotate the trace from your own code"; splitting them across files would be arbitrary |
| D3 | **No auto-tagging in `_shared.py`** — shared infra unchanged | Keeps `setup_tracing()` predictable and non-magical. Tagging is opt-in, shown explicitly |
| D4 | **Skip sessions** (`session_id`, `user`) for now | Defer to item I. Noted as future work below |
| D5 | **Querying (`search_traces`) is docs-only** — no script, no example code | Belongs to item I's reference doc |
| D6 | **B is NOT a prerequisite for H.** H brings its own tracing | Removes B from the critical path; H's boundary instrumentation is specced with H, where the real requirements are known |
| D7 | **Repo stance: lean examples, deep docs** | The "great MLflow resource" goal is served by prose (item I), not by more runnable files. **Item I is therefore the primary MLflow deliverable** and should be specced ambitiously |
| D8 | **Teach the span-type *choice*, don't mandate one** | `SpanType` has 15 values. Use `GUARDRAIL` for validating/blocking middleware, `TASK` for generic work. Showing the reasoning is the lesson |

---

## 4. Deliverables

### 4.1 `examples/08_custom_middleware.py` — new section

A single added section, roughly 30–40 lines, placed after the existing hook
demonstrations. Contents:

1. **Frame it with finding 4.** Lead with the fact that autolog already traces
   every hook — show the `traced_mw.before_model [CHAIN]` span — then motivate the
   manual span as *intra-hook detail*, not hook visibility.
2. **`mlflow.start_span`** inside a hook, with `span_type="GUARDRAIL"` and a
   `set_attribute` recording what the middleware inspected. Comment explaining the
   span-type choice per D8.
3. **`mlflow.update_current_trace(tags={...})`** from inside the same hook,
   showing that tags reach the enclosing agent trace (finding 3).
4. **A pointer**, not a tutorial, to `@mlflow.trace` for helper functions
   (finding 2) — one commented line, since the tool-helper case is a different
   context from middleware.
5. **A "you probably don't need this" note** — the honest counterweight. Reach for
   manual spans when the *reason* for a decision matters and autolog can't see it.

Guard the whole section on `MLFLOW_TRACING` being enabled, matching how
`_shared.setup_tracing()` already behaves, so the example still runs with tracing
off.

### 4.2 `docs/middleware_reference.md`

Short subsection: middleware hooks are auto-traced; here's how to add detail
within one. Cross-link to item I's tracing reference once it exists.

### 4.3 `scripts/smoke_test.py`

The existing fake-model loop already asserts a trace with `CHAT_MODEL` + `TOOL`
spans. Extend minimally:

- Assert the manual `GUARDRAIL` span is present **and that the run still produced
  exactly one trace** — that is the real regression risk (a future MLflow version
  could stop nesting and split the trace, silently).
- Assert the tag from `update_current_trace` is on the trace.

Both are API-key-free.

### 4.4 Not touched

`_shared.py` (D3), no new example file, no `scripts/query_traces.py` (D5).

---

## 5. Consequences for the roadmap

- **B leaves Phase 0.** It no longer blocks anything (D6). The critical chain is
  now `A → G → H`; B can land any time.
- **Item I is promoted** from capstone documentation to *the* MLflow deliverable
  (D7). Its spec should be correspondingly ambitious — it now carries the
  querying material (D5), sessions (D4), and the depth that examples won't.
- **Findings 1–4 belong to item I**, already measured. It should reuse the span
  tree above rather than re-deriving it.

---

## 6. Deferred / not doing

| Item | Why | Revisit |
|---|---|---|
| `13_tracing.py` as its own example | Lean-examples stance (D7) | If MLflow examples later feel underweight |
| Auto-tagging in `setup_tracing()` (example name, model id, git SHA) | Keeps shared infra non-magical (D3) | If item I's search/query material needs richer traces to demo against |
| Sessions — `session_id` / `user` on `update_current_trace` | Deferred (D4). The semantically right mapping is `session_id = checkpointer thread_id` | Item I, or whenever `05_memory.py` is revisited |
| `scripts/query_traces.py` | Docs-only decision (D5) | If the reference doc's snippets prove awkward without a runnable tool |
| `mlflow.trace(output_reducer=…)` for streamed output | Genuinely interesting for example 10, but out of B's scope | Item I, or a future streaming pass |
| `log_feedback` / `log_expectation` | Belongs to item K | Item K |

---

## 7. Done when

- [ ] `08_custom_middleware.py` has the tracing section, framed by finding 4
- [ ] Span-type choice explained (D8), not just used
- [ ] Section is inert when `MLFLOW_TRACING=0`
- [ ] `docs/middleware_reference.md` subsection added
- [ ] Smoke test asserts: `GUARDRAIL` span present, **exactly one trace**, tag applied
- [ ] `uv run scripts/smoke_test.py` passes without an API key
- [ ] Findings 1–4 handed to item I's spec rather than re-derived
