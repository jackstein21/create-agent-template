"""09 — Human-in-the-loop: pausing the agent for approval.

COVERS:
    HumanInTheLoopMiddleware — interrupt on specific TOOLS with
        approve / edit / reject decisions (the high-level, recommended API)
    interrupt_before / interrupt_after kwargs — the low-level LangGraph
        equivalent: pause at named graph NODES ("model", "tools")
    Resuming with Command(resume=...) — requires a checkpointer + thread_id
    mlflow.log_feedback — recording the human's decision against the
        tool-call SPAN it judged (see record_decision_as_feedback below)

FLOW: invoke → agent wants to call a guarded tool → run STOPS and returns an
`__interrupt__` payload → your app shows it to a human → you re-invoke the
SAME thread with Command(resume=[decision]) → execution continues.

The human's approve/edit/reject decision IS an evaluation judgment ("was this
tool call okay?") — the same kind of judgment item E's scorers produce, just
made by a person instead of an LLM judge. mlflow.log_feedback (OSS MLflow,
no Databricks required) records it against the trace produced by the
RESUMED run, targeted at the specific tool-call span whenever one exists —
`span_id=...` lets feedback single out one span instead of rubber-stamping
the whole trace. On a REJECT decision the tool never runs, so there is no
tool span to target; feedback then falls back to the trace as a whole
(`span_id=None`) — still queryable, just less precise.

Note the distinction from `mlflow.log_expectation` (not used here):
log_feedback records a *judgment* about something that already happened
("was this okay?"); log_expectation records *ground truth* ("what should
the value have been?"). A human approving/editing/rejecting a tool call is
feedback, not an expectation. `source=AssessmentSource(source_type=HUMAN)`
marks the provenance as a person, distinguishing it from an LLM-judge
scorer (`source_type=LLM_JUDGE`) evaluating the same trace.

Databricks-only MLflow features (LabelingSession, ReviewApp, scheduled
scorers as a running service) are NOT covered here — they raise
`ImportError: The 'databricks-agents' package is required...` at CALL time
on open-source MLflow. Everything in this file runs on OSS MLflow + SQLite.

Docs: https://docs.langchain.com/oss/python/langchain/middleware (HITL section)
Docs: https://mlflow.org/docs/latest/llms/tracing/tracing-schema#assessment (feedback vs. expectation)
"""

import os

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


def record_decision_as_feedback(decision: dict) -> None:
    """Log the human's HITL decision as MLflow feedback on the tool-call span.

    Requires the MLflow tracing this repo enables by default
    (_shared.py's setup_tracing(), via mlflow.langchain.autolog()) — if
    tracing is off (MLFLOW_TRACING=0) or nothing was traced, there is no
    trace_id and this is a no-op.

    Call this AFTER the resumed agent.invoke() — that call is the one that
    (on approve/edit) actually executes the tool, and it produces its own
    trace separate from the pre-interrupt invoke.
    """
    if os.getenv("MLFLOW_TRACING", "1") == "0":
        return

    import mlflow
    from mlflow.entities import SpanType
    from mlflow.entities.assessment_source import AssessmentSource, AssessmentSourceType

    trace_id = mlflow.get_last_active_trace_id()
    if trace_id is None:
        return
    trace = mlflow.get_trace(trace_id, flush=True)
    if trace is None:
        return

    # Find the span for the specific tool call the human judged. On
    # "reject" the tool never executes, so no such span exists in this
    # trace — fall back to trace-level feedback (span_id=None) rather than
    # silently dropping the judgment.
    tool_spans = trace.search_spans(span_type=SpanType.TOOL, name="send_email")
    span_id = tool_spans[0].span_id if tool_spans else None

    assessment = mlflow.log_feedback(
        trace_id=trace_id,
        name="hitl_decision",
        value={"decision": decision["type"]},
        source=AssessmentSource(source_type=AssessmentSourceType.HUMAN, source_id="cli-reviewer"),
        rationale=f"Human {decision['type']}d the send_email tool call.",
        span_id=span_id,
    )
    target = f"span {span_id}" if span_id else "trace (no tool span — call was rejected)"
    print(f"Logged feedback {assessment.assessment_id} on {target}")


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
    #
    # `decision` is kept as a named value — not inlined into the resume
    # call — because it feeds BOTH the resume below AND
    # record_decision_as_feedback() afterward: the runtime HITL decision and
    # the after-the-fact feedback record are the same judgment, just
    # captured for two different consumers (the graph, and the eval trace).
    decision = {"type": "approve"}
    result = agent.invoke(
        Command(resume={"decisions": [decision]}),
        config,  # SAME thread_id — that's how it finds the paused run
    )
    print(result["messages"][-1].content)

    record_decision_as_feedback(decision)


if __name__ == "__main__":
    main()
