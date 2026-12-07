import asyncio

import httpx
import pytest
from google.genai import errors, types
from pydantic import BaseModel

from app.llm.base import (
    ChatMessage,
    LLMClient,
    LLMProviderError,
    LLMResponseError,
    TextDelta,
    ToolCallRequest,
    ToolSpec,
    UsageReport,
)
from app.llm.vertex import VertexLLMClient
from tests.llm.fake_genai import (
    FakeGenaiClient,
    api_error,
    call_part,
    response,
    text_part,
    usage,
)


class Pet(BaseModel):
    nome: str
    idade: int | None = None


class Sleeper:
    """Injected in place of time.sleep / asyncio.sleep: records the waits and never waits."""

    def __init__(self) -> None:
        self.delays: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)

    async def wait(self, seconds: float) -> None:
        self.delays.append(seconds)


def make_client(fake: FakeGenaiClient, sleeper: Sleeper | None = None, **kwargs):
    sleeper = sleeper or Sleeper()
    return VertexLLMClient(
        fake,
        model="gemini-test",
        sleep=sleeper,
        async_sleep=sleeper.wait,
        **kwargs,
    )


BUSCAR = ToolSpec(
    name="buscar_trechos",
    description="Busca trechos dos diários.",
    parameters={
        "type": "object",
        "properties": {"consulta": {"type": "string"}, "cidade": {"enum": ["Betim", "Contagem"]}},
        "required": ["consulta"],
    },
)


async def collect(stream) -> list:
    return [event async for event in stream]


def run_stream(client: VertexLLMClient, messages=None, tools=(BUSCAR,), system="sys") -> list:
    messages = messages if messages is not None else [ChatMessage.user("Qual a merenda?")]
    return asyncio.run(collect(client.stream_chat(system, messages, tools)))


def test_adapter_satisfies_the_llm_client_protocol():
    client: LLMClient = make_client(FakeGenaiClient())  # static check

    assert client is not None


# --- complete_json -------------------------------------------------------------------------------


def test_complete_json_asks_for_structured_output_with_the_schema_of_the_model():
    fake = FakeGenaiClient(generate=[response(text_part('{"nome": "Rex", "idade": 3}'))])

    pet = make_client(fake).complete_json("system text", "user text", Pet)

    assert pet == Pet(nome="Rex", idade=3)
    (call,) = fake.generate_calls
    assert call.model == "gemini-test"
    assert call.contents == "user text"
    assert call.config.system_instruction == "system text"
    assert call.config.response_mime_type == "application/json"
    assert call.config.response_json_schema == Pet.model_json_schema()


def test_complete_json_exposes_the_usage_of_the_last_call_for_diagnostics():
    fake = FakeGenaiClient(
        generate=[response(text_part('{"nome": "A"}'), usage_metadata=usage(40, 6, thoughts=1))]
    )
    client = make_client(fake)
    assert client.last_usage is None

    client.complete_json("s", "u", Pet)

    assert client.last_usage == UsageReport(tokens_entrada=40, tokens_saida=7)


def test_complete_json_keeps_the_default_temperature_and_asks_for_minimal_thinking():
    # Google: for Gemini 3, keep temperature at its default (1.0); lowering it may loop or degrade.
    fake = FakeGenaiClient(generate=[response(text_part('{"nome": "A"}'))])

    make_client(fake).complete_json("s", "u", Pet)

    config = fake.generate_calls[0].config
    assert config.temperature is None
    assert config.thinking_config.thinking_level == types.ThinkingLevel.MINIMAL


def test_the_thinking_level_is_configurable_and_can_be_left_to_the_model():
    low = FakeGenaiClient(generate=[response(text_part('{"nome": "A"}'))])
    none = FakeGenaiClient(generate=[response(text_part('{"nome": "A"}'))])

    make_client(low, thinking_level="LOW").complete_json("s", "u", Pet)
    make_client(none, thinking_level=None).complete_json("s", "u", Pet)

    assert low.generate_calls[0].config.thinking_config.thinking_level == types.ThinkingLevel.LOW
    assert none.generate_calls[0].config.thinking_config is None


