"""02 — Everything the `tools` kwarg accepts, and tool ergonomics.

COVERS:
    tools kwarg forms:
        1. plain callables (docstring → description, hints → schema)
        2. @tool-decorated functions (custom name/description/schema control)
        3. ToolRuntime injection — tools that read agent state / runtime context
           WITHOUT the model seeing (or controlling) that argument
    Tool error handling — raising ToolException vs returning error strings.

Docs: https://docs.langchain.com/oss/python/langchain/tools
"""

from langchain.agents import create_agent
from langchain.tools import ToolRuntime, tool

from _shared import make_model, require_api_key


# --- Form 1: plain callable (see 01_basic_agent.py) -------------------------
def get_weather(city: str) -> str:
    """Get the current weather for a city."""
    return f"Sunny in {city}."


# --- Form 2: @tool decorator ------------------------------------------------
# Use @tool when you want to control the tool's name, add argument
# descriptions, or attach a richer schema than the bare signature provides.
@tool("search_knowledge_base", parse_docstring=True)
def search_kb(query: str, limit: int = 3) -> str:
    """Search the internal knowledge base for relevant documents.

    Args:
        query: Natural-language search query.
        limit: Maximum number of documents to return (1-10).
    """
    return f"Top {limit} results for {query!r}: [doc-14, doc-7, doc-92]"


# --- Form 3: ToolRuntime injection ------------------------------------------
# Declare a parameter typed `ToolRuntime` and LangChain injects it at call
# time. The model NEVER sees this parameter — it is not part of the tool
# schema. Through it a tool can read:
#   runtime.state    — the agent state (messages + custom state_schema fields)
#   runtime.context  — the per-run context object (see 07_state_and_context.py)
#   runtime.store    — the long-term store, if one was passed (see 06_memory.py)
@tool
def summarize_conversation_length(runtime: ToolRuntime) -> str:
    """Report how many messages are in the current conversation."""
    return f"The conversation currently has {len(runtime.state['messages'])} messages."


# --- Error handling ---------------------------------------------------------
# Default behavior: if a tool RAISES, the exception text is returned to the
# model as a ToolMessage with status="error", and the model can retry or
# adapt. Return a plain string describing the failure when you want to steer
# the model's recovery; raise for genuinely exceptional cases. For automatic
# retries with backoff, see ToolRetryMiddleware in 08_builtin_middleware.py.
@tool
def divide(a: float, b: float) -> str:
    """Divide a by b."""
    if b == 0:
        # Steer the model instead of crashing the run:
        return "Error: division by zero. Ask the user for a non-zero divisor."
    return str(a / b)


def main() -> None:
    require_api_key()

    agent = create_agent(
        model=make_model(),
        tools=[get_weather, search_kb, summarize_conversation_length, divide],
        system_prompt="You are a helpful assistant. Prefer tools over guessing.",
    )

    result = agent.invoke(
        {
            "messages": [
                {
                    "role": "user",
                    "content": "Search the knowledge base for 'onboarding docs' (2 results), "
                    "then tell me how many messages this conversation has.",
                }
            ]
        }
    )
    for msg in result["messages"]:
        msg.pretty_print()


if __name__ == "__main__":
    main()
