"""09 — Human-in-the-loop: pausing the agent for approval.

COVERS:
    HumanInTheLoopMiddleware — interrupt on specific TOOLS with
        approve / edit / reject decisions (the high-level, recommended API)
    interrupt_before / interrupt_after kwargs — the low-level LangGraph
        equivalent: pause at named graph NODES ("model", "tools")
    Resuming with Command(resume=...) — requires a checkpointer + thread_id

FLOW: invoke → agent wants to call a guarded tool → run STOPS and returns an
`__interrupt__` payload → your app shows it to a human → you re-invoke the
SAME thread with Command(resume=[decision]) → execution continues.

Docs: https://docs.langchain.com/oss/python/langchain/middleware (HITL section)
"""

from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from _shared import make_model, require_api_key


def read_email(folder: str) -> str:
    """Read the latest email from a folder."""
    return f"Latest email in {folder}: 'Meeting moved to 3pm'."


def send_email(to: str, subject: str, body: str) -> str:
    """Send an email."""
    return f"Email sent to {to}: {subject}"


def main() -> None:
    require_api_key()

    agent = create_agent(
        model=make_model(),
        tools=[read_email, send_email],
        system_prompt="You are an email assistant. Be decisive.",
        middleware=[
            HumanInTheLoopMiddleware(
                interrupt_on={
                    # Dangerous tool → require a decision, allow all three kinds:
                    "send_email": {"allowed_decisions": ["approve", "edit", "reject"]},
                    # Safe tool → never interrupt:
                    "read_email": False,
                }
            ),
        ],
        # Interrupts REQUIRE a checkpointer: state must survive the pause.
        checkpointer=InMemorySaver(),
        # Low-level alternative (node-level, no decision semantics):
        # interrupt_before=["tools"],   # pause before EVERY tool execution
        # interrupt_after=["model"],    # pause after every model step
    )

    config = {"configurable": {"thread_id": "hitl-demo"}}

    # --- Run until the interrupt --------------------------------------------
    result = agent.invoke(
        {
            "messages": [
                {
                    "role": "user",
                    "content": "Email bob@example.com that the meeting moved to 3pm. Subject 'Schedule change'.",
                }
            ]
        },
        config,
    )

    interrupts = result.get("__interrupt__")
    if not interrupts:
        print("No interrupt — model may not have called send_email.")
        print(result["messages"][-1].content)
        return

    # Each interrupt describes the pending tool call(s) for the human:
    for req in interrupts[0].value["action_requests"]:
        print(f"PENDING APPROVAL: {req['name']}({req['args']})")

    # --- Resume with a decision ---------------------------------------------
    # One decision per pending action, under a "decisions" key. Other decision shapes:
    #   {"type": "reject", "message": "Don't email Bob."}
    #   {"type": "edit", "edited_action": {"name": "send_email", "args": {...}}}
    result = agent.invoke(
        Command(resume={"decisions": [{"type": "approve"}]}),
        config,  # SAME thread_id — that's how it finds the paused run
    )
    print(result["messages"][-1].content)


if __name__ == "__main__":
    main()
