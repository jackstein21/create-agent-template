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
| 14 | `cache` | `BaseCache \| None` | `None` | LangGraph node-level execution cache (not LLM response caching) | — |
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
