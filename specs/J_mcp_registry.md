# Spec J — MLflow MCP server registry

**Status:** specced, not implemented
**Roadmap item:** J — see [ROADMAP.md](../ROADMAP.md)
**Design session:** 2026-08-07 (specced autonomously — see §3 for flagged assumptions)
**Confidence:** medium — viability verified, **relevance is the open question**
**Depends on:** item G (MCP integration)

---

## 1. What this item is

MLflow 3.15.1 can register MCP servers as versioned, governed artifacts. This is
the bridge between the MCP track and the MLflow track — two things the original
roadmap wrongly treated as unrelated.

**The honest question for this item is not "can we?" but "should we?"** Viability
is settled; fit is not. §3/A1 records my call and how to reverse it.

---

## 2. Research findings

### ✅ Viable on open-source MLflow + SQLite

`mlflow.genai.search_mcp_servers()` runs clean against `sqlite:///mlflow.db` — no
Databricks, no tracking server. This distinguishes J from the labeling/review-app
half of item K, which **is** Databricks-gated.

```python
mlflow.genai.register_mcp_server(
    server_json: dict[str, Any],              # standard MCP server JSON
    source: str | None = None,
    status: Literal["draft", "active"] = "draft",
    tools: list[MCPTool] | None = ...,
    create_access_endpoints_from_remotes: bool = False,
    mcp_server_access_headers: Mapping[str, str] | None = None,
) -> MCPServerVersion
```

Related: `register_mcp_server_from_url`, `search_mcp_server_versions`,
`get_mcp_server_version_by_alias`, `set_mcp_server_alias`,
`refresh_mcp_server_version_tools`, `mcp_tool_discovery`,
`create_mcp_access_endpoint`, `delete_mcp_server_version`.

### Observations shaping the design

- `server_json` is the **standard MCP server descriptor** — the same shape item G
  will already have written for `MultiServerMCPClient`. One source of truth is
  feasible.
- `status: draft|active` and aliases mean this is a **governance** surface
  ("which server version is approved?"), not a convenience cache.
- `refresh_mcp_server_version_tools` implies MLflow **stores a tool list** per
  version — which can drift from what the live server actually exposes. That
  tension is the most interesting thing here and the docs must address it.

---

## 3. ⚠️ Assumptions made without asking

| # | Assumption | Basis | If wrong |
|---|---|---|---|
| A1 | **Docs-only. No example.** | Inferred rule: MLflow-side → prose. And governance is a deployment concern, not a `create_agent` lesson. A reader learning `create_agent` does not need a server registry | Promote to an example if you want the MCP↔MLflow bridge shown running |
| A2 | **Deliberately framed as "beyond the tutorial"** | Honest about scope — this repo teaches `create_agent`; this is fleet management | Frame as core |
| A3 | **Reuses G's server descriptor** rather than inventing one | One source of truth | — |
| A4 | **`create_access_endpoint` / remote-access features are out of scope** | Squarely deployment infrastructure | — |

---

## 4. Deliverables

A section in the MCP documentation (item G's docs, or item I), covering:

1. **What it is** — a versioned, governed record of MCP servers with draft/active
   status and aliases. The answer to "which MCP tools is my agent allowed to use,
   and which version?"
2. **That it works on OSS MLflow + SQLite** — worth stating, since much of
   `mlflow.genai` is Databricks-gated and readers will assume this is too.
3. **`register_mcp_server` round-trip** — snippet, using the same `server_json` G
   already defines.
4. **The drift caveat** — the registry caches a tool list per version
   (`refresh_mcp_server_version_tools`); the live server is the real source of
   truth. Registry governs, client executes. Say so explicitly.
5. **When this earns its keep** — many servers, multiple environments, review
   before enabling. Not: one local stdio server in a tutorial.

---

## 5. Open questions for implementation

- Does `register_mcp_server` validate `server_json`, or accept anything?
- Do registered servers change how tool calls appear in traces? (**Verify** — if
  yes, that's a genuine reason to promote this item.)
- Is there any read path back into `MultiServerMCPClient`, or are registry and
  client fully disconnected? A one-way registry is much weaker, and the answer
  decides whether A1 should be reversed.

---

## 6. Done when

- [ ] §5 answered empirically
- [ ] Docs section written with a verified round-trip snippet
- [ ] Drift caveat documented
- [ ] SQLite viability stated explicitly
- [ ] Revisit A1 once §5's trace question is answered
