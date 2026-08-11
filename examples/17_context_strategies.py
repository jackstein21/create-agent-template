"""17 — Four ways to manage context growth, benchmarked against ONE MCP task.

COVERS:
    Same MCP-heavy task (many `convert_time` calls against the real local
    time server — see examples/15_mcp.py), run under four strategies:

        1. Naive           — no management; everything accumulates.
        2. Context editing  — `ContextEditingMiddleware(edits=[ClearToolUsesEdit(...)])`.
        3. Tool selection   — `LLMToolSelectorMiddleware(max_tools=...)`.
        4. Subagent         — delegation from examples/16_subagents.py.

    One printed comparison table: approximate tokens, message count,
    tool-definition tokens, and model calls per strategy — measured with
    `count_tokens_approximately` (see the GOTCHA below for why).

GOTCHA — usage_metadata is NOT available offline:
    `AIMessage.usage_metadata` is `None` when the model is a
    `FakeMessagesListChatModel`, and MLflow's `CHAT_MODEL` spans carry no
    token attributes for a fake model either. A token-based benchmark
    CANNOT run in the smoke test using real usage data. `count_tokens_approximately`
    (from `langchain_core.messages.utils`) is deterministic, needs no API key,
    and — not just a fallback — is the SAME counter `ContextEditingMiddleware`
    uses internally (`token_count_method="approximate"`), so these numbers are
    consistent with what the middleware itself uses to decide when to fire.
    It also accepts `tools=`, which is the only way to see tool-DEFINITION
    overhead — the thing `LLMToolSelectorMiddleware` attacks and that
    `usage_metadata` would never show you either.

GOTCHA — ContextEditingMiddleware does NOT shrink the persisted transcript:
    `ClearToolUsesEdit.apply()` runs on a `deepcopy` of `request.messages`
    inside `wrap_model_call`, and the edited copy is only used for THAT
    model call (`handler(request.override(messages=edited_messages))`). It
    never writes back into the graph's checkpointed state. Verified: running
    the SAME task with and without `ContextEditingMiddleware` produces
    IDENTICAL `len(result["messages"])` and identical
    `count_tokens_approximately(result["messages"])` — the persisted
    transcript is untouched. What actually shrinks is what gets SENT to the
    model on the next call. This file measures that (captured with a small
    `wrap_model_call` spy placed innermost — see `make_spy()` below) and
    reports it separately from the persisted-transcript size, because
    conflating the two would misrepresent what this middleware does.

GOTCHA — LLMToolSelectorMiddleware re-selects on EVERY model call, not once:
    Its `wrap_model_call` hook fires before every model turn, which means
    it makes an EXTRA model call (the selection call) EVERY turn, not just
    at the start of the conversation. Verified below: a 15-turn task makes
    30 model calls under tool selection, not 15 — double the cost of the
    other three strategies. This is a real tradeoff the middleware's own
    docstring doesn't foreground.

Docs: docs/context_management.md, examples/16_subagents.py, examples/15_mcp.py
"""

import asyncio
import sys

from langchain.agents import create_agent
from langchain.agents.middleware import (
    ClearToolUsesEdit,
    ContextEditingMiddleware,
    LLMToolSelectorMiddleware,
    ModelRequest,
    wrap_model_call,
)
from langchain.tools import tool
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.messages.utils import count_tokens_approximately
from langchain_mcp_adapters.client import MultiServerMCPClient

from _shared import make_model, require_api_key

# --- Same local time server as examples/15_mcp.py and examples/16_subagents.py
SERVERS = {
    "time": {
        "transport": "stdio",
        "command": sys.executable,
        "args": ["-m", "mcp_server_time", "--local-timezone=UTC"],
    }
}

# Bloat via MANY repeated MCP calls (spec H finding 5): each convert_time
# result is only ~100s of bytes, so a realistic-looking transcript needs
# many of them, not one huge payload. Uses the real server throughout.
TIMEZONES = [
    "America/New_York", "America/Los_Angeles", "America/Chicago", "America/Denver",
    "Europe/London", "Europe/Paris", "Europe/Berlin", "Europe/Moscow",
    "Asia/Tokyo", "Asia/Shanghai", "Asia/Kolkata", "Asia/Dubai",
    "Australia/Sydney", "Pacific/Auckland",
]

