"""15 — MCP: connecting create_agent to a real Model Context Protocol server.

COVERS:
    1. What MCP is, in two lines, and why the client is async-only.
    2. Connect + discover tools from a local MCP server (`SERVERS`, `get_tools()`).
    3. MCP tools passed straight into `create_agent(tools=...)` — the headline:
       they are just tools.
    4. GOTCHA: MCP tool results are content blocks, not strings.
    5. `tool_interceptors` (MCP-client-scoped) vs. `wrap_tool_call` middleware
       (agent-scoped) — the same "log every tool call" concern implemented
       both ways, and why they see different things.
    6. Trace note: MCP tool calls show up as ordinary TOOL spans — no
       transport hop visible.

WHAT MCP IS, IN TWO LINES:
    The Model Context Protocol is a standard client/server RPC for exposing
    tools/prompts/resources to a model host. `langchain-mcp-adapters` turns
    whatever a server exposes into ordinary LangChain `BaseTool` objects, so
    `create_agent` never has to know MCP exists.

WHY THIS EXAMPLE IS ASYNC TOP TO BOTTOM:
    `MultiServerMCPClient` has no sync method at all — `get_tools()` and MCP
    tool execution are `await`-only in `langchain-mcp-adapters` (there is no
    sync fallback). This repo's async idiom (async tools, `ainvoke`, async
    middleware hooks — see the async example/guide once added) applies here
    unconditionally: MCP is the one case where async isn't a choice.

NOT COVERED HERE (see docs/mcp_guide.md for why):
    Prompts and resources (`get_prompt`/`get_resources`) — the time server
    below is tools-only and raises `Method not found` for both; faking
    support for them would teach something that isn't real. Remote
    transports (`http`/`sse`) — need a hosted server, documented instead.

Docs: docs/mcp_guide.md, https://docs.langchain.com/oss/python/langchain/mcp
"""

import asyncio
import sys
from typing import Any, Callable

from langchain.agents import create_agent
from langchain.agents.middleware import ToolCallRequest, wrap_tool_call
from langchain.tools import tool
from langchain_mcp_adapters.client import MultiServerMCPClient

from _shared import make_model, require_api_key

# --- 2. Connect + discover ---------------------------------------------------
# Launched via `sys.executable -m mcp_server_time` (NOT `uvx`) so the example
# is hermetic: no network at run time, no separate install step, and safe to
# run inside the smoke test. `mcp-server-time` is a core dependency (see
# pyproject.toml), not something readers need to install separately.
#
# Stateless is the default here: MultiServerMCPClient opens and tears down
# its own ClientSession — and, for a stdio transport, its own subprocess —
# on every `get_tools()` call. There is no `.close()`/`.aclose()` to call
# afterward (verified: `dir(MultiServerMCPClient)` exposes only `get_prompt`,
# `get_resources`, `get_server_info`, `get_tools`, `session` — no teardown
# method — and a subprocess check after `get_tools()` confirmed zero leaked
# `mcp_server_time` processes). If you need state to persist ACROSS calls
# (e.g. a server with session-scoped context), use
# `async with client.session("time") as session:` instead — see
# docs/mcp_guide.md.
SERVERS = {
    "time": {
        "transport": "stdio",
        "command": sys.executable,
        "args": ["-m", "mcp_server_time", "--local-timezone=UTC"],
    }
}


# --- A local tool, for the content-blocks comparison in section 4 -----------
@tool
def get_weather(city: str) -> str:
    """Get the current weather for a city."""
    return f"Sunny in {city}."


# --- 5a. tool_interceptors: per-MCP-client, transport-level concerns --------
def make_tool_interceptor() -> tuple[list[str], Callable]:
    """Build an MCP `tool_interceptor` that logs every call THIS CLIENT makes.

    Right for: auth headers, retries, redaction — transport concerns that
    apply to this MCP client regardless of which agent (or non-agent caller)
    uses it. Sees ONLY calls routed through this client's own servers — a
    local tool the agent also has access to is invisible to it.
    """
    calls: list[str] = []

    async def interceptor(request, handler):
        calls.append(request.name)
        return await handler(request)

    return calls, interceptor


