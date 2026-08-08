# Spec I — `docs/mlflow_tracing_reference.md` ⭐

**Status:** specced, not implemented
**Roadmap item:** I — see [ROADMAP.md](../ROADMAP.md)
**Design session:** 2026-08-07 (specced autonomously — see §3 for flagged assumptions)
**Priority:** ⭐ **the primary MLflow deliverable**

---

## 1. What this item is

Per the stance set in spec B — *lean examples, deep docs* — this document **is**
the answer to "I need a great resource for all things MLflow tracing." It is not a
capstone summary of the examples; it is where the MLflow depth lives, because the
examples deliberately stay thin on it.

It should stand on its own for someone who has never opened this repo's examples.

---

## 2. Material already verified and waiting

The single biggest advantage this doc has: **it does not need to research
anything.** Six prior design sessions handed it measured results. Reuse them
verbatim rather than re-deriving.

| From | Finding | Use in |
|---|---|---|
| Spec B | Full span tree of an agent run (`LangGraph [CHAIN]` → hooks → `model` → `tools`) | §4.2 anatomy |
| Spec B | Autolog **already** emits a span per middleware hook | §4.2, §4.4 |
| Spec B | Manual spans **nest** — 1 trace, not 2; `@mlflow.trace` under `TOOL` works | §4.4 |
| Spec B | `update_current_trace(tags=…)` from inside a hook reaches the enclosing trace | §4.5 |
| Spec A | N concurrent runs → N **distinct** traces, 9 spans each, no interleaving | §4.7 |
| Spec A | Concurrent runs sharing a `thread_id` **lose checkpointer updates** (6 of 10) | §4.7 hazard |
| Spec C | A 3-attempt retry produces **3 `TOOL` spans**, each `SpanStatusCode.ERROR` | §4.3, §4.8 |
| Spec D | A **cached** model call still emits a `CHAT_MODEL` span — at ~0 ms vs 202 ms | §4.3 |
| Backend spike | `search_traces(flush=True)`; `locations=` replaces deprecated `experiment_ids=` | §4.6 |
| Backend spike | Much of `mlflow.genai` is Databricks-gated and **fails at call time** | §4.9 |

---

## 3. ⚠️ Assumptions made without asking

