import dataclasses

import pytest

from app.llm.base import (
    ChatMessage,
    LLMError,
    LLMProviderError,
    LLMResponseError,
    TextDelta,
    ToolCallRequest,
    ToolSpec,
    UsageReport,
)


def make_call(**overrides) -> ToolCallRequest:
    values = {"id": "call-1", "name": "buscar_trechos", "args": {"consulta": "merenda"}}
    return ToolCallRequest(**{**values, **overrides})


def test_events_are_immutable_values():
    assert TextDelta("oi") == TextDelta("oi")
    with pytest.raises(dataclasses.FrozenInstanceError):
        TextDelta("oi").text = "outro"  # type: ignore[misc]


def test_tool_call_carries_an_opaque_provider_blob_that_defaults_to_none():
    assert make_call().provider_state is None
    assert make_call(provider_state=b"\x00sig").provider_state == b"\x00sig"


def test_tool_call_repr_does_not_dump_the_provider_blob():
    # The blob can be large and ends up in logs through repr().
    assert "sig-secret" not in repr(make_call(provider_state=b"sig-secret"))


def test_usage_reports_add_up():
    total = UsageReport(10, 2) + UsageReport(5, 1)

    assert total == UsageReport(tokens_entrada=15, tokens_saida=3)


def test_tool_spec_holds_a_json_schema():
    spec = ToolSpec(
        name="buscar_trechos",
        description="Busca trechos",
        parameters={"type": "object", "properties": {"consulta": {"type": "string"}}},
    )

    assert spec.parameters["type"] == "object"


def test_user_message():
    message = ChatMessage.user("Qual a merenda?")

    assert (message.role, message.content) == ("user", "Qual a merenda?")
    assert message.tool_calls == ()


def test_assistant_message_can_replay_the_tool_calls_it_made():
    call = make_call(provider_state=b"sig")

    message = ChatMessage.assistant("Vou buscar.", tool_calls=[call])

    assert message.role == "assistant"
    assert message.tool_calls == (call,)  # kept as a tuple, with the blob untouched
    assert message.tool_calls[0].provider_state == b"sig"


def test_assistant_message_may_have_only_tool_calls():
    assert ChatMessage.assistant(tool_calls=[make_call()]).content == ""


def test_assistant_message_needs_text_or_tool_calls():
    with pytest.raises(ValueError, match="assistant"):
        ChatMessage.assistant()


def test_tool_message_carries_call_id_name_and_result():
    message = ChatMessage.tool(tool_call_id="call-1", tool_name="buscar_trechos", result={"n": 1})

    assert message.role == "tool"
    assert (message.tool_call_id, message.tool_name, message.result) == (
        "call-1",
        "buscar_trechos",
        {"n": 1},
    )


def test_messages_do_not_accept_fields_of_another_role():
    with pytest.raises(ValueError):
        ChatMessage(role="user", content="oi", tool_calls=(make_call(),))
    with pytest.raises(ValueError):
        ChatMessage(role="tool", result={"a": 1})  # no call id and name
    with pytest.raises(ValueError):
        ChatMessage(role="user", content="oi", tool_call_id="x")


def test_response_and_provider_errors_are_distinct_llm_errors():
    # Extraction retries on LLMResponseError only: a provider failure must not be swallowed there.
    assert issubclass(LLMResponseError, LLMError)
    assert issubclass(LLMProviderError, LLMError)
    assert not issubclass(LLMProviderError, LLMResponseError)
    assert not issubclass(LLMResponseError, LLMProviderError)
