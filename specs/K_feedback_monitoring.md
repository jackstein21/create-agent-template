# Spec K — Feedback & production monitoring

**Status:** specced, not implemented
**Roadmap item:** K — see [ROADMAP.md](../ROADMAP.md)
**Design session:** 2026-08-07 (specced autonomously — see §3 for flagged assumptions)
**Confidence:** medium-high on the OSS half; the Databricks half is settled (excluded)
**Depends on:** item E (scorers)

---

## 1. What this item is

Close the loop: attach judgments to traces after the fact, and check agent quality
continuously rather than once.

Nice symmetry worth stating in the docs: `09_human_in_the_loop.py` is
human-in-the-loop **at runtime** (approve/edit/reject a tool call). K is
human-in-the-loop **on the evaluation record** (was that run any good?).

---

## 2. Research findings

### ✅ Available on open-source MLflow

```python
mlflow.log_feedback(
    *, trace_id: str,
    name: str = "feedback",
    value: float | int | str | bool | dict | list | None = None,
    source: AssessmentSource | None = None,
    error: Exception | AssessmentError | None = None,
    rationale: str | None = None,
    metadata: dict | None = None,
    span_id: str | None = None,          # <- feedback can target ONE span
) -> Assessment
```

Also importable and constructible: `mlflow.log_expectation`,
`mlflow.genai.scheduled_scorers` / `ScorerScheduleConfig`,
`mlflow.genai.ConversationSimulator`, `mlflow.genai.test_agent` / `agent_tester`.

**`span_id` is the standout.** Feedback can attach to a *specific span*, not just
the whole trace — so "this particular tool call was wrong" is expressible. That is
the natural pairing with HITL, where the human is judging one tool call.

### ❌ Databricks-only — excluded

`mlflow.genai.get_review_app()` raises:

> `ImportError: The 'databricks-agents' package is required to use labeling functionality.`

That removes `LabelingSession`, `ReviewApp`, `create_labeling_session`, and
`label_schemas`. Note this fails **at call time**, not import time — `hasattr`
will lie about availability.

---

## 3. ⚠️ Assumptions made without asking

| # | Assumption | Basis | If wrong |
|---|---|---|---|
| A1 | **K is split**: K1 feedback (ready), K2 multi-turn simulation (bigger, needs its own session) | `ConversationSimulator`/`test_agent` are arguably more valuable than the feedback half — the smoke test has **no multi-turn coverage at all** — and shouldn't be a footnote | Keep as one item |
| A2 | **Feedback demonstrated in `09_human_in_the_loop.py`**, not a new example | Inferred rule: MLflow-side → lean. And the approve/edit/reject decision is exactly the thing to record | New example |
| A3 | **Scheduled scorers are docs-only** | Inherently a deployed-service concern; nothing meaningful to demo locally | Demo it |
| A4 | **Labeling/review app → one honest docs sentence** saying it needs Databricks | Better than silence; readers will find these APIs and wonder | Omit entirely |
| A5 | **Feedback targets a span (`span_id`), not just the trace** | It's the more precise and more interesting capability | Trace-level only |

---

## 4. Deliverables

### 4.1 K1 — feedback (ready to implement)

**`examples/09_human_in_the_loop.py`** — guarded section: after the human
approves/edits/rejects, call `mlflow.log_feedback(trace_id=…, span_id=…,
value=…, rationale=…)` recording that decision against the tool-call span. The
HITL decision and the feedback record are the same judgment; showing them wired
together is the lesson.

**Docs** — `log_feedback` vs. `log_expectation` (judgment vs. ground truth),
span-level vs. trace-level targeting, `AssessmentSource` for human-vs-LLM
provenance, and how feedback feeds item E's scorers.

**`scripts/smoke_test.py`** — log feedback against a trace produced by the fake
loop, then read it back via `search_traces` (the `assessments` column exists —
seen in the backend spike). No API key needed.

### 4.2 K2 — multi-turn simulation (needs its own design session)

`ConversationSimulator` + `test_agent` would give the repo its **first multi-turn
testing**, which is a real gap. Questions that session must answer: does the
simulator need a live LLM (probably)? Does it fit the smoke test at all, or is it
strictly live? Does it belong to K, E, or its own item?

### 4.3 Docs — the Databricks boundary

One honest paragraph: labeling sessions and the review app exist in
`mlflow.genai` but require `databricks-agents`; they fail at call time, not
import. Everything else in K works on OSS + SQLite.

---

## 5. Deferred / not doing

| Item | Why |
|---|---|
| Labeling sessions, review app, label schemas | Databricks-gated (§2) |
| Scheduled scorers as runnable code | Deployed-service concern (A3) |
| A feedback-collection UI | Far outside a `create_agent` template |
| Wiring feedback into a training loop | Out of scope |

---

## 6. Done when

**K1:**
- [ ] `09_human_in_the_loop.py` logs the human decision as span-targeted feedback
- [ ] Docs cover feedback vs. expectation, span vs. trace, `AssessmentSource`
- [ ] Smoke test logs and reads back feedback, no API key
- [ ] Databricks boundary documented honestly
- [ ] `uv run scripts/smoke_test.py` passes

**K2:**
- [ ] Own design session, after E
