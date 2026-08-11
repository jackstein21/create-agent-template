# Contributing

Thanks for considering a contribution. This repo is documentation-as-code:
every `create_agent` kwarg and extension point gets a runnable, heavily
commented example, and the examples double as the regression suite.
Correctness here means **"matches the installed package,"** not "matches
what the docs site says" — the two disagree more often than you'd expect
(see `CLAUDE.md`'s Gotchas list for examples).

## Before you start

Read [CLAUDE.md](CLAUDE.md) first. It covers the repo's structure, the
verified package versions everything is pinned against, and a running list
of package behaviors that don't match their documentation. If you're about
to write something that contradicts a gotcha listed there, re-verify against
the installed package before assuming the gotcha is stale.

## Setup

```bash
uv sync
cp .env.example .env   # add your ANTHROPIC_API_KEY (only needed for live runs)
```

## Making a change

1. **Re-verify the API you're touching against the installed package**, not
   the docs site:
   ```bash
   uv run python -c "import inspect; from langchain.agents import create_agent; print(inspect.signature(create_agent))"
   ```
   `dir(langchain.agents.middleware)` is the source of truth for which
   middleware actually ships in the pinned version — the docs site has
   documented middleware that doesn't exist in the installed release before.
2. **Follow the existing shape.** Each `examples/NN_*.py` defines its
   tools/middleware at module level (so the smoke test can import and
   construct them) and does live invocation only inside `main()`. New
   examples should do the same.
3. **Run the smoke test:**
   ```bash
   uv run scripts/smoke_test.py
   ```
   This needs no API key — it imports every example, compiles
   `template/agent.py`'s graph, and runs a full agent loop with a scripted
   fake model. It must pass before you open a PR.
4. **If you find a behavior that surprised you** — an API that doesn't match
   its docs, a silent footgun, a version-specific quirk — add it to
   `CLAUDE.md`'s "Gotchas (learned the hard way)" list. That list is most of
   this repo's actual value; a PR that only adds a gotcha, with no code
   change, is welcome.
5. **If your change touches a doc file** (`docs/*.md`), keep code snippets
   runnable and verified — don't paste something you haven't actually
   executed against the installed package.

## What not to touch

- `.agents/skills/` and `.claude/skills/` are vendored, byte-identical
  copies of the upstream
  [langchain-ai/langchain-skills](https://github.com/langchain-ai/langchain-skills)
  repo. Don't hand-edit them — `scripts/sync_skills.sh check` will flag
  drift. If the skills themselves need a fix, that fix belongs upstream.

## Opening a PR

- Keep the diff scoped to one example/doc/fix at a time where practical.
- Include the `scripts/smoke_test.py` output in the PR description if it's
  not obviously green from CI.
- If a package upgrade changes a documented behavior, prefer re-deriving the
  correct behavior and updating the affected example + doc + `CLAUDE.md`
  together, rather than patching just the symptom.

## Reporting a stale example

If an example no longer matches the installed package version (this happens
on every LangChain/MLflow minor bump), opening an issue with the
`inspect.signature(...)` output of the API in question is more useful than a
description of the symptom.
