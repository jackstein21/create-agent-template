# Spec D — The `cache` kwarg (and what actually caches)

**Status:** specced, not implemented
**Roadmap item:** D — see [ROADMAP.md](../ROADMAP.md)
**Design session:** 2026-08-07 (specced autonomously — see §3 for flagged assumptions)
**Verified against:** langchain 1.3.14, langgraph 1.2.10, mlflow 3.15.1

---

## 1. What this item is

The roadmap scoped D as "show a cache hit and its effect on latency and traces."
Research killed that framing: **`create_agent`'s `cache` kwarg does nothing on its
own.** D became an item about a kwarg that looks functional and isn't — plus the
mechanism that actually works.

---

## 2. Research findings

### Finding 1 — ⚠️ `cache=` is inert in `create_agent`

```python
agent = create_agent(model=..., tools=[], cache=InMemoryCache())
agent.invoke(p); agent.invoke(p)      # identical input, twice
```

- Accepted without error.
- Second invoke **not** faster.
- The cache object holds **0 entries** afterwards.
- Cause: `agent.nodes` is `['__start__', 'model']` and **both have
  `cache_policy=None`**.

LangGraph caching is *node-level* and requires a `CachePolicy(key_func=…, ttl=…)`
per node. `create_agent` plumbs `cache` into the compiled graph but never attaches
a policy to any node, and exposes no kwarg to do so. So the kwarg is reachable,
type-checked, documented — and inert.

### Finding 2 — LLM-level caching works, and works well

```python
from langchain_core.caches import InMemoryCache
from langchain_core.globals import set_llm_cache
set_llm_cache(InMemoryCache())
```

Measured on identical invocations: **0.308s → 0.002s (≈150×).** This is what
people reaching for `cache=` actually want, and it is a `langchain-core` global,
not a `create_agent` feature.

### Finding 3 — a cache hit still produces a `CHAT_MODEL` span

| invoke | `CHAT_MODEL` spans | duration |
|---|---|---|
| 1st | 1 | 202 ms |
| 2nd (cached) | 1 | **0 ms** |

The span is not skipped. A cached call is visible as a near-zero-duration
`CHAT_MODEL` span — which is a *better* teaching visual than a missing span, and
directly contradicts the guess in the original roadmap ("a cached run that shows
no CHAT_MODEL span is a great teaching visual — confirm it behaves that way"). It
does not behave that way.

---

## 3. ⚠️ Assumptions made without asking

| # | Assumption | Basis | If wrong |
|---|---|---|---|
| A1 | **No new example.** D becomes a docs section + a corrected annotation in `template/agent.py` | Inferred rule: `create_agent` capabilities earn examples — but this one *isn't* a working capability. The useful mechanism (`set_llm_cache`) is `langchain-core`, not `create_agent` | Give D a small `13_cache.py` demonstrating `set_llm_cache` + the span timing |
| A2 | **`cache=`'s inertness is stated bluntly in the docs**, not softened | Consistent with the myth-correcting framings chosen in specs A and B | Soften to "requires node-level policies, not currently exposed" |
| A3 | **No custom `BaseCache` implementation** | Would demonstrate an interface that `create_agent` can't use anyway | Add one if the interface itself is worth teaching |
| A4 | **`set_llm_cache` is presented as the answer**, with its global-state caveat noted | It's the only thing that measurably works at this version | — |

---

## 4. Deliverables

### 4.1 `template/agent.py` — correct the annotation

`cache` is currently annotated inline as a real knob. Replace with the verified
truth: accepted, plumbed to the graph, **no effect** because no node carries a
`CachePolicy`. Point to the docs section.

This matters more than it sounds — the kitchen-sink template is where someone
copies from. Right now it implies the kwarg works.

### 4.2 `docs/create_agent_reference.md` — a `cache` entry worth reading

1. What the kwarg is (`BaseCache | None`, from `langgraph.cache.base`).
2. **What it does today: nothing**, with the evidence (nodes have
   `cache_policy=None`; cache stays empty).
3. Why: LangGraph caching is node-level; `create_agent` sets no policy.
4. **What to use instead**: `set_llm_cache(InMemoryCache())`, with the 150× number.
5. The caveat: `set_llm_cache` is process-global — it affects every model in the
   process, which is fine for a script and a hazard in a server.
6. Tracing note: a cache hit still emits a `CHAT_MODEL` span at ~0 ms (finding 3).

### 4.3 `CLAUDE.md`

New gotcha: `create_agent(cache=…)` is inert at langgraph 1.2.10 — it's accepted
and does nothing. Use `set_llm_cache` for model-level caching. **Re-check on
upgrade**, since this is exactly the kind of thing a minor release fixes.

### 4.4 `scripts/smoke_test.py`

One assertion, and it's a tripwire rather than a test of our own code: after two
identical invokes with `cache=InMemoryCache()`, the cache is still empty. If a
future langgraph starts populating it, the assertion fails and tells us the docs
are now wrong. Cheap, deterministic, no API key.

---

## 5. Deferred / not doing

| Item | Why |
|---|---|
| Persistent cache backend | `langgraph.cache.sqlite` does not exist at 1.2.10; and node caching is unreachable via `create_agent` anyway |
| Building the graph manually to attach `CachePolicy` | Leaves `create_agent` territory entirely — a LangGraph lesson, not this repo's |
| Cache-invalidation strategy | No working cache to invalidate |
| `cache` × `checkpointer` interaction | Moot while `cache` is inert |

---

## 6. Done when

- [ ] `template/agent.py`'s `cache` annotation states it is inert
- [ ] `docs/create_agent_reference.md` has the full entry incl. `set_llm_cache` and the 150× number
- [ ] `CLAUDE.md` gotcha added, flagged for re-check on upgrade
- [ ] Smoke test asserts the cache stays empty (tripwire)
- [ ] Finding 3 (cached call still emits a ~0 ms `CHAT_MODEL` span) handed to item I
- [ ] Re-verify findings 1–2 against installed versions at implementation time
