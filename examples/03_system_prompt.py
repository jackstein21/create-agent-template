"""03 — `system_prompt`: static string, SystemMessage, and DYNAMIC prompts.

COVERS:
    system_prompt kwarg — str | SystemMessage | None
    @dynamic_prompt middleware — compute the system prompt per model call from
        state/context (the 1.x replacement for the old callable `prompt` param)
    mlflow.genai prompt registry — version a system_prompt as a registry
        artifact instead of a hardcoded Python string (register -> load -> use)

KEY POINT: `system_prompt` itself is STATIC. If the prompt must change per
run or per step (user name, current date, retrieved context, mode switches),
use a `@dynamic_prompt` middleware. The middleware receives the ModelRequest
and returns the system prompt string to use for that call.

The registry section below (`demo_prompt_registry`) is the OTHER axis: even a
STATIC system_prompt benefits from being versioned in production instead of
living as a string literal in source. `mlflow.genai.register_prompt` can also
carry a `response_format` (a structured-output schema) alongside the prompt
text, which pairs with the response_format kwarg in 04_structured_output.py —
not demonstrated here, to avoid coupling the two examples.

Docs: https://docs.langchain.com/oss/python/langchain/middleware
Docs: https://mlflow.org/docs/latest/genai/prompt-version-mgmt/prompt-registry/
"""

import os
from dataclasses import dataclass

from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest, dynamic_prompt

from _shared import make_model, require_api_key

# Registry demo constants — see demo_prompt_registry() below.
PROMPT_NAME = "create-agent-template-03-system-prompt"
PROMPT_TEXT = "You are a terse, no-nonsense assistant. Answer in one short sentence."


# --- Per-run context the prompt will read (full story in 07) ----------------
@dataclass
class Context:
    user_name: str
    tone: str  # "formal" | "casual"


# --- Dynamic prompt middleware ----------------------------------------------
@dynamic_prompt
def personalized_prompt(request: ModelRequest) -> str:
    """Build the system prompt for THIS model call.

    `request.runtime.context` is the Context dataclass passed at invoke time;
    `request.state` is the live agent state if you need the conversation so far.
    """
    ctx = request.runtime.context
    tone_line = (
        "Use precise, formal language."
        if ctx.tone == "formal"
        else "Keep it friendly and casual."
    )
    return f"You are a helpful assistant for {ctx.user_name}. {tone_line}"


def demo_prompt_registry() -> None:
    """Register this example's system prompt, load it back by NAME, use it.

    Opt-in and guarded like tracing (see _shared.setup_tracing): skipped
    outright when MLFLOW_TRACING=0, so the rest of this example still runs
    standalone with no MLflow state. Importing `_shared` already pointed
    MLflow at sqlite:///<repo>/mlflow.db and called set_experiment(), so
    register_prompt/load_prompt below land in that same local backend —
    verified directly against the installed mlflow==3.15.1 package (no API
    key needed for this half; only the final agent.invoke() needs one).
    """
    if os.getenv("MLFLOW_TRACING", "1") == "0":
        print("[registry] MLFLOW_TRACING=0 -- skipping prompt registry demo.")
        return

    import mlflow.genai as genai

    # register_prompt creates the registered prompt on first call and a new
    # VERSION on each subsequent call — this is what "prompt as a registry
    # artifact" buys over a Python string literal: every edit is versioned
    # and diffable, and old versions stay loadable by version number.
    registered = genai.register_prompt(
        name=PROMPT_NAME,
        template=PROMPT_TEXT,
        commit_message="Registered from examples/03_system_prompt.py",
        tags={"example": "03_system_prompt"},
    )
    print(f"[registry] registered {registered.uri}")

    # Load it back BY NAME + VERSION rather than trusting the `registered`
    # object still in memory — this round-trip is the point: any process,
    # any day, can pull the exact same prompt via its URI.
    loaded = genai.load_prompt(f"prompts:/{PROMPT_NAME}/{registered.version}")
    print(f"[registry] loaded template: {loaded.template!r}")

    agent = create_agent(
        model=make_model(),
        tools=[],
        system_prompt=loaded.template,  # plain str is accepted as-is
    )
    result = agent.invoke({"messages": [{"role": "user", "content": "What is 2+2?"}]})
    print(result["messages"][-1].content)


def main() -> None:
    require_api_key()

    agent = create_agent(
        model=make_model(),
        tools=[],
        # NOTE: no system_prompt kwarg here — the middleware supplies it.
        # If BOTH are given, the dynamic prompt middleware overrides the static
        # one for the calls it handles.
        middleware=[personalized_prompt],
        context_schema=Context,
    )

    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Introduce yourself in one sentence."}]},
        # context is passed per-invocation, separate from state:
        context=Context(user_name="Jack", tone="casual"),
    )
    print(result["messages"][-1].content)

    # Same agent, different context → different behavior, no rebuild:
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Introduce yourself in one sentence."}]},
        context=Context(user_name="Dr. Stein", tone="formal"),
    )
    print(result["messages"][-1].content)

    # --- Prompt registry round-trip (register -> load -> use) ---------------
    demo_prompt_registry()


if __name__ == "__main__":
    main()