TASK = {
    "messages": [
        {
            "role": "user",
            "content": "Convert UTC 12:00 to all of these timezones, then summarize.",
        }
    ]
}


# --- Decorative tools, for the tool-selection strategy only -----------------
# LLMToolSelectorMiddleware's whole premise is "an agent with MANY tools
# available" (its own docstring). The time server alone only has 2 tools,
# which understates the definition-token savings — these 4 stand in for
# "the rest of a real agent's toolbelt" and are never called.
@tool
def lookup_weather(city: str) -> str:
    """Look up the current weather for a city. (decorative — unused here)"""
    return "sunny"


@tool
def search_docs(query: str) -> str:
    """Search internal documentation. (decorative — unused here)"""
    return "no results"


@tool
def send_email(to: str, body: str) -> str:
    """Send an email. (decorative — unused here)"""
    return "sent"


@tool
def create_ticket(title: str) -> str:
    """Create a support ticket. (decorative — unused here)"""
    return "created"


DECORATIVE_TOOLS = [lookup_weather, search_docs, send_email, create_ticket]


async def get_mcp_tools():
    client = MultiServerMCPClient(SERVERS)
    return await client.get_tools()


def real_turns() -> list[AIMessage]:
    """The scripted 'real' conversation: one convert_time call per timezone,
    then a final free-text summary. Shared by every strategy so the
    underlying task is identical across all four.
    """
    turns = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "convert_time",
                    "args": {"source_timezone": "UTC", "time": "12:00", "target_timezone": tz},
                    "id": f"t{i}",
                }
            ],
        )
        for i, tz in enumerate(TIMEZONES)
    ]
    turns.append(AIMessage(content="Here are all the conversions."))
    return turns


class ModelCallCounter(BaseCallbackHandler):
    """Counts EVERY model call reached during one `.ainvoke()`, including
    ones that bypass the `wrap_model_call` handler chain entirely — e.g.
    `LLMToolSelectorMiddleware`'s internal selection call, which invokes the
    model directly rather than via `handler(request)`. Verified: a
    `wrap_model_call` spy under-counts tool selection's calls (it never sees
    the selection call); this callback-based counter does not, because
    LangChain's callback propagation reaches it regardless of which code
    path invoked the model. This is what actually measures "model calls" in
    the table below, rather than assuming a fixed count from the scripted
    task shape.
    """

    def __init__(self):
        self.count = 0

    def on_chat_model_start(self, serialized, messages, **kwargs):
        self.count += 1


def make_spy():
    """A `wrap_model_call` probe that records the LAST request actually sent
    to the model — i.e. AFTER any other middleware (context editing, tool
    selection) has edited it. Must be placed LAST in `middleware=[...]` to
    be innermost (see CLAUDE.md's middleware-ordering gotcha): the last
    entry is closest to the model, so it sees the final, edited request.
    """
    captured: dict = {}

    @wrap_model_call
    async def spy(request: ModelRequest, handler):
        captured["messages"] = list(request.messages)
        captured["tools"] = list(request.tools)
        return await handler(request)

    return captured, spy


# =============================================================================
# Strategy 1: naive — no management at all.
# =============================================================================
async def run_naive(model, mcp_tools):
    captured, spy = make_spy()
    agent = create_agent(model=model, tools=mcp_tools, middleware=[spy])
    counter = ModelCallCounter()
    result = await agent.ainvoke(TASK, config={"callbacks": [counter]})
    return result, captured, counter.count


# =============================================================================
# Strategy 2: context editing — prune old tool results (transiently; see
# the module docstring's gotcha).
# =============================================================================
async def run_context_editing(model, mcp_tools):
    captured, spy = make_spy()
    agent = create_agent(
        model=model,
        tools=mcp_tools,
        middleware=[
            ContextEditingMiddleware(edits=[ClearToolUsesEdit(trigger=500, keep=2)]),
            spy,  # innermost: sees the post-edit request
        ],
    )
    counter = ModelCallCounter()
    result = await agent.ainvoke(TASK, config={"callbacks": [counter]})
    return result, captured, counter.count


