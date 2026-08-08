# Spec E — Evaluation (`13_evaluation.py`)

**Status:** specced, not implemented
**Roadmap item:** E — see [ROADMAP.md](../ROADMAP.md)
**Design session:** 2026-08-07 (full Q&A)
**Verified against:** langchain 1.3.14, mlflow 3.15.1

---

## 1. What this item is

Turn traced runs into **graded** runs. The natural next chapter after tracing:
tracing shows you what happened; evaluation tells you whether it was any good.

This is the one MLflow item that gets a **runnable example** rather than prose —
an explicit exception to the repo's lean-examples stance, because evaluation
teaches a *skill* (how to grade an agent) rather than documenting infrastructure.

---

## 2. Research findings

### ⚠️ Correction to an earlier claim

An earlier note in this repo's planning said "eval runs fully offline, no API key,"
based on `RegexMatch`. **That was over-optimistic.** The real split:

| Deterministic — no API key (3) | Require an LLM judge (21) |
|---|---|
| `PIIDetection`, `RegexMatch`, `ResponseLength` | `ToolCallCorrectness`, `ToolCallEfficiency`, `Correctness`, `Guidelines`, `Safety`, `Equivalence`, `Completeness`, `Fluency`, `RelevanceToQuery`, `KnowledgeRetention`, `Summarization`, `UserFrustration`, `ExpectationsGuidelines`, `RetrievalGroundedness`/`Relevance`/`Sufficiency`, and the 5 `Conversational*`/`Conversation*` scorers |

The *mechanism* is smoke-testable. The *useful built-ins* are not — including the
two most on-theme ones. Detected by checking for a `model` field on each scorer
class.

### ✅ The decisive finding: custom scorers close the gap

A hand-written `@scorer` **can inspect tool calls and runs with no API key.**
Verified end-to-end:

```python
@scorer(name="called_expected_tool")
def called_expected_tool(trace, expectations):
    want = (expectations or {}).get("tool_name")
    spans = [s for s in trace.data.spans if s.span_type == "TOOL"]
    return 1.0 if want in [s.name for s in spans] else 0.0

mlflow.genai.evaluate(data=data, scorers=[...], predict_fn=predict_fn)
```

- Ran the **real agent** through `predict_fn`, offline, fake model, dummy key.
- Metrics returned as `called_expected_tool/mean: 1.0`.
- **Discriminates correctly** — a deliberately wrong expectation on 1 of 2 rows
  gave exactly `0.5`. It genuinely fails, it doesn't just pass everything.

So the most on-theme evaluation in this repo (*did the agent call the right tool
with the right arguments?*) is achievable **without an LLM judge at all**. That
inverts the obvious design, where built-ins are the lesson and custom scorers are
an appendix.

### Scorer function contract

A scorer takes a **subset** of `inputs`, `outputs`, `expectations`, `trace`.
`@scorer` accepts `name`, `description`, `aggregations`, `pass_if`.

### Other observations

- `evaluate()` temporarily force-enables autolog during the run, and validates by
  predicting the first row (`MLFLOW_GENAI_EVAL_SKIP_TRACE_VALIDATION` disables).
- Every scorer is marked *"Experimental: may change or be removed in a future
  release without warning."*
- Results log to an MLflow run; per-row scores appear in that run's Traces tab.

---

## 3. Decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | **New `examples/13_evaluation.py`** | Eval teaches a skill, not infrastructure — worth breaking the lean-examples rule |
| D2 | **Custom `@scorer` first, built-in second** | The custom tool-call scorer is on-theme, offline, and teaches the extension point that actually matters, since built-ins won't fit real use cases |
| D3 | **Separate `CREATE_AGENT_JUDGE_MODEL` env var** | Judge configurable independently of the agent; avoids silently having the model grade its own homework |
| D4 | **Note "Experimental" once, don't dwell** | Most of `mlflow.genai` is experimental; flagging it everywhere would clutter |
| D5 | **Custom-scorer half is smoke-tested; built-in half is live-only** | Follows directly from §2 — it's the only split the API permits |

---

## 4. Deliverables