@pytest.mark.parametrize(
    "raw",
    ["not json at all", '{"nome": ', '{"idade": 3}', '{"nome": 42}', "[]"],
    ids=["text", "truncated", "missing field", "wrong type", "wrong shape"],
)
def test_output_that_does_not_validate_raises_llm_response_error(raw):
    fake = FakeGenaiClient(generate=[response(text_part(raw))])

    with pytest.raises(LLMResponseError):
        make_client(fake).complete_json("s", "u", Pet)


def test_response_error_does_not_echo_the_model_output_even_in_the_chained_cause():
    fake = FakeGenaiClient(
        generate=[response(text_part('{"nome": "diario-sigiloso", "idade": "x"}'))]
    )

    with pytest.raises(LLMResponseError) as excinfo:
        make_client(fake).complete_json("s", "u", Pet)

    assert "sigiloso" not in str(excinfo.value)
    # A pydantic error chained as __cause__ quotes the input and shows up in logged tracebacks.
    assert excinfo.value.__cause__ is None


def test_an_answer_without_text_is_a_response_error_naming_the_finish_reason_only():
    fake = FakeGenaiClient(generate=[response(finish=types.FinishReason.SAFETY)])

    with pytest.raises(LLMResponseError, match="SAFETY"):
        make_client(fake).complete_json("s", "u", Pet)


def test_a_blocked_prompt_without_candidates_is_a_response_error():
    blocked = types.GenerateContentResponse(
        candidates=None,
        prompt_feedback=types.GenerateContentResponsePromptFeedback(
            block_reason=types.BlockedReason.PROHIBITED_CONTENT
        ),
    )

    with pytest.raises(LLMResponseError, match="PROHIBITED_CONTENT"):
        make_client(FakeGenaiClient(generate=[blocked])).complete_json("s", "u", Pet)


# --- retry (complete_json) -----------------------------------------------------------------------


@pytest.mark.parametrize("code", [429, 500, 503])
def test_transient_http_errors_are_retried_with_growing_waits(code):
    fake = FakeGenaiClient(
        generate=[api_error(code), api_error(code), response(text_part('{"nome": "A"}'))]
    )
    sleeper = Sleeper()

    pet = make_client(fake, sleeper, backoff_s=1.0).complete_json("s", "u", Pet)

    assert pet == Pet(nome="A")
    assert len(fake.generate_calls) == 3
    assert sleeper.delays == [1.0, 2.0]


def test_after_three_attempts_the_provider_error_is_raised_and_nothing_leaks():
    fake = FakeGenaiClient(
        generate=[api_error(503, "UNAVAILABLE"), api_error(503), api_error(503, "UNAVAILABLE")]
    )
    sleeper = Sleeper()

    with pytest.raises(LLMProviderError) as excinfo:
        make_client(fake, sleeper, max_attempts=3).complete_json("s", "u", Pet)

    assert len(fake.generate_calls) == 3
    assert len(sleeper.delays) == 2  # no wait after the last attempt
    assert "503" in str(excinfo.value)
    assert "SECRET-PROMPT-ECHO" not in str(excinfo.value)


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_other_client_errors_fail_at_once_without_waiting(code):
    fake = FakeGenaiClient(generate=[api_error(code, "INVALID_ARGUMENT")])
    sleeper = Sleeper()

    with pytest.raises(LLMProviderError, match=str(code)):
        make_client(fake, sleeper).complete_json("s", "u", Pet)

    assert len(fake.generate_calls) == 1
    assert sleeper.delays == []


def test_network_errors_are_retried_like_5xx():
    fake = FakeGenaiClient(
        generate=[httpx.ConnectError("boom"), response(text_part('{"nome": "A"}'))]
    )

    assert make_client(fake).complete_json("s", "u", Pet) == Pet(nome="A")
    assert len(fake.generate_calls) == 2


def test_an_invalid_answer_is_not_retried_by_the_adapter():
    # Retrying bad output is the caller's decision (extraction retries once), not the adapter's.
    fake = FakeGenaiClient(generate=[response(text_part("not json"))])

    with pytest.raises(LLMResponseError):
        make_client(fake).complete_json("s", "u", Pet)

    assert len(fake.generate_calls) == 1


# --- stream_chat: events ------------------------------------------------------------------------


