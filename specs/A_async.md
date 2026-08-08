# Spec A — Async (`11_async.py`) + Concurrency (`12_concurrency.py`)

**Status:** specced, not implemented
**Roadmap item:** A — see [ROADMAP.md](../ROADMAP.md)
**Design session:** 2026-08-07
**Verified against:** langchain 1.3.14, langgraph 1.2.10, mlflow 3.15.1

---

## 1. What this item is

Add async coverage to a repo that is currently 100% synchronous, and do it
without repeating the myth that async is what makes agent tool calls parallel.

Item A was originally one example. The design session split it in two, because
research turned up that "async" and "concurrency" are **not the same lesson** in
`create_agent` — and conflating them would teach something false.

---

## 2. Research findings that drove the design

All measured locally with `FakeMessagesListChatModel` (no API key). Reproduce
before implementing; these are the load-bearing facts.

| # | Finding | Measured | Consequence |
|---|---|---|---|
| 1 | Async tools work under `ainvoke` | 4-message transcript, tool ran | Async is smoke-testable with no API key |
| 2 | `asyncio.gather` over N agent runs genuinely overlaps | 5 runs × 0.5s tool → **0.66s** (vs ~2.5s sequential, 3.8×) | Fan-out is a real, demonstrable win; timing assertion is safe at this margin |
| 3 | MLflow traces stay separate under concurrency | 6 concurrent runs → 6 distinct traces, 9 spans each, `CHAIN`/`CHAT_MODEL`/`TOOL` | Concurrency does **not** scramble traces — worth showing explicitly |
| 4 | **Intra-turn tool calls already run concurrently** | 3 tool calls in one `AIMessage` → **0.51s** (vs 1.5s sequential) | Nothing to enable; this is automatic |
| 5 | **Sync `invoke` parallelizes them too**, via threadpool | Same 3 calls, sync → **0.51s** | ⚠️ "async makes tool calls parallel" is **FALSE**. Async's wins are fan-out + not blocking the loop |
| 6 | **Concurrent runs on one `thread_id` lose checkpointer updates** | 5 runs → 6 messages, expected 10, **4 silently lost** | Real race. Must be documented as a hazard |
| 7 | Distinct `thread_id`s are isolated | 5 threads → exactly 2 messages each | The safe pattern, and what the smoke test should guard |
| 8 | `run_all_examples.py` needs no changes | Uses `subprocess.run` | `asyncio.run(main())` in an example just works |
| 9 | `_shared.py` needs no async constructor | `make_model()` returns `ChatAnthropic`, which has `ainvoke`/`astream` | One helper serves both |

**Finding 5 is the reason this spec exists in its current shape.** The obvious
version of this example would have "proved" async speeds up tool calls by timing
async-with-3-tools against an imagined sequential baseline. That comparison is
dishonest — sync already does it. Example 12 leads with this correction.

---

## 3. Decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | **Split into `11_async.py` + `12_concurrency.py`** | Two distinct lessons (mechanics vs. throughput). Matches how 01–10 are each scoped to one point |
| D2 | **11 = async mechanics**: async tools, async middleware hooks (incl. `aon_error`), `ainvoke` | The 80% case someone reaches for first |
| D3 | **12 = concurrency**, thesis *"what you get free vs. what async buys"* | Leads with finding 5. Corrects a widespread misconception with measured numbers |
| D4 | **Example 10 keeps streaming ownership**, including `astream_events` v3 | One home per concept. 10 owns streaming *vocabulary*; if 11 re-taught modes, the async lesson would be unfindable. 11/12 use `astream` only where concurrency requires it (interleaving output from concurrent runs — something 10 structurally cannot show) |
| D5 | **Familiar tools, new scenario** | Reuse 02's tool shapes so the sync→async diff stays readable; new task that actually needs concurrency so the motivation is real |
| D6 | **Stance: "async only where it pays"** | Documented as an explicit rule, not a vibe. Finding 5 makes the rule narrower than most write-ups claim |
| D7 | **Inline async notes** in `02_tools.py`, `08_custom_middleware.py`, `10_streaming.py`, `template/agent.py` | Async becomes a habit rather than a chapter |
| D8 | **New `docs/async_guide.md`** | Fourth prose reference, alongside the existing three |
| D9 | **Smoke test asserts timing overlap** | 3.8× margin (finding 2) makes `elapsed < 60% of sequential` robust. Proves concurrency works, not merely that it didn't crash |
| D10 | **Smoke test asserts the safe checkpointer path only** | Asserting a race is nondeterministic. Guard distinct-`thread_id` isolation (finding 7); document the race (finding 6) |
| D11 | **Show the trace-separation result in 12** | Verified (finding 3), reinforces the repo's tracing story, answers a real worry |
| D12 | **Checkpointer race → guide callout + `CLAUDE.md` gotcha** | It is exactly the "learned the hard way" genre the repo already keeps |

---

## 4. Deliverables

### 4.1 `examples/11_async.py` — async mechanics

Module docstring states the rule from D6 and points to `docs/async_guide.md`.

Covers, in order:
1. `async def` tool via `@tool` — the thing people need first.
2. `await agent.ainvoke(...)` — same transcript shape as sync (assert it).
3. **Async middleware hooks**, specifically `ToolErrorMiddleware(aon_error=...)`.
   Call out that async error handling is a *separate kwarg*, not an inferred
   variant of `on_error` — verified in the signature, and genuinely non-obvious.
