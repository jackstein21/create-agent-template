"""01 — The minimal agent: model + tools + system_prompt.

COVERS these create_agent kwargs:
    model          (required) — str "provider:model" or a chat-model instance
    tools          — plain functions with docstrings become tools automatically
    system_prompt  — str (or SystemMessage) prepended to every model call

THE MENTAL MODEL (from the docs): "Agent = Model + Harness".
create_agent returns a compiled LangGraph state graph implementing the
tool-calling loop: model → (tool_calls? → tools → model → ...) → done.
You interact with it exactly like any LangGraph graph: .invoke / .stream /
.ainvoke / .astream, with {"messages": [...]} as input.

Docs: https://docs.langchain.com/oss/python/langchain/agents
"""

from langchain.agents import create_agent

from _shared import make_model, require_api_key


# --- Tools ------------------------------------------------------------------
# A plain function works as a tool. The FUNCTION NAME becomes the tool name and
# the DOCSTRING becomes the tool description the model reads — write it for the
# model, not for humans. Type hints become the input schema.
def get_weather(city: str) -> str:
    """Get the current weather for a city."""
    return f"It's always sunny in {city}, 72°F."


def add_numbers(a: float, b: float) -> float:
    """Add two numbers and return the sum."""
    return a + b


def main() -> None:
    require_api_key()

    agent = create_agent(
        # Instance form. Equivalent string form: model="anthropic:claude-opus-5"
        model=make_model(),
        tools=[get_weather, add_numbers],
        # tools=None (or []) is also valid: you get a single model node with no
        # tool loop — useful when you only want middleware/structured output.
        system_prompt="You are a concise assistant. Use tools when they help.",
    )

    # Input is a dict matching the agent's state schema; "messages" is the one
    # built-in key. Roles: "user" / "assistant" / "system" dicts, or Message objects.
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "What's the weather in Paris, and what is 21.5 + 20.5?"}]}
    )

    # result["messages"] is the FULL transcript: HumanMessage, AIMessage (with
    # tool_calls), ToolMessage(s), and the final AIMessage.
    for msg in result["messages"]:
        msg.pretty_print()


if __name__ == "__main__":
    main()
