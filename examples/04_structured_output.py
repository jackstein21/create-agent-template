"""04 — `response_format`: guaranteed-shape output from the agent.

COVERS:
    response_format kwarg forms:
        1. Bare Pydantic model  → LangChain auto-picks a strategy
        2. ProviderStrategy     → provider-native structured output API
        3. ToolStrategy         → structured output via a synthetic tool call
           (+ Union schemas, custom tool_message_content, handle_errors)
    Reading result["structured_response"]

STRATEGY SELECTION (from the docs):
  - Pass a schema class directly and LangChain chooses:
      ProviderStrategy if the provider has a NATIVE structured-output API
      (OpenAI, Anthropic, Grok, Gemini); ToolStrategy otherwise.
  - Raw JSON-schema dicts do NOT auto-detect — wrap them explicitly.

PROVIDER INTERCHANGE NOTE (this differs across backend SDKs):
  - ProviderStrategy maps to each provider's own mechanism — for Anthropic
    that's output_config/structured outputs in the Claude API; for OpenAI it's
    response_format json_schema. `strict=True` is an OpenAI/xAI concept; other
    providers ignore it.
  - ToolStrategy works on ANY tool-calling model, so it's the portable
    fallback — and the only option for Union-of-schemas.

Docs: https://docs.langchain.com/oss/python/langchain/structured-output
"""

from typing import Literal, Union

from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy, ToolStrategy
from pydantic import BaseModel, Field

from _shared import make_model, require_api_key


class Answer(BaseModel):
    """A researched answer with confidence."""

    summary: str = Field(description="One-paragraph answer")
    confidence: float = Field(description="0-1 confidence", ge=0, le=1)


class ProductReview(BaseModel):
    """Analysis of a product review."""

    rating: int | None = Field(description="Star rating if stated", ge=1, le=5)
    sentiment: Literal["positive", "negative", "mixed"]
    key_points: list[str]


class CustomerComplaint(BaseModel):
    """A complaint that needs routing."""

    issue_type: Literal["product", "service", "shipping", "billing"]
    severity: Literal["low", "medium", "high"]
    description: str


def lookup_price(product: str) -> str:
    """Look up the current price of a product."""
    return f"{product} costs $49.99."


def main() -> None:
    require_api_key()
    model = make_model()

    # --- 1. Bare schema: auto strategy (Anthropic → ProviderStrategy) -------
    agent = create_agent(model=model, tools=[lookup_price], response_format=Answer)
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "How much does the WidgetPro cost?"}]}
    )
    answer: Answer = result["structured_response"]  # validated Pydantic instance
    print(f"[auto] {answer.summary!r} (confidence={answer.confidence})")

    # --- 2. Explicit ProviderStrategy ---------------------------------------
    agent = create_agent(
        model=model,
        response_format=ProviderStrategy(Answer),  # strict= is OpenAI/xAI-only
    )
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Is the sky blue? Answer briefly."}]}
    )
    print(f"[provider] {result['structured_response']}")

    # --- 3. ToolStrategy: portable + Union + error handling -----------------
    agent = create_agent(
        model=model,
        response_format=ToolStrategy(
            # Union: model picks whichever schema fits the input.
            schema=Union[ProductReview, CustomerComplaint],
            # What appears in the transcript as the synthetic tool's result:
            tool_message_content="Structured record captured.",
            # On schema-validation failure, retry with this instruction.
            # Also accepts: True (default template) / False (raise) /
            # an Exception type / a callable (Exception) -> str.
            handle_errors="Invalid format — re-emit matching the schema exactly.",
        ),
    )
    result = agent.invoke(
        {
            "messages": [
                {
                    "role": "user",
                    "content": "Review: 'Great product, 5/5. Fast shipping but pricey.'",
                }
            ]
        }
    )
    print(f"[tool/union] {result['structured_response']}")


if __name__ == "__main__":
    main()
