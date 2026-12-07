import uuid
from datetime import date

import pytest

from app.agent.fontes import Fonte, Fontes


def _registrar(fontes: Fontes, trecho_id: uuid.UUID, **overrides) -> int:
    values = {
        "cidade": "Contagem",
        "data": date(2026, 11, 25),
        "url_pdf": "https://example.test/diario.pdf",
    }
    values.update(overrides)
    return fontes.registrar(trecho_id, **values)


def test_numbers_start_at_one_and_follow_the_order_of_first_appearance():
    fontes = Fontes()
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    assert [_registrar(fontes, a), _registrar(fontes, b), _registrar(fontes, c)] == [1, 2, 3]


def test_the_same_chunk_keeps_its_number():
    fontes = Fontes()
    a, b = uuid.uuid4(), uuid.uuid4()

    first = _registrar(fontes, a)
    _registrar(fontes, b)
    again = _registrar(fontes, a)

    assert first == again == 1
    assert len(fontes) == 2


def test_get_returns_the_source_with_its_data():
    fontes = Fontes()
    trecho_id = uuid.uuid4()
    n = _registrar(fontes, trecho_id, cidade="Betim", data=date(2026, 10, 2), url_pdf="u.pdf")

    assert fontes.get(n) == Fonte(
        n=1, trecho_id=trecho_id, cidade="Betim", data=date(2026, 10, 2), url_pdf="u.pdf"
    )


@pytest.mark.parametrize("n", [0, 1, 2, -1, 99])
def test_get_returns_none_for_a_number_that_was_not_registered(n):
    fontes = Fontes()
    assert fontes.get(n) is None


def test_each_question_starts_over_with_its_own_registry():
    first, second = Fontes(), Fontes()
    trecho_id = uuid.uuid4()

    _registrar(first, uuid.uuid4())
    assert _registrar(second, trecho_id) == 1
    assert first.get(2) is None


def test_the_first_registration_wins_if_the_same_chunk_comes_with_other_data():
    fontes = Fontes()
    trecho_id = uuid.uuid4()
    _registrar(fontes, trecho_id, cidade="Contagem")

    _registrar(fontes, trecho_id, cidade="Betim")

    fonte = fontes.get(1)
    assert fonte is not None
    assert fonte.cidade == "Contagem"
