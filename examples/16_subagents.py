"""16 — Subagents: wrapping a compiled agent as a `@tool` to bound context.

COVERS:
    1. THE PROBLEM: run an MCP-heavy task inline and measure what it costs the
       parent's context.
    2. Building a subagent: its own model, its own tools, its own system prompt.
    3. Wrapping it as a `@tool` — the `delegate` function. A subagent is
       NOTHING MORE than a second `create_agent` graph called from inside a tool.
    4. INBOUND contract: fresh messages + an explicit typed context object
       (`context_schema`, see `examples/06_state_and_context.py`) — the
       subagent does NOT receive the parent's message history.
    5. OUTBOUND contract: three ways for a subagent to report back, each with
       a measured parent-context token cost and a real tradeoff.
    6. THE TRACE: the delegation boundary is one nested MLflow trace, not two
       correlated ones — printed live from this run, not just described.
    7. FAILURE MODE: what the parent sees when the subagent's own tool call
       raises, unhandled vs. wrapped in `ToolErrorMiddleware` (ties to spec
       C's tool-error/retry ordering rules).

WHY THIS MATTERS (the core claim, proven in numbers below):
    A subagent is not an architecture, a framework, or a product feature —
    it's a compiled graph you already know how to build, invoked from inside
    a tool. Wrapping it costs nothing on top of `create_agent`. What it BUYS
    you is real: everything the subagent does — every MCP call, every
    intermediate tool result — lives in the SUBAGENT's own messages list.
    Only the `delegate` tool's return value ever reaches the parent's
    checkpointed state. No framework hides this; the boundary is exactly
    the `delegate` function's `return` statement.

HAND-ROLLED, NOT `deepagents` (see ROADMAP.md item L): this file shows
DELIBERATELY every moving part — the reader should be able to explain what
crosses the parent/subagent boundary and why, not just import a decorator.

SPIKED BEFORE WRITING (specs/H_subagents_context.md §5):
    - Passing an explicit typed context object into a subagent invoked from
      inside a tool works cleanly: `runtime.context` inside the `delegate`
      tool IS the parent's own `context_schema` instance (from `ToolRuntime`,
      see `06_state_and_context.py`); forwarding it via
      `sub.ainvoke(..., context=parent_ctx)` requires no special threading —
      the subagent's OWN `context_schema` just needs to accept the same shape.
    - `delegate` is async throughout, consistent with spec G's MCP client
      (await-only) and spec A's async idiom. A sync `delegate` calling
      `sub.invoke(...)` also nests correctly in the trace, but async keeps
      one execution style end to end.

Docs: docs/context_management.md, examples/15_mcp.py, examples/06_state_and_context.py
"""

import asyncio
import sys
from dataclasses import dataclass

from langchain.agents import create_agent
from langchain.agents.middleware import ToolCallRequest, ToolErrorMiddleware
from langchain.agents.structured_output import ToolStrategy
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import ToolMessage
from langchain_core.messages.utils import count_tokens_approximately
from langchain_mcp_adapters.client import MultiServerMCPClient
from pydantic import BaseModel

from _shared import make_model, require_api_key

# --- Same local time server as examples/15_mcp.py: hermetic, no network ----
SERVERS = {
    "time": {
        "transport": "stdio",
        "command": sys.executable,
        "args": ["-m", "mcp_server_time", "--local-timezone=UTC"],
    }
}

TIMEZONES = ["America/New_York", "Europe/London", "Asia/Tokyo"]


# --- 4. Inbound contract: explicit typed context, NOT the parent's messages -
# The subagent gets a fresh `{"messages": [...]}` (see build_subagent below)
# plus whatever facts the parent chooses to hand over explicitly through its
# OWN context_schema. This is deliberate: the parent's full conversation
# (system prompt, unrelated turns, other tool results) never leaks into the
# subagent's context window, and the subagent's own bloat never leaks back
# until the `delegate` tool returns.
@dataclass
class DelegationContext:
    """Facts the parent shares on purpose — not its whole message history."""

    reference_time: str
    source_timezone: str


# --- 5c. One of the three outbound modes: structured output ------------------
class ConversionResult(BaseModel):
    """Typed conclusion a subagent can hand back instead of prose."""

    conversions: dict[str, str]
    note: str


# --- A tool that always fails, for section 7 (failure mode) -----------------
@tool
async def flaky_sub_tool(reason: str) -> str:
    """A tool that always raises (simulates a subagent's MCP call failing)."""
    raise ValueError(f"subagent tool call failed: {reason}")


