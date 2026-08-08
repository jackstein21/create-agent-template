# Spec G — Direct MCP integration (`15_mcp.py`)

**Status:** specced, not implemented
**Roadmap item:** G — see [ROADMAP.md](../ROADMAP.md)
**Design session:** 2026-08-07 (full Q&A)
**Verified against:** langchain 1.3.14, langchain-mcp-adapters 0.3.2, mcp 1.29.0, mcp-server-time 2026.7.10

---

## 1. What this item is

Connect `create_agent`'s `tools=` to a real MCP server, and answer a question
nothing online answers well: **when do you reach for MCP `tool_interceptors`
versus `create_agent` middleware?**

Dependencies are now installed as core (approved 2026-08-07):
`langchain-mcp-adapters>=0.3.2`, `mcp-server-time>=2026.7.10`.

---

## 2. Research findings — all verified live

### ✅ Connection & tool discovery

```python
SERVERS = {
    "time": {
        "transport": "stdio",
        "command": sys.executable,
        "args": ["-m", "mcp_server_time", "--local-timezone=UTC"],
    }
}
client = MultiServerMCPClient(SERVERS)
tools = await client.get_tools()      # await-only -> depends on spec A
```

Discovered: `get_current_time(timezone)` and
`convert_time(source_timezone, time, target_timezone)`.

Launching via `sys.executable -m mcp_server_time` (rather than `uvx`) keeps the
example **hermetic** — no network at run time, no separate install step, works in
the smoke test.

### ✅ Agent round-trip

`create_agent(model, tools)` + `await agent.ainvoke(...)` produced the full
`HumanMessage → AIMessage → ToolMessage → AIMessage` transcript with **real
output from the server** (`{"timezone": "UTC", "datetime": "…", "day_of_week":
"Saturday", "is_dst": false}`).

### ✅ `tool_interceptors` fire

```python
async def interceptor(request, handler):
    ...                      # request.name available
    return await handler(request)

MultiServerMCPClient(SERVERS, tool_interceptors=[interceptor])
```

Verified: interceptor recorded `['get_current_time']`.

### ✅ MCP tool calls trace as ordinary `TOOL` spans

```
LangGraph [CHAIN] → model [CHAIN] → ToolFake [CHAT_MODEL]
                  → tools [CHAIN] → get_current_time [TOOL]
```

**No transport hop appears.** An MCP tool is indistinguishable from a local tool
in the trace — answers the roadmap's open question, and is reassuring for item H.

### ⚠️ Finding — MCP tool results are content blocks, not strings

A local tool returns `"Sunny in SF"`. The MCP tool returned:

```python
[{'type': 'text', 'text': '{\n  "timezone": "UTC", ...}'}]
```

A **list of content blocks**, not a plain string. Anything parsing tool output
will break on this. Gets an explicit callout and a `CLAUDE.md` gotcha (D2).

### ⚠️ Finding — the time server is tools-only

`list_prompts` and `list_resources` both raise `McpError: Method not found`;
reported capabilities are `None`. MCP servers implement only the sub-protocols
they choose. This killed the original plan to cover prompts/resources (D3).

---

## 3. Decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | **One example, `15_mcp.py`** | Keeps MCP a single lesson before H builds on it. 11–14 are taken by specs A/E/F |
| D2 | **Content-blocks difference is a first-class gotcha** | Verified, and it silently breaks output parsing |
| D3 | **Prompts & resources dropped from scope** | The chosen server can't demonstrate them; faking it would teach nothing real |
| D4 | **`tool_interceptors` vs. middleware is the centerpiece** | The genuinely novel teaching point |
| D5 | **Core dependencies, not an optional extra** | `uv sync` keeps working with no new steps |
| D6 | **Stateless (default) tool loading is the baseline** | Not selected in Q&A, but it's the necessary scaffolding everything else sits on — included as plumbing, not as the lesson |
| D7 | **Launch via `sys.executable -m mcp_server_time`** | Hermetic and smoke-testable; no `uvx`, no network |

---

## 4. Deliverables

### 4.1 `examples/15_mcp.py`

