# Spec F — Log the agent as an MLflow model (`14_model_logging.py`)

**Status:** specced, not implemented
**Roadmap item:** F — see [ROADMAP.md](../ROADMAP.md)
**Design session:** 2026-08-07 (full Q&A)
**Verified against:** langchain 1.3.14, mlflow 3.15.1

---

## 1. What this item is

Package a `create_agent` graph as a versioned MLflow model, register it, load it
back, and — the actual payoff — attribute traces to the model version that
produced them.

---

## 2. Research findings

### ⚠️ Finding 1 — you cannot log a live agent object

```python
mlflow.langchain.log_model(lc_model=agent, name="obj_agent")
```

fails with an explicit MLflow error:

> `MlflowException: LangChain v1 onward only supports models-from-code, i.e., the
> 'lc_model' argument value must be a path containing the LangChain model code.`

There is no pickling fallback. **models-from-code is the only route** at langchain
1.x — which retires the roadmap's open question ("is models-from-code the only
viable path?"). It is, and MLflow says so in the error rather than failing
mysteriously.

### ✅ Finding 2 — models-from-code round-trips cleanly

A standalone module ending in `mlflow.models.set_model(agent)`, logged by path:

```python
info = mlflow.langchain.log_model(lc_model="model_code.py", name="code_agent")
m = mlflow.langchain.load_model(info.model_uri)
m.invoke({"messages": [...]})          # works, 2-message transcript
```

Verified end-to-end on the SQLite backend with a fake model — no API key.

### ✅ Finding 3 — `set_model()` outside a logging context is harmless

Importing a module that calls `mlflow.models.set_model(agent)` normally does
**not** raise, and the agent stays fully usable and invokable. This is what makes
D2 (reusing `template/agent.py` unguarded) safe — the smoke test compiles that
file on every run.

### ✅ Finding 4 — logging auto-sets the active model

`log_model` emits: *"Active model is set to the logged model with ID: m-…"*. So
traces recorded afterwards are attributable to that model version without extra
wiring — the mechanism behind `search_traces(model_id=…)`.

### ✅ Finding 5 — registry works on SQLite

`MlflowClient.create_registered_model` confirmed in the backend spike. No tracking
server required.

---

## 3. Decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | **New `examples/14_model_logging.py`** | Packaging/versioning an agent is a skill → example, per the calibrated rule |
| D2 | **Reuse `template/agent.py` as the model code**, adding an unguarded `mlflow.models.set_model(agent)` | It is already standalone (deliberately doesn't import `_shared`), already smoke-tested, and finding 3 proves the call is inert outside logging. No duplicated agent-building code |
| D3 | **Scope: log → register → load → invoke.** No `mlflow models serve` | Full round-trip on existing infrastructure; serving would add a server process the smoke test can't cover |
| D4 | **Trace linking is the payoff, covered properly** | `set_active_model` + `search_traces(model_id=…)`. Without it, logging is a checkbox; with it, runs are attributable to a version |

---

## 4. Deliverables

### 4.1 `template/agent.py` — one added line

Append `mlflow.models.set_model(agent)` at module scope, with a comment
explaining: this is what makes the file loggable as an MLflow model, it is inert
during normal execution (finding 3), and langchain 1.x permits no other route
(finding 1).

This also gives the kitchen-sink template a second job — it is now both the
"everything at once" reference *and* the deployable artifact. Worth saying in its
docstring.

### 4.2 `examples/14_model_logging.py`

1. **Why models-from-code** — state finding 1 up front, including the error you'd
   otherwise hit. This is the single most likely stumbling block.
2. **Log** `template/agent.py` via `log_model(lc_model=<path>, name=…,
   registered_model_name=…)`.
3. **Register** — show the registered model and its version.
4. **Load back** with `load_model(model_uri)` and invoke it, proving the round-trip.
5. **Trace linking (D4)** — after loading, invoke and then
   `search_traces(model_id=…)` to show the trace is attributed to that version.
   Note that `log_model` set the active model automatically (finding 4).
6. **Cleanup note** — this writes registry state and artifacts; say where, and how
   to remove it.

### 4.3 `scripts/smoke_test.py`

Fully offline:
- Log `template/agent.py`, load it back, invoke, assert the transcript shape.
- Assert `search_traces(model_id=…)` returns the run's trace.
- **Clean up the registered model and artifacts** so repeated runs don't
  accumulate state — the existing suite is stateless and should stay that way.

Use a scratch registered-model name, not one a reader might also create.

### 4.4 Docs

Section in the evaluation/deployment reference (or item I): models-from-code as
the only route, what `code_paths` / `loader_fn` / `persist_dir` are for, aliases
for staging vs production, and the trace↔model-version link.

---

## 5. Open questions for implementation

- Does `log_model` capture `template/agent.py`'s **dependencies** correctly
  (`langchain-anthropic`, `langgraph`) in the inferred pip requirements?
- Where do artifacts land under the SQLite backend, and does that path need a
  `.gitignore` entry? (`mlartifacts/` is likely — **check before implementing**.)
- Does a logged agent that requires `ANTHROPIC_API_KEY` fail informatively when
  loaded without one?

---

## 6. Deferred / not doing

| Item | Why |
|---|---|
| `mlflow models serve` / HTTP deployment | D3 — out of scope, needs a server process |
| Model signatures / `input_example` | Worth a docs mention; agent message schemas are awkward to express |
| Pickling / object logging | Impossible at langchain 1.x (finding 1) |
| Multi-version promotion workflows | Aliases documented, not demonstrated |

---

## 7. Done when

- [ ] `template/agent.py` has `set_model(agent)` + explanatory comment; still compiles in the smoke test
- [ ] `14_model_logging.py`: log → register → load → invoke → trace-link
- [ ] Finding 1 stated prominently (the error readers will otherwise hit)
- [ ] Smoke test round-trips offline **and cleans up registry/artifact state**
- [ ] §5 answered, incl. whether `mlartifacts/` needs gitignoring
- [ ] `uv run scripts/smoke_test.py` passes without an API key
