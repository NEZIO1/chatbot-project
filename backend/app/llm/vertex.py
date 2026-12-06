"""`LLMClient` for Gemini on Vertex AI, through the official `google-genai` SDK.

Choices that come from Google's documentation for Gemini 3 (checked on 2026-12-05):

- `temperature` is NOT set. "For Gemini 3, it is strongly recommended to keep the temperature
  parameter at its default value of 1.0": lowering it may loop or degrade the answer.
  https://docs.cloud.google.com/vertex-ai/generative-ai/docs/start/get-started-with-gemini-3
- `thinking_level` is MINIMAL by default: the fewest thinking tokens (they are billed), and the
  documented default of Gemini 3.1 Flash-Lite. The docs call it "best for straightforward tasks",
  which fits our two jobs (filling a JSON schema, choosing a tool and its filters). If the evals
  show weak tool calling, raise it to LOW or MEDIUM through `Settings.llm_thinking_level` before
  changing the model.
  https://docs.cloud.google.com/vertex-ai/generative-ai/docs/thinking
- Thought signatures: Gemini 3 attaches a signature to a function call and answers HTTP 400 if the
  next request does not send it back in the same part. It travels as the opaque
  `ToolCallRequest.provider_state`. When parallel calls are made only the first has a signature,
  and the calls and their results must be sent as all calls first, then all results, in order.
  https://docs.cloud.google.com/vertex-ai/generative-ai/docs/thought-signatures
"""

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import aclosing
from typing import Any, Self

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.llm._vertex_common import (
    TRANSIENT_ERRORS,
    RetryPolicy,
    describe_error,
    new_genai_client,
    provider_error,
)
from app.llm.base import (
    ChatMessage,
    LLMEvent,
    LLMResponseError,
    TextDelta,
    ToolCallRequest,
    ToolSpec,
    UsageReport,
)

logger = logging.getLogger(__name__)

# Finish reasons that mean "the answer is complete". Anything else (MALFORMED_FUNCTION_CALL,
# SAFETY, MAX_TOKENS, ...) means the model answered with something unusable.
_OK_FINISH = {types.FinishReason.STOP, types.FinishReason.FINISH_REASON_UNSPECIFIED, None}


class VertexLLMClient:
    """Talks to Gemini. Build it with `from_settings`; tests pass a fake SDK client directly."""

    def __init__(
        self,
        client: genai.Client,
        *,
        model: str,
        thinking_level: str | None = "MINIMAL",
        max_attempts: int = 3,
        backoff_s: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
        async_sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self._model = model
        self._thinking = (
            types.ThinkingConfig(thinking_level=types.ThinkingLevel(thinking_level))
            if thinking_level
            else None
        )
        self._retry = RetryPolicy(max_attempts, backoff_s, sleep, async_sleep)
        # Tokens of the last `complete_json` call, for diagnostics (the smoke script prints it).
        # Not meant for accounting: with several threads calling at once it is the last to finish.
        self.last_usage: UsageReport | None = None

    @classmethod
    def from_settings(cls, settings: Settings, *, timeout_s: float = 60.0) -> Self:
        if settings.gcp_project_id is None:
            raise ValueError("GCP_PROJECT_ID is not set: the real LLM provider is off")
        client = new_genai_client(
            project=settings.gcp_project_id, location=settings.llm_location, timeout_s=timeout_s
        )
        return cls(client, model=settings.llm_model, thinking_level=settings.llm_thinking_level)

    # --- complete_json ---------------------------------------------------------------------

    def complete_json[T: BaseModel](self, system: str, user: str, schema: type[T]) -> T:
        config = self._config(
            system,
            response_mime_type="application/json",
            response_json_schema=schema.model_json_schema(),
        )
        started = time.monotonic()
        response = self._retry.call(
            "complete_json",
            lambda: self._client.models.generate_content(
                model=self._model, contents=user, config=config
            ),
        )
        _log_usage("complete_json", self._model, response.usage_metadata, started)
        self.last_usage = _usage_report(response.usage_metadata)
        text = _answer_text(response)
        try:
            return schema.model_validate_json(text)
        except ValidationError as exc:
            # Only the count: pydantic's message quotes the output, which may be gazette text.
            # `from None` for the same reason: a chained cause would show it in logged tracebacks.
            raise LLMResponseError(
                f"Output does not match {schema.__name__} ({exc.error_count()} validation errors)"
            ) from None

    # --- stream_chat -----------------------------------------------------------------------

    async def stream_chat(
        self, system: str, messages: Sequence[ChatMessage], tools: Sequence[ToolSpec]
    ) -> AsyncIterator[LLMEvent]:
        config = self._config(system, tools=_to_tools(tools))
        contents = _to_contents(messages)
        attempt = 1
        while True:
            delivered = False  # True once an event reached the caller: no retry from then on
            try:
                async with aclosing(self._stream_once(contents, config)) as events:
                    async for event in events:
                        delivered = True
                        yield event
                return
            except TRANSIENT_ERRORS as exc:
                # A partial stream cannot be replayed: the caller already holds (and showed) what
                # was yielded, and a new sample would not continue it.
                if delivered or not self._retry.should_retry(exc, attempt):
                    logger.error(
                        "Vertex AI stream_chat failed (%s) after %d attempt(s), delivered=%s",
                        describe_error(exc),
                        attempt,
                        delivered,
                    )
                    raise provider_error("stream_chat", exc) from exc
                self._retry.log_retry("stream_chat", exc, attempt)
                await self._retry.async_sleep(self._retry.delay(attempt))
                attempt += 1

    async def _stream_once(
        self, contents: list[types.Content], config: types.GenerateContentConfig
    ) -> AsyncIterator[LLMEvent]:
        started = time.monotonic()
        stream = await self._client.aio.models.generate_content_stream(
            model=self._model, contents=contents, config=config
        )
        last_usage: types.GenerateContentResponseUsageMetadata | None = None
        try:
            async for chunk in stream:
                # Each chunk repeats the running totals, so the last one is the final count.
                last_usage = chunk.usage_metadata or last_usage
                for event in _events_of(chunk):
                    yield event
        finally:
            # Release the HTTP stream also when the caller stops reading early.
            aclose = getattr(stream, "aclose", None)
            if aclose is not None:
                await aclose()
        report = _usage_report(last_usage)
        _log_usage("stream_chat", self._model, last_usage, started)
        if report is not None:
            yield report

    # --- request building ------------------------------------------------------------------

    def _config(self, system: str, **extra: Any) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            system_instruction=system,
            thinking_config=self._thinking,
            # We run the tools ourselves (the agent loop, with its round ceiling and citations).
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            **extra,
        )


