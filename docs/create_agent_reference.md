# `create_agent()` — complete kwarg reference

> Verified against **langchain 1.3.14** by introspecting the installed package
> (`inspect.signature(create_agent)`), cross-checked with the official docs:
> <https://docs.langchain.com/oss/python/langchain/agents>

```python
from langchain.agents import create_agent
```

`create_agent` builds and compiles a LangGraph state graph implementing the
tool-calling loop: **model → (tool calls? → tools → model → …) → done**. The
return value is a `CompiledStateGraph` — you use `.invoke()`, `.stream()`,
`.ainvoke()`, `.astream()`, and can embed it as a node in a bigger graph.

## The mental model

> **Agent = Model + Harness.** The model decides; the harness (prompt, tools,
> middleware, state) shapes what the model sees and what its decisions can do.

## Signature (authoritative)

| # | kwarg | type | default | one-liner | example |
|---|-------|------|---------|-----------|---------|
| 1 | `model` | `str \| BaseChatModel` | **required** | The LLM. `"provider:model"` string (resolved via `init_chat_model`) or an instance like `ChatAnthropic(...)` | [01](../examples/01_basic_agent.py) |
| 2 | `tools` | `Sequence[BaseTool \| Callable \| dict] \| None` | `None` | What the agent can *do*. Plain functions, `@tool` functions, or provider tool dicts. `None`/`[]` → model-only node, no loop | [02](../examples/02_tools.py) |
| 3 | `system_prompt` | `str \| SystemMessage \| None` | `None` | Static instructions prepended to every model call. Dynamic → `@dynamic_prompt` middleware | [03](../examples/03_system_prompt.py) |
| 4 | `middleware` | `Sequence[AgentMiddleware]` | `()` | The extension surface: hooks around every stage of the loop, plus a big built-in catalog | [07](../examples/07_builtin_middleware.py), [08](../examples/08_custom_middleware.py) |
| 5 | `response_format` | `ToolStrategy \| ProviderStrategy \| type \| dict \| None` | `None` | Guaranteed-shape final output in `result["structured_response"]` | [04](../examples/04_structured_output.py) |
| 6 | `state_schema` | `type[AgentState] \| None` | `None` | Extend agent state with custom, checkpointed, mutable fields | [06](../examples/06_state_and_context.py) |
| 7 | `context_schema` | `type \| None` | `None` | Shape of immutable per-run config passed as `invoke(..., context=...)` | [06](../examples/06_state_and_context.py) |
| 8 | `checkpointer` | `Checkpointer \| None` | `None` | Short-term memory: persists state per `thread_id`. Required for HITL/interrupts | [05](../examples/05_memory.py) |
| 9 | `store` | `BaseStore \| None` | `None` | Long-term memory: namespaced KV shared across threads/users, reachable from tools via `ToolRuntime.store` | [05](../examples/05_memory.py) |
| 10 | `interrupt_before` | `list[str] \| None` | `None` | Pause *before* named nodes (`"model"`, `"tools"`) — low-level HITL | [09](../examples/09_human_in_the_loop.py) |
| 11 | `interrupt_after` | `list[str] \| None` | `None` | Pause *after* named nodes | [09](../examples/09_human_in_the_loop.py) |
| 12 | `debug` | `bool` | `False` | Verbose logging of every node execution and state transition | — |
| 13 | `name` | `str \| None` | `None` | Graph name — used when this agent becomes a subgraph node in a multi-agent system | [template](../template/agent.py) |
| 14 | `cache` | `BaseCache \| None` | `None` | Accepted and plumbed into the graph, but **inert** — no node gets a `CachePolicy`, so nothing is ever cached. See [below](#cache-accepted-but-inert) | — |
| 15 | `transformers` | `Sequence[TransformerFactory] \| None` | `None` | Advanced: extra scope-aware `StreamTransformer` factories appended after agent defaults + middleware-declared ones | — |

## Invocation surface

```python
result = agent.invoke(
    {"messages": [{"role": "user", "content": "..."}],  # + custom state fields
     },
    config={"configurable": {"thread_id": "abc"}},       # checkpointer key
    context=MyContext(...),                              # context_schema instance
)

result["messages"]             # full transcript (Human/AI/Tool messages)
result["structured_response"]  # only when response_format is set
result["__interrupt__"]        # only when the run paused (HITL)
```

Streaming: `agent.stream(input, stream_mode="updates" | "messages" | "custom"
| "values" | "debug" | [list])` — see [10](../examples/10_streaming.py).

## `cache` — accepted, but inert

`cache: BaseCache[Any] | None = None` (`BaseCache` from `langgraph.cache.base`,
e.g. `InMemoryCache` from `langgraph.cache.memory`) looks like a normal
`create_agent` knob: it type-checks, it's accepted without warning, and it's
documented in the signature. **At langgraph 1.2.10 it does nothing.**

**What it does today: nothing.** Verified by introspection —

```python
agent = create_agent(model=model, tools=[], cache=InMemoryCache())
print([n for n in agent.nodes])                          # ['__start__', 'model']
print(agent.nodes["model"].cache_policy)                 # None
print(agent.nodes["__start__"].cache_policy)              # None

agent.invoke(prompt); agent.invoke(prompt)                # identical input, twice
print(len(cache._cache))                                  # 0
```

Two identical invokes leave the cache with **0 entries**. The second invoke is
not faster.

**Why:** LangGraph's caching is *node-level* — it only activates when a node
carries a `CachePolicy(key_func=..., ttl=...)`. `create_agent` threads the
`cache` object into the compiled graph's config, but it never attaches a
`CachePolicy` to the `model` node (or any node), and exposes no kwarg to do so.
The result is a cache that is reachable and structurally wired in, but has
nothing telling any node to use it.

**What to use instead** — `langchain-core`'s global LLM response cache:

```python
from langchain_core.caches import InMemoryCache
from langchain_core.globals import set_llm_cache

set_llm_cache(InMemoryCache())
```

This is a `langchain-core` global, not a `create_agent` feature, but it's what
people reaching for `cache=` actually want. Measured on identical invocations
against a real model: **≈0.8-1.0s → ≈0.001s (roughly 900-1500x, workload- and
network-dependent)** — consistent with the spec's own measurement of ~150x on a
different run; the exact multiplier moves with network latency, but the effect
(a live network call collapses to a dict lookup) is the reproducible part.

**Caveat:** `set_llm_cache` is **process-global** — it affects every
`ChatModel` instantiated in that process afterwards. Fine for a script or
notebook; a hazard in a server handling multiple users/requests, since one
call's cached response can silently answer another's identical prompt.

**Tracing note:** a cache hit is not invisible to MLflow. It still emits a
`CHAT_MODEL` span — just a near-zero-duration one. Measured: a fresh call
produced a `~700ms` `CHAT_MODEL` span; the cached repeat produced a
`CHAT_MODEL` span at **~0.4ms**. The span isn't skipped, which is arguably a
*better* teaching visual than a missing span — you can literally watch the
duration collapse to noise while everything else about the trace shape stays
identical. See [docs/mlflow_tracing_reference.md](mlflow_tracing_reference.md#3-span-types)
for this and other diagnostic trace-reading patterns.

## Deploying: logging the agent as an MLflow model

See [14](../examples/14_model_logging.py) for the full runnable version. This
section covers what's non-obvious.

**You cannot log a live agent object at langchain 1.x:**

```python
mlflow.langchain.log_model(lc_model=agent, name="obj_agent")
```

raises immediately —

```
MlflowException: LangChain v1 onward only supports models-from-code, i.e., the
'lc_model' argument value must be a path containing the LangChain model code.
```

There is no pickling fallback. **"models-from-code" — logging by file path,
not by object — is the only route.** `template/agent.py` is written so it can
serve as that file directly: it builds `agent` at module scope and ends with

```python
mlflow.models.set_model(agent)
```

which is what `mlflow.langchain.log_model(lc_model="template/agent.py", ...)`
picks up. That call is a no-op during normal use — importing the file and
invoking `agent` behaves exactly as it would without that line.

**The round trip:**

```python
info   = mlflow.langchain.log_model(lc_model="template/agent.py", name="kitchen-sink-agent",
                                     registered_model_name="my-agent")
loaded = mlflow.langchain.load_model(info.model_uri)
loaded.invoke({"messages": [...]})
```

`log_model` also sets the **active model** — every trace recorded afterward is
attributable to that exact version via `mlflow.search_traces(model_id=info.model_id)`.
Without this, "logging a model" is a checkbox; with it, runs are attributable
to a version. Verified: after log → load → invoke, `search_traces(model_id=...)`
returns the trace from that invoke. See
[docs/mlflow_tracing_reference.md §6](mlflow_tracing_reference.md#6-querying-traces)
for the rest of the `search_traces` surface (filters, `locations=`, `flush=`).

**Gotcha — logging a file with its own MLflow bootstrap:** `log_model()` and
`load_model()` **execute the target file in-process** (to introspect and
reconstruct the object). `template/agent.py` *also* has its own module-level
tracing setup (`mlflow.set_tracking_uri(...)` computed from `__file__`). Once
that file has been copied into the MLflow artifact store, `__file__` no longer
points at the repo, so that bootstrap recomputes a bogus path and repoints the
**global** tracking URI mid-operation — this isn't cosmetic, it made
`log_model()` itself fail (`Logged model with ID '...' not found`) in testing,
because the registration call started against one tracking store and finished
against another. **Fix:** set `MLFLOW_TRACING=0` in the environment around the
`log_model()`/`load_model()` calls; do the tracking/experiment/autolog setup
in the *calling* script instead (autolog is a process-wide patch, so it still
captures spans from the loaded graph regardless of this flag). See
[14](../examples/14_model_logging.py) for the exact pattern.

**Where artifacts land:** `mlruns/<experiment_id>/models/<model_id>/artifacts/`
on the SQLite backend — **not** `mlartifacts/`. `mlruns/` is already
gitignored, so no new gitignore entry is needed.

**Dependency inference is incomplete:** the auto-inferred `requirements.txt`
for `template/agent.py` captured `langchain`, `langchain-anthropic`, `pydantic`,
`mlflow`, and `cloudpickle` — but **not** `langgraph` or `python-dotenv`,
despite both being imported directly in the file. If you rely on this for a
real deployment, pass `pip_requirements` or `extra_pip_requirements` to
`log_model()` explicitly rather than trusting the inferred list.

**A logged agent invoked without `ANTHROPIC_API_KEY`** fails only once it
actually needs the network — construction succeeds with no key at all (`ChatAnthropic`
doesn't validate credentials until first use), and the eventual failure is an
informative `AuthenticationError` from the Anthropic client (`invalid x-api-key`
/ "Could not resolve authentication method"), not a mysterious one.

## Which knob do I reach for?

| I want to… | Use |
|---|---|
| change what the model *knows* per step | `@dynamic_prompt` / `before_model` middleware |
| change what the model *can do* | `tools`, or `request.override(tools=...)` in `wrap_model_call` |
| guarantee output shape | `response_format` |
| remember the conversation | `checkpointer` + `thread_id` |
| remember the *user* across conversations | `store` |
| pass per-request config (user id, flags) | `context_schema` |
| track custom run data | `state_schema` (+ middleware to update it) |
| get approval before dangerous tools | `HumanInTheLoopMiddleware` (+ `checkpointer`) |
| cap cost / loop length | `ModelCallLimitMiddleware`, `ToolCallLimitMiddleware` |
| survive flaky models/tools | `ModelFallbackMiddleware`, `ModelRetryMiddleware`, `ToolRetryMiddleware` |
| keep long chats under the context window | `SummarizationMiddleware`, `ContextEditingMiddleware`, or a trim hook |
| compose agents | `name` + embed the compiled graph as a node |

## Prompt registry (`mlflow.genai`)

`system_prompt` (row 3 above) can be a plain string — but in production you
usually want that string versioned, diffable, and swappable without a code
deploy. `mlflow.genai` ships a prompt registry for exactly this; see the
round-trip in [03_system_prompt.py](../examples/03_system_prompt.py)
(`demo_prompt_registry`).

Verified against the installed `mlflow==3.15.1` / SQLite backend
(`sqlite:///mlflow.db`, same one tracing already uses):

```python
import mlflow.genai as genai

registered = genai.register_prompt(
    name="my-prompt",
    template="You are a helpful assistant for {{user_name}}.",  # {{...}} = mustache-style variable
    commit_message="Initial version",
    tags={"team": "support"},
)
# registered.uri == "prompts:/my-prompt/1"

loaded = genai.load_prompt("prompts:/my-prompt/1")   # by explicit version
loaded.template                                       # the raw string back
loaded.format(user_name="Jack")                       # "...for Jack." — fills {{vars}}
```

**Versions.** Every `register_prompt` call with a changed template creates a
new, immutable version (`1`, `2`, ...) under the same name — never overwrites
in place. Old versions stay loadable forever by number.

**Aliases — the staging/production pointer pattern.** An alias is a mutable
name -> version pointer, so code can reference `@production` and get whatever
version was last promoted, with no redeploy:

```python
genai.set_prompt_alias("my-prompt", "production", version=3)
current = genai.load_prompt("prompts:/my-prompt@production")

# promote a new version later:
genai.set_prompt_alias("my-prompt", "production", version=4)

genai.delete_prompt_alias("my-prompt", "production")  # unpromote
```

**`search_prompts`.** Find registered prompts by name/tag filter:

```python
genai.search_prompts(filter_string="name = 'my-prompt'")
```

**`response_format` — pairs with [04_structured_output.py](../examples/04_structured_output.py).**
`register_prompt(..., response_format=MyPydanticModel)` lets a registered
prompt carry its structured-output schema alongside the prompt text, so
loading the prompt also tells you the shape its caller should pass as
`response_format` to `create_agent`. Not demonstrated in this repo (would
couple 03 and 04); see the `register_prompt` signature above for the kwarg.

**Cleanup.** `mlflow.genai` only exposes `delete_prompt_alias`,
`delete_prompt_model_config`, and `delete_prompt_tag` at the top level —
there is no top-level `delete_prompt(name)`. Full teardown (deleting a
version or an entire registered prompt) requires the lower-level client:

```python
from mlflow import MlflowClient

client = MlflowClient()
client.delete_prompt_version("my-prompt", "3")
client.delete_prompt("my-prompt")   # only after all versions are gone
```
