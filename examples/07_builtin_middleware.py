"""07 — The built-in middleware catalog (the `middleware` kwarg, part 1).

COVERS the middleware that ships with langchain 1.x, grouped by job. This file
wires several together in ONE agent to show composition + ordering; the full
parameter tables live in docs/middleware_reference.md.

    Context management : SummarizationMiddleware, ContextEditingMiddleware
    Reliability        : ModelFallbackMiddleware, ModelRetryMiddleware,
                         ToolRetryMiddleware, ToolErrorMiddleware
    Budgets/guardrails : ModelCallLimitMiddleware, ToolCallLimitMiddleware,
                         PIIMiddleware
    Tool scaling       : LLMToolSelectorMiddleware, ProviderToolSearchMiddleware
    Planning/testing   : TodoListMiddleware, LLMToolEmulator
    Environment        : ShellToolMiddleware, FilesystemFileSearchMiddleware
    Anthropic-specific : AnthropicPromptCachingMiddleware (langchain_anthropic)

ORDERING (verified against langchain.agents.factory, 1.3.14): with
middleware=[m1, m2, m3] — before_* hooks run m1→m2→m3, wrap_* hooks nest
m1(m2(m3(handler))) (so m1 is OUTERMOST, m3 is INNERMOST), after_* hooks run
in REVERSE m3→m2→m1. See demonstrate_ordering_trap() below for what this
means when two wrap_tool_call middleware (ToolRetryMiddleware,
ToolErrorMiddleware) both catch exceptions: whichever is LAST in the list
sits closest to the tool and wins.

Docs: https://docs.langchain.com/oss/python/langchain/middleware
"""

from langchain.agents import create_agent
from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    ModelFallbackMiddleware,
    PIIMiddleware,
    SummarizationMiddleware,
    ToolCallLimitMiddleware,
    ToolErrorMiddleware,
    ToolRetryMiddleware,
)
from langchain_anthropic.middleware import AnthropicPromptCachingMiddleware
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from _shared import DEFAULT_MODEL, make_model, require_api_key


def flaky_search(query: str) -> str:
    """Search the web for a query. (Simulated: fails on first call.)"""
    calls = getattr(flaky_search, "_calls", 0) + 1
    flaky_search._calls = calls
    if calls == 1:
        raise ConnectionError("search backend timed out")
    return f"Results for {query!r}: LangChain 1.x released create_agent."


# --- The ordering trap: ToolRetryMiddleware + ToolErrorMiddleware ------------
# Both wrap `wrap_tool_call`. Composition rule (verified against
# langchain.agents.factory._chain_tool_call_wrappers, 1.3.14):
#
#   middleware=[m1, m2, m3]  ->  request flows m1 -> m2 -> m3 -> tool
#                                response flows tool -> m3 -> m2 -> m1
#
# So the FIRST entry in the list is OUTERMOST and the LAST entry is
# INNERMOST (closest to the tool) — the opposite of what reading the list
# top-to-bottom suggests. For two middleware that both catch tool
# exceptions, whichever is listed LAST sees the exception FIRST.


class ToolFake(FakeMessagesListChatModel):
    """FakeMessagesListChatModel has no bind_tools; return self unchanged."""

    def bind_tools(self, tools, **kwargs):
        return self


def _make_always_raising_tool():
    """A tool that always raises ValueError, with an attached call counter."""
    calls = {"n": 0}

    def always_raises(x: str) -> str:
        """Always fails."""
        calls["n"] += 1
        raise ValueError(f"boom #{calls['n']}")

    return always_raises, calls


def _on_error(exc: Exception, request) -> str:
    return f"handled by ToolErrorMiddleware: {type(exc).__name__}: {exc}"


def _invoke_with_middleware(middleware: list) -> tuple[int, str]:
    """Run one scripted invoke against a fresh flaky tool; no API key needed.

    Returns (invocation_count, final_tool_message_content).
    """
    tool_fn, calls = _make_always_raising_tool()
    fake_model = ToolFake(
        responses=[
            AIMessage(content="", tool_calls=[{"name": "always_raises", "args": {"x": "a"}, "id": "t1"}]),
            AIMessage(content="done"),
        ]
    )
    agent = create_agent(model=fake_model, tools=[tool_fn], middleware=middleware)
    result = agent.invoke({"messages": [{"role": "user", "content": "go"}]})
    tool_msg = next(m for m in result["messages"] if type(m).__name__ == "ToolMessage")
    return calls["n"], tool_msg.content


