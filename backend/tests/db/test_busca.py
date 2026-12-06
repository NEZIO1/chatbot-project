"""Queries behind the agent tools, against a real Postgres (pgvector and Portuguese full-text)."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import event, text

from app.db import busca
from app.db.busca import fundir_rrf
from tests.busca_seed import BETIM, CONTAGEM, vetor

# --- fundir_rrf: pure function -------------------------------------------------------------------


def test_rrf_scores_each_item_with_one_over_k_plus_position():
    resultado = fundir_rrf([["a", "b", "c"]], k=60)

    assert [item for item, _ in resultado] == ["a", "b", "c"]
    assert [score for _, score in resultado] == pytest.approx([1 / 61, 1 / 62, 1 / 63])


def test_rrf_default_k_is_60():
    assert fundir_rrf([["a"]]) == fundir_rrf([["a"]], k=60)
    assert fundir_rrf([["a"]])[0][1] == pytest.approx(1 / 61)


def test_rrf_sums_the_scores_of_an_item_that_is_in_both_rankings():
    resultado = dict(fundir_rrf([["a", "b"], ["b", "c"]]))

    assert resultado["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert resultado["a"] == pytest.approx(1 / 61)
    assert resultado["c"] == pytest.approx(1 / 62)


def test_rrf_puts_the_item_present_in_both_rankings_first():
    resultado = fundir_rrf([["a", "b", "c"], ["d", "c", "b"]])

    assert [item for item, _ in resultado][:2] == ["b", "c"]


def test_rrf_breaks_ties_by_id_whatever_the_input_order():
    # "x" is first in one ranking and "y" first in the other: same score.
    um = fundir_rrf([["y"], ["x"]])
    outro = fundir_rrf([["x"], ["y"]])

    assert [item for item, _ in um] == ["x", "y"]
    assert um == outro


def test_rrf_breaks_ties_between_uuids_by_their_value():
    menor, maior = uuid.UUID(int=1), uuid.UUID(int=2)

    resultado = fundir_rrf([[maior], [menor]])

    assert [item for item, _ in resultado] == [menor, maior]


def test_rrf_counts_an_item_repeated_inside_one_ranking_only_once():
    resultado = dict(fundir_rrf([["a", "a", "b"]]))

    assert resultado["a"] == pytest.approx(1 / 61)
    assert resultado["b"] == pytest.approx(1 / 63)  # position 3: the repeat still takes a place


def test_rrf_of_nothing_is_empty():
    assert fundir_rrf([]) == []
    assert fundir_rrf([[], []]) == []


def test_rrf_does_not_change_its_input():
    rankings = [["a", "b"], ["b", "a"]]

    fundir_rrf(rankings)

    assert rankings == [["a", "b"], ["b", "a"]]


# --- full-text search ----------------------------------------------------------------------------


def test_fulltext_finds_the_chunks_that_match_and_only_those(seed, db_session):
    diario = seed.diario()
    achado = seed.chunk(diario, "Aviso de licitação para pavimentação de vias.", ordem=0)
    seed.chunk(diario, "Nomeação de servidores para a secretaria de saúde.", ordem=1)

    ids = busca.buscar_fulltext(db_session, "pavimentação")

    assert ids == [achado.id]


def test_fulltext_matches_the_stem_of_the_words(seed, db_session):
    diario = seed.diario()
    achado = seed.chunk(diario, "Foram abertas licitações para obras.")

    # "licitação" and "licitações" share the stem in the Portuguese configuration.
    assert busca.buscar_fulltext(db_session, "licitação") == [achado.id]


def test_fulltext_uses_or_so_a_word_that_is_in_no_chunk_does_not_hide_the_match(seed, db_session):
    diario = seed.diario()
    achado = seed.chunk(diario, "Aviso de pavimentação asfáltica das ruas do bairro.")

    # With AND semantics ("websearch_to_tsquery") the extra word would make this return nothing.
    ids = busca.buscar_fulltext(db_session, "licitações de pavimentação em novembro zzzzzz")

    assert ids == [achado.id]


def test_fulltext_ranks_a_chunk_that_matches_more_terms_above_one_that_repeats_a_term(
    seed, db_session
):
    diario = seed.diario()
    repete = seed.chunk(diario, "Pavimentação. Pavimentação. Pavimentação asfáltica.", ordem=0)
    tres_termos = seed.chunk(
        diario, "Licitação para pavimentação, com abertura em novembro.", ordem=1
    )
    um_termo = seed.chunk(diario, "A reunião de novembro foi adiada.", ordem=2)

    ids = busca.buscar_fulltext(db_session, "licitação pavimentação novembro")

    assert ids == [tres_termos.id, repete.id, um_termo.id]


def test_fulltext_ranks_by_density_among_chunks_with_the_same_terms(seed, db_session):
    diario = seed.diario()
    uma_vez = seed.chunk(
        diario, "Pavimentação das vias principais." + " Outro assunto." * 30, ordem=0
    )
    varias = seed.chunk(diario, "Pavimentação. Pavimentação. Pavimentação das vias.", ordem=1)

    ids = busca.buscar_fulltext(db_session, "pavimentação")

    assert ids == [varias.id, uma_vez.id]


def test_fulltext_with_only_noise_words_returns_nothing(seed, db_session):
    diario = seed.diario()
    seed.chunk(diario, "Qualquer texto de um diário.")

    assert busca.buscar_fulltext(db_session, "de a o") == []


def test_fulltext_ignores_query_syntax_instead_of_failing(seed, db_session):
    diario = seed.diario()
    achado = seed.chunk(diario, "Pregão para merenda escolar.")

    ids = busca.buscar_fulltext(db_session, "merenda & ( | !escolar <-> ' \\ :* ")

    assert ids == [achado.id]


def test_fulltext_does_not_strip_accents_known_limitation(seed, db_session):
    """The `portuguese` configuration keeps accents in the stem, so "licitacao" misses "licitação".

    The vector search covers a question typed without accents. If this test starts failing, the
    configuration changed (for example with `unaccent`) and the limitation can be dropped.
    """
    diario = seed.diario()
    seed.chunk(diario, "Aviso de licitação.")

    assert busca.buscar_fulltext(db_session, "licitacao") == []


def test_fulltext_filters_by_city(seed, db_session):
    contagem = seed.chunk(seed.diario(cidade_ibge=CONTAGEM), "Pregão de merenda escolar.")
    betim = seed.chunk(seed.diario(cidade_ibge=BETIM), "Pregão de merenda escolar.")

    assert busca.buscar_fulltext(db_session, "merenda", cidade_ibge=BETIM) == [betim.id]
    assert busca.buscar_fulltext(db_session, "merenda", cidade_ibge=CONTAGEM) == [contagem.id]


def test_fulltext_filters_by_date_with_inclusive_limits(seed, db_session):
    antes = seed.chunk(seed.diario(data=date(2026, 10, 31)), "Merenda escolar.")
    primeiro = seed.chunk(seed.diario(data=date(2026, 11, 1)), "Merenda escolar.")
    ultimo = seed.chunk(seed.diario(data=date(2026, 11, 30)), "Merenda escolar.")
    depois = seed.chunk(seed.diario(data=date(2026, 12, 1)), "Merenda escolar.")

    novembro = busca.buscar_fulltext(
        db_session, "merenda", desde=date(2026, 11, 1), ate=date(2026, 11, 30)
    )

    assert set(novembro) == {primeiro.id, ultimo.id}
    assert set(busca.buscar_fulltext(db_session, "merenda", desde=date(2026, 11, 30))) == {
        ultimo.id,
        depois.id,
    }
    assert set(busca.buscar_fulltext(db_session, "merenda", ate=date(2026, 10, 31))) == {antes.id}


def test_fulltext_returns_at_most_the_limit(seed, db_session):
    diario = seed.diario()
    for ordem in range(25):
        seed.chunk(diario, "Merenda escolar.", ordem=ordem)

    assert len(busca.buscar_fulltext(db_session, "merenda")) == 20
    assert len(busca.buscar_fulltext(db_session, "merenda", limite=5)) == 5


def test_fulltext_is_deterministic_when_the_rank_ties(seed, db_session):
    diario = seed.diario()
    for ordem in range(6):
        seed.chunk(diario, "Merenda escolar.", ordem=ordem)

    primeiro = busca.buscar_fulltext(db_session, "merenda")

    assert primeiro == sorted(primeiro)
    assert busca.buscar_fulltext(db_session, "merenda") == primeiro


def test_fulltext_runs_a_sql_injection_attempt_as_plain_text(seed, db_session):
    diario = seed.diario()
    seed.chunk(diario, "Nomeação de servidores.")

    ids = busca.buscar_fulltext(db_session, "'; DROP TABLE chunks; --")

    assert ids == []
    assert db_session.execute(text("SELECT count(*) FROM chunks")).scalar_one() == 1


# --- vector search -------------------------------------------------------------------------------


def test_vector_orders_by_cosine_distance(seed, db_session):
    diario = seed.diario()
    longe = seed.chunk(diario, ordem=0, embedding=vetor(0.0, 1.0))
    perto = seed.chunk(diario, ordem=1, embedding=vetor(0.6, 0.8))
    exato = seed.chunk(diario, ordem=2, embedding=vetor(1.0))

    ids = busca.buscar_vetorial(db_session, vetor(1.0))

    assert ids == [exato.id, perto.id, longe.id]


def test_vector_ignores_the_vector_length_so_direction_is_what_counts(seed, db_session):
    diario = seed.diario()
    mesma_direcao = seed.chunk(diario, ordem=0, embedding=vetor(5.0, 0.0))
    outra = seed.chunk(diario, ordem=1, embedding=vetor(0.6, 0.8))

    assert busca.buscar_vetorial(db_session, vetor(1.0)) == [mesma_direcao.id, outra.id]


def test_vector_filters_by_city_and_date(seed, db_session):
    contagem = seed.chunk(
        seed.diario(cidade_ibge=CONTAGEM, data=date(2026, 11, 5)), embedding=vetor(1.0)
    )
    betim_antigo = seed.chunk(
        seed.diario(cidade_ibge=BETIM, data=date(2026, 9, 5)), embedding=vetor(1.0)
    )
    betim_novo = seed.chunk(
        seed.diario(cidade_ibge=BETIM, data=date(2026, 11, 5)), embedding=vetor(1.0)
    )

    assert set(busca.buscar_vetorial(db_session, vetor(1.0))) == {
        contagem.id,
        betim_antigo.id,
        betim_novo.id,
    }
    assert busca.buscar_vetorial(
        db_session, vetor(1.0), cidade_ibge=BETIM, desde=date(2026, 10, 1)
    ) == [betim_novo.id]
    assert busca.buscar_vetorial(db_session, vetor(1.0), ate=date(2026, 9, 30)) == [betim_antigo.id]


def test_vector_returns_at_most_the_limit(seed, db_session):
    diario = seed.diario()
    seed.chunks_em_massa(diario, [vetor(1.0, i / 100) for i in range(30)])

    assert len(busca.buscar_vetorial(db_session, vetor(1.0))) == 20
    assert len(busca.buscar_vetorial(db_session, vetor(1.0), limite=3)) == 3


def _cenario_filtro_seletivo(seed):
    """100 Contagem chunks close to the question and 30 Betim chunks farther away.

    The HNSW index reads the 40 nearest neighbours first (`hnsw.ef_search`). With a filter on
    Betim, all 40 are Contagem and get dropped, unless the iterative scan keeps reading.
    """
    contagem = seed.diario(cidade_ibge=CONTAGEM)
    seed.chunks_em_massa(contagem, [vetor(1.0, 0.001 * i) for i in range(100)])
    betim = seed.diario(cidade_ibge=BETIM)
    betim_ids = seed.chunks_em_massa(betim, [vetor(0.3, 1.0, 0.001 * i) for i in range(30)])
    return set(betim_ids)


def test_vector_with_a_selective_filter_still_returns_all_the_candidates(seed, db_session):
    betim_ids = _cenario_filtro_seletivo(seed)
    # On tables this small the planner prefers to read the few chunks of the Betim gazette and sort
    # them (an exact plan that needs no iterative scan). Forbidding the sort leaves the HNSW index
    # as the only way to order by distance, which is the plan production gets when the filter is
    # not selective enough for the planner to start from it.
    db_session.execute(text("SET LOCAL enable_sort = off"))
    enviadas = _capturar_sql(db_session)

    ids = busca.buscar_vetorial(db_session, vetor(1.0), cidade_ibge=BETIM)

    assert len(ids) == 20
    assert set(ids) <= betim_ids
    # The search ran through the HNSW index ...
    (sql, parametros) = next(par for par in enviadas if "<=>" in par[0])
    conexao = db_session.connection()
    plano = conexao.exec_driver_sql("EXPLAIN " + sql, parametros).scalars().all()
    assert any("ix_chunks_embedding" in linha for linha in plano), "\n".join(plano)
    # ... and, control: the very same statement without the iterative scan loses candidates to
    # the filter. So the 20 above come from `SET LOCAL`, not from the data being easy.
    db_session.execute(text("SET LOCAL hnsw.iterative_scan = off"))
    sem_iterativa = conexao.exec_driver_sql(sql, parametros).all()
    assert len(sem_iterativa) < 20


def test_vector_sets_the_iterative_scan_only_for_the_current_transaction(seed, db_session):
    seed.chunk(seed.diario(), embedding=vetor(1.0))
    assert db_session.execute(text("SHOW hnsw.iterative_scan")).scalar_one() == "off"

    busca.buscar_vetorial(db_session, vetor(1.0), cidade_ibge=CONTAGEM)

    # SET LOCAL stays inside the session's transaction: it is visible to the next query of the
    # same session (so the setting really reached the connection that ran the search) ...
    assert db_session.execute(text("SHOW hnsw.iterative_scan")).scalar_one() == "relaxed_order"
    # ... and it is undone with the transaction, so it never leaks to another request.
    db_session.rollback()
    assert db_session.execute(text("SHOW hnsw.iterative_scan")).scalar_one() == "off"


def test_vector_without_filter_does_not_change_the_session_settings(seed, db_session):
    seed.chunk(seed.diario(), embedding=vetor(1.0))

    busca.buscar_vetorial(db_session, vetor(1.0))

    assert db_session.execute(text("SHOW hnsw.iterative_scan")).scalar_one() == "off"


def _capturar_sql(session) -> list[tuple[str, object]]:
    """Records the (SQL, parameters) the session sends from now on, as the driver gets them."""
    enviadas: list[tuple[str, object]] = []

    @event.listens_for(session.connection(), "before_cursor_execute")
    def _registrar(conn, cursor, statement, parameters, context, executemany):
        enviadas.append((statement, parameters))

    return enviadas


# --- hybrid search -------------------------------------------------------------------------------


def test_hybrid_fuses_the_two_rankings(seed, db_session):
    diario = seed.diario()
    # Full-text order: ambos (more matches), so_texto. Vector order: so_vetor, ambos, so_texto.
    ambos = seed.chunk(
        diario,
        "Pavimentação das ruas. Pavimentação do bairro.",
        ordem=0,
        embedding=vetor(0.9, 0.44),
    )
    so_texto = seed.chunk(
        diario, "Pavimentação de uma avenida.", ordem=1, embedding=vetor(0.0, 1.0)
    )
    so_vetor = seed.chunk(diario, "Nomeação de servidores.", ordem=2, embedding=vetor(1.0))

    trechos = busca.buscar_hibrido(db_session, "pavimentação", vetor(1.0))

    # ambos: 1/61 + 1/62. so_texto: 1/62 + 1/63. so_vetor: 1/61 only.
    assert [t.id for t in trechos] == [ambos.id, so_texto.id, so_vetor.id]


def test_hybrid_returns_the_data_a_citation_needs(seed, db_session):
    diario = seed.diario(cidade_ibge=BETIM, data=date(2026, 10, 2), url_pdf="https://x.test/a.pdf")
    chunk = seed.chunk(diario, "Pregão de merenda escolar.", ordem=4, embedding=vetor(1.0))

    (trecho,) = busca.buscar_hibrido(db_session, "merenda", vetor(1.0))

    assert (trecho.id, trecho.ordem, trecho.texto) == (chunk.id, 4, "Pregão de merenda escolar.")
    assert (trecho.cidade_ibge, trecho.data, trecho.url_pdf) == (
        BETIM,
        date(2026, 10, 2),
        "https://x.test/a.pdf",
    )


def test_hybrid_returns_the_top_eight_by_default(seed, db_session):
    diario = seed.diario()
    seed.chunks_em_massa(diario, [vetor(1.0, i / 100) for i in range(30)])

    assert len(busca.buscar_hibrido(db_session, "qualquer", vetor(1.0))) == 8
    assert len(busca.buscar_hibrido(db_session, "qualquer", vetor(1.0), limite=3)) == 3


def test_hybrid_still_answers_when_the_full_text_finds_nothing(seed, db_session):
    diario = seed.diario()
    perto = seed.chunk(diario, "Texto sem relação.", ordem=0, embedding=vetor(1.0))
    seed.chunk(diario, "Outro texto.", ordem=1, embedding=vetor(0.0, 1.0))

    trechos = busca.buscar_hibrido(db_session, "licitacao", vetor(1.0))

    assert trechos[0].id == perto.id
    assert len(trechos) == 2


def test_hybrid_applies_the_same_filters_to_both_searches(seed, db_session):
    contagem = seed.chunk(
        seed.diario(cidade_ibge=CONTAGEM), "Merenda escolar.", embedding=vetor(1.0)
    )
    betim = seed.chunk(seed.diario(cidade_ibge=BETIM), "Merenda escolar.", embedding=vetor(1.0))

    trechos = busca.buscar_hibrido(db_session, "merenda", vetor(1.0), cidade_ibge=BETIM)

    assert [t.id for t in trechos] == [betim.id]
    assert contagem.id not in [t.id for t in trechos]


def test_hybrid_on_an_empty_database_returns_nothing(db_session):
    assert busca.buscar_hibrido(db_session, "merenda", vetor(1.0)) == []


# --- licitacoes ----------------------------------------------------------------------------------


def _semear_licitacoes(seed):
    """Four licitacoes in two cities; two of them have no value."""
    contagem = seed.diario(cidade_ibge=CONTAGEM, data=date(2026, 11, 3))
    betim = seed.diario(cidade_ibge=BETIM, data=date(2026, 11, 20))
    c0 = seed.chunk(contagem, ordem=0)
    c1 = seed.chunk(contagem, ordem=1)
    b0 = seed.chunk(betim, ordem=0)
    return {
        "merenda": seed.licitacao(
            c0,
            modalidade="pregao",
            numero="10/2026",
            objeto="Aquisição de gêneros alimentícios para a merenda escolar",
            valor=Decimal("1500.50"),
        ),
        "asfalto": seed.licitacao(
            c1,
            modalidade="concorrencia",
            numero="11/2026",
            objeto="Pavimentação asfáltica de vias urbanas",
            valor=Decimal("9000000.00"),
        ),
        "sem_valor": seed.licitacao(
            b0,
            modalidade="dispensa",
            numero="12/2026",
            objeto="Contratação de serviço de limpeza",
            valor=None,
        ),
        "sem_valor_2": seed.licitacao(
            b0,
            modalidade="pregao",
            numero="13/2026",
            objeto="Aquisição de merenda para creches",
            valor=None,
        ),
    }


def _numeros(licitacoes):
    return [item.numero for item in licitacoes]


def test_licitacoes_returns_the_row_with_the_data_of_its_source_chunk(seed, db_session):
    diario = seed.diario(data=date(2026, 11, 3), url_pdf="https://x.test/d.pdf")
    chunk = seed.chunk(diario)
    seed.licitacao(
        chunk, modalidade="pregao", numero="7/2026", objeto="Merenda", valor=Decimal("10.00")
    )

    (item,), _ = busca.consultar_licitacoes(db_session)

    assert item == busca.LicitacaoEncontrada(
        chunk_id=chunk.id,
        cidade_ibge=CONTAGEM,
        data=date(2026, 11, 3),
        url_pdf="https://x.test/d.pdf",
        modalidade="pregao",
        numero="7/2026",
        objeto="Merenda",
        valor=Decimal("10.00"),
    )


def test_licitacoes_default_order_is_newest_first_and_newest_row_first_on_a_tie(seed, db_session):
    _semear_licitacoes(seed)

    itens, _ = busca.consultar_licitacoes(db_session)

    # The Betim gazette (11/20) comes before the Contagem one (11/03); inside a gazette, the row
    # inserted last (the highest id) comes first.
    assert _numeros(itens) == ["13/2026", "12/2026", "11/2026", "10/2026"]


def test_licitacoes_filters_by_city(seed, db_session):
    _semear_licitacoes(seed)

    itens, resumo = busca.consultar_licitacoes(db_session, cidade_ibge=BETIM)

    assert {item.numero for item in itens} == {"12/2026", "13/2026"}
    assert resumo.total == 2


def test_licitacoes_filters_by_modalidade(seed, db_session):
    _semear_licitacoes(seed)

    itens, _ = busca.consultar_licitacoes(db_session, modalidade="pregao", ordenar_por="data_asc")

    assert _numeros(itens) == ["10/2026", "13/2026"]


def test_licitacoes_filters_by_date_with_inclusive_limits(seed, db_session):
    _semear_licitacoes(seed)

    itens, _ = busca.consultar_licitacoes(
        db_session, desde=date(2026, 11, 3), ate=date(2026, 11, 3)
    )

    assert {item.numero for item in itens} == {"10/2026", "11/2026"}


def test_licitacoes_filters_the_objeto_by_full_text_in_portuguese(seed, db_session):
    _semear_licitacoes(seed)

    # "merendas escolares" has the same stems as "merenda escolar".
    itens, resumo = busca.consultar_licitacoes(db_session, texto_objeto="merendas escolares")

    assert _numeros(itens) == ["10/2026"]
    assert resumo.total == 1


def test_licitacoes_texto_objeto_needs_every_word_so_the_summary_is_not_inflated(seed, db_session):
    _semear_licitacoes(seed)

    itens, resumo = busca.consultar_licitacoes(db_session, texto_objeto="merenda creches")

    assert _numeros(itens) == ["13/2026"]
    assert resumo.total == 1


def test_licitacoes_texto_objeto_of_noise_words_matches_nothing(seed, db_session):
    _semear_licitacoes(seed)

    itens, resumo = busca.consultar_licitacoes(db_session, texto_objeto="de a o")

    assert itens == []
    assert resumo.total == 0


def test_licitacoes_runs_a_sql_injection_attempt_as_plain_text(seed, db_session):
    _semear_licitacoes(seed)

    itens, resumo = busca.consultar_licitacoes(
        db_session, texto_objeto="'; DROP TABLE licitacoes; --"
    )

    assert itens == []
    assert resumo.total == 0
    assert db_session.execute(text("SELECT count(*) FROM licitacoes")).scalar_one() == 4


def test_licitacoes_orders_by_value_with_nulls_last_in_both_directions(seed, db_session):
    _semear_licitacoes(seed)

    decrescente, _ = busca.consultar_licitacoes(db_session, ordenar_por="valor_desc")
    crescente, _ = busca.consultar_licitacoes(db_session, ordenar_por="valor_asc")

    assert _numeros(decrescente)[:2] == ["11/2026", "10/2026"]
    assert _numeros(crescente)[:2] == ["10/2026", "11/2026"]
    assert [item.valor for item in decrescente[2:]] == [None, None]
    assert [item.valor for item in crescente[2:]] == [None, None]


def test_licitacoes_orders_by_date_ascending(seed, db_session):
    _semear_licitacoes(seed)

    itens, _ = busca.consultar_licitacoes(db_session, ordenar_por="data_asc")

    assert [item.data for item in itens] == sorted(item.data for item in itens)


def test_licitacoes_order_is_deterministic_when_the_sort_key_ties(seed, db_session):
    chunk = seed.chunk(seed.diario())
    for numero in ("a", "b", "c", "d"):
        seed.licitacao(chunk, numero=numero, valor=Decimal("5.00"))

    for ordenar_por in busca.ORDENACOES_LICITACOES:
        primeira, _ = busca.consultar_licitacoes(db_session, ordenar_por=ordenar_por)
        segunda, _ = busca.consultar_licitacoes(db_session, ordenar_por=ordenar_por)
        assert _numeros(primeira) == _numeros(segunda)


def test_licitacoes_only_the_four_documented_orders_exist(seed, db_session):
    assert set(busca.ORDENACOES_LICITACOES) == {"data_desc", "data_asc", "valor_desc", "valor_asc"}
    with pytest.raises(KeyError):
        busca.consultar_licitacoes(db_session, ordenar_por="valor; DROP TABLE licitacoes")


def test_licitacoes_limit_cuts_the_rows_but_not_the_summary(seed, db_session):
    _semear_licitacoes(seed)

    itens, resumo = busca.consultar_licitacoes(db_session, limite=1)

    assert len(itens) == 1
    assert resumo.total == 4


def test_licitacoes_summary_covers_every_row_that_passes_the_filter_and_handles_null_values(
    seed, db_session
):
    _semear_licitacoes(seed)

    _, resumo = busca.consultar_licitacoes(db_session, limite=1)

    assert resumo == busca.ResumoLicitacoes(
        total=4,
        com_valor=2,
        soma_valor=Decimal("9001500.50"),
        maior_valor=Decimal("9000000.00"),
        menor_valor=Decimal("1500.50"),
    )


def test_licitacoes_summary_follows_the_same_filters_as_the_rows(seed, db_session):
    _semear_licitacoes(seed)

    _, resumo = busca.consultar_licitacoes(db_session, cidade_ibge=CONTAGEM, modalidade="pregao")

    assert resumo == busca.ResumoLicitacoes(
        total=1,
        com_valor=1,
        soma_valor=Decimal("1500.50"),
        maior_valor=Decimal("1500.50"),
        menor_valor=Decimal("1500.50"),
    )


def test_licitacoes_summary_when_no_row_has_a_value(seed, db_session):
    _semear_licitacoes(seed)

    itens, resumo = busca.consultar_licitacoes(db_session, cidade_ibge=BETIM)

    assert len(itens) == 2
    assert resumo == busca.ResumoLicitacoes(
        total=2, com_valor=0, soma_valor=None, maior_valor=None, menor_valor=None
    )


def test_licitacoes_summary_of_nothing(db_session):
    itens, resumo = busca.consultar_licitacoes(db_session)

    assert itens == []
    assert resumo == busca.ResumoLicitacoes(
        total=0, com_valor=0, soma_valor=None, maior_valor=None, menor_valor=None
    )


# --- a chunk and its neighbours ------------------------------------------------------------------


def test_neighbours_of_a_chunk_in_the_middle(seed, db_session):
    diario = seed.diario()
    c0, c1, c2 = (seed.chunk(diario, f"trecho {i}", ordem=i) for i in range(3))

    achado = busca.buscar_trecho_com_vizinhos(db_session, c1.id)

    assert achado is not None
    assert achado.trecho.id == c1.id
    assert achado.anterior is not None and achado.anterior.id == c0.id
    assert achado.proximo is not None and achado.proximo.id == c2.id
    assert (achado.anterior.texto, achado.trecho.texto, achado.proximo.texto) == (
        "trecho 0",
        "trecho 1",
        "trecho 2",
    )


def test_the_first_chunk_of_a_gazette_has_no_previous_one(seed, db_session):
    diario = seed.diario()
    c0, c1 = (seed.chunk(diario, ordem=i) for i in range(2))

    achado = busca.buscar_trecho_com_vizinhos(db_session, c0.id)

    assert achado is not None
    assert achado.anterior is None
    assert achado.proximo is not None and achado.proximo.id == c1.id


def test_the_last_chunk_of_a_gazette_has_no_next_one(seed, db_session):
    diario = seed.diario()
    c0, c1 = (seed.chunk(diario, ordem=i) for i in range(2))

    achado = busca.buscar_trecho_com_vizinhos(db_session, c1.id)

    assert achado is not None
    assert achado.anterior is not None and achado.anterior.id == c0.id
    assert achado.proximo is None


def test_a_gazette_with_a_single_chunk_has_no_neighbours(seed, db_session):
    chunk = seed.chunk(seed.diario())

    achado = busca.buscar_trecho_com_vizinhos(db_session, chunk.id)

    assert achado is not None
    assert (achado.anterior, achado.proximo) == (None, None)


def test_neighbours_come_from_the_same_gazette_only(seed, db_session):
    um = seed.diario(cidade_ibge=CONTAGEM)
    outro = seed.diario(cidade_ibge=BETIM)
    seed.chunk(um, "do outro diario", ordem=0)
    seed.chunk(outro, "do outro diario", ordem=1)
    alvo = seed.chunk(um, "alvo", ordem=1)
    seed.chunk(outro, "do outro diario", ordem=2)

    achado = busca.buscar_trecho_com_vizinhos(db_session, alvo.id)

    assert achado is not None
    assert achado.anterior is not None and achado.anterior.cidade_ibge == CONTAGEM
    assert achado.proximo is None


def test_neighbours_carry_the_data_of_the_gazette(seed, db_session):
    diario = seed.diario(cidade_ibge=BETIM, data=date(2026, 9, 3), url_pdf="https://x.test/b.pdf")
    seed.chunk(diario, ordem=0)
    alvo = seed.chunk(diario, ordem=1)

    achado = busca.buscar_trecho_com_vizinhos(db_session, alvo.id)

    assert achado is not None and achado.anterior is not None
    assert (achado.anterior.cidade_ibge, achado.anterior.data, achado.anterior.url_pdf) == (
        BETIM,
        date(2026, 9, 3),
        "https://x.test/b.pdf",
    )


def test_neighbours_of_an_unknown_chunk(db_session):
    assert busca.buscar_trecho_com_vizinhos(db_session, uuid.uuid4()) is None
