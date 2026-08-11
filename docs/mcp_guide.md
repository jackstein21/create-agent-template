# MCP — connecting `create_agent` to real servers

`examples/15_mcp.py` covers the runnable example: connect, discover, run the
agent, the content-blocks gotcha, and `tool_interceptors` vs. middleware. This
page is the prose reference for the parts that don't fit in code comments —
transports, the stateless-vs-stateful call, partial server capabilities, and
the interceptor/middleware decision table.

All findings below were verified locally against `langchain-mcp-adapters
0.3.2`, `mcp 1.29.0`, and `mcp-server-time 2026.7.10` — no network, no API
key, fully reproducible (see `specs/G_mcp.md` for the original research
session).

## 1. Transports

`MultiServerMCPClient` takes a dict of server configs, keyed by server name,
each a `TypedDict` with a `transport` field:

| Transport | `TypedDict` | Use for |
|---|---|---|
| `stdio` | `StdioConnection` | Local subprocess servers — `command`, `args`, optional `env`/`cwd`. What `examples/15_mcp.py` uses (`sys.executable -m mcp_server_time`). |
| `streamable_http` | `StreamableHttpConnection` | Remote/hosted servers over HTTP. Takes `url`, optional `headers` (e.g. `Authorization`), and `auth` (an `httpx.Auth` instance) for OAuth-style flows. |
| `sse` | `SSEConnection` | Server-Sent Events — the transport `streamable_http` superseded. Still supported for servers that haven't migrated; prefer `streamable_http` for anything new. |
| `websocket` | `WebsocketConnection` | Persistent bidirectional connection over WebSocket. |

This template only runs `stdio` live (hermetic, no hosted server available).
`streamable_http`/`sse` are documented, not demonstrated — set them up the
same way as `stdio`, just with a `url` (+ `headers`/`auth`) instead of a
`command`.

## 2. Stateless vs. stateful calls

`client.get_tools()` (and `get_prompt`/`get_resources`/`get_server_info`) are
**stateless by default**: each call opens a fresh `ClientSession` — for
`stdio`, that means spawning a fresh subprocess — and tears it down before
returning. There is no `.close()`/`.aclose()` on `MultiServerMCPClient` to
call afterward; `dir(MultiServerMCPClient)` exposes only `get_prompt`,
`get_resources`, `get_server_info`, `get_tools`, and `session`. Verified: a
process check immediately after `get_tools()` shows zero leftover
`mcp_server_time` processes.

Reach for the stateful form, `async with client.session(name) as session:`,
when you need multiple calls to share server-side context (e.g. a server
that tracks state across `call_tool` invocations within one session, or you
want to avoid the per-call subprocess-spawn cost for a batch of calls):

```python
async with client.session("time") as session:
    tools = await load_mcp_tools(session)
    result = await session.call_tool("get_current_time", {"timezone": "UTC"})
```

The time server used here is stateless anyway (each `get_current_time` call
is independent), so `examples/15_mcp.py` uses the plain `get_tools()` form
throughout — that's the necessary baseline, not the lesson.

## 3. Servers implement only the sub-protocols they choose

MCP defines several sub-protocols — tools, prompts, resources, sampling — and
a server can implement any subset. `mcp-server-time` implements only tools.
Its advertised `ServerCapabilities` (from `client.get_server_info()`) show
this directly:

```
ServerCapabilities(experimental={}, logging=None, prompts=None,
                    resources=None, tools=ToolsCapability(listChanged=False),
                    completions=None, tasks=None)
```

`prompts=None` and `resources=None` — not populated, not empty, `None`.
Calling `client.get_prompt("time", ...)` or `client.get_resources("time")`
against a server like this doesn't return an empty list; it raises. In
practice the raised exception is nested — Python's `TaskGroup` machinery
wraps it — so what you actually see is an `ExceptionGroup` (possibly nested
two deep) whose innermost cause is `mcp.shared.exceptions.McpError: Method
not found`. Catch broadly (or use `except*` if you're on 3.11+ and want to
match structurally) rather than assuming a bare `McpError`.

