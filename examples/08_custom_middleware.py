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

Docs: https://docs.langchain.com/oss/python/langchain/middleware
"""

import time
from typing import Any, Callable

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
        ],
    )

    result = agent.invoke(
        {"messages": [{"role": "user", "content": "What is the secret number plus one?"}]}
    )
    print(result["messages"][-1].content)


if __name__ == "__main__":
    main()
