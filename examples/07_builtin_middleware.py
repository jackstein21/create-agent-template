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

ORDERING (from the docs): with middleware=[m1, m2, m3] —
    before_* hooks run m1→m2→m3, wrap_* hooks nest m1(m2(m3(handler))),
    after_* hooks run in REVERSE m3→m2→m1.

Docs: https://docs.langchain.com/oss/python/langchain/middleware
"""

from langchain.agents import create_agent
from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    ModelFallbackMiddleware,
    PIIMiddleware,
    SummarizationMiddleware,
    ToolCallLimitMiddleware,
    ToolRetryMiddleware,
)
from langchain_anthropic.middleware import AnthropicPromptCachingMiddleware
from langgraph.checkpoint.memory import InMemorySaver

from _shared import DEFAULT_MODEL, make_model, require_api_key


def flaky_search(query: str) -> str:
    """Search the web for a query. (Simulated: fails on first call.)"""
    calls = getattr(flaky_search, "_calls", 0) + 1
    flaky_search._calls = calls
    if calls == 1:
        raise ConnectionError("search backend timed out")
    return f"Results for {query!r}: LangChain 1.x released create_agent."


def main() -> None:
    require_api_key()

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
