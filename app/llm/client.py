from functools import lru_cache

import anthropic

from app.config import get_settings

# Server-side refusal fallback: if the primary model declines, the API re-runs the
# request on a fallback model it picks by refusal category, inside the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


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
