"""KITCHEN SINK — every create_agent() kwarg in one annotated file.

This is the reference template: each parameter of create_agent appears below,
set to a sensible value, with a comment saying what it does, what types it
accepts, and where the deep-dive example lives. Copy this file into a project
and delete what you don't need.

Second job: this file doubles as MLflow "models-from-code" — the only route
for logging a langchain 1.x agent (see examples/14_model_logging.py). The
`mlflow.models.set_model(agent)` call near the bottom is what makes that work;
it is a no-op during normal import/execution (verified: importing this module
and calling agent.invoke() outside of an mlflow.langchain.log_model() context
behaves exactly as before — set_model just registers the object for MLflow to
pick up *if* it's logging). langchain 1.x's log_model rejects a live agent
object outright (`lc_model=agent` raises "LangChain v1 onward only supports
models-from-code") — pointing log_model at this file's path is the only way.

Authoritative signature (langchain 1.3.x, verified by introspection):

    create_agent(
        model:            str | BaseChatModel,                       # REQUIRED
        tools:            Sequence[BaseTool | Callable | dict] | None = None,
        system_prompt:    str | SystemMessage | None = None,
        middleware:       Sequence[AgentMiddleware] = (),
        response_format:  ToolStrategy | ProviderStrategy | type | dict | None = None,
        state_schema:     type[AgentState] | None = None,
        context_schema:   type | None = None,
        checkpointer:     Checkpointer | None = None,
        store:            BaseStore | None = None,
        interrupt_before: list[str] | None = None,
        interrupt_after:  list[str] | None = None,
        debug:            bool = False,
        name:             str | None = None,
        cache:            BaseCache | None = None,
        transformers:     Sequence[TransformerFactory] | None = None,
    ) -> CompiledStateGraph

Docs hub: https://docs.langchain.com/oss/python/langchain/agents
"""

from dataclasses import dataclass

from dotenv import load_dotenv
from langchain.agents import AgentState, create_agent
from langchain.agents.middleware import (
    HumanInTheLoopMiddleware,
    PIIMiddleware,
    SummarizationMiddleware,
    ToolCallLimitMiddleware,
    ToolRetryMiddleware,
    before_model,
)
from langchain.tools import ToolRuntime, tool
from langchain_anthropic import ChatAnthropic
from langchain_anthropic.middleware import AnthropicPromptCachingMiddleware
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime
from langgraph.store.memory import InMemoryStore
from pydantic import BaseModel, Field

load_dotenv()

# ============================================================================
# Observability — local MLflow tracing (not a create_agent kwarg, but you
# almost always want it). autolog() instruments every invoke/stream: one span
# per graph node, model call, and tool call. View with:
#   uv run mlflow ui --backend-store-uri sqlite:///mlflow.db --port 5000
# ============================================================================
import os

if os.getenv("MLFLOW_TRACING", "1") != "0":
    from pathlib import Path

    import mlflow

    _db = Path(__file__).resolve().parent.parent / "mlflow.db"
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"sqlite:///{_db}"))
    mlflow.set_experiment("create-agent-template")
    mlflow.langchain.autolog()

# ============================================================================
# model — REQUIRED. str "provider:model" or a chat-model instance.
# ============================================================================
# String form (most portable — swaps providers with one edit):
#   model = "anthropic:claude-opus-5"
# Instance form (use when you need provider-specific kwargs):
model = ChatAnthropic(
    model="claude-hikau-4-5",
    max_tokens=4096,
    # Provider-specific knobs live HERE, not on create_agent — e.g. for
    # Anthropic: thinking={...}, betas=[...]; for OpenAI: reasoning_effort=...
)
# → examples/01, examples/_shared.py


# ============================================================================
# tools — plain callables, @tool functions, or provider tool dicts.
# ============================================================================
def get_weather(city: str) -> str:
    """Get the current weather for a city."""  # docstring = model-facing description
    return f"Sunny in {city}."


@tool
def save_note(note: str, runtime: ToolRuntime) -> str:
    """Save a note for the user for later conversations."""
    runtime.store.put(("notes",), f"note-{len(note)}", {"text": note})  # store kwarg
    return "Saved."


def send_email(to: str, subject: str, body: str) -> str:
    """Send an email on the user's behalf."""
    return f"Sent to {to}."


tools = [get_weather, save_note, send_email]
# → examples/02 (forms, ToolRuntime, errors)


# ============================================================================
# system_prompt — str | SystemMessage. Static; for dynamic use @dynamic_prompt.
# ============================================================================
system_prompt = (
    "You are a careful personal assistant. Use tools when they help, "
    "confirm before irreversible actions, and keep answers brief."
)
# → examples/03 (dynamic prompts via middleware)


# ============================================================================
# response_format — guaranteed-shape final output.
# ============================================================================
class FinalReport(BaseModel):
    """Structured wrap-up of what the agent did."""

    summary: str = Field(description="What was accomplished")
    actions_taken: list[str] = Field(description="Tools used, in order")


