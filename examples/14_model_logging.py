"""14 — Log the agent as an MLflow model (models-from-code).

COVERS:
    Why you can't log a live agent OBJECT at langchain 1.x — mlflow raises
        immediately; "models-from-code" (log by FILE PATH) is the only route
    mlflow.langchain.log_model(lc_model=<path>, ...) — logging + registering
    mlflow.langchain.load_model(model_uri) — loading the artifact back
    Trace <-> model-version linking: log_model() sets the "active model", so
        traces recorded afterward are attributable via search_traces(model_id=...)

MENTAL MODEL:
    "Logging a model" here does not pickle a Python object. It snapshots a
    FILE (template/agent.py) plus a frozen pip environment. Loading
    re-executes that file in-process and captures whatever object it hands to
    `mlflow.models.set_model(...)`. template/agent.py already ends with that
    call (see its docstring/comment near the bottom) specifically so it can
    double as this example's model code — no agent-construction code is
    duplicated here.

GOTCHA (found while building this example, not mentioned by the design doc):
    template/agent.py ALSO has its own module-level MLflow bootstrap (the
    "Observability" section near the top — set_tracking_uri / set_experiment
    / autolog()). log_model()/load_model() execute that file IN THIS PROCESS
    to introspect/reconstruct it, so that bootstrap runs again on every log
    and every load. Left alone, its `set_tracking_uri()` call recomputes a
    path from `__file__` — which, once the file is copied into the MLflow
    artifact store, no longer points at the repo — and repoints the GLOBAL
    tracking URI mid-operation. In this environment that isn't cosmetic: it
    made log_model() itself fail ("Logged model with ID '...' not found")
    because the model-registration call that started against one tracking
    store finished against another. The fix used below: set
    MLFLOW_TRACING=0 in the environment before calling log_model()/
    load_model() so template/agent.py's own bootstrap becomes a no-op for
    that execution. This script's own mlflow.langchain.autolog() call
    (already active, process-wide) still captures every span regardless.

Docs: https://mlflow.org/docs/latest/ml/model/models-from-code/
"""

import os
from pathlib import Path

import mlflow

from _shared import require_api_key, setup_tracing

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_AGENT = REPO_ROOT / "template" / "agent.py"
REGISTERED_MODEL_NAME = "create-agent-template-kitchen-sink"


def demo_object_logging_fails() -> None:
    """Finding: you cannot log a *live* agent object at langchain 1.x.

    There is no pickling fallback — mlflow raises immediately with an
    explicit, actionable message. This is the single most likely stumbling
    block, so we reproduce the real error before showing the fix.
    """
    from langchain.agents import create_agent

    from _shared import make_model

    throwaway = create_agent(model=make_model(), tools=[])
    try:
        mlflow.langchain.log_model(lc_model=throwaway, name="wont_work")
        print("UNEXPECTED: logging a live object succeeded (mlflow/langchain version drift?)")
    except mlflow.MlflowException as e:
        print("Logging a live agent object fails, as expected:")
        print(f"  {type(e).__name__}: {e}\n")


def main() -> None:
    require_api_key()
    setup_tracing()  # this script's own tracking_uri/experiment/autolog
    mlflow.langchain.autolog()

    demo_object_logging_fails()

    # --- Log: point log_model at the FILE, not an object ----------------------
    # See the GOTCHA note above for why MLFLOW_TRACING=0 is required here.
    os.environ["MLFLOW_TRACING"] = "0"
    try:
        info = mlflow.langchain.log_model(
            lc_model=str(TEMPLATE_AGENT),
            name="kitchen-sink-agent",
            registered_model_name=REGISTERED_MODEL_NAME,
        )
    finally:
        os.environ["MLFLOW_TRACING"] = "1"
    print(f"Logged: {info.model_uri}  (model_id={info.model_id})")
    # log_model() also sets this as the ACTIVE MODEL — traces recorded from
    # here on are attributed to it automatically (no extra wiring needed).

    # --- Register: show the registered model + version ------------------------
    client = mlflow.MlflowClient()
    versions = client.search_model_versions(f"name='{REGISTERED_MODEL_NAME}'")
    for v in sorted(versions, key=lambda v: int(v.version)):
        print(f"Registered: {v.name} v{v.version} (stage={v.current_stage!r})")

    # --- Load back + invoke: prove the round trip ------------------------------
    os.environ["MLFLOW_TRACING"] = "0"
    try:
        loaded = mlflow.langchain.load_model(info.model_uri)
    finally:
        os.environ["MLFLOW_TRACING"] = "1"

    result = loaded.invoke(
        {
            "messages": [{"role": "user", "content": "What's the weather in Tokyo?"}],
            "user_id": "model-logging-demo",
        },
        {"configurable": {"thread_id": "model-logging-demo"}},
    )
    print(f"\nLoaded model produced {len(result['messages'])} messages. Last:")
    print(f"  {result['messages'][-1].content[:200]!r}")

    # --- Trace linking: the actual payoff --------------------------------------
    # Without this, "logging a model" is a checkbox. With it, every trace is
    # attributable to the exact model version that produced it.
    mlflow.flush_trace_async_logging()
    traces = mlflow.search_traces(model_id=info.model_id, max_results=5, return_type="list")
    print(
        f"\nsearch_traces(model_id={info.model_id!r}) found {len(traces)} trace(s) "
        "attributable to this exact model version."
    )

    print(
        "\nCleanup: this run created a registered model "
        f"({REGISTERED_MODEL_NAME!r}) and wrote model artifacts under "
        f"{REPO_ROOT / 'mlruns'} (already gitignored — NOT mlartifacts/, which "
        "doesn't exist at this mlflow/backend combo). To remove the registry "
        "entry:\n"
        "    uv run python -c \""
        "import mlflow; "
        f"mlflow.set_tracking_uri('sqlite:///{REPO_ROOT / 'mlflow.db'}'); "
        f"mlflow.MlflowClient().delete_registered_model('{REGISTERED_MODEL_NAME}')\""
    )


if __name__ == "__main__":
    main()
