# Evaluation reference (`mlflow.genai`)

> Verified against **mlflow 3.15.1** by introspecting the installed package
> (`dir(mlflow.genai.scorers)`, `inspect.signature(mlflow.genai.evaluate)`,
> checking `model_fields` on each scorer class). All of `mlflow.genai`
> (scorers, `evaluate()`, `@scorer`, `make_judge`) is marked *"Experimental:
> may change or be removed in a future release without warning."* Noted once
> here, not repeated below.

Tracing (see [mlflow_tracing_reference.md](mlflow_tracing_reference.md))
shows you *what* an agent run did. Evaluation grades it: turns a trace, or a
plain input/output pair, into a numeric or boolean score you can aggregate
across a dataset.

Runnable example: [examples/13_evaluation.py](../examples/13_evaluation.py).

## The 3-vs-21 split: deterministic scorers vs. LLM judges

An earlier assumption in this repo's planning was that evaluation could run
"fully offline, no API key" using built-in scorers. That's wrong for all but
three of them. The dividing line is a `model` field on the scorer's pydantic
schema (`ScorerClass.model_fields`) — if it has one, scoring means an LLM
call at evaluation time.

| Deterministic — no API key (3) | Require an LLM judge (21) |
|---|---|
| `PIIDetection`, `RegexMatch`, `ResponseLength` | `ToolCallCorrectness`, `ToolCallEfficiency`, `Correctness`, `Guidelines`, `Safety`, `Equivalence`, `Completeness`, `Fluency`, `RelevanceToQuery`, `KnowledgeRetention`, `Summarization`, `UserFrustration`, `ExpectationsGuidelines`, `RetrievalGroundedness`, `RetrievalRelevance`, `RetrievalSufficiency`, and the `Conversational*`/`Conversation*` scorers |

Notably, the two most on-theme built-ins for an agent framework —
`ToolCallCorrectness` and `ToolCallEfficiency` — are both in the judge
column. That's why this repo leads with **custom scorers**, not built-ins:
a hand-written `@scorer` can inspect the trace's `TOOL` spans directly and
answer "did the agent call the right tool?" with zero LLM calls. See
`called_expected_tool` in `examples/13_evaluation.py`.

## The scorer contract

A scorer is a function decorated with `@scorer` from `mlflow.genai.scorers`,
accepting **any subset** of these parameters (mlflow inspects the function
signature and only passes what's asked for):

| Parameter | What it is |
|---|---|
| `inputs` | The row's `inputs` dict (or `predict_fn`'s kwargs) |
| `outputs` | Whatever `predict_fn` returned (or the `outputs` column) |
| `expectations` | The row's ground-truth dict, if provided |
| `trace` | The full MLflow trace of the predict call — `trace.data.spans` gives every span (`CHAT_MODEL`, `TOOL`, etc.) with name, inputs, outputs |

`@scorer` itself takes `name`, `description`, `aggregations` (e.g.
`["mean", "p90"]`), and `pass_if` (a callable turning the raw score into a
pass/fail). A scorer can return a `float`, `bool`, `str`, or a structured
`Feedback`/`Assessment` object.

```python
from mlflow.genai.scorers import scorer

@scorer(name="called_expected_tool")
def called_expected_tool(expectations, trace) -> float:
    want = (expectations or {}).get("tool_name")
    called = [s.name for s in trace.data.spans if s.span_type == "TOOL"]
    return 1.0 if want in called else 0.0
```

## Datasets

`mlflow.genai.evaluate(data, scorers, predict_fn)` accepts `data` as a plain
list of dicts, a pandas DataFrame, or (not used in this repo — see below) a
dataset created with `mlflow.genai.create_dataset` and persisted to the
tracking store. Each row is `{"inputs": {...}, "expectations": {...}}`.
`inputs` is passed to `predict_fn` **as keyword arguments**, so its keys must
match `predict_fn`'s parameter names.

`mlflow.genai.create_dataset` works fine on this repo's SQLite backend, but
an inline list is clearer for teaching a first eval and avoids a stateful
fixture living in the tracking DB — so `examples/13_evaluation.py` uses one.
Reach for `create_dataset` when a dataset needs to be versioned or shared
across multiple eval runs/notebooks.