# --- 5b. wrap_tool_call middleware: per-agent, ALL tools, has agent state ---
def make_logging_middleware():
    """Build agent-level middleware that logs every tool call — MCP or local.

    Right for: approval, limits, policy — agent concerns with access to
    graph state/runtime. Sees every tool call the AGENT makes, not just the
    ones bound to one MCP server.
    """
    calls: list[str] = []

    @wrap_tool_call
    async def log_tool_calls(request: ToolCallRequest, handler: Callable):
        calls.append(request.tool_call["name"])
        return await handler(request)

    return calls, log_tool_calls


# --- Reusable builder: connect, discover, wire up interceptor + middleware --
async def build_agent(model: Any):
    """Connect to the time server, discover its tools, and build the agent.

    Split out from main() (rather than inlined) so scripts/smoke_test.py can
    call this with a scripted fake model — discovery against the REAL local
    subprocess, tool binding, and the interceptor/middleware wiring are all
    exercised fully offline (the time server needs no network and no API
    key; only the model is faked).
    """
    interceptor_calls, interceptor = make_tool_interceptor()
    middleware_calls, logging_middleware = make_logging_middleware()

    client = MultiServerMCPClient(SERVERS, tool_interceptors=[interceptor])
    mcp_tools = await client.get_tools()  # await-only — see module docstring

    agent = create_agent(
        model=model,
        tools=[get_weather, *mcp_tools],
        middleware=[logging_middleware],
    )
    return agent, mcp_tools, interceptor_calls, middleware_calls


async def main() -> None:
    require_api_key()

    agent, mcp_tools, interceptor_calls, middleware_calls = await build_agent(make_model())

    # --- 2. What got discovered ------------------------------------------
    print("=== Discovered MCP tools (server: time) ===")
    for t in mcp_tools:
        print(f"  {t.name}: {t.description}")
        print(f"    args: {t.args}")

    # --- 3. MCP tools are just tools ---------------------------------------
    print("\n=== Agent call using the MCP tool (get_current_time) ===")
    result = await agent.ainvoke(
        {"messages": [{"role": "user", "content": "What time is it right now in UTC?"}]}
    )
    for msg in result["messages"]:
        msg.pretty_print()

    # --- 4. GOTCHA: content blocks, not strings ----------------------------
    print("\n=== GOTCHA: MCP tool results are content blocks, not strings ===")
    local_result = get_weather.invoke({"city": "SF"})
    time_tool = next(t for t in mcp_tools if t.name == "get_current_time")
    mcp_result = await time_tool.ainvoke({"timezone": "UTC"})
    print(f"  local tool  get_weather(...)      -> {local_result!r}")
    print(f"    type: {type(local_result).__name__}")
    print(f"  MCP tool    get_current_time(...) -> {mcp_result!r}")
    print(f"    type: {type(mcp_result).__name__}")
    print(
        "  Anything downstream that does `result.startswith(...)` or\n"
        "  `json.loads(result)` on a tool's return value breaks the moment\n"
        "  that tool turns out to be an MCP tool — it returns a LIST of\n"
        "  content blocks (`[{'type': 'text', 'text': ...}]`), not a string."
    )

    # --- 5. interceptor vs. middleware, side by side -----------------------
    print("\n=== Agent call using the LOCAL tool (get_weather) ===")
    await agent.ainvoke(
        {"messages": [{"role": "user", "content": "What's the weather in Lisbon?"}]}
    )

    print("\n=== tool_interceptors vs. middleware: who saw what ===")
    print(f"  tool_interceptor (MCP-client-scoped):     {interceptor_calls}")
    print(f"  wrap_tool_call middleware (agent-scoped): {middleware_calls}")
    print(
        "  The interceptor only ever sees calls to ITS server (get_current_time).\n"
        "  The middleware sees every tool call the agent makes — MCP and local\n"
        "  alike — because it operates at the agent/graph level, not the\n"
        "  transport level. Use the interceptor for transport concerns (auth,\n"
        "  retries, redaction); use middleware for agent concerns (approval,\n"
        "  limits, policy) or anything that needs graph state."
    )

    # --- 6. Trace note -------------------------------------------------------
    print(
        "\nNote: MCP tool calls trace as ordinary TOOL spans in MLflow — no\n"
        "transport hop is visible. An MCP tool is indistinguishable from a\n"
        "local tool in the trace. See docs/mcp_guide.md."
    )


if __name__ == "__main__":
    asyncio.run(main())
