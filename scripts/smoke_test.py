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

    # Prompt registry round-trip: register -> load -> use -> clean up by id
    # (spec F2a).
    try:
        check_prompt_registry()
        print("PASS  prompt registry round-trip")
    except Exception:
        failures += 1
        print("FAIL  prompt registry round-trip")
        traceback.print_exc()

    # Full loop with a scripted fake model — verifies tool execution and
    # middleware firing end-to-end without any network call.
    try:
        run_fake_loop()
        print("PASS  end-to-end loop with fake model")
    except Exception:
        failures += 1
        traceback.print_exc()

    # Regression guard: middleware composition order for wrap_tool_call
    # (spec C) — [retry, error] must invoke the tool exactly 1x, [error,
    # retry] exactly 3x. See docs/middleware_reference.md#composition--ordering.
    try:
        check_tool_error_ordering()
        print("PASS  tool-error middleware ordering (1x / 3x invocation counts)")
    except Exception:
        failures += 1
        traceback.print_exc()

    # Regression guard: manual mlflow.start_span/update_current_trace inside
    # a middleware hook must still produce exactly ONE trace per invoke, not
    # two (spec B). See docs/middleware_reference.md#tracing-inside-a-hook.
    try:
        check_manual_tracing()
        print("PASS  manual tracing inside a hook (1 trace, GUARDRAIL span, tag)")
    except Exception:
        failures += 1
        traceback.print_exc()

    # Tripwire: create_agent(cache=...) is documented as inert (spec D). If a
    # langgraph upgrade changes that, this fails loudly instead of letting the
    # docs silently go stale.
    try:
        check_cache_is_inert()
        print("PASS  cache= is still inert (tripwire)")
    except Exception:
        failures += 1
        print("FAIL  cache= is still inert (tripwire)")
        traceback.print_exc()

    # Spec F: log -> register -> load -> invoke -> trace-link, fully
    # offline, with cleanup (see check_model_logging_roundtrip's docstring
    # for why this isn't a literal invoke of template/agent.py).
    try:
        check_model_logging_roundtrip()
        print("PASS  model logging round trip (log -> register -> load -> invoke -> trace-link)")
    except Exception:
        failures += 1
        print("FAIL  model logging round trip")
        traceback.print_exc()

    # Evaluation: run mlflow.genai.evaluate() with the two custom, judge-free
    # scorers from 13_evaluation.py against a fake-model agent — verifies the
    # deterministic half of evaluation works fully offline (see spec E).
    try:
        run_fake_eval()
        print("PASS  evaluation: custom scorers via mlflow.genai.evaluate()")
    except Exception:
        failures += 1
        print("FAIL  evaluation: custom scorers via mlflow.genai.evaluate()")
        traceback.print_exc()

    # Async/concurrency checks for examples 11-12 (specs/A_async.md): async
    # fake-model loop, timing overlap, trace separation, safe checkpointer
    # path. All fake-model / no-API-key.
    try:
        run_async_concurrency_checks()
        print("PASS  async + concurrency checks")
    except Exception:
        failures += 1
        traceback.print_exc()

    # MCP: connect to the real local time-server subprocess, discover tools,
    # run the agent with a fake model, and assert the content-blocks gotcha
    # (spec G_mcp.md D2) plus interceptor-vs-middleware scoping (D4). Fully
    # offline -- the time server is a local subprocess, no network, no API
    # key -- only the chat model is faked. See examples/15_mcp.py.
    try:
        check_mcp()
        print("PASS  MCP: discovery, transcript, interceptor, content-blocks (15_mcp.py)")
    except Exception:
        failures += 1
        print("FAIL  MCP: discovery, transcript, interceptor, content-blocks (15_mcp.py)")
        traceback.print_exc()

    # Subagents: delegation boundary is real (bulk MCP payload never enters
    # the parent's transcript), the trace nests (delegate TOOL span has a
    # CHAIN descendant), and an unhandled subagent tool error propagates to
    # the parent while a ToolErrorMiddleware-wrapped one doesn't (spec H).
    # Fully offline -- the time server is a local subprocess, only the chat
    # models are faked. See examples/16_subagents.py.
    try:
        check_subagents()
        print("PASS  subagents: payload isolation, trace nesting, failure mode (16_subagents.py)")
    except Exception:
        failures += 1
        print("FAIL  subagents: payload isolation, trace nesting, failure mode (16_subagents.py)")
        traceback.print_exc()

    # Context strategies: all four strategies (naive / context editing /
    # tool selection / subagent) run offline and produce a comparison row
    # each; subagent delegation measurably shrinks the persisted parent
    # transcript relative to naive (spec H D5 -- count_tokens_approximately,
    # not usage_metadata, which is None for fake models). See
    # examples/17_context_strategies.py.
    try:
        check_context_strategies()
        print("PASS  context strategies: 4-way benchmark runs, subagent row measurably smaller (17_context_strategies.py)")
    except Exception:
        failures += 1
        print("FAIL  context strategies: 4-way benchmark runs, subagent row measurably smaller (17_context_strategies.py)")
        traceback.print_exc()

    print(f"\n{len(files) + 13 - failures} passed, {failures} failed")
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
        from mlflow.entities import SpanType
        from mlflow.entities.assessment_source import AssessmentSource, AssessmentSourceType

        mlflow.flush_trace_async_logging(terminate=False)
        traces = mlflow.search_traces(return_type="list", max_results=1)
        assert traces, "autolog enabled but no trace recorded"
        trace = traces[0]
        span_types = {s.span_type for s in trace.data.spans}
        assert "CHAT_MODEL" in span_types and "TOOL" in span_types, span_types
        print(f"      (trace {trace.info.trace_id}: {len(trace.data.spans)} spans)")

        # --- K1 (specs/K_feedback_monitoring.md §4.1): log_feedback against
        # the tool-call SPAN (not just the trace), then read it back via a
        # fresh search_traces() call — mirrors examples/09_human_in_the_loop.py.
        tool_spans = trace.search_spans(span_type=SpanType.TOOL, name="get_weather")
        assert tool_spans, "expected a get_weather TOOL span"
        span_id = tool_spans[0].span_id

        mlflow.log_feedback(
            trace_id=trace.info.trace_id,
            name="hitl_decision",
            value={"decision": "approve"},
            source=AssessmentSource(source_type=AssessmentSourceType.HUMAN, source_id="smoke-test"),
            rationale="Smoke-test feedback on the tool-call span.",
            span_id=span_id,
        )
        mlflow.flush_trace_async_logging(terminate=False)
        reloaded = mlflow.search_traces(return_type="list", max_results=1)[0]
        assessments = reloaded.info.assessments
        assert assessments, "expected feedback to be readable via search_traces' assessments"
        assert any(a.name == "hitl_decision" and a.span_id == span_id for a in assessments), assessments
        print(f"      (feedback {assessments[0].assessment_id} on span {span_id}: readback OK)")