def build_subagent(model, mcp_tools, *, structured: bool = False):
    """Build the subagent: its own model, its own tools, its own prompt.

    This is the whole trick. A subagent is a second `create_agent()` call.
    Nothing about it is special-cased for delegation — the ONLY thing that
    makes it a "subagent" is that nobody calls `.invoke()` on it directly;
    a `@tool` does, below.
    """
    kwargs = {}
    if structured:
        kwargs["response_format"] = ToolStrategy(
            ConversionResult, tool_message_content="Structured conversion captured."
        )
    return create_agent(
        model=model,
        tools=mcp_tools,
        system_prompt=(
            "Convert the reference time to the requested timezones using the "
            "convert_time tool. Be concise."
        ),
        context_schema=DelegationContext,
        **kwargs,
    )


async def get_mcp_tools():
    """Connect + discover once; see examples/15_mcp.py for why this is async
    and stateless (a fresh client/subprocess per call, no teardown needed).
    """
    client = MultiServerMCPClient(SERVERS)
    return await client.get_tools()


# =============================================================================
# 1. THE PROBLEM — do the MCP-heavy work INLINE and measure the damage.
# =============================================================================
async def run_naive_inline(model, mcp_tools) -> list:
    """The 'before': one agent, MCP tools bound directly, no delegation.

    Every intermediate `convert_time` result — the full JSON payload for
    EVERY timezone — lands in the parent's own messages list and stays there
    for the rest of the conversation.
    """
    agent = create_agent(model=model, tools=mcp_tools)
    task = f"Convert UTC 12:00 to {', '.join(TIMEZONES)} using convert_time, then summarize."
    result = await agent.ainvoke({"messages": [{"role": "user", "content": task}]})
    return result["messages"]


# =============================================================================
# 3. Wrap the subagent as a `@tool` — three outbound-contract variants (D3)
# =============================================================================
async def delegate_final_message(model, mcp_tools, task: str, ctx: DelegationContext) -> str:
    """Mode 1: return the subagent's own last AIMessage verbatim.

    Tradeoff: simplest, no extra model call. But the parent gets prose it
    has to interpret, and if the subagent's tool loop ends on a tool call
    (no trailing text) the parent gets nothing useful.
    """
    sub = build_subagent(model, mcp_tools)
    result = await sub.ainvoke({"messages": [{"role": "user", "content": task}]}, context=ctx)
    return result["messages"][-1].content


async def delegate_authored_summary(model, mcp_tools, task: str, ctx: DelegationContext) -> str:
    """Mode 2: an explicit distilling step before returning.

    Tradeoff: best compression, most control over what surfaces — but it
    costs a SEPARATE model call, and that call can drop a detail the parent
    actually needed. The failure mode is silent: nothing raises when the
    summary omits something; the parent just never finds out.
    """
    sub = build_subagent(model, mcp_tools)
    result = await sub.ainvoke({"messages": [{"role": "user", "content": task}]}, context=ctx)
    raw_answer = result["messages"][-1].content

    # The extra call: a plain model.invoke, NOT part of the subagent's own
    # graph/tool loop — this is what "costs an extra model call" means.
    distilled = await model.ainvoke(
        [
            {
                "role": "system",
                "content": "Compress the following into one short sentence for a "
                "caller who did not see the intermediate work.",
            },
            {"role": "user", "content": raw_answer},
        ]
    )
    return distilled.content


async def delegate_structured_output(model, mcp_tools, task: str, ctx: DelegationContext):
    """Mode 3: typed fields via `response_format` (ties to examples/04).

    Tradeoff: most robust for a programmatic parent — no prose to parse.
    Most setup (a schema), and a rigid schema can't express "I found
    something unexpected" the way free text can.
    """
    sub = build_subagent(model, mcp_tools, structured=True)
    result = await sub.ainvoke({"messages": [{"role": "user", "content": task}]}, context=ctx)
    return result["structured_response"]


# =============================================================================
# A real end-to-end delegate tool, used for the trace + failure-mode demos.
# =============================================================================
def make_delegate_tool(model, mcp_tools):
    """Build the `delegate` `@tool` — this IS all a subagent is.

    `model` is threaded in explicitly (rather than calling `make_model()`
    inside the closure) so tests/the smoke test can swap in a fake model
    without any monkeypatching.
    """

    @tool
    async def delegate(task: str, runtime: ToolRuntime) -> str:
        """Delegate a time-conversion task to a subagent; returns only its conclusion."""
        ctx: DelegationContext = runtime.context
        return await delegate_final_message(model, mcp_tools, task, ctx)

    return delegate


def make_flaky_delegate_tool(model):
    """A `delegate` whose subagent's OWN tool always raises — section 7."""

    @tool
    async def delegate(task: str) -> str:
        """Delegate a task to a subagent; returns only its conclusion."""
        sub = create_agent(model=model, tools=[flaky_sub_tool])
        result = await sub.ainvoke({"messages": [{"role": "user", "content": task}]})
        return result["messages"][-1].content

    return delegate


async def handle_delegate_error(exc: Exception, request: ToolCallRequest) -> str:
    return f"delegate failed ({type(exc).__name__}): {exc}"


