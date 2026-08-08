"""Smoke test: import every example and construct every agent graph.

Runs WITHOUT a real API key (a dummy key is injected if none is set) — graph
construction, middleware wiring, schema validation, and tool binding all
happen locally; only .invoke() would hit the network.

Usage: uv run scripts/smoke_test.py
"""

import importlib.util
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
sys.path.insert(0, str(EXAMPLES))

os.environ.setdefault("ANTHROPIC_API_KEY", "sk-ant-dummy-for-smoke-test")


def import_module(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    failures = 0
    files = sorted(EXAMPLES.glob("[0-9]*.py"))
    for f in files:
        try:
            import_module(f)  # module level: imports + tool/middleware defs
            print(f"PASS  {f.name}")
        except Exception:
            failures += 1
            print(f"FAIL  {f.name}")
            traceback.print_exc()

    # The kitchen-sink template constructs its agent at module level — the
    # strongest structural check we have.
    t = ROOT / "template" / "agent.py"
    try:
        mod = import_module(t)
        assert mod.agent is not None
        print(f"PASS  template/agent.py (graph compiled: {mod.agent.name})")
    except Exception:
        failures += 1
        print("FAIL  template/agent.py")
        traceback.print_exc()

    # Construct the graphs from a representative example explicitly.
    try:
        shared = import_module(EXAMPLES / "_shared.py")
        from langchain.agents import create_agent

        agent = create_agent(model=shared.make_model(), tools=[], system_prompt="hi")
        assert agent.get_graph()
        print("PASS  bare create_agent construction")
    except Exception:
        failures += 1
        traceback.print_exc()

    # Full loop with a scripted fake model — verifies tool execution and
    # middleware firing end-to-end without any network call.
    try:
        run_fake_loop()
        print("PASS  end-to-end loop with fake model")
    except Exception:
        failures += 1
        traceback.print_exc()

    print(f"\n{len(files) + 3 - failures} passed, {failures} failed")
    return 1 if failures else 0


def run_fake_loop() -> None:
    from langchain.agents import create_agent
    from langchain.agents.middleware import AgentState, after_model, before_model
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langgraph.runtime import Runtime

    calls = {"before": 0, "after": 0, "tool": 0}

    def get_weather(city: str) -> str:
        """Get weather."""
        calls["tool"] += 1
        return f"Sunny in {city}"

    @before_model
    def bm(state: AgentState, runtime: Runtime):
        calls["before"] += 1

    @after_model
    def am(state: AgentState, runtime: Runtime):
        calls["after"] += 1

    class ToolFake(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    fake = ToolFake(
        responses=[
            AIMessage(content="", tool_calls=[{"name": "get_weather", "args": {"city": "SF"}, "id": "t1"}]),
            AIMessage(content="It is sunny in SF."),
        ]
    )
    agent = create_agent(model=fake, tools=[get_weather], middleware=[bm, am])
    result = agent.invoke({"messages": [{"role": "user", "content": "weather in SF?"}]})

    kinds = [type(m).__name__ for m in result["messages"]]
    assert kinds == ["HumanMessage", "AIMessage", "ToolMessage", "AIMessage"], kinds
    assert calls == {"before": 2, "after": 2, "tool": 1}, calls

    # MLflow autolog was enabled by the example imports above (via _shared).
    # Verify the invoke produced a trace with model + tool spans.
    import os

    if os.getenv("MLFLOW_TRACING", "1") != "0":
        import mlflow

        mlflow.flush_trace_async_logging(terminate=False)
        traces = mlflow.search_traces(return_type="list", max_results=1)
        assert traces, "autolog enabled but no trace recorded"
        span_types = {s.span_type for s in traces[0].data.spans}
        assert "CHAT_MODEL" in span_types and "TOOL" in span_types, span_types
        print(f"      (trace {traces[0].info.trace_id}: {len(traces[0].data.spans)} spans)")


if __name__ == "__main__":
    raise SystemExit(main())
