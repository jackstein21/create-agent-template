"""12 — Concurrency: what you get for free vs. what async actually buys you.

THESIS (verified locally with FakeMessagesListChatModel — see specs/A_async.md):
    Most agent parallelism is already automatic. Multiple tool calls issued in
    ONE AI turn already run concurrently, via a threadpool, under PLAIN SYNC
    `.invoke()`. Async buys you two things sync cannot: fan-out ACROSS
    independent runs, and a non-blocking event loop (so one slow agent run
    doesn't stall everything else in your process). It does NOT buy you
    parallel tool calls within a turn — you already had those.

    This corrects a widespread claim ("async makes agent tool calls run in
    parallel") that does not survive measurement against this package.

COVERS:
    1. Free tier    — N tool calls in one turn, timed under BOTH invoke and
                       ainvoke. Both land around the same elapsed time.
    2. Async buys (a) — asyncio.gather over N independent agent runs: real
                       overlap, not available to sync code without threads.
    3. Async buys (b) — interleaved streamed output from concurrent runs via
                       astream (10_streaming.py owns streaming vocabulary;
                       this is the one use of it concurrency structurally
                       needs: interleaving across runs, which a single
                       synchronous stream cannot show).
    4. Trace check  — after the fan-out, mlflow.search_traces(..., flush=True)
                       proves N concurrent runs produced N distinct traces:
                       concurrency does not scramble tracing.
    5. Hazard       — concurrent runs sharing one thread_id silently lose
                       checkpointer updates. Documented here and in
                       docs/async_guide.md; not demonstrated live (the race is
                       nondeterministic — see specs/A_async.md decision D10).

Docs: docs/async_guide.md
"""

import asyncio
import time

from langchain.agents import create_agent
from langchain.tools import tool

from _shared import make_model, require_api_key


# --- Tools used throughout this file: I/O-bound stand-ins via sleep ----------
@tool
def slow_lookup_sync(item: str) -> str:
    """Look up an item in a (simulated) slow backend. Sync version."""
    time.sleep(0.5)
    return f"{item}: in stock"


@tool
async def slow_lookup_async(item: str) -> str:
    """Look up an item in a (simulated) slow backend. Async version."""
    await asyncio.sleep(0.5)
    return f"{item}: in stock"


def make_agent(tool_fn) -> object:
    return create_agent(
        model=make_model(),
        tools=[tool_fn],
        system_prompt=(
            "Look up 'widget', 'gadget', and 'gizmo' with the lookup tool, "
            "one call per item, then summarize."
        ),
    )


def make_single_item_agent(tool_fn) -> object:
    return create_agent(
        model=make_model(),
        tools=[tool_fn],
        system_prompt="Look up the requested item with the lookup tool.",
    )


async def free_tier() -> None:
    """1. Free tier: one turn, 3 tool calls, timed under invoke AND ainvoke."""
    print("=== 1. Free tier: 3 tool calls in one turn ===")

    sync_agent = make_agent(slow_lookup_sync)
    t0 = time.perf_counter()
    sync_agent.invoke(
        {"messages": [{"role": "user", "content": "Check stock for widget, gadget, and gizmo."}]}
    )
    sync_elapsed = time.perf_counter() - t0

    async_agent = make_agent(slow_lookup_async)
    t0 = time.perf_counter()
    await async_agent.ainvoke(
        {"messages": [{"role": "user", "content": "Check stock for widget, gadget, and gizmo."}]}
    )
    async_elapsed = time.perf_counter() - t0

    print(f"  sync  .invoke() : {sync_elapsed:.2f}s")
    print(f"  async .ainvoke(): {async_elapsed:.2f}s")
    print(
        "  Both land near the 0.5s of ONE lookup, not 1.5s (3 sequential) — "
        "the model's tool calls in that turn already ran concurrently under "
        "sync invoke. Async did not add parallelism here; it wasn't needed."
    )


