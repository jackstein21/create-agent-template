"""11 — Async mechanics: async tools, `ainvoke`, and async middleware hooks.

COVERS:
    1. `async def` tools via `@tool` — the thing you reach for first.
    2. `await agent.ainvoke(...)` — same transcript shape as sync `.invoke()`.
    3. Async middleware hooks — specifically `ToolErrorMiddleware(aon_error=...)`.
       `aon_error` is a SEPARATE constructor kwarg from `on_error`, not a variant
       LangChain infers because you happened to call `ainvoke`. Confirmed via
       `inspect.signature(ToolErrorMiddleware.__init__)`:
           (on_error=None, *, aon_error=None, tools=None)
       The sync execution path only ever calls `on_error`; a middleware
       configured with `aon_error` alone raises if you run it with plain
       `.invoke()` (there is no sync fallback — an async handler can't be
       awaited on the sync path).
    4. What this does NOT buy you (see below).

THE RULE (full case in docs/async_guide.md):
    Reach for async when: tools are I/O-bound, you're fanning out across
    independent runs, you're inside an event-loop host (FastAPI, etc.), or
    you're using MCP (whose client is `await`-only). Sync is fine otherwise.

WHAT THIS FILE DELIBERATELY DOES NOT COVER:
    Whether async makes TOOL CALLS run in parallel. It doesn't need to —
    plain sync `.invoke()` ALREADY runs multiple tool calls from one AI turn
    concurrently, via a threadpool. That is finding 5 in specs/A_async.md and
    it is the reason example 12 exists: see examples/12_concurrency.py for the
    measured numbers and an honest account of what async actually buys you
    (fan-out across runs, a non-blocking event loop) versus what you already
    had for free.

Docs: docs/async_guide.md, https://docs.langchain.com/oss/python/langchain/agents
"""

import asyncio

from langchain.agents import create_agent
from langchain.agents.middleware import ToolCallRequest, ToolErrorMiddleware
from langchain.tools import tool

from _shared import make_model, require_api_key


# --- 1. async def tool --------------------------------------------------------
# Identical @tool decorator to the sync tools in 02_tools.py — the model-facing
# schema (name, description, args) is unaffected by sync vs async. The only
# difference is `async def` + `await` in the body.
@tool
async def get_weather(city: str) -> str:
    """Get the current weather for a city."""
    await asyncio.sleep(0.1)  # stand-in for a real async HTTP call
    return f"Sunny in {city}."


# --- A tool that fails, to exercise async error handling below --------------
@tool
async def flaky_lookup(query: str) -> str:
    """Look up an account record. (Simulated: always fails.)"""
    await asyncio.sleep(0.05)
    raise ValueError(f"no record matching {query!r}")


# --- 3. Async middleware hook: ToolErrorMiddleware(aon_error=...) -----------
# See the module docstring — `aon_error` is its own kwarg, used on the async
# execution path (agent.ainvoke / astream). It receives the same
# (exception, ToolCallRequest) signature as `on_error`, just as an async def.
async def handle_lookup_error(exc: Exception, request: ToolCallRequest) -> str:
    tool_name = request.tool_call["name"]
    return f"`{tool_name}` failed ({type(exc).__name__}); tell the user to double-check the query."


async def main() -> None:
    require_api_key()

    agent = create_agent(
        model=make_model(),
        tools=[get_weather, flaky_lookup],
        system_prompt="You are a helpful assistant. Prefer tools over guessing.",
        middleware=[ToolErrorMiddleware(aon_error=handle_lookup_error)],
    )

    # --- 2. ainvoke — same transcript shape as sync invoke() -----------------
    print("=== await agent.ainvoke(...) ===")
    result = await agent.ainvoke(
        {"messages": [{"role": "user", "content": "What's the weather in Lisbon?"}]}
    )
    for msg in result["messages"]:
        msg.pretty_print()

    # --- Async error handling in action --------------------------------------
    print("\n=== aon_error handling a failing async tool ===")
    result = await agent.ainvoke(
        {"messages": [{"role": "user", "content": "Look up account record 'acct-404' for me."}]}
    )
    for msg in result["messages"]:
        msg.pretty_print()

    # --- 4. What this does NOT buy you ---------------------------------------
    print(
        "\nNote: nothing above made tool calls run any faster. Sync `.invoke()` "
        "already parallelizes multiple tool calls from one AI turn via a "
        "threadpool — see examples/12_concurrency.py for the measured proof "
        "and what async actually buys you."
    )


if __name__ == "__main__":
    asyncio.run(main())
