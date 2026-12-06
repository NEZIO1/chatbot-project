import asyncio

import pytest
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
from app.llm.fake import FakeLLMClient


class Pet(BaseModel):
    nome: str
    idade: int | None = None


def test_returns_the_programmed_response_parsed_into_the_schema():
    llm = FakeLLMClient(['{"nome": "Rex", "idade": 3}'])

    pet = llm.complete_json("system text", "user text", Pet)

    assert pet == Pet(nome="Rex", idade=3)


def test_responses_come_out_in_order():
    llm = FakeLLMClient(['{"nome": "A"}', '{"nome": "B"}'])

    names = [llm.complete_json("s", "u", Pet).nome for _ in range(2)]

    assert names == ["A", "B"]


def test_records_every_call():
    llm = FakeLLMClient(['{"nome": "A"}', "not json"])

    llm.complete_json("system 1", "user 1", Pet)
    with pytest.raises(LLMResponseError):
        llm.complete_json("system 2", "user 2", Pet)

    assert [(c.system, c.user, c.schema) for c in llm.calls] == [
        ("system 1", "user 1", Pet),
        ("system 2", "user 2", Pet),
    ]


@pytest.mark.parametrize(
    "raw",
    ["not json at all", '{"nome": ', '{"idade": 3}', '{"nome": 42}', "[]", ""],
    ids=["text", "truncated", "missing field", "wrong type", "wrong shape", "empty"],
)
def test_output_that_does_not_validate_raises_llm_response_error(raw):
    llm = FakeLLMClient([raw])

    with pytest.raises(LLMResponseError):
        llm.complete_json("s", "u", Pet)


def test_error_message_does_not_echo_the_model_output():
    # Messages end up in logs, and the output can quote the gazette text.
    llm = FakeLLMClient(['{"nome": "texto sigiloso do diario", "idade": "x"}'])

    with pytest.raises(LLMResponseError) as excinfo:
        llm.complete_json("s", "u", Pet)

    assert "sigiloso" not in str(excinfo.value)


def test_running_out_of_responses_is_a_loud_test_error_not_a_parse_error():
    llm = FakeLLMClient(['{"nome": "A"}'])
    llm.complete_json("s", "u", Pet)

    with pytest.raises(RuntimeError, match="no programmed response"):
        llm.complete_json("s", "u", Pet)
    # Not an LLMResponseError: code that retries on bad output must not swallow it.
    assert not issubclass(RuntimeError, LLMResponseError)


def test_fake_is_an_llm_client():
    client: LLMClient = FakeLLMClient([])  # static check: the Protocol is satisfied

    assert client is not None


# --- stream_chat ---------------------------------------------------------------------------------


async def collect(stream) -> list:
    return [event async for event in stream]


def run_chat(llm: FakeLLMClient, messages=None, tools=(), system="system") -> list:
    return asyncio.run(
        collect(llm.stream_chat(system, messages or [ChatMessage.user("oi")], tools))
    )


def test_stream_chat_plays_the_programmed_round_in_order():
    call = ToolCallRequest(id="c1", name="buscar_trechos", args={"consulta": "merenda"})
    events = [TextDelta("Vou "), TextDelta("buscar."), call, UsageReport(10, 3)]
    llm = FakeLLMClient(rounds=[events])

    assert run_chat(llm) == events


def test_each_call_to_stream_chat_consumes_the_next_round():
    llm = FakeLLMClient(rounds=[[TextDelta("um")], [TextDelta("dois")]])

    assert run_chat(llm) == [TextDelta("um")]
    assert run_chat(llm) == [TextDelta("dois")]


def test_stream_chat_records_system_messages_and_tools_of_every_call():
    spec = ToolSpec(name="buscar_trechos", description="d", parameters={"type": "object"})
    llm = FakeLLMClient(rounds=[[TextDelta("a")], [TextDelta("b")]])
    first = [ChatMessage.user("pergunta")]

    run_chat(llm, first, [spec], system="prompt 1")
    run_chat(llm, [*first, ChatMessage.assistant("a")], [], system="prompt 2")

    assert [c.system for c in llm.stream_calls] == ["prompt 1", "prompt 2"]
    assert llm.stream_calls[0].messages == (ChatMessage.user("pergunta"),)
    assert llm.stream_calls[0].tools == (spec,)
    assert len(llm.stream_calls[1].messages) == 2
    assert llm.stream_calls[1].tools == ()


def test_the_record_is_a_snapshot_because_the_agent_loop_keeps_appending_to_its_list():
    llm = FakeLLMClient(rounds=[[TextDelta("a")]])
    messages = [ChatMessage.user("pergunta")]

    run_chat(llm, messages)
    messages.append(ChatMessage.assistant("resposta"))

    assert llm.stream_calls[0].messages == (ChatMessage.user("pergunta"),)


def test_the_call_is_recorded_when_stream_chat_is_called_not_when_it_is_iterated():
    llm = FakeLLMClient(rounds=[[TextDelta("a")]])

    llm.stream_chat("s", [ChatMessage.user("oi")], [])

    assert len(llm.stream_calls) == 1


def test_stream_chat_without_a_programmed_round_fails_loudly_on_iteration():
    llm = FakeLLMClient(rounds=[[TextDelta("a")]])
    run_chat(llm)

    with pytest.raises(RuntimeError, match="no programmed round"):
        run_chat(llm)


def test_an_exception_in_a_round_is_raised_after_the_events_before_it():
    # How a test simulates a provider that dies half way through the stream.
    llm = FakeLLMClient(rounds=[[TextDelta("par"), LLMProviderError("HTTP 503")]])
    received: list = []

    async def consume() -> None:
        async for event in llm.stream_chat("s", [ChatMessage.user("oi")], []):
            received.append(event)

    with pytest.raises(LLMProviderError):
        asyncio.run(consume())
    assert received == [TextDelta("par")]


def test_complete_json_and_stream_chat_have_independent_queues():
    llm = FakeLLMClient(['{"nome": "A"}'], rounds=[[TextDelta("x")]])

    assert llm.complete_json("s", "u", Pet) == Pet(nome="A")
    assert run_chat(llm) == [TextDelta("x")]
    assert len(llm.calls) == 1
    assert len(llm.stream_calls) == 1
