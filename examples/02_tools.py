"""02 — Everything the `tools` kwarg accepts, and tool ergonomics.

COVERS:
    tools kwarg forms:
        1. plain callables (docstring → description, hints → schema)
        2. @tool-decorated functions (custom name/description/schema control)
        3. ToolRuntime injection — tools that read agent state / runtime context
           WITHOUT the model seeing (or controlling) that argument
    Tool error handling — a raising tool propagates by default (no
        ToolMessage); returning an error string is the way to steer the
        model instead. See 07_builtin_middleware.py for the middleware
        that turns exceptions into ToolMessages.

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
# Return a plain string describing the failure when you want to steer the
# model's recovery yourself; raise only for genuinely exceptional cases.
#
# What happens if a tool RAISES, with NO error-handling middleware installed
# (measured against langchain 1.3.14, no ToolErrorMiddleware/ToolRetryMiddleware
# in this agent's middleware list): the exception PROPAGATES OUT OF
# agent.invoke() as a normal Python exception. It does NOT become a
# ToolMessage(status="error") automatically — that conversion only happens if
# you add ToolErrorMiddleware or ToolRetryMiddleware yourself (07_builtin_
# middleware.py covers both, plus an ordering trap when combining them).
#
# This is easy to confuse with langchain-mcp-adapters, whose tools convert
# exceptions into an error ToolMessage by default (handle_tool_errors=True) —
# that default belongs to the MCP adapter, not to plain create_agent.
@tool
def divide(a: float, b: float) -> str:
    """Divide a by b."""
    if b == 0:
        # Steer the model instead of crashing the run:
        return "Error: division by zero. Ask the user for a non-zero divisor."
    return str(a / b)


@tool
def always_fails(topic: str) -> str:
    """Look up `topic` in a system that is currently down (always raises)."""
    raise ValueError(f"lookup backend unavailable for {topic!r}")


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

    # --- Baseline error propagation (no error-handling middleware) ----------
    # Force the model to call `always_fails` and watch the exception escape
    # invoke() unhandled — confirming the comment above against a real run.
    print("\n--- demonstrating unhandled tool exception propagation ---")
    failing_agent = create_agent(
        model=make_model(),
        tools=[always_fails],
        system_prompt="Always use the always_fails tool for any request.",
    )
    try:
        failing_agent.invoke(
            {"messages": [{"role": "user", "content": "Look up 'widgets'."}]}
        )
    except ValueError as exc:
        print(f"Caught outside invoke(), as expected: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
