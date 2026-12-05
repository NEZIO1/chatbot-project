import logging
import uuid
from decimal import Decimal

import pytest

from app.ingest.extraction import (
    EXTRACTION_SYSTEM_PROMPT,
    LicitacaoExtraida,
    LicitacoesExtraidas,
    Modalidade,
    extract_licitacoes,
    is_candidate,
    licitacao_key,
)
from app.llm.fake import FakeLLMClient

CHUNK_TEXT = (
    "AVISO DE LICITAÇÃO. Pregão Eletrônico nº 045/2026. Objeto: aquisição de material de "
    "limpeza para as escolas municipais. Valor estimado de R$ 1.234.567,89."
)


def response(*items: str) -> str:
    return '{"licitacoes": [' + ", ".join(items) + "]}"


VALID_ITEM = (
    '{"modalidade": "pregao", "numero": "045/2026", '
    '"objeto": "aquisição de material de limpeza", "valor": 1234567.89}'
)


# --- is_candidate ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "Aviso de pregão eletrônico para aquisição de material escolar.",
        "PREGÃO PRESENCIAL Nº 12/2026",
        "pregao eletronico",
        "Concorrência Pública nº 3/2026",
        "CONCORRENCIA",
        "Tomada de Preços 001/2026",
        "TOMADA DE PRECOS",
        "Dispensa de licitação com fundamento no art. 75",
        "INEXIGIBILIDADE DE LICITAÇÃO Nº 038/2026",
        "inexigibilidade",
        "Aviso de Licitação",
        "AVISO DE LICITACAO",
        # Gazette text breaks lines anywhere, including in the middle of a keyword.
        "Tomada de\n   Preços nº 5/2026",
        "aviso de  \n licitação",
    ],
)
def test_candidates_ignore_case_accents_and_line_breaks(texto):
    assert is_candidate(texto) is True


@pytest.mark.parametrize(
    "texto",
    [
        "",
        "   ",
        "Portaria nº 123/2026 nomeia servidor para o cargo de assessor.",
        "Extrato de contrato de prestação de serviços de limpeza.",
        "Decreto que abre crédito adicional suplementar.",
        "Resolução do conselho municipal de saúde.",
    ],
)
def test_texts_without_a_procurement_keyword_are_not_candidates(texto):
    assert is_candidate(texto) is False


# --- schema ------------------------------------------------------------------------------------


def test_modalidade_values_match_the_spec():
    assert {m.value for m in Modalidade} == {
        "pregao",
        "concorrencia",
        "tomada_de_precos",
        "dispensa",
        "inexigibilidade",
        "outra",
    }


def test_the_prompt_lists_every_modalidade_value():
    # The prompt is hand-written: this catches an enum change that the prompt does not follow.
    for modalidade in Modalidade:
        assert modalidade.value in EXTRACTION_SYSTEM_PROMPT


def test_the_prompt_forbids_estimating_values_and_asks_for_null():
    prompt = EXTRACTION_SYSTEM_PROMPT.lower()

    assert "nunca estime" in prompt
    assert "null" in prompt
    assert "ponto decimal" in prompt


# --- extract_licitacoes ------------------------------------------------------------------------


def test_valid_extraction_returns_the_parsed_licitacoes():
    llm = FakeLLMClient([response(VALID_ITEM)])

    result = extract_licitacoes(llm, CHUNK_TEXT)

    assert result == [
        LicitacaoExtraida(
            modalidade=Modalidade.PREGAO,
            numero="045/2026",
            objeto="aquisição de material de limpeza",
            valor=Decimal("1234567.89"),
        )
    ]


def test_the_chunk_goes_to_the_llm_with_the_system_prompt_and_the_wrapper_schema():
    llm = FakeLLMClient([response(VALID_ITEM)])

    extract_licitacoes(llm, CHUNK_TEXT)

    (call,) = llm.calls
    assert call.system == EXTRACTION_SYSTEM_PROMPT
    assert CHUNK_TEXT in call.user
    assert call.schema is LicitacoesExtraidas


def test_one_chunk_can_yield_several_licitacoes():
    second = '{"modalidade": "dispensa", "numero": null, "objeto": "reforma da creche"}'
    llm = FakeLLMClient([response(VALID_ITEM, second)])

    result = extract_licitacoes(llm, CHUNK_TEXT)

    assert [r.modalidade for r in result] == [Modalidade.PREGAO, Modalidade.DISPENSA]


def test_a_chunk_without_licitacoes_gives_an_empty_list_and_a_single_call():
    llm = FakeLLMClient([response()])

    assert extract_licitacoes(llm, CHUNK_TEXT) == []
    assert len(llm.calls) == 1


def test_a_missing_value_stays_none():
    explicit_null = '{"modalidade": "dispensa", "numero": null, "objeto": "obra", "valor": null}'
    omitted = '{"modalidade": "dispensa", "objeto": "obra"}'
    llm = FakeLLMClient([response(explicit_null, omitted)])

    result = extract_licitacoes(llm, CHUNK_TEXT)

    assert [(r.numero, r.valor) for r in result] == [(None, None), (None, None)]


