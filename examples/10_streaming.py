"""10 — Streaming: watching the agent work in real time.

COVERS:
    agent.stream(..., stream_mode=...) with modes:
        "updates"  — state deltas after each step (agent progress)
        "messages" — (token, metadata) tuples as the LLM generates
        "custom"   — arbitrary data emitted from inside tools
        "values"   — full state snapshot after each step
        (also "debug"; pass a LIST of modes to multiplex)
    get_stream_writer() — emitting custom progress from a tool
    async: agent.astream(...) works identically with `async for`

Docs: https://docs.langchain.com/oss/python/langchain/streaming
"""

from langgraph.config import get_stream_writer

from langchain.agents import create_agent

from _shared import make_model, require_api_key


def get_weather(city: str) -> str:
    """Get the weather for a city."""
    # Custom progress events, visible under stream_mode="custom":
    writer = get_stream_writer()
    writer({"progress": f"Looking up weather for {city}..."})
    writer({"progress": "Found it."})
    return f"It's always sunny in {city}!"


def main() -> None:
    require_api_key()

    agent = create_agent(
        model=make_model(),
        tools=[get_weather],
        system_prompt="You are a weather assistant.",
    )
    user_input = {"messages": [{"role": "user", "content": "Weather in San Francisco?"}]}

    # --- Mode: updates (which node did what) ---------------------------------
    print("=== stream_mode='updates' ===")
    for chunk in agent.stream(user_input, stream_mode="updates"):
        for node, update in chunk.items():
            desc = ""
            if isinstance(update, dict) and update.get("messages"):
                last = update["messages"][-1]
                desc = getattr(last, "content", "") or str(getattr(last, "tool_calls", ""))
            print(f"[{node}] {str(desc)[:100]}")

    # --- Mode: messages (token-by-token) -------------------------------------
    print("\n=== stream_mode='messages' (tokens) ===")
    for token, metadata in agent.stream(user_input, stream_mode="messages"):
        # metadata["langgraph_node"] tells you which node produced the token
        if token.content_blocks:
            for block in token.content_blocks:
                if block["type"] == "text":
                    print(block["text"], end="", flush=True)
    print()

    # --- Multiplex: custom + updates -----------------------------------------
    print("\n=== stream_mode=['custom', 'updates'] ===")
    for mode, chunk in agent.stream(user_input, stream_mode=["custom", "updates"]):
        if mode == "custom":
            print(f"[custom] {chunk}")
        else:
            print(f"[update] nodes: {list(chunk.keys())}")


if __name__ == "__main__":
    main()
