"""Shared helpers for the examples.

Every example imports `make_model()` from here so there is exactly one place
where the chat model is constructed. Two equivalent ways to give a model to
`create_agent`:

1. A model INSTANCE (what this template uses — explicit, provider-specific
   kwargs available):

       from langchain_anthropic import ChatAnthropic
       model = ChatAnthropic(model="claude-opus-5")

2. A model STRING in "provider:model" format — LangChain resolves it through
   `init_chat_model()` and picks the right integration package:

       agent = create_agent(model="anthropic:claude-opus-5", ...)

   The string form is the most provider-agnostic: swap "anthropic:..." for
   "openai:gpt-...", "google_genai:gemini-...", etc. without changing imports.
   The instance form is what you want when you need provider-specific kwargs
   (e.g. ChatAnthropic(..., thinking={...}, max_tokens=..., betas=[...])).

Docs: https://docs.langchain.com/oss/python/langchain/models
"""

import os

from dotenv import load_dotenv
from langchain_anthropic import ChatAnthropic

# Load ANTHROPIC_API_KEY (and optional CREATE_AGENT_MODEL) from .env at repo root.
load_dotenv()

DEFAULT_MODEL = os.getenv("CREATE_AGENT_MODEL", "claude-opus-5")


def make_model(**kwargs) -> ChatAnthropic:
    """Build the ChatAnthropic model used across examples.

    Any kwargs are passed through to ChatAnthropic, so examples can add
    provider-specific settings (max_tokens, thinking, etc.) without
    re-stating the model id.
    """
    return ChatAnthropic(model=DEFAULT_MODEL, **kwargs)


def require_api_key() -> None:
    """Fail fast with a helpful message instead of a mid-run auth error."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise SystemExit(
            "ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key."
        )