def test_text_arrives_as_deltas_in_order_followed_by_the_usage():
    chunks = [
        response(text_part("Na "), finish=None),
        response(text_part("merenda"), finish=None, usage_metadata=usage(100, 1)),
        response(text_part("."), usage_metadata=usage(100, 5, thoughts=2)),
    ]
    fake = FakeGenaiClient(stream=[chunks])

    events = run_stream(make_client(fake))

    assert events == [
        TextDelta("Na "),
        TextDelta("merenda"),
        TextDelta("."),
        UsageReport(tokens_entrada=100, tokens_saida=7),  # last chunk: 5 answer + 2 thinking
    ]


def test_usage_is_the_last_report_not_a_sum_of_the_cumulative_ones():
    chunks = [
        response(text_part("a"), finish=None, usage_metadata=usage(50, 1)),
        response(text_part("b"), usage_metadata=usage(50, 2)),
    ]

    events = run_stream(make_client(FakeGenaiClient(stream=[chunks])))

    assert events[-1] == UsageReport(50, 2)


def test_without_usage_metadata_no_usage_report_is_made_up():
    events = run_stream(make_client(FakeGenaiClient(stream=[[response(text_part("oi"))]])))

    assert events == [TextDelta("oi")]


def test_a_function_call_becomes_a_tool_call_request_with_its_signature():
    chunks = [
        response(
            call_part(
                "buscar_trechos", {"consulta": "merenda", "cidade": "Betim"}, signature=b"S1"
            ),
            usage_metadata=usage(80, 12),
        )
    ]

    events = run_stream(make_client(FakeGenaiClient(stream=[chunks])))

    call, report = events
    assert isinstance(call, ToolCallRequest)
    assert call.name == "buscar_trechos"
    assert call.args == {"consulta": "merenda", "cidade": "Betim"}
    assert call.provider_state == b"S1"
    assert call.id
    assert report == UsageReport(80, 12)


def test_the_sdk_call_id_is_kept_and_a_missing_one_is_generated_and_unique():
    chunks = [
        response(
            call_part("buscar_trechos", {"consulta": "a"}, id="sdk-id", signature=b"S"),
            call_part("buscar_trechos", {"consulta": "b"}),
            call_part("buscar_trechos", {"consulta": "c"}),
        )
    ]

    calls = run_stream(make_client(FakeGenaiClient(stream=[chunks])))

    assert calls[0].id == "sdk-id"
    ids = [c.id for c in calls]
    assert all(ids) and len(set(ids)) == 3


def test_parallel_calls_keep_their_order_and_only_the_first_has_a_signature():
    chunks = [
        response(
            call_part("buscar_trechos", {"consulta": "a"}, signature=b"S1"),
            call_part("buscar_trechos", {"consulta": "b"}),
        )
    ]

    calls = run_stream(make_client(FakeGenaiClient(stream=[chunks])))

    assert [c.args["consulta"] for c in calls] == ["a", "b"]
    assert [c.provider_state for c in calls] == [b"S1", None]


def test_text_and_calls_come_out_in_the_order_they_arrived():
    chunks = [
        response(text_part("Vou buscar. "), finish=None),
        response(call_part("buscar_trechos", {"consulta": "x"}, signature=b"S")),
    ]

    events = run_stream(make_client(FakeGenaiClient(stream=[chunks])))

    assert [type(e) for e in events] == [TextDelta, ToolCallRequest]


def test_empty_text_parts_and_thought_parts_do_not_become_deltas():
    # Gemini 3 may send the signature in a chunk whose text is empty; thoughts are not answer text.
    chunks = [
        response(text_part("", signature=b"S"), finish=None),
        response(text_part("raciocinio interno", thought=True), finish=None),
        response(text_part("Resposta")),
    ]

    events = run_stream(make_client(FakeGenaiClient(stream=[chunks])))

    assert events == [TextDelta("Resposta")]


def test_a_trailing_chunk_with_usage_but_no_candidates_is_not_an_error():
    chunks = [
        response(text_part("ok"), usage_metadata=usage(10, 1)),
        types.GenerateContentResponse(candidates=None, usage_metadata=usage(10, 3)),
    ]

    events = run_stream(make_client(FakeGenaiClient(stream=[chunks])))

    assert events == [TextDelta("ok"), UsageReport(10, 3)]