**Takeaway:** before writing code against `get_prompt`/`get_resources` for a
new server, check `get_server_info()`'s capabilities first, or be ready to
catch the nested `ExceptionGroup` / `McpError`. This is also why
`examples/15_mcp.py` doesn't demonstrate prompts or resources — the chosen
server can't, and faking it would teach something that isn't real.

## 4. Content blocks, not strings

A local `@tool` in this repo returns a plain string:

```python
"Sunny in SF."
```

An MCP tool's return value — even when invoked directly via
`tool.ainvoke(...)`, or as the `content` of the `ToolMessage` a `create_agent`
run produces — is a **list of content blocks**:

```python
[{'type': 'text', 'text': '{\n  "timezone": "UTC", ...}', 'id': 'lc_...'}]
```

This is real langchain-mcp-adapters behavior (`langchain_mcp_adapters.tools`
converts MCP's `CallToolResult.content` — a list of `TextContent` /
`ImageContent` / etc. — into LangChain content blocks), not an artifact of
this one server. Any code that does `result.startswith(...)`,
`json.loads(result)`, or otherwise assumes a tool's return is `str` breaks
silently (wrong type, not an exception you'd necessarily catch) the moment
that tool turns out to be MCP-backed.

**Structured content, separately:** `CallToolResult` also has a
`structuredContent` field, which `langchain_mcp_adapters` surfaces as
`message.artifact["structured_content"]` (an `MCPToolArtifact` TypedDict)
*when the server populates it*. `mcp-server-time` doesn't — it only returns
JSON-formatted text inside a `TextContent` block, so `message.artifact` is
`None` here even though the text happens to look like JSON. Don't confuse
"the text content is JSON-shaped" with "structured content was returned" —
check `message.artifact` if you need to know which one actually happened.

## 5. `tool_interceptors` vs. middleware

Both let you wrap tool execution for a cross-cutting concern (logging,
retries, auth). They operate at different layers and see different things —
verified directly in `examples/15_mcp.py` by running the SAME agent against
one MCP tool call and one local tool call, with both mechanisms recording
which tool names they saw:

| | `tool_interceptors` (`MultiServerMCPClient(..., tool_interceptors=[...])`) | `wrap_tool_call` middleware (`create_agent(middleware=[...])`) |
|---|---|---|
| Scope | Per **MCP client** — wraps calls to that client's server(s) only | Per **agent** — wraps every tool call the agent makes |
| Sees local tools? | No — invisible outside this MCP client | Yes |
| Sees other agents using the same MCP client? | Yes | No (only calls from this agent) |
| Access to agent state/runtime | No — `request.runtime` is `None` outside a graph | Yes — full `ToolCallRequest`/graph state |
| Right for | Transport concerns: auth headers, retries, redaction, rate limiting at the MCP-client level | Agent concerns: approval, limits, policy, anything needing state |

Measured: an interceptor on the `time` MCP client recorded `['get_current_time']`
after two agent calls (one to the local `get_weather` tool, one to
`get_current_time`) — it never saw `get_weather`. A `wrap_tool_call`
middleware on the same agent recorded both `get_current_time` and
`get_weather`.

## 6. Tracing

MCP tool calls trace as ordinary `TOOL` spans under MLflow autolog — no
transport hop is visible in the trace tree:

```
LangGraph [CHAIN] → model [CHAIN] → ChatAnthropic [CHAT_MODEL]
                  → tools [CHAIN] → get_current_time [TOOL]
```

An MCP tool is indistinguishable from a local tool in the trace. This also
means a *failing* MCP tool call surfaces the same way a failing local tool
does: `MultiServerMCPClient`'s default `handle_tool_errors=True` catches the
server-side error and returns a `ToolMessage` with `status="error"` (verified
by calling `get_current_time` with an invalid timezone — the model sees a
readable error message, not an exception), so `ToolErrorMiddleware`/
`ToolRetryMiddleware` (see `docs/middleware_reference.md`) apply to MCP tools
exactly as they do to local ones.

## 7. Not covered here

- **Prompts & resources** (`get_prompt`, `get_resources`) exist in the MCP
  spec and in `langchain-mcp-adapters`, but `mcp-server-time` doesn't
  implement either sub-protocol (§3) — nothing here to demonstrate honestly.
- **`http`/`sse` transports as runnable code** — need a hosted server; the
  connection-config shape is documented in §1, not exercised live.
- **Elicitation / progress / logging callbacks** — real parts of the MCP
  spec, out of scope for this template.
- **Multiple simultaneous servers** — `MultiServerMCPClient` supports more
  than one entry in its `SERVERS` dict; one server keeps this lesson focused
  on the interceptor/middleware distinction rather than multi-server routing.
- **The MLflow MCP server registry** (`mlflow.genai.register_mcp_server` and
  friends) — a separate, disconnected governance layer for versioning and
  approving MCP servers, orthogonal to everything above. See §8.

## 8. Beyond the client: the MLflow MCP server registry

Everything above (§1–§7) is the **client** side: `create_agent` connecting to
a live MCP server through `MultiServerMCPClient` and using whatever tools it
discovers. `mlflow.genai` also ships a **server registry** —
`register_mcp_server`, `search_mcp_servers`, `set_mcp_server_alias`,
`refresh_mcp_server_version_tools`, and related functions — for tracking MCP
servers as versioned, governed records, independent of any running agent.
This section covers that registry: what it is, that it runs on this repo's
own OSS/SQLite setup, and — the important part — how disconnected it
currently is from the client side above.

Verified directly against the installed `mlflow==3.15.1` (SQLite backend, no
Databricks) in a scratch tracking store; nothing here is Databricks-gated.

### 8.1 What it is

A versioned, governed record of MCP servers, independent of `create_agent`:

```python
mlflow.genai.register_mcp_server(
    server_json: dict[str, Any],      # canonical MCP registry "server.json"
    source: str | None = None,
    status: Literal["draft", "active"] = "draft",
    tools: list[MCPTool] | None = ...,  # omit for best-effort auto-discovery
    create_access_endpoints_from_remotes: bool = False,
    mcp_server_access_headers: Mapping[str, str] | None = None,
) -> MCPServerVersion
```

Each `(name, version)` pair is an immutable `MCPServerVersion`; `name` alone
groups them into an `MCPServer` that carries `status` (`draft` / `active` /
`deprecated` / `deleted`), tags, and **aliases** — a named pointer to one
version (e.g. `"production" -> "1.0.0"`), settable with `set_mcp_server_alias`
and resolved with `get_mcp_server_version_by_alias`. That's the shape of the
answer to "which MCP tools is my agent allowed to use, and which version?" —
draft/active status plus an alias gives you a reviewable, promotable pointer,
the same shape as a model registry alias.

### 8.2 Runs on open-source MLflow + SQLite — not Databricks-gated

Worth stating up front: a lot of `mlflow.genai` (the review app / labeling
half of item K, for instance) raises `ImportError: The 'databricks-agents'
package is required...` without a Databricks tracking URI. The MCP registry
does not — every function used below ran clean against a local
`sqlite:///...` tracking store.

### 8.3 Round trip (verified)

```python
import mlflow

mlflow.set_tracking_uri("sqlite:///mlflow.db")  # same store this repo's examples use

server_json = {
    "name": "io.github.example/local-time",  # "<reverse-dns namespace>/<slug>"
    "version": "1.0.0",  # must be valid semver
    "description": "Local stdio time server used in examples/15_mcp.py.",
}

# tools=[] means "skip auto-discovery" -- see 8.5 for why that matters here.
version = mlflow.genai.register_mcp_server(server_json=server_json, status="draft", tools=[])
print(version.name, version.version, version.status)
# io.github.example/local-time 1.0.0 draft

mlflow.genai.set_mcp_server_alias(name=version.name, alias="production", version=version.version)
resolved = mlflow.genai.get_mcp_server_version_by_alias(name=version.name, alias="production")
assert resolved.version == "1.0.0"

drafts = [s.name for s in mlflow.genai.search_mcp_servers(filter_string="status = 'draft'")]
assert version.name in drafts
```

### 8.4 `server_json` is validated, and it is *not* the `SERVERS` dict from §1

Two findings worth calling out precisely:

**It validates for real.** `name` must match `<reverse-dns
namespace>/<slug>` (e.g. `io.github.example/local-time`) and `version` must
be a valid semantic version — both checked before anything is written.
Confirmed directly:

```python
mlflow.genai.register_mcp_server(server_json={"name": "local-time", "version": "1.0.0"})
# MlflowException: Invalid MCP server name. Expected '<reverse-dns namespace>/<server slug>'
# such as 'com.example/server-name'.

mlflow.genai.register_mcp_server(
    server_json={"name": "io.github.example/local-time", "version": "not-a-version"}
)
# MlflowException: Invalid semantic version for server_json.version: 'not-a-version'
```

**It is a different schema from §1's `SERVERS` dict, not a reuse of it.**
`server_json` is the canonical MCP **registry** `server.json` document —
`name`, `version`, `description`, optionally `remotes` (a list of hosted
`streamable-http`/`sse` endpoints) and `packages`. That is a *catalog*
description of a server. `SERVERS` in `examples/15_mcp.py` (§1 above) is a
`langchain-mcp-adapters` **connection config** — `{"transport": "stdio",
"command": sys.executable, "args": [...]}` — telling `MultiServerMCPClient`
how to actually reach a server. These describe the same conceptual server
from two different angles and do not convert into each other automatically;
keeping them in sync is a hand job this repo doesn't automate. (This
corrects this spec's own working assumption that reusing "G's server
descriptor" gives "one source of truth" — it doesn't, the shapes don't
overlap beyond `name`/`description` in spirit.)

