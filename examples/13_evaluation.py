"""13 — Evaluation: grading agent runs with mlflow.genai scorers.

Tracing (see the MLflow bits wired into every example via `_shared.py`) shows
you WHAT an agent run did. Evaluation says whether that was any good — it
turns a trace into a graded, aggregable score.

NOTE: `mlflow.genai` (scorers, `evaluate()`, `@scorer`) is marked
"Experimental: may change or be removed without warning" as of mlflow 3.15.1.
Stated once here; not repeated below.

COVERS:
    A tiny inline eval dataset (`inputs` + `expectations` per row).
    Custom scorers via `@scorer` — the centerpiece, and the one part of this
    file that needs NO API key:
        1. trace-based  — did the agent call the expected tool?
        2. outputs-based — a scorer that only looks at the final text.
    `mlflow.genai.evaluate(data, scorers, predict_fn)` running the real agent.
    Built-in LLM-judge scorers (`ToolCallCorrectness`, `Guidelines`) — these
    cost one LLM call per row per scorer and need a real API key.
    The self-judging caveat: grading a model's work with the same model.

WHAT ISN'T HERE (see docs/evaluation_reference.md):
    `mlflow.genai.create_dataset` (an inline list is clearer for teaching),
    `mlflow.genai.judges.make_judge` (custom judges), multi-turn/conversational
    scorers, scheduled scorers.

Docs: https://mlflow.org/docs/latest/genai/eval-monitor/
"""

import os

import mlflow.genai as genai
from langchain.agents import create_agent
from mlflow.genai.scorers import Guidelines, ToolCallCorrectness, scorer

from _shared import DEFAULT_MODEL, make_judge_model, make_model, require_api_key


# --- The tool (same one from 02_tools.py, so the scenario is familiar) ------
def get_weather(city: str) -> str:
    """Get the current weather for a city."""
    return f"Sunny in {city}."


TOOLS = [get_weather]


# --- A tiny eval dataset ------------------------------------------------------
# Each row has `inputs` (passed to predict_fn as kwargs) and `expectations`
# (ground truth a scorer can check against). Row 3's expectation is
# DELIBERATELY WRONG — the agent has no "search_the_web" tool, it will always
# call get_weather — so we can prove a scorer actually discriminates instead
# of vacuously passing everything. See scripts/smoke_test.py for the assertion.
EVAL_DATASET = [
    {
        "inputs": {"question": "What's the weather in San Francisco?"},
        "expectations": {"tool_name": "get_weather", "city": "San Francisco"},
    },
    {
        "inputs": {"question": "What's the weather in Tokyo?"},
        "expectations": {"tool_name": "get_weather", "city": "Tokyo"},
    },
    {
        "inputs": {"question": "What's the weather in Berlin?"},
        # Wrong on purpose: the agent will call get_weather, not this.
        "expectations": {"tool_name": "search_the_web", "city": "Berlin"},
    },
]


# --- Custom scorer #1 (trace-based): did the agent call the expected tool? --
# Inspects the run's TOOL spans directly off the trace. No API key, no judge.
@scorer(name="called_expected_tool")
def called_expected_tool(expectations, trace) -> float:
    """1.0 if a TOOL span named `expectations['tool_name']` appears in the trace."""
    want = (expectations or {}).get("tool_name")
    called = [s.name for s in trace.data.spans if s.span_type == "TOOL"]
    return 1.0 if want in called else 0.0


# --- Custom scorer #2 (outputs-based): simpler shape, no trace needed -------
@scorer(name="mentions_expected_city")
def mentions_expected_city(outputs, expectations) -> bool:
    """True if the final response text mentions the city that was asked about."""
    city = (expectations or {}).get("city", "")
    return city.lower() in (outputs or "").lower()


def main() -> None:
    require_api_key()

    print(__doc__)

    # `predict_fn` receives each row's `inputs` dict as keyword arguments and
    # must return the thing being graded (here, the agent's final text).
    # mlflow.genai.evaluate() also calls this once up front to validate the
    # dataset shape before the real run (MLFLOW_GENAI_EVAL_SKIP_TRACE_VALIDATION
    # disables that).
    agent = create_agent(model=make_model(), tools=TOOLS)

    def predict_fn(question: str) -> str:
        result = agent.invoke({"messages": [{"role": "user", "content": question}]})
        return result["messages"][-1].content

    print("=== Custom scorers (deterministic + trace-based; no LLM judge) ===")
    custom_result = genai.evaluate(
        data=EVAL_DATASET,
        scorers=[called_expected_tool, mentions_expected_city],
        predict_fn=predict_fn,
    )
    print(custom_result.metrics)

    # --- Built-ins: one LLM call per row, per scorer. Needs a real key. -----
    judge_model = make_judge_model()
    print(f"\n=== Built-in LLM-judge scorers (judge model: {judge_model}) ===")
    builtin_result = genai.evaluate(
        data=EVAL_DATASET,
        scorers=[
            ToolCallCorrectness(model=judge_model),
            Guidelines(
                name="mentions_the_city",
                guidelines="The response must mention the specific city the user asked about.",
                model=judge_model,
            ),
        ],
        predict_fn=predict_fn,
    )
    print(builtin_result.metrics)

    # --- Self-judging caveat -------------------------------------------------
    judge_env = os.getenv("CREATE_AGENT_JUDGE_MODEL")
    if not judge_env or judge_env == DEFAULT_MODEL:
        print(
            "\nNOTE: CREATE_AGENT_JUDGE_MODEL is not set to a model different from "
            f"the agent's ({DEFAULT_MODEL!r}), so the judge above is grading its own "
            "kind's homework. Set CREATE_AGENT_JUDGE_MODEL to a different model for "
            "an independent judge, and treat these built-in scores as a weaker "
            "signal than the custom, judge-free scorers above."
        )


if __name__ == "__main__":
    main()
