# Spec F2 — Prompt registry & optimization

**Status:** specced, not implemented
**Roadmap item:** F2 — see [ROADMAP.md](../ROADMAP.md)
**Design session:** 2026-08-07 (specced autonomously — see §3 for flagged assumptions)
**Confidence:** medium — registry verified, **optimization not** (see §2)

---

## 1. What this item is

Version prompts as first-class registry artifacts instead of Python string
literals, and optionally optimize them against scorers.

`03_system_prompt.py` currently hardcodes strings — correct for teaching, wrong
for production. F2 is the production answer.

---

## 2. Research findings

### ✅ Verified — the registry works on SQLite

```python
mlflow.genai.register_prompt(
    name: str,
    template: str | list[dict],          # str or chat-style message list
    commit_message: str | None = None,
    tags: dict[str, str] | None = None,
    response_format: type[BaseModel] | dict | None = None,
    model_config: PromptModelConfig | dict | None = None,
) -> PromptVersion
```

Confirmed working against `sqlite:///mlflow.db` (backend spike, 2026-08-07). Also
available: `load_prompt`, `search_prompts`, `set_prompt_alias`,
`set_prompt_model_config`, `delete_prompt_alias`.

`response_format` is notable — a registered prompt can carry its **structured
output schema**, which pairs directly with `04_structured_output.py`.

### ⚠️ NOT verified — optimization

`mlflow.genai.optimize_prompt` exposes only `(*args, **kwargs)` at the top level.
The real surface lives in `mlflow.genai.optimize`: `GepaPromptOptimizer`,
`MetaPromptOptimizer`, `OptimizerConfig`, `LLMParams`,
`PromptOptimizationResult`.

**Unresolved, must be answered before implementing:**
- Does `GepaPromptOptimizer` require the external `gepa` package (an extra)?
- Does optimization require a live LLM (almost certainly), making it live-only and
  not smoke-testable?
- What does it consume — a dataset + scorers (hard dependency on item E)?

Do not write the optimization half of this spec's deliverables until these are
answered empirically.

---

## 3. ⚠️ Assumptions made without asking

| # | Assumption | Basis | If wrong |
|---|---|---|---|
| A1 | **No new example.** Registry shown as a section in `03_system_prompt.py`, depth in docs | Inferred rule: MLflow-side → lean examples, deep docs | Give F2 its own example |
| A2 | **Split F2 in two**: registry (ready now) and optimization (blocked on E + verification) | Registry is verified and independently useful; optimization isn't | Keep as one item and wait |
| A3 | **Registry section is opt-in/guarded**, like tracing is | `03` must keep working with `MLFLOW_TRACING=0` and no MLflow state | — |
| A4 | **`response_format` pairing with `04` is documented, not demonstrated** | Avoids coupling two examples | Demonstrate it |

---

## 4. Deliverables

### 4.1 F2a — registry (ready to implement)

**`examples/03_system_prompt.py`** — a guarded section: register the example's own
system prompt, load it back by name, use it in `create_agent`. The lesson is the
round-trip and that the prompt is now versioned, not the API surface.

**`docs/` (item I or its own prompt section)** — the depth: versions, aliases
(`set_prompt_alias`) as the staging/production pointer pattern, `search_prompts`,
tags, and `response_format` carrying a structured-output schema (pairs with `04`).

**`scripts/smoke_test.py`** — register + load round-trip against the SQLite
backend. Verified to work without an API key. **Must clean up after itself** —
note the asymmetry from the roadmap gotchas: `delete_prompt_*` needs ids, and
`delete_dataset(name=…)` is Databricks-only, so capture ids at creation.

### 4.2 F2b — optimization (blocked)

Blocked on: item E (needs scorers + a dataset) **and** the §2 verification.
When unblocked: docs-only unless it turns out to be cheap to run offline.

---

## 5. Deferred / not doing

| Item | Why |
|---|---|
| `optimize_prompt` deliverables | Blocked (§2, §4.2) |
| Prompt-driven A/B evaluation | Item E territory |
| Migrating existing examples to registry-loaded prompts | Would make every example depend on MLflow state — bad for a teaching repo |

---

## 6. Done when

**F2a:**
- [ ] `03_system_prompt.py` has a guarded register/load round-trip
- [ ] Docs cover versions, aliases, `search_prompts`, `response_format`
- [ ] Smoke test round-trips and cleans up by id
- [ ] `uv run scripts/smoke_test.py` passes without an API key

**F2b:**
- [ ] §2 questions answered empirically
- [ ] Item E landed
- [ ] Re-spec with real information