def check_prompt_registry() -> None:
    """Register + load a prompt against the SQLite backend, then clean up.

    No API key needed — mlflow.genai.register_prompt/load_prompt don't touch
    the model provider at all. Skipped when MLFLOW_TRACING=0, matching the
    guard in examples/03_system_prompt.py's demo_prompt_registry() (with
    tracing off, _shared.setup_tracing() never calls mlflow.set_tracking_uri,
    so mlflow would fall back to the file store MLflow 3.x disabled).

    Cleans up by id: capture (name, version) at creation time and delete
    both the version and the prompt via MlflowClient — mlflow.genai only
    exposes delete_prompt_alias/delete_prompt_model_config/delete_prompt_tag
    at the top level, not a bare delete_prompt(name), so the client is
    required for full teardown.
    """
    if os.getenv("MLFLOW_TRACING", "1") == "0":
        print("SKIP  prompt registry round-trip (MLFLOW_TRACING=0)")
        return

    import mlflow.genai as genai
    from mlflow import MlflowClient

    from langchain.agents import create_agent

    shared = import_module(EXAMPLES / "_shared.py")

    name = "smoke-test-prompt-registry"
    template = "You are a smoke-test assistant. Reply in one word."
    registered = genai.register_prompt(
        name=name,
        template=template,
        commit_message="smoke test",
        tags={"source": "scripts/smoke_test.py"},
    )
    try:
        loaded = genai.load_prompt(f"prompts:/{name}/{registered.version}")
        assert loaded.template == template, loaded.template

        agent = create_agent(
            model=shared.make_model(), tools=[], system_prompt=loaded.template
        )
        assert agent.get_graph()
    finally:
        # Clean up by id, captured at creation — see docstring.
        client = MlflowClient()
        client.delete_prompt_version(name, str(registered.version))
        client.delete_prompt(name)