1. **What MCP is, in two lines**, and why `get_tools()` is `await`-only (points to `11_async.py`).
2. **Connect + discover** — the `SERVERS` dict, `get_tools()`, print the discovered
   tool names and schemas. Note that stateless is the default: each call opens and
   closes its own `ClientSession`.
3. **Run the agent** — MCP tools passed straight to `create_agent(tools=…)`. The
   headline: *they are just tools*.
4. **⚠️ The content-blocks gotcha (D2)** — show the actual returned shape next to a
   local tool's string. This is the part readers will thank you for.
5. **`tool_interceptors` vs. middleware (D4)** — the same cross-cutting concern
   (logging a tool call) implemented both ways, with guidance:
   - **Interceptor** — per-MCP-client, sees every call to that server regardless of
     which agent uses it. Right for transport concerns: auth, retries, redaction.
   - **Middleware** — per-agent, sees all tools including local ones, and has access
     to agent state/runtime. Right for agent concerns: approval, limits, policy.
6. **Trace note** — MCP tool calls appear as ordinary `TOOL` spans (verified).

### 4.2 `docs/mcp_guide.md` (or a section in an existing doc)

- Transports: `stdio`, `http`/`streamable-http`, `sse` (deprecated); headers and
  `auth` for remote servers.
- Stateless vs. `async with client.session(name)` — when state across calls matters.
- **Servers implement only the sub-protocols they choose** — the time server's
  `Method not found` as the concrete example (finding §2).
- Content blocks, `message.artifact["structured_content"]`, `content_blocks`.
- Interceptors vs. middleware — the same decision table as the example.
- Briefly: prompts/resources exist (`get_prompt`, `get_resources`) but aren't
  demonstrated here, and why (D3).

### 4.3 `CLAUDE.md`

New gotchas:
- MCP tool results arrive as **content blocks**, not strings.
- The MCP client is **await-only**; MCP examples are async.
- MCP servers advertise partial capabilities — `list_prompts`/`list_resources` can
  raise `Method not found`.

### 4.4 `scripts/smoke_test.py`

Fully offline (the time server is a local subprocess, no network, no API key):
- Import/construct `15_mcp.py`.
- Connect, assert `get_current_time` and `convert_time` are discovered.
- Run the agent with the fake model; assert the 4-message transcript.
- Assert the interceptor fired.
- **Assert the ToolMessage content is a list, not a str** — the regression guard
  for D2, and the one most likely to change under us.

Keep the subprocess short-lived; make sure it's torn down so the suite doesn't
leak processes.

### 4.5 `README.md`

Row for `15_mcp.py`; note MCP deps are core, and that the time server is upstream
(`modelcontextprotocol/servers/src/time`), not vendored.

---

## 5. Open questions for implementation

- Does `MultiServerMCPClient` need explicit cleanup, or is stateless teardown
  automatic? (Smoke test must not leak subprocesses.)
- Does `--local-timezone=UTC` make output stable enough to assert on, or should
  assertions stay structural (keys present) rather than value-based?
- Trace behavior for a **failing** MCP tool — does it surface like a local tool
  error (ties to spec C)?

---

## 6. Deferred / not doing

| Item | Why |
|---|---|
| Prompts & resources | D3 — chosen server lacks them |
| `http`/`sse` transports as runnable code | Needs a hosted server; documented instead |
| Session-scoped/stateful usage | Documented; the time server is stateless anyway |
| Elicitation / progress / logging callbacks | Real but niche; docs mention only |
| Multiple simultaneous servers | `MultiServerMCPClient` supports it; one server keeps the lesson clear. Item H may revisit |

---

## 7. Done when

- [ ] `15_mcp.py` runs against the local time server with no network or API key
- [ ] Content-blocks gotcha shown side-by-side with a local tool's string output
- [ ] Interceptor-vs-middleware comparison with the decision guidance
- [ ] Docs written incl. transports, capabilities caveat, content blocks
- [ ] `CLAUDE.md` gotchas added
- [ ] Smoke test asserts discovery, transcript, interceptor firing, and list-not-str content
- [ ] No leaked subprocesses after the suite runs
- [ ] `uv run scripts/smoke_test.py` passes without an API key
