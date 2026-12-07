"""Pieces shared by the Gemini adapters: the SDK client, error handling and retries.

The adapters work on Vertex AI (Application Default Credentials) or on the Gemini Developer API
(an API key). `genai_client_from_settings` is the one place that picks between them.

This is one of the few modules that import the Google SDK. Nothing outside `app/llm/` does.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx
from google import genai
from google.auth.exceptions import DefaultCredentialsError
from google.genai import errors, types

from app.config import Settings
from app.llm.base import LLMProviderError

logger = logging.getLogger(__name__)

# What counts as a transient failure. APIError is the SDK's HTTP error (it has the status code);
# the other two are connection problems and timeouts raised by the HTTP layer underneath.
_TRANSPORT_ERRORS = (httpx.TransportError, TimeoutError)
TRANSIENT_ERRORS = (errors.APIError, *_TRANSPORT_ERRORS)


def new_genai_client(*, project: str, location: str, timeout_s: float) -> genai.Client:
    """A Vertex AI client authenticated with Application Default Credentials (ADC).

    On Cloud Run the credentials are the service account of the service; on a laptop they come
    from `gcloud auth application-default login`. No API key and no file with a secret. The project
    and the location are passed explicitly because the ADC of a laptop may not carry a quota
    project. The SDK's own retries stay off: `RetryPolicy` is the only place that retries.
    """
    try:
        return genai.Client(
            vertexai=True,
            project=project,
            location=location,
            http_options=types.HttpOptions(timeout=int(timeout_s * 1000)),
        )
    except DefaultCredentialsError:
        # The library's message lists many ways to authenticate; here there is one.
        raise LLMProviderError(
            "No Google credentials found. On a laptop, run `gcloud auth application-default "
            "login`; on Cloud Run, the service account of the service provides them."
        ) from None


def new_api_key_client(*, api_key: str, timeout_s: float) -> genai.Client:
    """A Gemini Developer API client (AI Studio, prepaid), authenticated with an API key.

    `vertexai=False` is explicit so that `GOOGLE_GENAI_USE_VERTEXAI` in the environment cannot flip
    the client to Vertex. There is no project or location here: the models are global. The key
    travels in a request header and is never logged by this package. The SDK's own retries stay
    off, as in `new_genai_client`.
    """
    return genai.Client(
        vertexai=False,
        api_key=api_key,
        http_options=types.HttpOptions(timeout=int(timeout_s * 1000)),
    )


def genai_client_from_settings(
    settings: Settings, *, location: str, timeout_s: float
) -> genai.Client:
    """The SDK client of the configured provider: the API key when set, otherwise Vertex AI.

    `location` is the Vertex location of the caller (the LLM and the embeddings use different
    ones) and is ignored in API-key mode. The adapters tell the two modes apart by
    `client.vertexai`, so this is the only place that decides.
    """
    if settings.gemini_api_key is not None:
        return new_api_key_client(
            api_key=settings.gemini_api_key.get_secret_value(), timeout_s=timeout_s
        )
    if settings.gcp_project_id is None:
        raise ValueError(
            "Neither GEMINI_API_KEY nor GCP_PROJECT_ID is set: the real providers are off"
        )
    return new_genai_client(project=settings.gcp_project_id, location=location, timeout_s=timeout_s)


# The 403 Vertex AI answers while it gates a billing account. On 2026-12-06 it came and went for
# this project: the same model answered 200 and this 403 within the same minute (spec, section 8).
# Unlike any other 403, a retry often succeeds, so it is treated as transient. Matched on the
# provider's message because the status (PERMISSION_DENIED) is the same as a real missing grant.
_BILLING_GATE = "eligible paid billing account"


def is_retryable(exc: BaseException) -> bool:
    """HTTP 429 and 5xx, connection errors and timeouts, and the billing-gate 403.

    Any other 4xx will not change on retry.
    """
    if isinstance(exc, errors.APIError):
        if exc.code == 403:
            return _BILLING_GATE in (exc.message or "")
        return exc.code == 429 or 500 <= exc.code < 600
    return isinstance(exc, _TRANSPORT_ERRORS)


def describe_error(exc: BaseException) -> str:
    """A short, safe description for logs and messages: status code and name, never the details.

    The SDK's own message carries the provider's JSON error body, which can quote the request.
    """
    if isinstance(exc, errors.APIError):
        return f"HTTP {exc.code} {exc.status or ''}".strip()
    return type(exc).__name__


def provider_error(operation: str, exc: BaseException) -> LLMProviderError:
    return LLMProviderError(f"{operation} failed: {describe_error(exc)}")


@dataclass(frozen=True)
class RetryPolicy:
    """Up to `max_attempts` tries in total, waiting `backoff_s`, then twice that, and so on.

    The same shape as the Querido Diario client. `sleep` (used by threads) and `async_sleep` (used
    by the event loop) are injectable so tests run without waiting. No jitter, on purpose: the
    waits are deterministic and testable; the embedder's parallel requests are few (8).
    """

    max_attempts: int = 3
    backoff_s: float = 1.0
    sleep: Callable[[float], None] = time.sleep
    async_sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

    def delay(self, failed_attempt: int) -> float:
        return self.backoff_s * 2 ** (failed_attempt - 1)

    def should_retry(self, exc: BaseException, failed_attempt: int) -> bool:
        return failed_attempt < self.max_attempts and is_retryable(exc)

    def log_retry(self, operation: str, exc: BaseException, attempt: int) -> None:
        logger.warning(
            "Gemini %s failed (%s), attempt %d/%d, retrying in %.1fs",
            operation,
            describe_error(exc),
            attempt,
            self.max_attempts,
            self.delay(attempt),
        )

    def call[T](self, operation: str, fn: Callable[[], T]) -> T:
        """Run `fn`, retrying transient failures. Raises `LLMProviderError` when it gives up."""
        attempt = 1
        while True:
            try:
                return fn()
            except TRANSIENT_ERRORS as exc:
                if not self.should_retry(exc, attempt):
                    logger.error(
                        "Gemini %s failed (%s) after %d attempt(s)",
                        operation,
                        describe_error(exc),
                        attempt,
                    )
                    raise provider_error(operation, exc) from exc
                self.log_retry(operation, exc, attempt)
                self.sleep(self.delay(attempt))
                attempt += 1