def check_tool_error_ordering() -> None:
    """Regression guard for middleware composition order (spec C).

    ToolRetryMiddleware and ToolErrorMiddleware both wrap `wrap_tool_call`.
    The last middleware in the list is innermost (closest to the tool) and
    sees exceptions first. Wrong order silently disables retries with no
    error, no warning -- just fewer tool invocations than expected. This is
    the only place in the suite that would catch langchain reversing that
    composition order.
    """
    example = import_module(EXAMPLES / "07_builtin_middleware.py")
    counts = example.demonstrate_ordering_trap()
    assert counts["wrong_order_invocations"] == 1, counts  # retry silently skipped
    assert counts["right_order_invocations"] == 3, counts  # max_retries=2 -> 3 attempts


def check_manual_tracing() -> None:
    """Regression guard for manual spans/tags inside a middleware hook (spec B).

    Verifies that instrumenting a hook with mlflow.start_span +
    update_current_trace (examples/08_custom_middleware.py::
    MessageCountGuardrail) still produces exactly ONE trace per invoke()
    (autolog nests the manual span rather than starting a second trace — a
    future MLflow version could silently split this), that the manual
    GUARDRAIL span is present, and that the tag landed on the trace.

    Skipped when MLFLOW_TRACING=0, matching the guard in the example itself.
    """
    if os.getenv("MLFLOW_TRACING", "1") == "0":
        return

    import mlflow
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage

    class ToolFake(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    example = import_module(EXAMPLES / "08_custom_middleware.py")

    mlflow.flush_trace_async_logging(terminate=False)
    before = len(mlflow.search_traces(return_type="list", max_results=100_000))

    fake = ToolFake(responses=[AIMessage(content="42")])
    agent = create_agent(
        model=fake,
        tools=[example.get_secret_number],
        middleware=[example.MessageCountGuardrail()],
    )
    agent.invoke({"messages": [{"role": "user", "content": "hi"}]})

    mlflow.flush_trace_async_logging(terminate=False)
    traces = mlflow.search_traces(return_type="list", max_results=100_000)
    after = len(traces)

    assert after - before == 1, f"expected exactly 1 new trace, got {after - before}"

    latest = traces[0]
    span_types = {s.span_type for s in latest.data.spans}
    assert "GUARDRAIL" in span_types, span_types
    assert latest.info.tags.get("guardrail_checked") == "message_count", latest.info.tags


def check_cache_is_inert() -> None:
    """Tripwire, not a test of our own code: create_agent(cache=...) is inert
    at langgraph 1.2.10 (no node gets a CachePolicy attached). If a future
    langgraph version starts populating the cache, this assertion fails and
    tells us docs/create_agent_reference.md's `cache` section is now wrong.
    """
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langgraph.cache.memory import InMemoryCache

    class ToolFake(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    cache = InMemoryCache()
    fake = ToolFake(responses=[AIMessage(content="hi"), AIMessage(content="hi")])
    agent = create_agent(model=fake, tools=[], cache=cache)

    assert agent.nodes["model"].cache_policy is None, "cache_policy is no longer None — cache docs are stale"

    prompt = {"messages": [{"role": "user", "content": "hello"}]}
    agent.invoke(prompt)
    agent.invoke(prompt)

    assert len(cache._cache) == 0, f"cache is no longer inert ({len(cache._cache)} entries) — update docs/create_agent_reference.md"


def check_model_logging_roundtrip() -> None:
    """Spec F: log -> register -> load -> invoke -> trace-link, fully
    offline, with full cleanup.

    Two parts, because template/agent.py's `model` is a real ChatAnthropic
    instance and invoking a loaded models-from-code graph makes a genuine
    network call (verified: with a dummy key this raises a real 401
    AuthenticationError from Anthropic's servers, not an offline-safe
    failure) --

    1. template/agent.py itself is logged and loaded back (NOT invoked) --
       proves the real, committed file round-trips through MLflow
       "models-from-code".
    2. A scratch fake-model module (mirroring run_fake_loop's pattern) is
       logged, registered, loaded, invoked, and its trace is looked up via
       search_traces(model_id=...) -- proves the full mechanism, including
       the trace <-> model-version link that is the actual point of this
       spec, works end to end without a network call.

    Uses a throwaway SQLite tracking store under a temp directory (so the
    repo's real mlflow.db/mlruns/ are never touched) and a scratch
    registered-model name, and deletes the registry entry + temp directory
    afterward.
    """
    import shutil
    import tempfile

    import mlflow

    fake_model_code = '''
import mlflow
from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage


class ToolFake(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


fake = ToolFake(responses=[AIMessage(content="hi from a logged fake model")])
agent = create_agent(model=fake, tools=[])
mlflow.models.set_model(agent)
'''

    original_uri = mlflow.get_tracking_uri()
    scratch_dir = Path(tempfile.mkdtemp(prefix="smoke_test_model_logging_"))
    prev_tracing = os.environ.get("MLFLOW_TRACING")
    try:
        mlflow.set_tracking_uri(f"sqlite:///{scratch_dir / 'mlflow.db'}")
        mlflow.set_experiment("smoke-test-model-logging")
        mlflow.langchain.autolog()

        # MLFLOW_TRACING=0 stops template/agent.py's OWN module-level
        # tracing bootstrap (which recomputes a tracking URI from __file__)
        # from firing during log_model()/load_model() and clobbering the
        # scratch URI set above. See docs/create_agent_reference.md.
        os.environ["MLFLOW_TRACING"] = "0"

        # --- Part 1: the real template/agent.py logs + loads cleanly ---------
        info = mlflow.langchain.log_model(
            lc_model=str(ROOT / "template" / "agent.py"),
            name="smoke-template-agent",
        )
        loaded = mlflow.langchain.load_model(info.model_uri)
        assert "model" in loaded.nodes, loaded.nodes.keys()

        # --- Part 2: fake-model round trip incl. invoke + trace-link ---------
        scratch_module = scratch_dir / "fake_model_code.py"
        scratch_module.write_text(fake_model_code)
        info2 = mlflow.langchain.log_model(
            lc_model=str(scratch_module),
            name="smoke-fake-agent",
            registered_model_name="smoke-test-fake-agent-DELETE-ME",
        )
        loaded2 = mlflow.langchain.load_model(info2.model_uri)
        result = loaded2.invoke({"messages": [{"role": "user", "content": "hello"}]})
        assert result["messages"][-1].content, result

        mlflow.flush_trace_async_logging(terminate=False)
        traces = mlflow.search_traces(model_id=info2.model_id, max_results=5, return_type="list")
        assert traces, "search_traces(model_id=...) found no trace for the loaded fake model"

        client = mlflow.MlflowClient()
        client.delete_registered_model("smoke-test-fake-agent-DELETE-ME")
        client.delete_logged_model(info.model_id)
        client.delete_logged_model(info2.model_id)
    finally:
        if prev_tracing is None:
            os.environ.pop("MLFLOW_TRACING", None)
        else:
            os.environ["MLFLOW_TRACING"] = prev_tracing
        # log_model()/set_active_model() set a process-global "active model"
        # id that outlives this scratch tracking store — left set, the next
        # check (run_fake_eval's mlflow.genai.evaluate()) tries to log
        # metrics against a model_id that only exists in the now-deleted
        # scratch DB, and mlflow's real store rejects it with a SQLite
        # FOREIGN KEY error. Clear it before restoring the tracking URI.
        mlflow.clear_active_model()
        mlflow.set_tracking_uri(original_uri)
        shutil.rmtree(scratch_dir, ignore_errors=True)


def run_fake_eval() -> None:
    """Run mlflow.genai.evaluate() with 13_evaluation.py's two custom scorers
    against a fake-model agent. No API key, no LLM judge -- this is the half
    of evaluation the API actually permits running offline (see
    specs/E_evaluation.md section 2 for why the other 21 built-in scorers
    can't be smoke-tested this way: they require a `model` field, i.e. a
    live LLM judge call).

    Asserts a passing row scores 1.0 AND the deliberately-wrong row (row 3
    of EVAL_DATASET, whose expectation names a tool the agent doesn't have)
    scores 0.0 -- asserting only the passing case would let a vacuously-true
    scorer through undetected, which is the real risk with eval code.
    """
    import mlflow.genai as genai
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage

    ev = import_module(EXAMPLES / "13_evaluation.py")

    class ToolFake(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    # A fresh fake model per row, keyed off that row's own expectations, so
    # evaluate()'s extra pre-flight predict_fn(row 0) validation call can't
    # desync a shared response queue -- FakeMessagesListChatModel cycles a
    # single `responses` list across ALL calls made on the same instance,
    # and evaluate() calls predict_fn once to validate before the real run.
    def predict_fn(question: str) -> str:
        row = next(r for r in ev.EVAL_DATASET if r["inputs"]["question"] == question)
        city = row["expectations"]["city"]
        fake = ToolFake(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[{"name": "get_weather", "args": {"city": city}, "id": "t1"}],
                ),
                AIMessage(content=f"It is sunny in {city}."),
            ]
        )
        agent = create_agent(model=fake, tools=ev.TOOLS)
        result = agent.invoke({"messages": [{"role": "user", "content": question}]})
        return result["messages"][-1].content

    result = genai.evaluate(
        data=ev.EVAL_DATASET,
        scorers=[ev.called_expected_tool, ev.mentions_expected_city],
        predict_fn=predict_fn,
    )
    df = result.tables["eval_results"]
    tool_scores = df["called_expected_tool/value"].tolist()
    city_scores = df["mentions_expected_city/value"].tolist()
    assert 1.0 in tool_scores, tool_scores
    assert 0.0 in tool_scores, tool_scores  # the deliberately-wrong row must fail
    assert all(city_scores), city_scores
    print(f"      (called_expected_tool: {tool_scores}, mentions_expected_city: {city_scores})")


def run_async_concurrency_checks() -> None:
    """Covers examples 11/12 (specs/A_async.md): async loop, timing overlap,
    trace separation, and the safe (distinct thread_id) checkpointer path.
    All fake-model / no-API-key, per repo convention.
    """
    import asyncio
    import time

    from langchain.agents import create_agent
    from langchain.tools import tool
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langgraph.checkpoint.memory import InMemorySaver

    class ToolFake(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    tool_calls = {"n": 0}

    @tool
    async def slow_tool(x: int) -> str:
        """Sleep then return."""
        tool_calls["n"] += 1
        await asyncio.sleep(0.5)
        return f"done {x}"

    def make_single_call_agent():
        fake = ToolFake(
            responses=[
                AIMessage(content="", tool_calls=[{"name": "slow_tool", "args": {"x": 1}, "id": "a"}]),
                AIMessage(content="done"),
            ]
        )
        return create_agent(model=fake, tools=[slow_tool])

    async def _run() -> tuple[float, float]:
        # -- Async loop: ainvoke works, 4-message transcript, tool ran -------
        agent = make_single_call_agent()
        result = await agent.ainvoke({"messages": [{"role": "user", "content": "go"}]})
        kinds = [type(m).__name__ for m in result["messages"]]
        assert kinds == ["HumanMessage", "AIMessage", "ToolMessage", "AIMessage"], kinds
        assert tool_calls["n"] == 1, tool_calls

        # -- Timing: N concurrent runs overlap (specs/A_async.md finding 2) --
        n = 5
        agents = [make_single_call_agent() for _ in range(n)]
        t0 = time.perf_counter()
        await asyncio.gather(
            *[a.ainvoke({"messages": [{"role": "user", "content": "go"}]}) for a in agents]
        )
        concurrent_elapsed = time.perf_counter() - t0
        sequential_estimate = n * 0.5
        assert concurrent_elapsed < 0.6 * sequential_estimate, (
            concurrent_elapsed,
            sequential_estimate,
        )
        return concurrent_elapsed, sequential_estimate

    concurrent_elapsed, sequential_estimate = asyncio.run(_run())
    print(
        f"      (concurrency: {concurrent_elapsed:.2f}s for 5 runs vs "
        f"{sequential_estimate:.2f}s sequential estimate)"
    )

    # -- Trace assertion: N concurrent runs -> N distinct trace ids ----------
    if os.getenv("MLFLOW_TRACING", "1") != "0":
        import mlflow

        async def _run_traced(n: int) -> None:
            agents = [make_single_call_agent() for _ in range(n)]
            await asyncio.gather(
                *[a.ainvoke({"messages": [{"role": "user", "content": "go"}]}) for a in agents]
            )

        n = 6
        asyncio.run(_run_traced(n))
        traces = mlflow.search_traces(return_type="list", max_results=n, flush=True)
        trace_ids = {t.info.trace_id for t in traces[:n]}
        assert len(trace_ids) == n, (len(trace_ids), n)
        print(f"      ({n} concurrent runs -> {len(trace_ids)} distinct trace ids)")

    # -- Checkpointer safe path: distinct thread_ids stay isolated -----------
    async def _run_checkpointed() -> list[int]:
        checkpointer = InMemorySaver()
        fake = ToolFake(responses=[AIMessage(content="ok") for _ in range(10)])
        agent = create_agent(model=fake, tools=[], checkpointer=checkpointer)
        n = 5
        results = await asyncio.gather(
            *[
                agent.ainvoke(
                    {"messages": [{"role": "user", "content": f"msg{i}"}]},
                    {"configurable": {"thread_id": f"smoke-thread-{i}"}},
                )
                for i in range(n)
            ]
        )
        return [len(r["messages"]) for r in results]

    counts = asyncio.run(_run_checkpointed())
    assert counts == [2, 2, 2, 2, 2], counts


def check_mcp() -> None:
    """Regression guard for spec G (specs/G_mcp.md): MCP integration is fully
    offline-testable because the time server is a local subprocess (no
    network, no API key needed) -- only the chat model needs faking.

    Asserts:
      - both `get_current_time` and `convert_time` are discovered from the
        real MCP server subprocess.
      - the agent loop produces the standard 4-message transcript when
        driven by a scripted fake model that calls `get_current_time`.
      - the MCP `tool_interceptor` fired for the MCP tool call.
      - the ToolMessage's content is a LIST of content blocks, not a str --
        the regression guard for D2 (the finding most likely to change
        under a langchain-mcp-adapters upgrade).
      - a SEPARATE agent run that only calls the local `get_weather` tool
        does NOT fire the MCP tool_interceptor, while the agent-level
        `wrap_tool_call` middleware DOES fire for it -- the D4
        interceptor-vs-middleware scoping comparison.
      - (POSIX only) no `mcp_server_time` subprocess is left running after
        the checks complete.
    """
    import asyncio
    import subprocess
    import sys

    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage

    mcp_example = import_module(EXAMPLES / "15_mcp.py")

    class ToolFake(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    async def _run():
        fake_time = ToolFake(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[{"name": "get_current_time", "args": {"timezone": "UTC"}, "id": "t1"}],
                ),
                AIMessage(content="It is currently that time in UTC."),
            ]
        )
        agent, mcp_tools, interceptor_calls, middleware_calls = await mcp_example.build_agent(fake_time)

        names = {t.name for t in mcp_tools}
        assert names == {"get_current_time", "convert_time"}, names

        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": "what time is it in UTC?"}]}
        )
        kinds = [type(m).__name__ for m in result["messages"]]
        assert kinds == ["HumanMessage", "AIMessage", "ToolMessage", "AIMessage"], kinds

        tool_message = result["messages"][2]
        assert isinstance(tool_message.content, list), type(tool_message.content)

        assert interceptor_calls == ["get_current_time"], interceptor_calls
        assert middleware_calls == ["get_current_time"], middleware_calls

        # Fresh build_agent() -> fresh interceptor/middleware closures --
        # calling ONLY the local tool. The MCP interceptor must not see it;
        # the agent-level middleware must.
        fake_weather = ToolFake(
            responses=[
                AIMessage(content="", tool_calls=[{"name": "get_weather", "args": {"city": "SF"}, "id": "t2"}]),
                AIMessage(content="Sunny in SF."),
            ]
        )
        agent2, _, interceptor_calls2, middleware_calls2 = await mcp_example.build_agent(fake_weather)
        await agent2.ainvoke({"messages": [{"role": "user", "content": "weather in SF?"}]})
        assert interceptor_calls2 == [], interceptor_calls2
        assert middleware_calls2 == ["get_weather"], middleware_calls2

    asyncio.run(_run())

    if sys.platform != "win32":
        ps_out = subprocess.run(["ps", "aux"], capture_output=True, text=True).stdout
        leaked = [
            line for line in ps_out.splitlines()
            if "mcp_server_time" in line and "grep" not in line
        ]
        assert not leaked, f"leaked mcp_server_time subprocess(es): {leaked}"