async def main() -> None:
    require_api_key()
    model = make_model()
    mcp_tools = await get_mcp_tools()

    # --- 1. THE PROBLEM -----------------------------------------------------
    print("=== 1. The problem: MCP-heavy work done INLINE ===")
    naive_messages = await run_naive_inline(model, mcp_tools)
    naive_tokens = count_tokens_approximately(naive_messages)
    print(f"  parent transcript: {len(naive_messages)} messages, ~{naive_tokens} tokens")
    print("  every convert_time payload is now permanently in the parent's context.\n")

    # --- 4. Inbound contract -------------------------------------------------
    print("=== 4. Inbound: fresh messages + explicit typed context (no parent history) ===")
    ctx = DelegationContext(reference_time="12:00", source_timezone="UTC")
    task = f"Convert the reference time to {', '.join(TIMEZONES)}."
    print(f"  subagent sees ONLY: {{'messages': [user: {task!r}]}}, context={ctx}")
    print("  it never sees the naive run's messages above, or the parent's system prompt.\n")

    # --- 5. Outbound contract: three modes, each measured --------------------
    print("=== 5. Outbound: three modes, same task, parent-context token cost ===")

    final_msg = await delegate_final_message(model, mcp_tools, task, ctx)
    final_tm = ToolMessage(content=str(final_msg), tool_call_id="x", name="delegate")
    print(f"  [final message]    -> {count_tokens_approximately([final_tm])} tokens")
    print(f"      {final_msg!r}")

    summary_msg = await delegate_authored_summary(model, mcp_tools, task, ctx)
    summary_tm = ToolMessage(content=str(summary_msg), tool_call_id="x", name="delegate")
    print(f"  [authored summary] -> {count_tokens_approximately([summary_tm])} tokens (+1 extra model call)")
    print(f"      {summary_msg!r}")

    structured = await delegate_structured_output(model, mcp_tools, task, ctx)
    structured_tm = ToolMessage(content=str(structured), tool_call_id="x", name="delegate")
    print(f"  [structured output] -> {count_tokens_approximately([structured_tm])} tokens")
    print(f"      {structured!r}")
    print(
        "\n  Tradeoffs: final message is free but unstructured; authored summary "
        "compresses best but can silently drop details and costs a call; "
        "structured output is the most robust for a programmatic parent but "
        "can't express an unexpected finding outside its schema.\n"
    )

    # --- 6. THE TRACE: printed LIVE from this run's own MLflow trace --------
    print("=== 6. The trace: one nested run, not two correlated ones ===")
    delegate_tool = make_delegate_tool(model, mcp_tools)
    parent = create_agent(
        model=model, tools=[delegate_tool], context_schema=DelegationContext
    )
    await parent.ainvoke(
        {"messages": [{"role": "user", "content": task}]}, context=ctx
    )
    import mlflow

    mlflow.flush_trace_async_logging(terminate=False)
    traces = mlflow.search_traces(return_type="list", max_results=1)
    if traces:
        depth = {}
        for span in traces[0].data.spans:
            depth[span.span_id] = 0 if span.parent_id is None else depth.get(span.parent_id, 0) + 1
        for span in traces[0].data.spans:
            print(f"  {'  ' * depth[span.span_id]}{span.name} [{span.span_type}]")
    print(
        "  Everything nested UNDER `delegate [TOOL]` is the subagent's entire "
        "run — MCP calls included — and none of it entered the parent's own "
        "messages list. One trace, correctly nested; not two correlated traces.\n"
    )

    # --- 7. Failure mode -------------------------------------------------------
    print("=== 7. Failure mode: subagent's tool raises, unhandled ===")
    unhandled_parent = create_agent(model=make_model(), tools=[make_flaky_delegate_tool(make_model())])
    try:
        await unhandled_parent.ainvoke(
            {"messages": [{"role": "user", "content": "please delegate"}]}
        )
    except ValueError as exc:
        print(f"  UNHANDLED: the exception propagates all the way to the caller: {exc!r}")
        print(
            "  create_agent does NOT catch tool exceptions by default (spec C) — "
            "a subagent's unhandled tool error crashes the PARENT's run too, "
            "with no ToolMessage explaining why."
        )

    print("\n=== 7b. Same failure, PARENT wraps `delegate` in ToolErrorMiddleware ===")
    handled_parent = create_agent(
        model=make_model(),
        tools=[make_flaky_delegate_tool(make_model())],
        middleware=[ToolErrorMiddleware(aon_error=handle_delegate_error)],
    )
    result = await handled_parent.ainvoke(
        {"messages": [{"role": "user", "content": "please delegate"}]}
    )
    for msg in result["messages"]:
        msg.pretty_print()
    print(
        "  Wrapping `delegate` itself (an ordinary tool, from the parent's point "
        "of view) with ToolErrorMiddleware turns the subagent's crash into a "
        "normal ToolMessage — the parent's model gets a chance to respond."
    )


if __name__ == "__main__":
    asyncio.run(main())
