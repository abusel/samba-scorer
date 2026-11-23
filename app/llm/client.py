from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import anthropic
from pydantic import BaseModel

from app.config import Settings, get_settings

# Server-side refusal fallback: if the primary model declines, the API re-runs the
# request on a fallback model it picks by refusal category, inside the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Models that accept server-side fallbacks. Claude Haiku 5.5 has none; a refusal there
# just surfaces as image_rejected.
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1"}


class LlmCallError(Exception):
    """An LLM call that didn't produce a usable answer. `code` is surfaced to API clients."""

    def __init__(self, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


@lru_cache
def get_anthropic_client() -> anthropic.AsyncAnthropic:
    settings = get_settings()
    api_key = settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else None
    return anthropic.AsyncAnthropic(api_key=api_key, timeout=settings.llm_timeout_seconds, max_retries=2)


def translate_api_error(exc: anthropic.APIError) -> LlmCallError:
    """Map SDK exceptions (most specific first) to our error codes."""
    if isinstance(exc, anthropic.RateLimitError):
        return LlmCallError(
            "llm_rate_limited", "The model provider is rate limiting; try again shortly.", retryable=True
        )
    if isinstance(exc, anthropic.BadRequestError):
        return LlmCallError("llm_request_rejected", f"The model provider rejected the request: {exc.message}")
    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return LlmCallError("llm_misconfigured", "The server's model credentials are invalid.")
    if isinstance(exc, anthropic.APIStatusError):
        return LlmCallError("llm_unavailable", "The model provider returned an error; try again.", retryable=True)
    if isinstance(exc, anthropic.APIConnectionError):  # includes APITimeoutError
        return LlmCallError("llm_unavailable", "Could not reach the model provider; try again.", retryable=True)
    return LlmCallError("llm_error", str(exc))


@dataclass(frozen=True)
class LlmOptions:
    model: str
    effort: str
    max_tokens: int

    @classmethod
    def for_hand(cls, settings: Settings) -> "LlmOptions":
        return cls(model=settings.hand_llm_model, effort=settings.hand_llm_effort, max_tokens=settings.llm_max_tokens)

    @classmethod
    def for_board(cls, settings: Settings) -> "LlmOptions":
        return cls(model=settings.board_llm_model, effort=settings.board_llm_effort, max_tokens=settings.llm_max_tokens)


@dataclass(frozen=True)
class StructuredResult[T: BaseModel]:
    parsed: T
    model: str  # the model that actually answered (may differ if a refusal fallback ran)
    input_tokens: int
    output_tokens: int


async def parse_structured[T: BaseModel](
    client: anthropic.AsyncAnthropic,
    opts: LlmOptions,
    *,
    system: str,
    content: list[dict[str, Any]],
    output_format: type[T],
) -> StructuredResult[T]:
    """One user turn, answer constrained to `output_format`. Raises LlmCallError on any failure."""
    fallback: dict[str, Any] = (
        {"betas": [FALLBACK_BETA], "fallbacks": "default"} if opts.model in FALLBACK_MODELS else {}
    )
    try:
        response = await client.beta.messages.parse(
            model=opts.model,
            max_tokens=opts.max_tokens,
            **fallback,
            output_config={"effort": opts.effort},
            output_format=output_format,
            system=system,
            messages=[{"role": "user", "content": content}],
        )
    except anthropic.APIError as exc:
        raise translate_api_error(exc) from exc

    if response.stop_reason == "refusal":
        raise LlmCallError("image_rejected", "The image could not be processed.")
    if response.stop_reason == "max_tokens":
        raise LlmCallError("llm_bad_output", "The model's answer was cut off before it finished.", retryable=True)
    if response.parsed_output is None:
        raise LlmCallError("llm_bad_output", "The model returned an answer we could not parse.", retryable=True)
    return StructuredResult(
        parsed=response.parsed_output,
        model=response.model,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
    )