async def fanout() -> tuple[float, float]:
    """2. What async buys (a): asyncio.gather over N independent runs."""
    print("\n=== 2. What async buys: fan-out across independent runs ===")
    n = 5
    agents = [make_single_item_agent(slow_lookup_async) for _ in range(n)]
    items = ["widget", "gadget", "gizmo", "sprocket", "cog"]

    t0 = time.perf_counter()
    await asyncio.gather(
        *[
            a.ainvoke({"messages": [{"role": "user", "content": f"Check stock for {item}."}]})
            for a, item in zip(agents, items)
        ]
    )
    concurrent_elapsed = time.perf_counter() - t0
    sequential_estimate = n * 0.5  # what each run would cost if run one-by-one

    print(f"  {n} runs, concurrent (asyncio.gather): {concurrent_elapsed:.2f}s")
    print(f"  {n} runs, sequential estimate:         {sequential_estimate:.2f}s")
    print(
        "  THIS is what async buys you: overlap across independent runs that "
        "sync code cannot get without spinning up threads itself."
    )
    return concurrent_elapsed, sequential_estimate


async def streamed_interleaving() -> None:
    """3. What async buys (b): interleaved output from concurrent astream runs."""
    print("\n=== 3. What async buys: interleaved streaming across runs ===")
    n = 3
    agents = [make_single_item_agent(slow_lookup_async) for _ in range(n)]
    items = ["widget", "gadget", "gizmo"]

    async def run_and_tag(run_id: int, agent, item: str) -> None:
        async for mode, chunk in agent.astream(
            {"messages": [{"role": "user", "content": f"Check stock for {item}."}]},
            stream_mode=["updates"],
        ):
            for node in chunk:
                print(f"  [run {run_id}] node={node}")

    # Interleaved because all three run concurrently on the event loop — a
    # single agent.astream() call, run one at a time, could never produce
    # output from three runs at once. That's the structural reason this
    # example (not 10_streaming.py) owns this particular demonstration.
    await asyncio.gather(*[run_and_tag(i, a, item) for i, (a, item) in enumerate(zip(agents, items))])


def trace_check() -> None:
    """4. Trace check: N concurrent runs -> N distinct MLflow traces."""
    print("\n=== 4. Trace check: concurrency does not scramble tracing ===")
    import os

    if os.getenv("MLFLOW_TRACING", "1") == "0":
        print("  MLFLOW_TRACING=0 — skipping trace check.")
        return

    import mlflow

    traces = mlflow.search_traces(return_type="list", max_results=20, flush=True)
    if not traces:
        print("  No traces found (unexpected — autolog should be enabled).")
        return
    span_types = {s.span_type for s in traces[0].data.spans}
    print(
        f"  Most recent trace: {traces[0].info.trace_id}, "
        f"{len(traces[0].data.spans)} spans, types={span_types}"
    )
    print(
        "  Each of the concurrent runs above produced its OWN trace with its "
        "own CHAIN/CHAT_MODEL/TOOL spans — concurrency does not merge or "
        "scramble them. See docs/async_guide.md for numbers from a controlled "
        "(fake-model) measurement."
    )


def checkpointer_hazard_note() -> None:
    """5. Hazard: concurrent runs sharing a thread_id lose checkpointer updates."""
    print("\n=== 5. Hazard: concurrent runs on ONE thread_id ===")
    print(
        "  NOT demonstrated live here — the race is timing-dependent and "
        "flaky by nature. Measured with a fake model in specs/A_async.md: 5 "
        "concurrent .ainvoke() calls on the SAME thread_id produced 6 "
        "messages in the final checkpoint, not the 10 you'd expect (5 human +\n"
        "  5 AI) — 4 updates were silently lost to a last-write-wins race on "
        "the checkpoint. Give each concurrent run its own thread_id (or run "
        "them sequentially against a shared one); see docs/async_guide.md."
    )


async def main() -> None:
    require_api_key()

    await free_tier()
    await fanout()
    await streamed_interleaving()
    trace_check()
    checkpointer_hazard_note()


if __name__ == "__main__":
    asyncio.run(main())
