"""06 — `state_schema` and `context_schema`: custom data flowing through the agent.

COVERS:
    state_schema kwarg   — extend AgentState with your own MUTABLE, persisted fields
    context_schema kwarg — IMMUTABLE per-run configuration passed at invoke time
    Reading both from tools (ToolRuntime) and middleware (Runtime)

STATE vs CONTEXT — the distinction that matters:
    state   : lives inside the graph, checkpointed, can be UPDATED by nodes/
              middleware/tools as the run progresses. ("what has happened")
    context : passed alongside each invoke, read-only, never checkpointed.
              ("who is running this, with what settings")

Docs: https://docs.langchain.com/oss/python/langchain/agents (state/context sections)
"""

from dataclasses import dataclass

from langchain.agents import AgentState, create_agent
from langchain.agents.middleware import after_model
from langchain.tools import ToolRuntime, tool
from langgraph.runtime import Runtime

from _shared import make_model, require_api_key


# --- Custom state ------------------------------------------------------------
# Subclass AgentState (a TypedDict). Fields you add are part of the graph state:
# you can seed them at invoke time, tools/middleware can read + update them,
# and a checkpointer persists them per thread.
class MyState(AgentState):
    user_id: str
    model_call_count: int


# --- Runtime context ---------------------------------------------------------
# Any dataclass (or TypedDict). Passed per-invocation via `context=`.
@dataclass
class MyContext:
    environment: str  # e.g. "dev" | "prod"
    feature_flags: tuple[str, ...] = ()


# --- A tool reading BOTH -----------------------------------------------------
@tool
def whoami(runtime: ToolRuntime) -> str:
    """Describe the current user and environment."""
    state_user = runtime.state["user_id"]          # from state_schema
    env = runtime.context.environment              # from context_schema
    return f"user_id={state_user}, environment={env}"


# --- Middleware UPDATING custom state ----------------------------------------
# Node-style hooks return a dict that merges into state.
@after_model(state_schema=MyState)
def count_model_calls(state: MyState, runtime: Runtime):
    return {"model_call_count": state.get("model_call_count", 0) + 1}


def main() -> None:
    require_api_key()

    agent = create_agent(
        model=make_model(),
        tools=[whoami],
        system_prompt="Answer using the whoami tool when identity questions come up.",
        state_schema=MyState,
        context_schema=MyContext,
        middleware=[count_model_calls],
    )

    result = agent.invoke(
        # Seed custom state fields alongside messages:
        {
            "messages": [{"role": "user", "content": "Who am I and where am I running?"}],
            "user_id": "user_123",
            "model_call_count": 0,
        },
        # Context rides on the invocation, not the state dict:
        context=MyContext(environment="dev", feature_flags=("beta_search",)),
    )

    print(result["messages"][-1].content)
    print("model calls this run:", result["model_call_count"])


if __name__ == "__main__":
    main()