def test_a_blocked_prompt_in_the_stream_is_a_response_error():
    blocked = types.GenerateContentResponse(
        candidates=None,
        prompt_feedback=types.GenerateContentResponsePromptFeedback(
            block_reason=types.BlockedReason.SAFETY
        ),
    )

    with pytest.raises(LLMResponseError, match="SAFETY"):
        run_stream(make_client(FakeGenaiClient(stream=[[blocked]])))


def test_stopping_early_closes_the_sdk_stream():
    # E.g. the browser disconnects: the HTTP stream must not stay open until the model finishes.
    fake = FakeGenaiClient(
        stream=[[response(text_part("a"), finish=None), response(text_part("b"))]]
    )

    async def read_one_then_stop():
        stream = make_client(fake).stream_chat("s", [ChatMessage.user("oi")], [])
        await anext(stream)
        await stream.aclose()

    asyncio.run(read_one_then_stop())

    assert fake.aio.models.closed_streams == 1


def test_the_stream_is_lazy_events_are_yielded_before_the_stream_ends():
    # The browser must see the first token before the model finishes: no buffering in the adapter.
    chunks = [
        response(text_part("primeiro"), finish=None),
        RuntimeError("the stream was read to the end before the first yield"),
    ]

    async def first_event():
        stream = make_client(FakeGenaiClient(stream=[chunks])).stream_chat(
            "s", [ChatMessage.user("oi")], []
        )
        try:
            return await anext(stream)
        finally:
            await stream.aclose()

    assert asyncio.run(first_event()) == TextDelta("primeiro")


@pytest.mark.parametrize(
    "finish",
    [
        types.FinishReason.MALFORMED_FUNCTION_CALL,
        types.FinishReason.SAFETY,
        types.FinishReason.MAX_TOKENS,
        types.FinishReason.MISSING_THOUGHT_SIGNATURE,
    ],
)
def test_a_bad_finish_reason_is_a_response_error_not_a_silent_empty_answer(finish):
    fake = FakeGenaiClient(stream=[[response(finish=finish)]])

    with pytest.raises(LLMResponseError, match=finish.value):
        run_stream(make_client(fake))


# --- stream_chat: the request -------------------------------------------------------------------


def test_the_request_carries_system_tools_and_the_conversation():
    fake = FakeGenaiClient(stream=[[response(text_part("ok"))]])

    run_stream(make_client(fake), [ChatMessage.user("Pergunta 1")], system="Seja breve.")

    (call,) = fake.stream_calls
    assert call.model == "gemini-test"
    assert call.config.system_instruction == "Seja breve."
    assert call.config.temperature is None
    assert call.config.thinking_config.thinking_level == types.ThinkingLevel.MINIMAL
    (tool,) = call.config.tools
    (declaration,) = tool.function_declarations
    assert declaration.name == "buscar_trechos"
    assert declaration.description == "Busca trechos dos diários."
    assert declaration.parameters_json_schema == BUSCAR.parameters
    assert [(c.role, c.parts[0].text) for c in call.contents] == [("user", "Pergunta 1")]


def test_the_sdk_never_runs_tools_by_itself():
    fake = FakeGenaiClient(stream=[[response(text_part("ok"))]])

    run_stream(make_client(fake))

    assert fake.stream_calls[0].config.automatic_function_calling.disable is True


def test_without_tools_the_request_declares_none():
    fake = FakeGenaiClient(stream=[[response(text_part("ok"))]])

    run_stream(make_client(fake), tools=[])

    assert not fake.stream_calls[0].config.tools


def test_a_tool_turn_is_replayed_with_the_signature_untouched():
    first_round = [
        response(call_part("buscar_trechos", {"consulta": "merenda"}, signature=b"\x00SIG\xff"))
    ]
    fake = FakeGenaiClient(stream=[first_round, [response(text_part("Achei."))]])
    client = make_client(fake)
    question = ChatMessage.user("Qual a merenda?")

    (call,) = run_stream(client, [question])
    history = [
        question,
        ChatMessage.assistant(tool_calls=[call]),
        ChatMessage.tool(tool_call_id=call.id, tool_name=call.name, result={"trechos": [1]}),
    ]
    run_stream(client, history)

    contents = fake.stream_calls[1].contents
    assert [c.role for c in contents] == ["user", "model", "user"]
    replayed = contents[1].parts[0]
    assert replayed.function_call.name == "buscar_trechos"
    assert replayed.function_call.args == {"consulta": "merenda"}
    assert replayed.function_call.id == call.id
    assert replayed.thought_signature == b"\x00SIG\xff"
    response_part = contents[2].parts[0]
    assert response_part.function_response.name == "buscar_trechos"
    assert response_part.function_response.id == call.id
    assert response_part.function_response.response == {"trechos": [1]}