### 8.5 The drift caveat is sharper than "it can go stale" for a local server

`refresh_mcp_server_version_tools` re-scrapes a server for its current tools
and overwrites the stored snapshot — but only by hitting a URL in
`server_json["remotes"]`. There is no stdio path into it at all. For a
server descriptor with no `remotes` (true of every local server in this
repo, including the one in `examples/15_mcp.py`):

- Registering with `tools` **omitted** does not error — it soft-fails to
  `tools=None` with a logged warning:
  `MCP tool discovery failed; creating version with tools=None: No usable
  MCP remote found in server_json.remotes for tool discovery.`
- Calling `refresh_mcp_server_version_tools` on that version **raises** the
  same underlying error instead of soft-failing:
  `MlflowException: No usable MCP remote found in server_json.remotes for
  tool discovery.`

So: for a purely local/stdio MCP server, the registry can never
auto-refresh its tool list — you either pass an explicit `tools=[...]` list
yourself at registration time, or treat the entry as identity/governance
metadata with no tool cache at all. For a genuinely remote
(`streamable_http`/`sse`) server, the cached tool list is a one-time
snapshot per version; nothing keeps it in sync automatically, and it goes
stale the moment the live server's tools change until someone calls
`refresh_mcp_server_version_tools` again. Either way: **the registry
governs (what was reviewed and approved); the live client (§2–§6 above) is
the only thing that actually executes tool calls, and is the real source of
truth for what a server can currently do.**