def check_subagents() -> None:
    """Regression guard for spec H (specs/H_subagents_context.md): the
    delegation boundary is real and offline-testable.

    Asserts:
      - the naive inline run and the delegated run produce different message
        counts, and the delegated parent transcript has MEASURABLY fewer
        tokens than the naive one (the core claim: subagents keep bulk MCP
        payloads out of the parent's context) -- generous margin, not an
        exact percentage, since real numbers vary slightly run to run.
      - all three outbound modes (final message / authored summary /
        structured output) run fully offline with scripted fake models and
        return the expected shape.
      - the delegation boundary nests as ONE trace: the `delegate` `TOOL`
        span has a `CHAIN` descendant (the subagent's own `LangGraph` run).
      - an unhandled subagent tool error propagates all the way to the
        top-level caller (default create_agent behavior, per spec C).
      - the SAME failure wrapped in `ToolErrorMiddleware(aon_error=...)` on
        the PARENT produces a normal 4-message transcript instead of
        raising.
      - (POSIX only) no `mcp_server_time` subprocess is left running after
        the checks complete.
    """
    import asyncio
    import subprocess
    import sys

    from langchain.agents.middleware import ToolErrorMiddleware
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.messages.utils import count_tokens_approximately

    m16 = import_module(EXAMPLES / "16_subagents.py")

    class ToolFake(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    def convert_calls():
        return [
            AIMessage(
                content="",
                tool_calls=[{
                    "name": "convert_time",
                    "args": {"source_timezone": "UTC", "time": "12:00", "target_timezone": tz},
                    "id": f"c{i}",
                }],
            )
            for i, tz in enumerate(m16.TIMEZONES)
        ]

    async def _run():
        mcp_tools = await m16.get_mcp_tools()
        assert {t.name for t in mcp_tools} == {"get_current_time", "convert_time"}

        # --- core claim: naive vs. delegated parent-context token count ---
        fake_naive = ToolFake(responses=[*convert_calls(), AIMessage(content="summary done")])
        naive_msgs = await m16.run_naive_inline(fake_naive, mcp_tools)
        naive_tokens = count_tokens_approximately(naive_msgs)

        ctx = m16.DelegationContext(reference_time="12:00", source_timezone="UTC")
        task = f"Convert the reference time to {', '.join(m16.TIMEZONES)}."

        fake_parent = ToolFake(
            responses=[
                AIMessage(content="", tool_calls=[{"name": "delegate", "args": {"task": task}, "id": "p1"}]),
                AIMessage(content="done"),
            ]
        )
        fake_sub = ToolFake(responses=[*convert_calls(), AIMessage(content="Here are the conversions.")])
        delegate_tool = m16.make_delegate_tool(fake_sub, mcp_tools)
        parent = m16.create_agent(
            model=fake_parent, tools=[delegate_tool], context_schema=m16.DelegationContext
        )
        result = await parent.ainvoke(
            {"messages": [{"role": "user", "content": task}]}, context=ctx
        )
        delegated_tokens = count_tokens_approximately(result["messages"])

        # Generous margin -- measured reduction was ~85-98% depending on
        # exact scenario; assert well short of that so this isn't brittle.
        assert delegated_tokens < 0.5 * naive_tokens, (delegated_tokens, naive_tokens)
        assert len(result["messages"]) < len(naive_msgs), (len(result["messages"]), len(naive_msgs))

        kinds = [type(m).__name__ for m in result["messages"]]
        assert kinds == ["HumanMessage", "AIMessage", "ToolMessage", "AIMessage"], kinds

        # --- trace nesting: delegate TOOL span has a CHAIN descendant ---
        # Checked IMMEDIATELY after the parent invocation above, before any
        # other agent call -- mlflow.search_traces(max_results=1) returns the
        # MOST RECENT trace, and the outbound-mode calls below each produce
        # their own trace that would otherwise shadow this one.
        import mlflow
        from mlflow.entities import SpanType

        mlflow.flush_trace_async_logging(terminate=False)
        traces = mlflow.search_traces(return_type="list", max_results=1)
        trace = traces[0]
        tool_spans = trace.search_spans(span_type=SpanType.TOOL, name="delegate")
        assert tool_spans, "expected a delegate TOOL span"
        delegate_span_id = tool_spans[0].span_id
        descendants = [s for s in trace.data.spans if s.parent_id == delegate_span_id]
        assert any(s.span_type == "CHAIN" for s in descendants), descendants

        # --- three outbound modes run offline ---
        fake_sub_final = ToolFake(responses=[*convert_calls(), AIMessage(content="Here are the conversions.")])
        final_msg = await m16.delegate_final_message(fake_sub_final, mcp_tools, task, ctx)
        assert isinstance(final_msg, str) and final_msg

        fake_sub_summary = ToolFake(
            responses=[*convert_calls(), AIMessage(content="Here are the conversions."), AIMessage(content="Distilled.")]
        )
        summary_msg = await m16.delegate_authored_summary(fake_sub_summary, mcp_tools, task, ctx)
        assert summary_msg == "Distilled."

        fake_sub_structured = ToolFake(
            responses=[
                *convert_calls(),
                AIMessage(
                    content="",
                    tool_calls=[{
                        "name": "ConversionResult",
                        "args": {"conversions": {"America/New_York": "07:00"}, "note": "done"},
                        "id": "cr1",
                    }],
                ),
            ]
        )
        structured = await m16.delegate_structured_output(fake_sub_structured, mcp_tools, task, ctx)
        assert structured.note == "done"

        # --- failure mode: unhandled propagates, wrapped recovers ---
        flaky_sub_model = ToolFake(
            responses=[AIMessage(content="", tool_calls=[{"name": "flaky_sub_tool", "args": {"reason": "x"}, "id": "f1"}])]
        )
        unhandled_parent = m16.create_agent(
            model=ToolFake(responses=[AIMessage(content="", tool_calls=[{"name": "delegate", "args": {"task": "go"}, "id": "p1"}])]),
            tools=[m16.make_flaky_delegate_tool(flaky_sub_model)],
        )
        try:
            await unhandled_parent.ainvoke({"messages": [{"role": "user", "content": "go"}]})
            raise AssertionError("expected ValueError to propagate unhandled")
        except ValueError:
            pass

        flaky_sub_model2 = ToolFake(
            responses=[AIMessage(content="", tool_calls=[{"name": "flaky_sub_tool", "args": {"reason": "x"}, "id": "f1"}])]
        )
        handled_parent = m16.create_agent(
            model=ToolFake(
                responses=[
                    AIMessage(content="", tool_calls=[{"name": "delegate", "args": {"task": "go"}, "id": "p1"}]),
                    AIMessage(content="recovered"),
                ]
            ),
            tools=[m16.make_flaky_delegate_tool(flaky_sub_model2)],
            middleware=[ToolErrorMiddleware(aon_error=m16.handle_delegate_error)],
        )
        r2 = await handled_parent.ainvoke({"messages": [{"role": "user", "content": "go"}]})
        kinds2 = [type(m).__name__ for m in r2["messages"]]
        assert kinds2 == ["HumanMessage", "AIMessage", "ToolMessage", "AIMessage"], kinds2

    asyncio.run(_run())

    if sys.platform != "win32":
        ps_out = subprocess.run(["ps", "aux"], capture_output=True, text=True).stdout
        leaked = [
            line for line in ps_out.splitlines()
            if "mcp_server_time" in line and "grep" not in line
        ]
        assert not leaked, f"leaked mcp_server_time subprocess(es): {leaked}"


def check_context_strategies() -> None:
    """Regression guard for spec H (specs/H_subagents_context.md): the
    four-way benchmark (naive / context editing / tool selection / subagent)
    runs fully offline and produces a measurable difference, per strategy.

    Asserts:
      - all four strategies run to completion with scripted fake models
        (no API key, no network beyond the local MCP subprocess).
      - the subagent row's persisted-transcript tokens are well below the
        naive row's (the flagship claim, generous margin).
      - the tool-selection row makes exactly DOUBLE the model calls of the
        naive row -- the "re-selects every turn" gotcha, asserted so a
        future langchain upgrade that changes this doesn't go unnoticed.
    """
    import asyncio

    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage

    m17 = import_module(EXAMPLES / "17_context_strategies.py")

    class ToolFake(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    async def _run():
        def make_naive():
            return ToolFake(responses=m17.real_turns())

        def make_ctx_edit():
            return ToolFake(responses=m17.real_turns())

        def make_tool_select():
            return ToolFake(responses=m17.build_tool_selection_responses())

        def make_subagent_pair():
            parent = ToolFake(
                responses=[
                    AIMessage(content="", tool_calls=[{"name": "delegate", "args": {"task": "convert times"}, "id": "p1"}]),
                    AIMessage(content="done"),
                ]
            )
            sub = ToolFake(responses=m17.real_turns())
            return parent, sub

        rows = await m17.run_benchmark(
            make_naive_model=make_naive,
            make_ctx_edit_model=make_ctx_edit,
            make_tool_select_model=make_tool_select,
            make_subagent_models=make_subagent_pair,
        )
        assert len(rows) == 4, rows
        by_strategy = {r["strategy"]: r for r in rows}

        naive_tokens = by_strategy["naive"]["persisted_tokens"]
        subagent_tokens = by_strategy["subagent"]["persisted_tokens"]
        assert subagent_tokens < 0.5 * naive_tokens, (subagent_tokens, naive_tokens)

        naive_calls = by_strategy["naive"]["model_calls"]
        tool_select_calls = by_strategy["tool selection"]["model_calls"]
        assert tool_select_calls == 2 * naive_calls, (tool_select_calls, naive_calls)

    asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())