# =============================================================================
# Strategy 3: tool selection — attacks tool-DEFINITION overhead, not history.
# =============================================================================
async def run_tool_selection(model, mcp_tools):
    """`model` must be scripted to answer a `ToolSelectionResponse` tool call
    BEFORE each real turn (see build_tool_selection_responses below) — the
    middleware reselects every turn (see the module docstring's gotcha).
    """
    all_tools = [*mcp_tools, *DECORATIVE_TOOLS]
    captured, spy = make_spy()
    agent = create_agent(
        model=model,
        tools=all_tools,
        middleware=[
            LLMToolSelectorMiddleware(max_tools=1, always_include=["convert_time"]),
            spy,  # innermost: sees the post-selection (filtered) tool list
        ],
    )
    counter = ModelCallCounter()
    result = await agent.ainvoke(TASK, config={"callbacks": [counter]})
    return result, captured, all_tools, counter.count


def build_tool_selection_responses() -> list[AIMessage]:
    """Interleave a selection response before each real turn."""
    responses = []
    for i, turn in enumerate(real_turns()):
        responses.append(
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "ToolSelectionResponse",
                        "args": {"tools": ["get_current_time"]},
                        "id": f"sel{i}",
                    }
                ],
            )
        )
        responses.append(turn)
    return responses


# =============================================================================
# Strategy 4: subagent — delegation prevents the history from ever existing
# in the parent. See examples/16_subagents.py for the full treatment.
# =============================================================================
async def run_subagent(parent_model, subagent_model, mcp_tools):
    """GOTCHA (discovered building this benchmark): callback config
    propagates AMBIENTLY across separate, independently-invoked graphs when
    one is called from inside the other's execution (e.g. from inside a
    `@tool`) -- NOT only when explicitly threaded through `config=`. This is
    the SAME mechanism that makes the trace nest automatically (see
    docs/context_management.md §2) -- MLflow's autolog callback rides the
    same ambient propagation. The practical consequence here: a
    `ModelCallCounter` attached to the PARENT's `ainvoke(config=...)` also
    counts every model call the subagent makes underneath it, even though
    the subagent's own `ainvoke()` was never explicitly given that config.
    Verified: `parent_counter.count` came back as 17 (2 parent + 15
    subagent), not 2. The subagent's OWN counter (explicitly attached to
    ITS `ainvoke`) is unaffected by this and correctly counts only its own
    15 calls -- so "parent-only" is recovered by subtraction, not by
    assuming the parent counter is isolated.
    """
    sub_agent = create_agent(
        model=subagent_model, tools=mcp_tools, system_prompt="Convert times as asked."
    )
    sub_counter = ModelCallCounter()

    @tool
    async def delegate(task: str) -> str:
        """Delegate a time-conversion task to a subagent; returns only its conclusion."""
        result = await sub_agent.ainvoke(
            {"messages": [{"role": "user", "content": task}]},
            config={"callbacks": [sub_counter]},
        )
        return result["messages"][-1].content

    captured, spy = make_spy()
    agent = create_agent(model=parent_model, tools=[delegate], middleware=[spy])
    parent_and_descendants_counter = ModelCallCounter()
    result = await agent.ainvoke(TASK, config={"callbacks": [parent_and_descendants_counter]})

    total_calls = parent_and_descendants_counter.count
    parent_only_calls = total_calls - sub_counter.count
    return result, captured, parent_only_calls, sub_counter.count


def tool_def_tokens(tools) -> int:
    """Tool-definition overhead alone (no messages) — see the module
    docstring on why `count_tokens_approximately(tools=...)` matters.
    """
    return count_tokens_approximately([], tools=tools)