### 4.1 `examples/13_evaluation.py`

Ordered so the offline, on-theme material leads:

1. **Frame it.** Tracing shows what happened; eval says whether it was good.
   One line noting scorers are experimental at mlflow 3.15.1 (D4).
2. **A tiny eval dataset** — 2–3 rows of `inputs` + `expectations`, inline, using
   the tools from an earlier example so the scenario is familiar.
3. **Custom scorer #1 — `trace`-based:** did the agent call the expected tool?
   Inspects `TOOL` spans. The centerpiece. No API key.
4. **Custom scorer #2 — `outputs`-based:** simpler shape, showing a scorer that
   needs no trace.
5. **`mlflow.genai.evaluate(data, scorers, predict_fn)`** where `predict_fn` runs
   the real agent. Print the returned metrics.
6. **Then the built-ins** — `ToolCallCorrectness` and one general scorer, guarded
   behind a real API key with a comment that these cost one LLM call per row.
   Judge model from `CREATE_AGENT_JUDGE_MODEL` (D3).
7. **A closing note** on the self-judging caveat: if the judge is the same model
   as the agent, say so and treat the scores accordingly.

### 4.2 `examples/_shared.py`

Add `make_judge_model()` reading `CREATE_AGENT_JUDGE_MODEL` (falling back to
`DEFAULT_MODEL`). **No import-time side effects** — consistent with the decision
in spec B to keep shared infra non-magical.

### 4.3 `.env.example`

Document `CREATE_AGENT_JUDGE_MODEL`, noting it only affects LLM-judge scorers and
that eval works without it.

### 4.4 `scripts/smoke_test.py`

Fully offline, no API key:
- Import/construct `13_evaluation.py`.
- Run `evaluate()` with **both custom scorers** over the fake-model agent.
- Assert the passing case scores `1.0` **and a deliberately-wrong row scores
  `0.0`** — verified to work (§2). Asserting only the pass would let a
  vacuously-true scorer through, which is the real risk with eval code.

### 4.5 Docs

Evaluation gets its **own reference** (spec I reserved `mlflow_tracing_reference.md`
for tracing). Contents: the deterministic-vs-judge table from §2, the scorer
contract, writing custom scorers, datasets, judges (`make_judge`), and the
self-judging caveat.

---

## 5. Consequences

- **Calibrates the repo's rule.** Not "MLflow → docs" but *MLflow infrastructure →
  docs; MLflow capabilities that teach a skill → examples.* Recorded because specs
  C/D/F2/J/K were written under the older, blunter rule.
- **F2b (prompt optimization) is unblocked-ish** — it needs a dataset + scorers,
  which this provides. Its other blocker (does `GepaPromptOptimizer` need an extra
  package?) stands.
- **Item K1** can reuse this example's dataset shape for feedback.
- **`13_evaluation.py` takes the next number**, after `11_async.py` and
  `12_concurrency.py` from spec A. MCP moves to 14+.

---

## 6. Deferred / not doing

| Item | Why |
|---|---|
| `mlflow.genai.create_dataset` | Works on SQLite, but an inline list is clearer for teaching. Docs mention it |
| `make_judge` custom judges | Docs-only; the built-ins plus custom scorers cover the lesson |
| Multi-turn / conversational scorers | Item K2 (`ConversationSimulator`) |
| Scheduled scorers | Item K, docs-only |
| `optimize_prompt` against these scorers | Item F2b |

---

## 7. Done when

- [ ] `13_evaluation.py`: 2 custom scorers, `evaluate()` with `predict_fn`, built-ins guarded behind an API key
- [ ] `make_judge_model()` in `_shared.py`, no import-time side effects
- [ ] `CREATE_AGENT_JUDGE_MODEL` in `.env.example`
- [ ] Smoke test asserts a passing row **and** a failing row, no API key
- [ ] Evaluation reference doc written, incl. the 3-vs-21 scorer table
- [ ] Self-judging caveat stated
- [ ] `uv run scripts/smoke_test.py` passes without an API key
- [ ] `uv run scripts/run_all_examples.py 13` passes live