response_format = FinalReport  # bare schema → auto ProviderStrategy on Anthropic
# Or explicitly: ToolStrategy(FinalReport, handle_errors=True) / ProviderStrategy(...)
# Read it from result["structured_response"].
# → examples/04


# ============================================================================
# state_schema — extend AgentState with custom, checkpointed fields.
# ============================================================================
class State(AgentState):
    user_id: str
# → examples/06


# ============================================================================
# context_schema — immutable per-run config, passed as invoke(..., context=...)
# ============================================================================
@dataclass
class Context:
    environment: str = "dev"
# → examples/06


# ============================================================================
# middleware — the extension surface: hooks + built-ins. ORDER MATTERS.
# ============================================================================
@before_model
def trim_history(state: AgentState, runtime: Runtime):
    """Custom middleware: naive message-count trim."""
    msgs = state["messages"]
    return None if len(msgs) <= 30 else {"messages": [msgs[0], *msgs[-15:]]}


middleware = [
    PIIMiddleware("email", strategy="redact", apply_to_input=True),   # guardrail
    trim_history,                                                     # custom hook
    SummarizationMiddleware(model="claude-haiku-4-5",                 # context mgmt
                            trigger=("tokens", 8000), keep=("messages", 20)),
    ToolRetryMiddleware(max_retries=2),                               # reliability
    ToolCallLimitMiddleware(run_limit=8),                             # budget
    HumanInTheLoopMiddleware(                                         # approval gate
        interrupt_on={"send_email": {"allowed_decisions": ["approve", "edit", "reject"]}}
    ),
    AnthropicPromptCachingMiddleware(),                               # provider perk
]
# → examples/07 (built-ins), examples/08 (custom), examples/09 (HITL)


# ============================================================================
# checkpointer / store — short-term (per-thread) and long-term (cross-thread)
# ============================================================================
checkpointer = InMemorySaver()   # prod: PostgresSaver / SqliteSaver
store = InMemoryStore()          # prod: PostgresStore
# → examples/05


# ============================================================================
# Assemble. Remaining kwargs inline below.
# ============================================================================
agent = create_agent(
    model=model,
    tools=tools,
    system_prompt=system_prompt,
    middleware=middleware,
    response_format=response_format,
    state_schema=State,
    context_schema=Context,
    checkpointer=checkpointer,
    store=store,
    # interrupt_before / interrupt_after: low-level node-name pauses
    # ("model", "tools"). Prefer HumanInTheLoopMiddleware for tool approval;
    # use these for coarse "pause every step" flows. → examples/09
    interrupt_before=None,
    interrupt_after=None,
    # debug=True prints every node execution + state transition — very useful
    # when middleware isn't firing in the order you expect.
    debug=False,
    # name: identifies this graph when embedded as a subgraph node in a larger
    # LangGraph — the multi-agent building block.
    name="kitchen-sink-agent",
    # cache: accepted and type-checked, but INERT at langgraph 1.2.10 —
    # create_agent plumbs it into the compiled graph without attaching a
    # CachePolicy to any node (agent.nodes["model"].cache_policy is None), so
    # nothing is ever read from or written to it. Verified: two identical
    # invokes leave an InMemoryCache with 0 entries. For LLM-response caching
    # (what most people actually want here), use the langchain-core global
    # instead: `set_llm_cache(InMemoryCache())`. See
    # docs/create_agent_reference.md#cache.
    cache=None,
    # transformers: advanced streaming customization — scope-aware
    # StreamTransformer factories appended after the agent defaults and any
    # middleware-declared transformers. Leave None unless you're reshaping
    # the stream protocol itself.
    transformers=None,
)

# ============================================================================
# MLflow "models-from-code" hook. This is what makes this file loggable as an
# MLflow model — langchain 1.x's mlflow.langchain.log_model() rejects a live
# agent object outright ("LangChain v1 onward only supports models-from-code
# ... the 'lc_model' argument value must be a path containing the LangChain
# model code"); pointing log_model(lc_model=<path to this file>, ...) at this
# path is the only route. See examples/14_model_logging.py for the full
# log -> register -> load -> invoke round trip.
#
# Unguarded and deliberately module-scope: outside a log_model() context this
# call is inert (verified) — importing this file and invoking `agent` behaves
# exactly as it would without this line. That's also what keeps this file
# both the "everything at once" kitchen-sink reference AND the deployable
# artifact, without duplicating agent-construction code anywhere.
import mlflow

mlflow.models.set_model(agent)


if __name__ == "__main__":
    config = {"configurable": {"thread_id": "kitchen-sink-1"}}
    result = agent.invoke(
        {
            "messages": [{"role": "user", "content": "What's the weather in Tokyo? Save a note that I asked."}],
            "user_id": "user_123",
        },
        config,
        context=Context(environment="dev"),
    )

    # If HITL tripped (it won't for weather; it would for send_email):
    if result.get("__interrupt__"):
        from langgraph.types import Command

        result = agent.invoke(Command(resume=[{"type": "approve"}]), config)

    for msg in result["messages"]:
        msg.pretty_print()
    print("\nStructured:", result["structured_response"])