def demonstrate_ordering_trap() -> dict[str, int]:
    """Measure both orderings of ToolRetryMiddleware + ToolErrorMiddleware.

    No API key required — uses a scripted fake model, deterministic and fast
    enough to run in the smoke test as a regression guard.

    Measured (langchain 1.3.14):

        # WRONG order -- retry listed first (outer), error listed last
        # (inner). The error middleware is closer to the tool: it catches
        # the FIRST exception and returns a ToolMessage immediately, so
        # ToolRetryMiddleware (outer) never observes a failure to retry.
        middleware=[ToolRetryMiddleware(max_retries=2), ToolErrorMiddleware(on_error=fn)]
        -> tool invoked 1x. Retries silently never fire. No exception, no
           warning -- just a plausible-looking error message and zero retries.

        # RIGHT order -- error listed first (outer), retry listed last
        # (inner). The retry middleware is closer to the tool: it retries
        # max_retries + 1 = 3 times total (max_retries=2 means 3 ATTEMPTS,
        # not 2), then hands the exhausted failure outward.
        middleware=[ToolErrorMiddleware(on_error=fn), ToolRetryMiddleware(max_retries=2)]
        -> tool invoked 3x.

    Note on the second case: ToolRetryMiddleware's default on_failure="continue"
    formats and returns its OWN ToolMessage on exhaustion (it does not raise),
    so ToolErrorMiddleware's on_error never actually runs here -- the retry
    middleware's message is what the model sees either way. The composition
    only matters for whether retries happen at all.
    """
    wrong_order_count, _ = _invoke_with_middleware(
        [ToolRetryMiddleware(max_retries=2), ToolErrorMiddleware(on_error=_on_error)]
    )
    right_order_count, _ = _invoke_with_middleware(
        [ToolErrorMiddleware(on_error=_on_error), ToolRetryMiddleware(max_retries=2)]
    )
    return {
        "wrong_order_invocations": wrong_order_count,  # expect 1
        "right_order_invocations": right_order_count,  # expect 3
    }


def main() -> None:
    require_api_key()

    # -- The ordering trap, measured live (no API key needed for this part) --
    print("--- ToolRetryMiddleware + ToolErrorMiddleware ordering trap ---")
    counts = demonstrate_ordering_trap()
    print(f"  [retry, error] (wrong order) -> tool invoked {counts['wrong_order_invocations']}x")
    print(f"  [error, retry] (right order) -> tool invoked {counts['right_order_invocations']}x")
    print()

    agent = create_agent(
        model=make_model(),
        tools=[flaky_search],
        system_prompt="You are a research assistant.",
        checkpointer=InMemorySaver(),  # required by the *thread*-level limits below
        middleware=[
            # -- Guardrail: redact emails in user input before the model sees them
            PIIMiddleware("email", strategy="redact", apply_to_input=True),
            # -- Context: summarize old turns once the history gets big
            SummarizationMiddleware(
                model=DEFAULT_MODEL,          # accepts a model string or instance
                trigger=("tokens", 4000),     # when to summarize
                keep=("messages", 20),        # what to keep verbatim
            ),
            # -- Reliability: if the primary model errors, try these in order
            ModelFallbackMiddleware("anthropic:claude-sonnet-5"),
            # -- Reliability: retry failing tools with exponential backoff
            ToolRetryMiddleware(max_retries=2, initial_delay=0.5, backoff_factor=2.0),
            # -- Budgets: hard caps on loop length
            ModelCallLimitMiddleware(thread_limit=10, run_limit=5, exit_behavior="end"),
            ToolCallLimitMiddleware(run_limit=5),  # exit_behavior default: "continue"
            # -- Anthropic-only: mark cache breakpoints so repeated prefixes
            #    (system prompt + tools) bill at ~10% on subsequent calls.
            #    Harmless to remove; other providers have no equivalent knob here.
            AnthropicPromptCachingMiddleware(),
        ],
    )

    config = {"configurable": {"thread_id": "mw-demo"}}
    result = agent.invoke(
        {
            "messages": [
                {
                    "role": "user",
                    # The email gets redacted by PIIMiddleware before the model call:
                    "content": "I'm jack@example.com — search for 'langchain 1.x create_agent news'.",
                }
            ]
        },
        config,
    )
    for msg in result["messages"]:
        msg.pretty_print()


if __name__ == "__main__":
    main()
