"""05 — Memory: `checkpointer` (short-term) and `store` (long-term).

COVERS:
    checkpointer kwarg — per-THREAD conversation persistence
        InMemorySaver for dev; PostgresSaver/SqliteSaver etc. for prod
        thread_id in config selects the conversation
    store kwarg — CROSS-thread key-value memory (per user, across conversations)
        accessed from tools via ToolRuntime.store
    Context-window management — trimming old messages with @before_model
        (see SummarizationMiddleware in 08 for the summarize-instead approach)

MENTAL MODEL:
    checkpointer = "this conversation remembers itself" (state snapshots per thread)
    store        = "the app remembers things ABOUT the user" (namespaced KV, any thread)

Docs: https://docs.langchain.com/oss/python/langchain/short-term-memory
      https://docs.langchain.com/oss/python/langchain/long-term-memory
"""

from langchain.agents import create_agent
from langchain.agents.middleware import AgentState, before_model
from langchain.tools import ToolRuntime, tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime
from langgraph.store.memory import InMemoryStore

from _shared import make_model, require_api_key

# --- Long-term memory tools (store) -----------------------------------------
NAMESPACE = ("user_facts",)  # stores are namespaced by tuple


@tool
def remember_fact(fact_key: str, fact: str, runtime: ToolRuntime) -> str:
    """Save a fact about the user for future conversations.

    Args:
        fact_key: Short snake_case key, e.g. 'favorite_color'.
        fact: The fact to remember.
    """
    runtime.store.put(NAMESPACE, fact_key, {"fact": fact})
    return f"Remembered {fact_key}."


@tool
def recall_facts(runtime: ToolRuntime) -> str:
    """List every fact previously saved about the user."""
    items = runtime.store.search(NAMESPACE)
    if not items:
        return "No saved facts."
    return "\n".join(f"- {it.key}: {it.value['fact']}" for it in items)


# --- Context-window management (trim) ----------------------------------------
@before_model
def keep_recent_messages(state: AgentState, runtime: Runtime):
    """Cheap trim: past 20 messages, keep the first + last 10.

    Returning a dict updates state; returning None leaves it untouched.
    For production, prefer token-based trimming or SummarizationMiddleware.
    """
    messages = state["messages"]
    if len(messages) <= 20:
        return None
    return {"messages": [messages[0], *messages[-10:]]}


def main() -> None:
    require_api_key()

    agent = create_agent(
        model=make_model(),
        tools=[remember_fact, recall_facts],
        system_prompt=(
            "You remember things about the user. Save durable facts with "
            "remember_fact; consult recall_facts when history might matter."
        ),
        middleware=[keep_recent_messages],
        checkpointer=InMemorySaver(),  # prod: PostgresSaver.from_conn_string(...)
        store=InMemoryStore(),         # prod: PostgresStore, etc.
    )

    # thread_id identifies the conversation for the checkpointer.
    thread_1 = {"configurable": {"thread_id": "thread-1"}}
    thread_2 = {"configurable": {"thread_id": "thread-2"}}

    # Turn 1, thread 1: introduce a fact.
    agent.invoke(
        {"messages": [{"role": "user", "content": "Hi! I'm Bob and my favorite color is teal — remember that."}]},
        thread_1,
    )

    # Turn 2, SAME thread: checkpointer supplies history, no need to repeat it.
    r = agent.invoke({"messages": [{"role": "user", "content": "What's my name?"}]}, thread_1)
    print("[same thread]", r["messages"][-1].content)

    # NEW thread: conversation history is gone (fresh checkpoint)…
    # …but the STORE persists across threads, so recall_facts still works.
    r = agent.invoke(
        {"messages": [{"role": "user", "content": "Do you know anything about me? Check your memory."}]},
        thread_2,
    )
    print("[new thread ]", r["messages"][-1].content)


if __name__ == "__main__":
    main()