4. A short "what this does NOT buy you" note pointing at 12.

Ends with `asyncio.run(main())`. Module-level tools/middleware so the smoke test
can import and construct them (repo convention).

**Explicitly out of scope:** stream modes (10 owns them), fan-out (12 owns it).

### 4.2 `examples/12_concurrency.py` — what's free vs. what async buys

Thesis stated in the docstring: *most agent parallelism is already automatic;
async buys you fan-out and a non-blocking loop.*

1. **Free tier** — 3 tool calls in one turn, timed under **both** `invoke` and
   `ainvoke`. Both ≈0.5s. Print both numbers; the point lands only with numbers.
2. **What async buys (a)** — `asyncio.gather` over N independent runs. Print
   concurrent vs. sequential-estimate elapsed.
3. **What async buys (b)** — streaming interleaved output from concurrent runs
   via `astream` (the one streaming use that belongs here, per D4).
4. **Trace check** — after the fan-out, `mlflow.search_traces(..., flush=True)`
   showing N runs → N distinct traces. Ties concurrency to the repo's tracing story.
5. **Hazard callout** — concurrent runs sharing a `thread_id` lose checkpointer
   updates; use distinct ids. Prose + a pointer to the guide, not a live race demo
   (per D10).

Use `flush=True` rather than the older `flush_trace_async_logging()` two-step.

### 4.3 `docs/async_guide.md`

Three sections (matching the round-2 selection — concurrency *patterns* live in
example 12, not here):

1. **The "where it pays" rule.** Async for: I/O-bound tools, fan-out across runs,
   any event-loop host (FastAPI), and MCP (whose client is await-only). Sync is
   fine otherwise. Include finding 5 prominently — *async is not how you get
   parallel tool calls; you already have those.*
2. **Sync→async migration table.** `invoke`→`ainvoke`, `stream`→`astream`,
   `stream_events`→`astream_events`, `def @tool`→`async def @tool`,
   `on_error`→`aon_error`.
3. **Async + tracing/checkpointer interactions.** Traces stay separate under
   concurrency (finding 3, with the measured span counts). The `thread_id` race
   (finding 6) with its numbers and the fix.

### 4.4 Inline notes (D7)

Short comment blocks, no restructuring:
- `02_tools.py` — async tool definition, pointer to 11.
- `08_custom_middleware.py` — async hook signatures, `aon_error`.
- `10_streaming.py` — `astream`/`astream_events` alongside sync; **10 remains the
  streaming reference** (D4).
- `template/agent.py` — every kwarg shown works identically under `ainvoke`.

### 4.5 `scripts/smoke_test.py`

- Import + construct 11 and 12 (existing per-example pattern).
- Async fake-model loop: `ToolFake` already works with `ainvoke`; assert the
  4-message transcript and that the async tool ran.
- **Timing assertion** (D9): N concurrent runs elapsed < 60% of sequential estimate.
- **Trace assertion**: N concurrent runs → N distinct trace ids.
- **Checkpointer safe path** (D10): N distinct `thread_id`s → exactly 2 messages each.
- Must stay API-key-free — all of the above is satisfiable with the fake model.

### 4.6 Repo-wide updates

- `README.md` — two rows in the kwarg→example table (async, concurrency); link
  `docs/async_guide.md` in the Docs section; extend the learning path past 10.
- `CLAUDE.md` — new gotcha: concurrent runs sharing a `thread_id` silently lose
  checkpointer updates; use distinct ids (D12).
- `ROADMAP.md` — mark A specced.

---

## 5. Consequences for later items

- **Numbering shifts.** MCP work lands at 13+, not 11+. Update ROADMAP item G/H.
- **Item G/H inherit async.** MCP's `client.get_tools()` is await-only; 11
  establishes the idiom those examples build on.
- **Item H gets its benchmark pattern from 12.** The "measure, tabulate, compare"
  shape in 12 is the template for H's four-way context-strategy comparison.
- **Item I** should absorb the trace-separation result rather than re-deriving it.

---

## 6. Deferred / not doing

| Item | Why |
|---|---|
| Async variants of every example (01–10) | Round-1 decision: dedicated examples + targeted inline notes. Full duplication would double ten files and blur each one's single point |
| Live demo of the checkpointer race | Nondeterministic; documented instead (D10) |
| `astream_events` v3 deep-dive in 11/12 | Belongs to example 10 (D4) |
| Rate limiting / backpressure under fan-out | Real production concern, but not a `create_agent` lesson. Guide gets a sentence, no code |
| Concurrency *patterns* section in the guide | Deselected in round 2 — example 12 carries it |

---

## 7. Done when

- [ ] `examples/11_async.py` and `examples/12_concurrency.py` run clean
- [ ] `docs/async_guide.md` written, all three sections, findings 3/5/6 with numbers
- [ ] Inline notes in 02, 08, 10, `template/agent.py`
- [ ] Smoke test: async loop, timing assertion, trace-count assertion, checkpointer safe path — all without an API key
- [ ] `uv run scripts/smoke_test.py` passes
- [ ] `uv run scripts/run_all_examples.py 11` passes live
- [ ] README rows + docs link; `CLAUDE.md` gotcha added
- [ ] Findings re-verified against installed versions at implementation time
