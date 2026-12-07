"""`extrair_citacoes`: from the finished text of an answer to its validated citations."""

import uuid
from datetime import date

import pytest

from app.agent.citations import extrair_citacoes
from app.agent.fontes import Fontes
from app.agent.runner import CitationEvent


@pytest.fixture
def fontes() -> Fontes:
    """Three sources: 1 and 2 in Contagem, 3 in Betim."""
    registro = Fontes()
    for cidade, dia in (("Contagem", 10), ("Contagem", 11), ("Betim", 12)):
        registro.registrar(
            uuid.uuid4(),
            cidade=cidade,
            data=date(2026, 11, dia),
            url_pdf=f"https://example.test/{dia}.pdf",
        )
    return registro


def numeros(citacoes: list[CitationEvent]) -> list[int]:
    return [citacao.n for citacao in citacoes]


def test_a_valid_marker_becomes_a_citation_with_the_fields_of_its_source(fontes):
    citacoes, invalidos = extrair_citacoes("A obra custa R$ 10 mil [2].", fontes)

    (citacao,) = citacoes
    fonte = fontes.get(2)
    assert fonte is not None
    assert citacao == CitationEvent(
        n=2,
        trecho_id=fonte.trecho_id,
        cidade="Contagem",
        data=date(2026, 11, 11),
        url_pdf="https://example.test/11.pdf",
    )
    assert invalidos == []


def test_citations_follow_the_order_of_first_appearance_in_the_text(fontes):
    citacoes, _ = extrair_citacoes("Primeiro [3], depois [1] e por fim [2].", fontes)

    assert numeros(citacoes) == [3, 1, 2]


def test_a_repeated_marker_gives_one_citation(fontes):
    citacoes, invalidos = extrair_citacoes(
        "Dois fatos [1], [2] e de novo o primeiro [1][1].", fontes
    )

    assert numeros(citacoes) == [1, 2]
    assert invalidos == []


def test_a_number_no_tool_returned_is_reported_and_not_cited(fontes):
    citacoes, invalidos = extrair_citacoes("Existe [1], mas [9] não existe.", fontes)

    assert numeros(citacoes) == [1]
    assert invalidos == [9]


def test_invalid_numbers_are_listed_once_in_order_of_first_appearance(fontes):
    _, invalidos = extrair_citacoes("[9] [1] [7] [9] [0] [7]", fontes)

    assert invalidos == [9, 7, 0]


def test_a_text_without_markers_has_no_citations(fontes):
    assert extrair_citacoes("Não encontrei nos diários.", fontes) == ([], [])


def test_with_no_sources_every_marker_is_invalid():
    citacoes, invalidos = extrair_citacoes("Algo [1] e [2].", Fontes())

    assert citacoes == []
    assert invalidos == [1, 2]


def test_adjacent_markers_count_one_by_one(fontes):
    citacoes, _ = extrair_citacoes("Vários trechos [1][2][3].", fontes)

    assert numeros(citacoes) == [1, 2, 3]


@pytest.mark.parametrize(
    "texto",
    [
        "[1, 2]",  # one number per bracket: this is not a marker
        "[1-3]",
        "[ 1 ]",
        "[a]",
        "[]",
        "[1",
        "1]",
        "(1)",
        "[1.5]",
        "[-1]",
        "[+1]",
        "[١]",  # an Arabic-Indic digit is not an ASCII digit
        "[１]",  # neither is a full-width one
    ],
)
def test_text_that_is_not_a_single_number_in_brackets_is_ignored(fontes, texto):
    assert extrair_citacoes(f"Texto {texto} fim.", fontes) == ([], [])


def test_a_huge_number_cannot_break_the_parser(fontes):
    # Python refuses to turn a string of more than 4300 digits into an int; gazette text can make
    # the model write anything, so the digits of a marker are bounded.
    texto = "Veja [" + "9" * 5000 + "] e [1]."

    citacoes, invalidos = extrair_citacoes(texto, fontes)

    assert numeros(citacoes) == [1]
    assert invalidos == []


def test_leading_zeros_name_the_same_source(fontes):
    citacoes, _ = extrair_citacoes("Veja [01].", fontes)

    assert numeros(citacoes) == [1]