def test_blank_numero_becomes_none():
    item = '{"modalidade": "outra", "numero": "  ", "objeto": "leilão de veículos"}'
    llm = FakeLLMClient([response(item)])

    (result,) = extract_licitacoes(llm, CHUNK_TEXT)

    assert result.numero is None


@pytest.mark.parametrize(
    ("raw_valor", "expected"),
    [
        ("1234567.89", Decimal("1234567.89")),
        ("1500", Decimal("1500.00")),
        ('"1500.5"', Decimal("1500.50")),
        ("0", Decimal("0.00")),
        ("1234.567", Decimal("1234.57")),  # the column has 2 decimals
    ],
)
def test_valor_is_a_decimal_with_two_places(raw_valor, expected):
    item = f'{{"modalidade": "pregao", "objeto": "obra", "valor": {raw_valor}}}'
    llm = FakeLLMClient([response(item)])

    (result,) = extract_licitacoes(llm, CHUNK_TEXT)

    assert result.valor == expected
    assert isinstance(result.valor, Decimal)


@pytest.mark.parametrize(
    "raw_valor",
    [
        '"R$ 1.234,56"',  # Brazilian format: the prompt asks for a plain number
        "-5",
        "1e30",  # would overflow numeric(18,2) and abort the whole transaction
        "9999999999999999.999",  # inside the limit until it is rounded to cents
        '"NaN"',
        '"Infinity"',
    ],
)
def test_a_valor_the_database_cannot_hold_is_rejected_like_invalid_json(raw_valor):
    bad = f'{{"modalidade": "pregao", "objeto": "obra", "valor": {raw_valor}}}'
    llm = FakeLLMClient([response(bad), response(VALID_ITEM)])

    result = extract_licitacoes(llm, CHUNK_TEXT)

    assert len(llm.calls) == 2
    assert [r.numero for r in result] == ["045/2026"]


def test_invalid_json_then_success_retries_once():
    llm = FakeLLMClient(["Claro! Aqui está o JSON: {", response(VALID_ITEM)])

    result = extract_licitacoes(llm, CHUNK_TEXT)

    assert len(llm.calls) == 2
    assert llm.calls[0] == llm.calls[1]
    assert [r.numero for r in result] == ["045/2026"]


def test_unknown_modalidade_counts_as_invalid():
    bad = '{"modalidade": "leilao", "objeto": "veículos"}'
    llm = FakeLLMClient([response(bad), response(VALID_ITEM)])

    result = extract_licitacoes(llm, CHUNK_TEXT)

    assert len(llm.calls) == 2
    assert len(result) == 1


def test_invalid_json_twice_gives_an_empty_list_and_logs_the_chunk_id(caplog):
    chunk_id = uuid.uuid4()
    llm = FakeLLMClient(["not json", "still not json", response(VALID_ITEM)])

    with caplog.at_level(logging.WARNING, logger="app.ingest.extraction"):
        result = extract_licitacoes(llm, CHUNK_TEXT, chunk_id=chunk_id)

    assert result == []
    assert len(llm.calls) == 2  # one retry only, the third programmed response is never used
    assert any(str(chunk_id) in r.getMessage() for r in caplog.records)


def test_the_log_never_carries_the_chunk_text(caplog):
    llm = FakeLLMClient(["not json", "not json"])

    with caplog.at_level(logging.DEBUG, logger="app.ingest.extraction"):
        extract_licitacoes(llm, CHUNK_TEXT, chunk_id=uuid.uuid4())

    assert caplog.records
    for record in caplog.records:
        assert "material de limpeza" not in record.getMessage()


def test_errors_that_are_not_bad_output_propagate():
    class DownLLM:
        def complete_json(self, system, user, schema):
            raise ConnectionError("provider unreachable")

    with pytest.raises(ConnectionError):
        extract_licitacoes(DownLLM(), CHUNK_TEXT)


# --- licitacao_key (dedupe) --------------------------------------------------------------------


def item(modalidade: str = "pregao", numero: str | None = "045/2026") -> LicitacaoExtraida:
    return LicitacaoExtraida(modalidade=Modalidade(modalidade), numero=numero, objeto="obra")


def test_the_key_ignores_case_and_surrounding_or_repeated_whitespace():
    assert licitacao_key(item(numero="PE 12/2026")) == licitacao_key(item(numero="  pe   12/2026 "))
    assert licitacao_key(item(numero="PE\n12/2026")) == licitacao_key(item(numero="pe 12/2026"))


def test_the_key_tells_apart_numbers_and_modalidades():
    assert licitacao_key(item(numero="12/2026")) != licitacao_key(item(numero="13/2026"))
    assert licitacao_key(item("pregao")) != licitacao_key(item("dispensa"))


def test_a_licitacao_without_numero_has_no_key():
    assert licitacao_key(item(numero=None)) is None
