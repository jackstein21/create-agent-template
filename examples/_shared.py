"""Shared helpers for the examples.

Every example imports `make_model()` from here so there is exactly one place
where the chat model is constructed. Two equivalent ways to give a model to
`create_agent`:

1. A model INSTANCE (what this template uses — explicit, provider-specific
   kwargs available):

       from langchain_anthropic import ChatAnthropic
       model = ChatAnthropic(model="claude-opus-5")

2. A model STRING in "provider:model" format — LangChain resolves it through
   `init_chat_model()` and picks the right integration package:

       agent = create_agent(model="anthropic:claude-opus-5", ...)

   The string form is the most provider-agnostic: swap "anthropic:..." for
   "openai:gpt-...", "google_genai:gemini-...", etc. without changing imports.
   The instance form is what you want when you need provider-specific kwargs
   (e.g. ChatAnthropic(..., thinking={...}, max_tokens=..., betas=[...])).

Docs: https://docs.langchain.com/oss/python/langchain/models
"""

import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_anthropic import ChatAnthropic

# Load ANTHROPIC_API_KEY (and optional CREATE_AGENT_MODEL) from .env at repo root.
load_dotenv()

DEFAULT_MODEL = os.getenv("CREATE_AGENT_MODEL", "claude-sonnet-5")

REPO_ROOT = Path(__file__).resolve().parent.parent


def setup_tracing() -> None:
    """Enable local MLflow tracing for every agent run (opt out: MLFLOW_TRACING=0).

    mlflow.langchain.autolog() instruments ALL LangChain/LangGraph execution —
    every create_agent invoke/stream becomes a trace with one span per graph
    node, model call, and tool call (inputs, outputs, latency, token usage).

    Traces land in sqlite at <repo>/mlflow.db (MLflow 3.x deprecated the
    ./mlruns file store). View them:

        uv run mlflow ui --backend-store-uri sqlite:///mlflow.db --port 5000
        # → http://localhost:5000 → Experiments → create-agent-template → Traces

    Docs: https://mlflow.org/docs/latest/llms/tracing/
    """
    if os.getenv("MLFLOW_TRACING", "1") == "0":
        return
    import mlflow

    # Absolute URI so examples trace to the same DB regardless of cwd.
    # MLFLOW_TRACKING_URI in .env overrides (e.g. a real MLflow server).
    uri = os.getenv("MLFLOW_TRACKING_URI", f"sqlite:///{REPO_ROOT / 'mlflow.db'}")
    mlflow.set_tracking_uri(uri)
    mlflow.set_experiment("create-agent-template")
    mlflow.langchain.autolog()


# Enabled on import: every example gets traced with zero per-file code.
setup_tracing()


def make_model(**kwargs) -> ChatAnthropic:
    """Build the ChatAnthropic model used across examples.

    Any kwargs are passed through to ChatAnthropic, so examples can add
    provider-specific settings (max_tokens, thinking, etc.) without
    re-stating the model id.
    """
    return ChatAnthropic(model=DEFAULT_MODEL, **kwargs)


def require_api_key() -> None:
    """Fail fast with a helpful message instead of a mid-run auth error."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise SystemExit(
            "ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key."
        )


def make_judge_model() -> str:
    """Build the model URI for mlflow.genai LLM-judge scorers (13_evaluation.py).

    Reads CREATE_AGENT_JUDGE_MODEL, falling back to DEFAULT_MODEL (the same
    model the agent itself uses) when unset. Kept separate from make_model()
    so the judge can be configured independently of the agent under test —
    otherwise the agent would silently grade its own homework.

    No import-time side effects (unlike setup_tracing() above): this only
    reads the env var when called, per the non-magical-shared-infra rule.

    mlflow.genai scorers take a "<provider>:/<model-id>" URI on their `model`
    field (see mlflow.genai.judges.utils.get_default_model, which defaults to
    "openai:/gpt-4.1-mini") — NOT the "provider:model" form langchain's
    init_chat_model() uses. "anthropic" is a natively-supported provider here
    (mlflow.gateway.provider_registry.is_supported_provider), so this routes
    through ANTHROPIC_API_KEY directly without needing litellm installed.
    """
    judge_model_id = os.getenv("CREATE_AGENT_JUDGE_MODEL", DEFAULT_MODEL)
    return f"anthropic:/{judge_model_id}"