def _to_tools(tools: Sequence[ToolSpec]) -> list[types.Tool] | None:
    if not tools:
        return None
    return [
        types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name=spec.name,
                    description=spec.description,
                    parameters_json_schema=spec.parameters,
                )
                for spec in tools
            ]
        )
    ]


def _to_contents(messages: Sequence[ChatMessage]) -> list[types.Content]:
    """Neutral messages to Gemini contents.

    Consecutive `tool` messages (the results of parallel calls) become ONE user content with all
    the function responses, right after the model content that holds all the calls.
    """
    contents: list[types.Content] = []
    results: list[types.Part] = []

    def flush_results() -> None:
        if results:
            contents.append(types.Content(role="user", parts=list(results)))
            results.clear()

    for message in messages:
        if message.role == "tool":
            results.append(
                types.Part(
                    function_response=types.FunctionResponse(
                        id=message.tool_call_id, name=message.tool_name, response=message.result
                    )
                )
            )
            continue
        flush_results()
        if message.role == "user":
            contents.append(types.Content(role="user", parts=[types.Part(text=message.content)]))
            continue
        parts = [types.Part(text=message.content)] if message.content else []
        parts.extend(
            types.Part(
                function_call=types.FunctionCall(id=call.id, name=call.name, args=call.args),
                # Back in the part where it came from, byte for byte: Gemini 3 checks it.
                thought_signature=call.provider_state,
            )
            for call in message.tool_calls
        )
        contents.append(types.Content(role="model", parts=parts))
    flush_results()
    return contents


# --- response reading -----------------------------------------------------------------------


def _parts_of(response: types.GenerateContentResponse) -> list[types.Part]:
    """The parts of the first candidate; raises if the model did not answer properly.

    A response without candidates is an error only when the prompt was blocked. Otherwise it is
    the usage-only chunk that can close a stream, and it has no parts.
    """
    if not response.candidates:
        feedback = response.prompt_feedback
        if feedback and feedback.block_reason:
            raise LLMResponseError(
                f"The prompt was blocked (block reason: {feedback.block_reason.value})"
            )
        return []
    candidate = response.candidates[0]
    if candidate.finish_reason not in _OK_FINISH:
        raise LLMResponseError(
            f"The model stopped with finish reason {candidate.finish_reason.value}"
        )
    return list(candidate.content.parts or []) if candidate.content else []


def _answer_text(response: types.GenerateContentResponse) -> str:
    text = "".join(part.text for part in _parts_of(response) if part.text and not part.thought)
    if not text:
        raise LLMResponseError("The model returned an empty answer")
    return text


def _events_of(chunk: types.GenerateContentResponse) -> list[LLMEvent]:
    events: list[LLMEvent] = []
    for part in _parts_of(chunk):
        if part.function_call is not None:
            call = part.function_call
            events.append(
                ToolCallRequest(
                    id=call.id or f"call_{uuid.uuid4().hex[:12]}",
                    name=call.name or "",
                    args=dict(call.args or {}),
                    provider_state=part.thought_signature,
                )
            )
        elif part.text and not part.thought:
            # A chunk may carry only a signature, with empty text: nothing to show.
            events.append(TextDelta(part.text))
    return events


def _usage_report(usage: types.GenerateContentResponseUsageMetadata | None) -> UsageReport | None:
    if usage is None:
        return None
    return UsageReport(
        tokens_entrada=usage.prompt_token_count or 0,
        # Thinking tokens are billed as output, so they count here.
        tokens_saida=(usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0),
    )


def _log_usage(
    operation: str,
    model: str,
    usage: types.GenerateContentResponseUsageMetadata | None,
    started: float,
) -> None:
    report = _usage_report(usage)
    logger.info(
        "Vertex AI %s done: model=%s tokens_in=%s tokens_out=%s seconds=%.2f",
        operation,
        model,
        report.tokens_entrada if report else None,
        report.tokens_saida if report else None,
        time.monotonic() - started,
    )