async def run_benchmark(make_naive_model, make_ctx_edit_model, make_tool_select_model, make_subagent_models):
    """Run all four strategies and return a list of result rows.

    Model FACTORIES (not instances) are passed in because each strategy
    needs its OWN freshly-scripted `FakeMessagesListChatModel` (or its own
    real `ChatAnthropic` instance) — reusing one model/response queue across
    strategies would desync the script.
    """
    mcp_tools = await get_mcp_tools()
    rows = []

    naive_result, naive_cap, naive_calls = await run_naive(make_naive_model(), mcp_tools)
    rows.append(
        {
            "strategy": "naive",
            "persisted_tokens": count_tokens_approximately(naive_result["messages"]),
            "sent_tokens": count_tokens_approximately(naive_cap["messages"]),
            "messages": len(naive_result["messages"]),
            "tool_def_tokens": tool_def_tokens(naive_cap["tools"]),
            "model_calls": naive_calls,
        }
    )

    ce_result, ce_cap, ce_calls = await run_context_editing(make_ctx_edit_model(), mcp_tools)
    rows.append(
        {
            "strategy": "context editing",
            "persisted_tokens": count_tokens_approximately(ce_result["messages"]),
            "sent_tokens": count_tokens_approximately(ce_cap["messages"]),
            "messages": len(ce_result["messages"]),
            "tool_def_tokens": tool_def_tokens(ce_cap["tools"]),
            "model_calls": ce_calls,
        }
    )

    ts_result, ts_cap, all_tools, ts_calls = await run_tool_selection(make_tool_select_model(), mcp_tools)
    rows.append(
        {
            "strategy": "tool selection",
            "persisted_tokens": count_tokens_approximately(ts_result["messages"]),
            "sent_tokens": count_tokens_approximately(ts_cap["messages"]),
            "messages": len(ts_result["messages"]),
            "tool_def_tokens": tool_def_tokens(ts_cap["tools"]),
            "model_calls": ts_calls,  # measured -- see the re-selects-every-turn gotcha
            "full_tool_def_tokens": tool_def_tokens(all_tools),  # for comparison
        }
    )

    parent_model, subagent_model = make_subagent_models()
    sub_result, sub_cap, sub_parent_calls, sub_internal_calls = await run_subagent(
        parent_model, subagent_model, mcp_tools
    )
    rows.append(
        {
            "strategy": "subagent",
            "persisted_tokens": count_tokens_approximately(sub_result["messages"]),
            "sent_tokens": count_tokens_approximately(sub_cap["messages"]),
            "messages": len(sub_result["messages"]),
            "tool_def_tokens": tool_def_tokens(sub_cap["tools"]),
            "model_calls": f"{sub_parent_calls} (parent) / {sub_parent_calls + sub_internal_calls} (total, incl. subagent)",
        }
    )

    return rows


def print_table(rows: list[dict]) -> None:
    header = f"{'strategy':<18} {'persisted':>10} {'sent-to-model':>14} {'messages':>9} {'tool-def':>9} {'model calls':>28}"
    print(header)
    print("-" * len(header))
    for row in rows:
        print(
            f"{row['strategy']:<18} {row['persisted_tokens']:>10} {row['sent_tokens']:>14} "
            f"{row['messages']:>9} {row['tool_def_tokens']:>9} {str(row['model_calls']):>28}"
        )
    naive_persisted = rows[0]["persisted_tokens"]
    subagent_persisted = rows[-1]["persisted_tokens"]
    reduction = 1 - subagent_persisted / naive_persisted
    print(
        f"\nsubagent delegation: {reduction:.1%} smaller persisted parent transcript "
        f"than naive ({naive_persisted} -> {subagent_persisted} tokens)."
    )
    full_def = rows[2].get("full_tool_def_tokens")
    if full_def:
        selected_def = rows[2]["tool_def_tokens"]
        print(
            f"tool selection: tool-definition tokens {full_def} -> {selected_def} "
            f"({1 - selected_def / full_def:.1%} smaller) — a DIFFERENT axis than history."
        )
    print(
        "\nThese are NOT mutually exclusive — they attack different problems:\n"
        "  - tool selection reduces TOOL-DEFINITION overhead (every turn, every tool)\n"
        "  - context editing prunes HISTORY sent to the model on later turns\n"
        "    (but never shrinks the persisted transcript itself)\n"
        "  - subagents prevent the history from ever entering the parent at all\n"
        "  - summarization (not shown here) compresses history that already exists\n"
        "Reach for tool selection when you have many tools; context editing when a\n"
        "single long-running conversation accumulates bulky tool results; a subagent\n"
        "when a whole SUB-TASK is bulky and self-contained."
    )


async def main() -> None:
    require_api_key()

    def make_real_model():
        return make_model()

    rows = await run_benchmark(
        make_naive_model=make_real_model,
        make_ctx_edit_model=make_real_model,
        make_tool_select_model=make_real_model,
        make_subagent_models=lambda: (make_real_model(), make_real_model()),
    )
    print_table(rows)


if __name__ == "__main__":
    asyncio.run(main())