| # | Assumption | Basis | If wrong |
|---|---|---|---|
| A1 | **One doc: tracing only.** Evaluation gets its own reference when E/K land | You emphasized *tracing*; one doc covering tracing + eval + registry would sprawl | Write one combined MLflow reference |
| A2 | **Snippets are verified-at-write-time and version-stamped**, not auto-tested | Matches existing `docs/` convention; auto-testing prose would need new infrastructure | Add a `scripts/verify_docs.py` |
| A3 | **Sessions are covered here** (deferred out of B), recommending `session_id = thread_id` | Semantically correct and ties to `05_memory.py` | Leave sessions out |
| A4 | **Written to stand alone**, not as a companion to the examples | It's the primary deliverable; a reader may arrive here first | Write as example commentary |
| A5 | **README gets a second table** (MLflow feature → where it's covered) | Mirrors the existing kwarg table, which works well | Skip it |

---

## 4. Outline

### 4.1 What autolog gives you for free
One line of setup; what gets instrumented; the `MLFLOW_TRACING=0` opt-out and
`MLFLOW_TRACKING_URI` override already in `_shared.setup_tracing()`. Why this repo
uses the SQLite backend (MLflow 3.x deprecated the `./mlruns` file store).

### 4.2 Anatomy of an agent trace
The verified span tree from spec B, annotated. What each span corresponds to in
the `create_agent` loop. **Includes the finding that middleware hooks are already
spans** — the thing most readers won't expect.

### 4.3 Span types
All 15 `SpanType` values, which ones a `create_agent` run actually produces
(`CHAIN`, `CHAT_MODEL`, `TOOL`), and how to choose one for your own spans
(`GUARDRAIL` for validation, `TASK` for generic work). Include the two diagnostic
readings: **3 `TOOL` spans = a retry storm** (spec C), **a 0 ms `CHAT_MODEL` span
= a cache hit** (spec D).

### 4.4 Adding your own spans
`@mlflow.trace` (decorator) vs. `mlflow.start_span` (context manager); nesting
behavior; `set_attribute`. The honest counterweight from spec B: **you usually
don't need this** — reach for it when the *reason* behind a decision matters and
autolog can't see it.

### 4.5 Tags, metadata, and `update_current_trace`
Full parameter list (`tags`, `metadata`, `client_request_id`, previews, `state`,
`model_id`, `session_id`, `user`). Tagging from inside middleware. What makes a
trace findable later — this section exists to make §4.6 useful.

### 4.6 Querying traces
`search_traces` in full: `filter_string`, `extract_fields`, `order_by`,
`return_type`, `include_spans`, `model_id`, and **`locations=` (not the deprecated
`experiment_ids=`)**. **`flush=True`** and why it exists (async export) — this
replaces the stale two-step in `CLAUDE.md`. The returned DataFrame's columns,
including `assessments` and `spans`. Worked examples: find failed runs, find slow
model calls, find traces by tag.

### 4.7 Sessions and concurrency
`session_id` / `user`; the recommended mapping **`session_id = checkpointer
thread_id`** (A3), tying to `05_memory.py`. Then the concurrency results from spec
A: N concurrent runs → N clean, distinct traces. And the **hazard**: concurrent
runs sharing a `thread_id` silently lose checkpointer updates — with the measured
numbers.

### 4.8 Reading traces to diagnose real problems
The section that makes this a *resource* rather than an API listing. Symptom →
what to look for:

| Symptom | In the trace |
|---|---|
| Agent is slow | Span durations; is it model latency or tool latency? |
| Agent loops | Count of `CHAT_MODEL` spans; `ModelCallLimitMiddleware` |
| Tool keeps failing | Repeated `TOOL` spans with `ERROR` status (spec C) |
| Cost spike | Token usage on `CHAT_MODEL` spans |
| Context bloat | Input token growth across turns — the lead-in to item H |
| "Did my cache work?" | `CHAT_MODEL` span at ~0 ms (spec D) |

### 4.9 Production notes & boundaries
`mlflow-tracing` (the lighter production SDK), sampling, PII redaction, pointing
at a real server via `MLFLOW_TRACKING_URI`. Then an honest boundary section:
**which `mlflow.genai` features need `databricks-agents`** (labeling, review app)
and that they **fail at call time, not import** — so `hasattr` is not a
reliable availability check.

### 4.10 Version-pinned truths
Mirroring `CLAUDE.md`'s discipline: what was verified, against which versions, and
what to re-derive on upgrade.

---

## 5. Also in scope

- **`CLAUDE.md`** — replace the stale `flush_trace_async_logging()` gotcha with
  `search_traces(flush=True)`.
- **`README.md`** — MLflow feature → coverage table (A5); link this doc beside the
  other three references.
- **`docs/` cross-links** — from `middleware_reference.md` (hooks are spans) and
  `create_agent_reference.md` (the `cache` entry's tracing note).

---

## 6. Deferred / not doing

| Item | Why |
|---|---|
| Evaluation reference (scorers, judges, datasets) | Separate doc after E/K (A1) |
| Prompt registry reference | Item F2 |
| MCP registry section | Item J |
| Auto-tested snippets | A2 — revisit if drift becomes a problem |
| Databricks-specific workflows | Out of scope; boundary documented in §4.9 |

---

## 7. Done when

- [ ] All ten sections written
- [ ] Every verified finding in §2 reused (not re-derived) and version-stamped
- [ ] §4.8 diagnostic table complete — the section that makes this a resource
- [ ] `CLAUDE.md` flush gotcha corrected
- [ ] README table + doc link added
- [ ] Cross-links from the other two docs
- [ ] Reads coherently for someone who has not opened the examples (A4)
