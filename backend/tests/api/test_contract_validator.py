"""The contract validator must reject what the contract forbids.

If it accepted anything, every other test in this folder would pass for the wrong reason.
"""

import httpx
import pytest
from jsonschema import ValidationError

CITACAO = {
    "n": 1,
    "trecho_id": "7f1c2a9e-1b2d-4c3e-9f00-1a2b3c4d5e6f",
    "cidade": "Contagem",
    "data": "2026-10-14",
    "url_pdf": "https://data.queridodiario.ok.org.br/3118601/2026-10-14/exemplo.pdf",
}
MENSAGEM = {
    "id": "0b7e6f0a-5c1d-4e2f-8a9b-0c1d2e3f4a5b",
    "papel": "assistente",
    "conteudo": "Resposta [1].",
    "citacoes": [CITACAO],
    "feedback": None,
    "uso": {"tokens_entrada": 10, "tokens_saida": 5},
    "criada_em": "2026-12-04T10:00:00Z",
}


def test_accepts_a_valid_message_and_resolves_nested_refs(contract):
    contract.validate_schema("Mensagem", MENSAGEM)


@pytest.mark.parametrize(
    "mutation",
    [
        {"uso": None},  # `uso` is a $ref to an object: null is not allowed (omit it instead)
        {"criada_em": "ontem"},  # format: date-time
        {"criada_em": "2026-12-04T10:00:00"},  # date-time without offset
        {"papel": "sistema"},  # enum
        {"feedback": "neutro"},  # enum
        {"id": "nao-e-uuid"},  # format: uuid
        {"citacoes": [{**CITACAO, "url_pdf": "nao-e-uri"}]},  # nested $ref + format: uri
        {"citacoes": [{**CITACAO, "data": "14/10/2026"}]},  # nested $ref + format: date
        {"citacoes": [{**CITACAO, "n": "1"}]},  # type
    ],
)
def test_rejects_invalid_messages(contract, mutation):
    with pytest.raises(ValidationError):
        contract.validate_schema("Mensagem", {**MENSAGEM, **mutation})


def test_rejects_a_message_with_a_missing_required_field(contract):
    without_citacoes = {k: v for k, v in MENSAGEM.items() if k != "citacoes"}

    with pytest.raises(ValidationError):
        contract.validate_schema("Mensagem", without_citacoes)


def test_accepts_a_documented_response(contract):
    response = httpx.Response(
        404,
        json={"type": "about:blank", "title": "Not Found", "status": 404, "detail": "Sumiu."},
        headers={"content-type": "application/problem+json"},
    )

    contract.assert_response(response, "GET", "/v1/conversas/{conversa_id}")


def test_rejects_an_undocumented_status(contract):
    # GET /v1/cidades documents 200 and 401 only.
    response = httpx.Response(500, json={})

    with pytest.raises(AssertionError, match="does not document"):
        contract.assert_response(response, "GET", "/v1/cidades")


def test_rejects_the_wrong_media_type(contract):
    # Errors must be problem+json, not plain json.
    response = httpx.Response(401, json={"type": "about:blank", "title": "x", "status": 401})

    with pytest.raises(AssertionError, match="documents"):
        contract.assert_response(response, "GET", "/v1/cidades")


def test_rejects_a_body_where_the_contract_documents_none(contract):
    response = httpx.Response(204, content=b"oops")

    with pytest.raises(AssertionError, match="empty body"):
        contract.assert_response(response, "POST", "/v1/mensagens/{mensagem_id}/feedback")


def test_rejects_an_operation_that_is_not_in_the_contract(contract):
    with pytest.raises(AssertionError, match="not in the contract"):
        contract.operation("DELETE", "/v1/cidades")
