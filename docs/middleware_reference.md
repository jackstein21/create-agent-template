# Middleware reference

> Source: <https://docs.langchain.com/oss/python/langchain/middleware>
> Exports verified against installed `langchain.agents.middleware` (1.3.14).

Middleware is *the* extension mechanism of `create_agent`. Everything that used
to be a bespoke kwarg (dynamic prompts, trimming, HITL, retries…) is now a
middleware you drop into the `middleware=[...]` list.

## Hook lifecycle

```
invoke
  └─ before_agent            (once)
       └─ LOOP:
            before_model     (every model call)
            wrap_model_call  (around the call — can retry/replace/rewrite)
            after_model
            wrap_tool_call   (around each tool execution)
       └─ after_agent        (once)
```

**Ordering with `middleware=[m1, m2, m3]`:** `before_*` run m1→m2→m3;
`wrap_*` nest m1(m2(m3(handler))); `after_*` run in reverse m3→m2→m1.

## Two ways to write one

**Decorators** — one hook, minimal ceremony:

```python
from langchain.agents.middleware import (
    before_agent, before_model, after_model, after_agent,
    wrap_model_call, wrap_tool_call, dynamic_prompt, hook_config,
)

@before_model
def trim(state: AgentState, runtime: Runtime) -> dict | None:
    ...            # return dict → merged into state; None → no change

@after_model
@hook_config(can_jump_to=["end"])        # enable jumps: "end" | "tools" | "model"
def guard(state, runtime):
    return {"jump_to": "end"} if blocked(state) else None

@wrap_model_call
def retry(request: ModelRequest, handler) -> ModelResponse:
    return handler(request)              # call 0..n times; override request first
```

**`AgentMiddleware` subclass** — several hooks together, plus class attributes:
`state_schema` (fields this middleware adds to state), `tools` (tools it ships),
`transformers` (stream transformers it registers). Async variants exist for
every hook (`abefore_model`, …).

**`ModelRequest`** (what wrap_model_call sees): `.messages`, `.system_message`,
`.model`, `.tools`, `.state`, `.runtime` — and `.override(**changes)` to swap
any of them for this one call.

## Built-in catalog (langchain 1.3.14)

| Middleware | Job | Key params (defaults) |
|---|---|---|
| `SummarizationMiddleware` | Replace old turns with a summary when context grows | `model` (req), `trigger=("tokens", N)` or clauses, `keep=("messages", 20)`, `summary_prompt`, `trim_tokens_to_summarize=4000` |
| `ContextEditingMiddleware` | Clear old tool outputs (Claude-style context editing) | `edits=[ClearToolUsesEdit(trigger=100000, keep=3, clear_tool_inputs=False, exclude_tools=(), placeholder="[cleared]")]`, `token_count_method="approximate"` |
| `HumanInTheLoopMiddleware` | Pause for approve/edit/reject on chosen tools (needs checkpointer) | `interrupt_on={"tool": {"allowed_decisions": [...]}} \| False}` |
| `ModelCallLimitMiddleware` | Cap model calls | `thread_limit`, `run_limit`, `exit_behavior="end"\|"error"` |
| `ToolCallLimitMiddleware` | Cap tool calls (global or per-tool) | `tool_name=None`, `thread_limit`, `run_limit`, `exit_behavior="continue"\|"error"\|"end"` |
| `ModelFallbackMiddleware` | Try other models when the primary errors | `first_model, *additional_models` |
| `ModelRetryMiddleware` | Retry failed model calls w/ backoff | `max_retries=2`, `retry_on=(Exception,)`, `on_failure="continue"`, `backoff_factor=2.0`, `initial_delay=1.0`, `max_delay=60.0`, `jitter=True` |
| `ToolRetryMiddleware` | Retry failed tool calls w/ backoff | same shape as ModelRetry + `tools=[...]` filter |
| `ToolErrorMiddleware` | Custom formatting/handling of tool exceptions | `on_error(exc, request) -> str\|None`, `aon_error`, `tools` |
| `PIIMiddleware` | Detect/handle PII in input/output/tool results | `pii_type` (`email`, `credit_card`, `ip`, `mac_address`, `url`, or custom), `strategy="redact"\|"block"\|"mask"\|"hash"`, `detector`, `apply_to_input=True`, `apply_to_output=False`, `apply_to_tool_results=False` |
| `LLMToolSelectorMiddleware` | Pre-select relevant tools with a (cheap) LLM when you have many | `model`, `system_prompt`, `max_tools`, `always_include` |
| `ProviderToolSearchMiddleware` | Defer tools behind provider-side tool search (Anthropic Claude 4+, OpenAI) | `searchable_tools` |
| `LLMToolEmulator` | Emulate tool results with an LLM (testing!) | `tools=None` (all), `model` |
| `TodoListMiddleware` | Give the agent a `write_todos` planning tool | `system_prompt`, `tool_description` |
| `ShellToolMiddleware` | Persistent shell tool with execution policies | `workspace_root`, `execution_policy` (`HostExecutionPolicy`, `DockerExecutionPolicy`, `CodexSandboxExecutionPolicy`), `redaction_rules`, `env`, … |
| `FilesystemFileSearchMiddleware` | Glob/grep file search tools | `root_path` (req), `use_ripgrep=True`, `max_file_size_mb=10` |

Decorator aliases also exist for most built-ins (`summarization`,
`human_in_the_loop`, `pii`, `tool_retry`, …) — see
`dir(langchain.agents.middleware)`.

## Provider-specific (langchain_anthropic.middleware)

| Middleware | Job |
|---|---|
| `AnthropicPromptCachingMiddleware` | Insert `cache_control` breakpoints so the stable prefix (system prompt + tools) is cached by the Claude API (~10% read cost) |
| `ClaudeBashToolMiddleware` | Claude's native bash tool wired to a local shell |
| `FilesystemClaudeTextEditorMiddleware` / `StateClaudeTextEditorMiddleware` | Claude's native text-editor tool backed by disk / by agent state |
| `FilesystemClaudeMemoryMiddleware` / `StateClaudeMemoryMiddleware` | Claude's memory tool backed by disk / state |
| `StateFileSearchMiddleware` | File search over state-backed files |

These use Anthropic *server-defined* tool types under the hood — they will not
work on other providers; remove them when swapping the model. (See
`docs/provider_interchange.md`.)

## Ecosystem: deepagents

The `deepagents` package layers more middleware on the same protocol —
`FilesystemMiddleware`, `SubAgentMiddleware`, `RubricMiddleware` — worth
knowing they exist; not installed in this template.
