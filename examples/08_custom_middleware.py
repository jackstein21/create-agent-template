"""08 — Writing your OWN middleware (the `middleware` kwarg, part 2).

COVERS:
    Decorator middleware : @before_agent, @before_model, @after_model,
                           @after_agent, @wrap_model_call, @wrap_tool_call,
                           @dynamic_prompt (see 03), @hook_config for jumps
    Class middleware     : subclass AgentMiddleware for multi-hook +
                           middleware-owned state/tools
    ModelRequest.override() — swap model/tools/messages for one call
    jump_to              — short-circuit the loop ("end" | "tools" | "model")

WHEN TO USE WHICH HOOK:
    before/after_agent : once per invoke — setup / teardown
    before/after_model : every model call — trim, validate, count, guard
    wrap_model_call    : intercept request+response — retries, fallbacks,
                         dynamic model selection, response rewriting
    wrap_tool_call     : intercept tool exec — auth checks, caching, tracing

    Manual tracing      : mlflow.start_span / update_current_trace inside a
                         hook, and WHY you usually don't need them (autolog
                         already traces every hook — see section 6 below)

Docs: https://docs.langchain.com/oss/python/langchain/middleware
"""

import os
import time
from typing import Any, Callable

import mlflow
from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    ModelRequest,
    ModelResponse,
    ToolCallRequest,
    after_model,
    before_model,
    hook_config,
    wrap_model_call,
    wrap_tool_call,
)
from langchain.messages import ToolMessage
from langgraph.runtime import Runtime

from _shared import make_model, require_api_key

# Matches _shared.setup_tracing()'s opt-out so this section is inert (and the
# example still runs cleanly) when MLFLOW_TRACING=0.
_TRACING_ENABLED = os.getenv("MLFLOW_TRACING", "1") != "0"


def get_secret_number() -> int:
    """Return the secret number."""
    return 41


# --- 1. Node-style decorator: observe / mutate state -------------------------
@before_model
def log_model_call(state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
    print(f"  [before_model] {len(state['messages'])} messages in context")
    return None  # no state change


# --- 2. Guardrail with a jump: end the run early -----------------------------
@after_model
@hook_config(can_jump_to=["end"])
def stop_if_blocked(state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
    last = state["messages"][-1]
    if isinstance(last.content, str) and "BLOCKED" in last.content:
        return {"jump_to": "end"}  # skip tools, finish now
    return None


# --- 3. Wrap-style decorator: time every model call --------------------------
@wrap_model_call
def time_model_call(
    request: ModelRequest,
    handler: Callable[[ModelRequest], ModelResponse],
) -> ModelResponse:
    t0 = time.perf_counter()
    response = handler(request)  # you decide if/when/how often this runs
    print(f"  [wrap_model_call] model call took {time.perf_counter() - t0:.2f}s")
    return response


# --- 4. Wrap-style decorator: intercept tool calls ---------------------------
@wrap_tool_call
def audit_tool_calls(
    request: ToolCallRequest,
    handler: Callable[[ToolCallRequest], ToolMessage],
):
    name = request.tool_call["name"]
    print(f"  [wrap_tool_call] executing {name} with {request.tool_call['args']}")
    result = handler(request)
    # You could rewrite `result`, short-circuit without calling handler(),
    # or return your own ToolMessage entirely.
    return result


# --- 5. Class-based middleware: multiple hooks + request.override() ----------
class BudgetAwareMiddleware(AgentMiddleware):
    """After N model calls, downgrade to a cheaper model for the rest of the run.

    Demonstrates request.override(): per-call replacement of model / tools /
    messages / system_prompt without touching the agent definition.
    """

    def __init__(self, cheap_model: str = "claude-haiku-4-5", after_calls: int = 3):
        super().__init__()
        self._cheap = make_model().__class__(model=cheap_model)
        self._after = after_calls
        self._calls = 0

    def wrap_model_call(self, request: ModelRequest, handler):
        self._calls += 1
        if self._calls > self._after:
            request = request.override(model=self._cheap)
            print(f"  [BudgetAware] call {self._calls}: downgraded model")
        return handler(request)


# --- 6. Manual spans & trace tags from inside a hook -------------------------
# FINDING (measured against mlflow 3.15.1, no API key needed): autolog
# already traces every middleware hook with ZERO manual instrumentation —
# `MessageCountGuardrail.before_model [CHAIN]` shows up in the span tree on
# its own. So the reason to reach for `mlflow.start_span` is NOT "so my
# middleware is visible in the trace" — it already is. The reason is to add
# DETAIL *inside* a hook: what it examined and why it decided what it did —
# information autolog has no way to see, because from the outside a hook is
# just a state-in/state-out function call.
class MessageCountGuardrail(AgentMiddleware):
    """Before every model call: record what was inspected, and why."""

    def before_model(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        if not _TRACING_ENABLED:
            return None  # keep this hook inert when tracing is off

        message_count = len(state["messages"])

        # span_type="GUARDRAIL" because this hook validates/blocks rather
        # than doing generic work ("TASK") or running a sub-pipeline
        # ("CHAIN"). mlflow.entities.SpanType has ~15 values — pick the one
        # that names what the code is actually doing; it shows up verbatim
        # in the trace UI and in later `search_traces()` filtering.
        with mlflow.start_span(name="check_message_count", span_type="GUARDRAIL") as span:
            span.set_attribute("message_count", message_count)
            span.set_attribute("would_warn", message_count > 20)

        # Tags set here land on the ENCLOSING agent trace — the one autolog
        # already started for this invoke() — not on a separate trace of
        # their own. Handy for filtering `search_traces()` by what a
        # guardrail saw, without threading a return value through state.
        mlflow.update_current_trace(tags={"guardrail_checked": "message_count"})
        return None

    # A helper called FROM A TOOL (not a middleware hook) is a different
    # context — decorate it directly and it nests under that tool's span
    # automatically, no request/response wiring needed:
    #     @mlflow.trace(span_type="TASK")
    #     def enrich_city(city: str) -> str: ...


# You probably don't need any of this. Autolog already gives you a span per
# model call, per tool call, and per middleware hook, with inputs/outputs/
# latency captured for free. Reach for a manual span only when the VALUE is
# in reasoning a span can't see on its own (e.g. "the guardrail almost
# warned here, and this is the number it compared against") — not as a
# substitute for hook visibility you already have.


def main() -> None:
    require_api_key()

    agent = create_agent(
        model=make_model(),
        tools=[get_secret_number],
        system_prompt="Answer using tools where relevant.",
        middleware=[
            log_model_call,       # before_* run in list order
            stop_if_blocked,
            time_model_call,      # wrap_* nest outermost-first
            audit_tool_calls,
            BudgetAwareMiddleware(),
            MessageCountGuardrail(),
        ],
    )

    result = agent.invoke(
        {"messages": [{"role": "user", "content": "What is the secret number plus one?"}]}
    )
    print(result["messages"][-1].content)


if __name__ == "__main__":
    main()
