"""03 — `system_prompt`: static string, SystemMessage, and DYNAMIC prompts.

COVERS:
    system_prompt kwarg — str | SystemMessage | None
    @dynamic_prompt middleware — compute the system prompt per model call from
        state/context (the 1.x replacement for the old callable `prompt` param)

KEY POINT: `system_prompt` itself is STATIC. If the prompt must change per
run or per step (user name, current date, retrieved context, mode switches),
use a `@dynamic_prompt` middleware. The middleware receives the ModelRequest
and returns the system prompt string to use for that call.

Docs: https://docs.langchain.com/oss/python/langchain/middleware
"""

from dataclasses import dataclass

from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest, dynamic_prompt

from _shared import make_model, require_api_key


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


if __name__ == "__main__":
    main()
