# Provider interchange — what changes when you swap the model

This template defaults to `ChatAnthropic`. `create_agent` is provider-agnostic
by design, but a few things behave differently per backend SDK. This page is
the checklist for swapping providers.

## The two model forms

```python
# 1. String — maximal portability. init_chat_model resolves the integration.
agent = create_agent(model="anthropic:claude-opus-5", ...)
agent = create_agent(model="openai:gpt-...", ...)
agent = create_agent(model="google_genai:gemini-...", ...)

# 2. Instance — needed for provider-specific kwargs.
from langchain_anthropic import ChatAnthropic
model = ChatAnthropic(model="claude-opus-5", max_tokens=4096)
```

Each string prefix requires its integration package installed
(`langchain-anthropic`, `langchain-openai`, `langchain-google-genai`, …).

## Where providers differ

### 1. `response_format` (the big one)

| Aspect | Anthropic | OpenAI | Others |
|---|---|---|---|
| Auto-selected strategy for a bare Pydantic schema | `ProviderStrategy` (native structured output) | `ProviderStrategy` | `ToolStrategy` unless the provider is on the native list (OpenAI, Anthropic, Grok, Gemini) |
| `ProviderStrategy(strict=True)` | ignored | enforced (also xAI) | ignored |
| Union-of-schemas | `ToolStrategy` only | `ToolStrategy` only | `ToolStrategy` only |

**Rule of thumb:** bare schema is fine everywhere (LangChain picks); reach for
explicit `ToolStrategy` when you need Unions, custom error handling, or a
provider without native support.

### 2. Model-construction kwargs (never on `create_agent`)

Provider knobs live on the chat-model instance:

| Concern | ChatAnthropic | ChatOpenAI |
|---|---|---|
| output cap | `max_tokens` | `max_tokens` / `max_completion_tokens` |
| reasoning | `thinking={...}` (adaptive on current Claude models) | `reasoning_effort` |
| beta features | `betas=[...]` | — |
| sampling | current Claude models reject `temperature`/`top_p` — steer via prompt | `temperature` etc. accepted |

### 3. Provider-specific middleware

`AnthropicPromptCachingMiddleware`, `ClaudeBashToolMiddleware`,
`*ClaudeTextEditor*`, `*ClaudeMemory*` (from `langchain_anthropic.middleware`)
wrap **Anthropic server-defined tools / cache_control** — delete them when
moving off Claude. `ProviderToolSearchMiddleware` works only on providers with
server-side tool search (Anthropic Claude 4+, recent OpenAI).

### 4. Message/content shapes

LangChain normalizes messages, so transcripts port across providers. Edge
cases: provider-native tool dicts in `tools` (e.g. Anthropic web search
`{"type": "web_search_20260209", ...}`) are provider-locked by definition, and
token-streaming granularity varies by SDK.

### 5. Anthropic model ids used in this template

| id | tier |
|---|---|
| `claude-opus-5` | default here — most capable Opus, coding/agentic workhorse |
| `claude-sonnet-5` | speed/intelligence balance |
| `claude-haiku-4-5` | fast + cheap (summarizers, tool selectors, subagents) |

Set `CREATE_AGENT_MODEL` in `.env` to switch every example at once.

## Swap checklist

1. Install the provider package; change the model string/instance.
2. Remove provider-specific middleware (§3) and provider-native tool dicts.
3. Re-check `response_format` behavior (§1) — Unions and `strict` especially.
4. Move sampling/reasoning kwargs to the new model's equivalents (§2).
5. Re-run `examples/` — they are the regression suite.