### 8.6 No read path back into the client, and no effect on traces

Two open questions from this item's design spec, answered empirically:

- **Does registering change how tool calls appear in an MLflow trace?** No.
  A registered server and a live `create_agent` run sharing the same MCP
  server are connected only by the human convention of using the same name
  — never by code. Tool calls trace exactly as described in §6 above
  whether or not that server has ever been registered.
- **Is there a read path back into `MultiServerMCPClient`?** No.
  `langchain-mcp-adapters` has no knowledge the registry exists, and nothing
  in the installed `mlflow` package references `MultiServerMCPClient` or
  `langchain_mcp_adapters` (confirmed by search over the installed
  package). The registry is a one-way, disconnected metadata store: useful
  for humans and CI gates asking "is this server version approved?", not
  something `create_agent` or the MCP client ever consult at run time.

### 8.7 When this earns its keep

Many MCP servers, across multiple environments, with a review/approval step
before a version is trusted, and an audit trail of who approved what and
when — that's a real fleet-management surface. It is not one local stdio
server in a tutorial. That's why this stays a documentation section rather
than an example: given §8.6, a runnable demo would only exercise the
registry API in isolation — it wouldn't gate, inform, or even appear
alongside a single real tool call the way `07`'s middleware-ordering demo or
`15`'s interceptor/middleware comparison do.