def test_parallel_results_go_in_one_message_after_all_the_calls_in_the_same_order():
    # Gemini 3 answers HTTP 400 if calls and responses are interleaved.
    a = ToolCallRequest(id="a", name="buscar_trechos", args={"consulta": "a"}, provider_state=b"S")
    b = ToolCallRequest(id="b", name="buscar_trechos", args={"consulta": "b"})
    history = [
        ChatMessage.user("duas coisas"),
        ChatMessage.assistant("Busco as duas.", tool_calls=[a, b]),
        ChatMessage.tool(tool_call_id="a", tool_name="buscar_trechos", result={"r": "A"}),
        ChatMessage.tool(tool_call_id="b", tool_name="buscar_trechos", result={"r": "B"}),
        ChatMessage.user("e agora?"),
    ]
    fake = FakeGenaiClient(stream=[[response(text_part("ok"))]])

    run_stream(make_client(fake), history)

    contents = fake.stream_calls[0].contents
    assert [c.role for c in contents] == ["user", "model", "user", "user"]
    model_parts = contents[1].parts
    assert model_parts[0].text == "Busco as duas."
    assert [p.function_call.id for p in model_parts[1:]] == ["a", "b"]
    assert [p.thought_signature for p in model_parts[1:]] == [b"S", None]
    results = contents[2].parts
    assert [p.function_response.id for p in results] == ["a", "b"]
    assert [p.function_response.response for p in results] == [{"r": "A"}, {"r": "B"}]
    assert contents[3].parts[0].text == "e agora?"


def test_an_assistant_text_message_is_replayed_as_a_model_turn():
    history = [ChatMessage.user("oi"), ChatMessage.assistant("olá"), ChatMessage.user("tudo bem?")]
    fake = FakeGenaiClient(stream=[[response(text_part("sim"))]])

    run_stream(make_client(fake), history)

    contents = fake.stream_calls[0].contents
    assert [(c.role, c.parts[0].text) for c in contents] == [
        ("user", "oi"),
        ("model", "olá"),
        ("user", "tudo bem?"),
    ]


# --- stream_chat: retry -------------------------------------------------------------------------


def test_a_failure_opening_the_stream_is_retried():
    fake = FakeGenaiClient(stream=[api_error(429), [response(text_part("ok"))]])
    sleeper = Sleeper()

    events = run_stream(make_client(fake, sleeper, backoff_s=0.5))

    assert events == [TextDelta("ok")]
    assert len(fake.stream_calls) == 2
    assert sleeper.delays == [0.5]


def test_a_failure_before_the_first_event_is_retried_even_after_empty_chunks():
    # Nothing reached the caller yet (the first chunk had no text), so the stream can be replayed.
    fake = FakeGenaiClient(
        stream=[
            [response(text_part("", signature=b"S"), finish=None), api_error(503)],
            [response(text_part("ok"))],
        ]
    )

    assert run_stream(make_client(fake)) == [TextDelta("ok")]
    assert len(fake.stream_calls) == 2


def test_a_failure_after_the_first_event_is_not_retried_and_the_text_already_sent_stays():
    # A partial answer cannot be replayed: the user already read it and a new sample would differ.
    fake = FakeGenaiClient(
        stream=[[response(text_part("Na merenda"), finish=None), api_error(503)]]
    )
    sleeper = Sleeper()
    received: list = []

    async def consume():
        async for event in make_client(fake, sleeper).stream_chat(
            "s", [ChatMessage.user("oi")], []
        ):
            received.append(event)

    with pytest.raises(LLMProviderError, match="503"):
        asyncio.run(consume())

    assert received == [TextDelta("Na merenda")]
    assert len(fake.stream_calls) == 1
    assert sleeper.delays == []


def test_a_stream_that_keeps_failing_gives_up_after_three_attempts():
    fake = FakeGenaiClient(stream=[api_error(503), api_error(503), api_error(500)])
    sleeper = Sleeper()

    with pytest.raises(LLMProviderError, match="500"):
        run_stream(make_client(fake, sleeper, max_attempts=3))

    assert len(fake.stream_calls) == 3
    assert sleeper.delays == [1.0, 2.0]