## Running an evaluation

```python
import mlflow.genai as genai

result = genai.evaluate(
    data=EVAL_DATASET,
    scorers=[called_expected_tool, mentions_expected_city],
    predict_fn=predict_fn,   # called once per row; also once extra, up front,
                             # to validate the dataset shape (disable with
                             # MLFLOW_GENAI_EVAL_SKIP_TRACE_VALIDATION=1)
)
print(result.metrics)               # {"called_expected_tool/mean": 0.67, ...}
result.tables["eval_results"]       # pandas DataFrame, one row per input row,
                                     # columns "<scorer_name>/value" hold the
                                     # per-row score
```

`evaluate()` temporarily force-enables MLflow autolog for the duration of the
run so every `predict_fn` call is traced, then restores the previous
autolog state. Results are logged to an MLflow run; per-row scores and their
justifications appear under that run's **Traces** tab in the MLflow UI.

## LLM judges

Built-in judge-backed scorers take a `model` field: a
`"<provider>:/<model-id>"` URI (e.g. `"anthropic:/claude-opus-5"`,
`"openai:/gpt-4.1-mini"` — the default when `model` is omitted). This is
**not** the same string format LangChain's `init_chat_model()` uses
(`"anthropic:claude-opus-5"`, single colon, no slash) — mind the slash.

```python
from mlflow.genai.scorers import ToolCallCorrectness, Guidelines

ToolCallCorrectness(model="anthropic:/claude-opus-5")
Guidelines(
    name="mentions_the_city",
    guidelines="The response must mention the city asked about.",
    model="anthropic:/claude-opus-5",
)
```

`"anthropic"` is a natively-supported provider in mlflow's own provider
registry, so this routes straight through `ANTHROPIC_API_KEY` — no `litellm`
install required. Providers outside mlflow's registry fall back to
`litellm`, which does need `pip install litellm`.

Use `examples/_shared.py`'s `make_judge_model()` to build this URI from the
`CREATE_AGENT_JUDGE_MODEL` env var (falling back to the agent's own
`CREATE_AGENT_MODEL`/`DEFAULT_MODEL`).

### Custom judges: `mlflow.genai.make_judge`

For a judge that doesn't map to a built-in, `mlflow.genai.make_judge` builds
one from natural-language instructions with template variables:

```python
from mlflow.genai import make_judge

concise_judge = make_judge(
    name="is_concise",
    instructions=(
        "Given {{ inputs }} and {{ outputs }}, decide if the response is "
        "appropriately concise for the question asked."
    ),
    model="anthropic:/claude-opus-5",
)
```

`instructions` must reference at least one of `{{ inputs }}`, `{{ outputs }}`,
`{{ expectations }}`, `{{ conversation }}`, or `{{ trace }}`.
`{{ conversation }}` can only be combined with `{{ expectations }}`, not with
`{{ inputs }}`/`{{ outputs }}`/`{{ trace }}`. This repo doesn't use
`make_judge` in the runnable example — the built-in judge scorers plus the
custom `@scorer` functions already cover the lesson — but reach for it when
none of the ~21 built-ins fit your grading criteria.

## The self-judging caveat

If the judge model is the same model as the agent being evaluated (e.g.
`CREATE_AGENT_JUDGE_MODEL` unset, defaulting to `CREATE_AGENT_MODEL`), the
model is grading its own output. Treat those scores as a weaker signal than
scores from an independent judge, and weaker still than the judge-free
custom scorers. `examples/13_evaluation.py` prints a note when this is the
case. Set `CREATE_AGENT_JUDGE_MODEL` to a different model (e.g. a stronger
or differently-tuned one than the agent under test) for a more independent
read.

## Not covered here

- `mlflow.genai.create_dataset` (see Datasets above)
- Multi-turn / conversational scorers (`Conversational*`, `Conversation*`) —
  paired with `mlflow.genai.ConversationSimulator`
- Scheduled scorers (`mlflow.genai.scorers.registry`,
  `ScorerScheduleConfig`) — running scorers automatically on new production
  traces
- `mlflow.genai.optimize_prompt` against these scorers — prompt
  optimization is a separate concern from grading
