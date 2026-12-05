import pytest
from pydantic import BaseModel

from app.llm.base import LLMClient, LLMResponseError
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