def test_a_400_while_streaming_fails_at_once():
    fake = FakeGenaiClient(stream=[api_error(400, "INVALID_ARGUMENT")])
    sleeper = Sleeper()

    with pytest.raises(LLMProviderError, match="400"):
        run_stream(make_client(fake, sleeper))

    assert len(fake.stream_calls) == 1
    assert sleeper.delays == []


def test_a_bad_finish_reason_is_not_retried():
    fake = FakeGenaiClient(stream=[[response(finish=types.FinishReason.MALFORMED_FUNCTION_CALL)]])

    with pytest.raises(LLMResponseError):
        run_stream(make_client(fake))

    assert len(fake.stream_calls) == 1


BILLING_GATE = (
    "Access requires an eligible paid billing account in a supported region, subject to our terms"
)


def billing_403() -> Exception:
    return errors.ClientError(
        403, {"error": {"code": 403, "status": "PERMISSION_DENIED", "message": BILLING_GATE}}
    )


def test_the_intermittent_billing_403_is_retried_like_a_transient_error():
    # Seen on 2026-12-06: the same model answers 200 and this 403 within the same minute.
    fake = FakeGenaiClient(
        generate=[billing_403(), billing_403(), response(text_part('{"nome": "A"}'))]
    )
    sleeper = Sleeper()

    pet = make_client(fake, sleeper).complete_json("s", "u", Pet)

    assert pet == Pet(nome="A")
    assert sleeper.delays == [1.0, 2.0]


def test_the_billing_403_is_retried_before_the_first_streamed_event_too():
    fake = FakeGenaiClient(stream=[billing_403(), [response(text_part("Na merenda"))]])
    sleeper = Sleeper()

    received = run_stream(make_client(fake, sleeper))

    assert received == [TextDelta("Na merenda")]
    assert sleeper.delays == [1.0]


def test_by_default_the_llm_tries_five_times_with_waits_of_up_to_8_seconds():
    fake = FakeGenaiClient(generate=[billing_403()] * 5)
    sleeper = Sleeper()

    with pytest.raises(LLMProviderError, match="403"):
        make_client(fake, sleeper).complete_json("s", "u", Pet)

    assert len(fake.generate_calls) == 5
    assert sleeper.delays == [1.0, 2.0, 4.0, 8.0]


# --- API-key mode (Gemini Developer API) --------------------------------------------------------


def test_the_calls_are_the_same_with_a_client_built_from_an_api_key():
    # The generation API is the same on both providers, so only the client differs.
    fake = FakeGenaiClient(vertexai=False, generate=[response(text_part('{"nome": "Rex"}'))])

    result = make_client(fake).complete_json("sys", "user", Pet)

    assert result == Pet(nome="Rex")
    (call,) = fake.generate_calls
    assert call.config.response_mime_type == "application/json"


def test_from_settings_with_an_api_key_builds_an_api_key_client(monkeypatch):
    from app.config import Settings
    from app.llm import _vertex_common

    seen: dict = {}
    monkeypatch.setattr(_vertex_common.genai, "Client", lambda **kwargs: seen.update(kwargs))
    settings = Settings(_env_file=None, gemini_api_key="chave-de-teste", llm_model="modelo-x")

    client = VertexLLMClient.from_settings(settings)

    assert seen["api_key"] == "chave-de-teste"
    assert seen["vertexai"] is False
    assert "project" not in seen
    assert client._model == "modelo-x"


def test_from_settings_with_only_a_project_still_builds_the_vertex_client(monkeypatch):
    from app.config import Settings
    from app.llm import _vertex_common

    seen: dict = {}
    monkeypatch.setattr(_vertex_common.genai, "Client", lambda **kwargs: seen.update(kwargs))

    VertexLLMClient.from_settings(Settings(_env_file=None, gcp_project_id="meu-projeto"))

    assert seen["vertexai"] is True
    assert seen["project"] == "meu-projeto"
    assert seen["location"] == "global"  # the LLM location, not the embedding one


def test_from_settings_without_a_key_or_a_project_is_refused():
    from app.config import Settings

    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        VertexLLMClient.from_settings(Settings(_env_file=None))
