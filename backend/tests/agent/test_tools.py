"""The agent tools: argument validation, JSON Schemas and the three tools over a real Postgres."""

import json
import re
import typing
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.agent.fontes import Fontes
from app.agent.runner import ToolCallEvent
from app.agent.tools import (
    TOOL_SPECS,
    BuscarTrechosArgs,
    ConsultarLicitacoesArgs,
    LerTrechoArgs,
    executar_ferramenta,
)
from app.api.cidades import CIDADES
from app.ingest.extraction import Modalidade
from tests.busca_seed import BETIM, CONTAGEM, EmbedderFixo, vetor

UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class _NaoUsar:
    """Stands in for the session and the embedder in tests where they must not be touched."""

    def __getattr__(self, nome: str):
        raise AssertionError(f"the tool touched {nome!r} before validating its arguments")


def _executar(nome, args, *, session, fontes=None, embedder=None):
    fontes = fontes if fontes is not None else Fontes()
    embedder = embedder if embedder is not None else EmbedderFixo(vetor(1.0))
    resultado = executar_ferramenta(nome, args, session=session, embedder=embedder, fontes=fontes)
    # Whatever a tool returns goes to the model as JSON, and the model must never see an id.
    serializado = json.dumps(resultado, ensure_ascii=False)
    assert not UUID_RE.search(serializado), "a chunk id leaked to the model"
    assert "Traceback" not in serializado
    return resultado


def _invalido(nome, args):
    return executar_ferramenta(nome, args, session=_NaoUsar(), embedder=_NaoUsar(), fontes=Fontes())


# --- tool specs ------------------------------------------------------------------------------


def _spec(nome):
    (spec,) = [s for s in TOOL_SPECS if s.name == nome]
    return spec


def _propriedades(nome):
    return _spec(nome).parameters["properties"]


def test_the_three_tools_have_the_names_the_contract_and_the_runner_use():
    nomes = [spec.name for spec in TOOL_SPECS]

    assert nomes == ["buscar_trechos", "consultar_licitacoes", "ler_trecho"]
    # The same values as the `ferramenta` field of the tool_call event (EventoToolCall).
    assert set(nomes) == set(typing.get_args(ToolCallEvent.model_fields["ferramenta"].annotation))


def test_every_tool_and_every_argument_is_described_in_portuguese():
    for spec in TOOL_SPECS:
        assert len(spec.description) > 40
        for nome, propriedade in spec.parameters["properties"].items():
            assert propriedade.get("description"), f"{spec.name}.{nome} has no description"


@pytest.mark.parametrize("spec", TOOL_SPECS, ids=lambda spec: spec.name)
def test_the_schemas_are_plain_json_schema_objects(spec):
    parametros = spec.parameters
    serializado = json.dumps(parametros)

    assert parametros["type"] == "object"
    # No $ref/$defs (the model gets the enum inline) and no anyOf/null for the optional filters.
    assert "$ref" not in serializado and "$defs" not in serializado
    assert "anyOf" not in serializado and '"null"' not in serializado
    assert '"title"' not in serializado


def test_cidade_is_an_enum_of_the_city_names_in_every_tool_that_has_it():
    nomes = [info.nome for info in CIDADES.values()]

    for ferramenta in ("buscar_trechos", "consultar_licitacoes"):
        cidade = _propriedades(ferramenta)["cidade"]
        assert cidade["type"] == "string"
        assert sorted(cidade["enum"]) == sorted(nomes)


def test_modalidade_and_ordenar_por_are_enums():
    props = _propriedades("consultar_licitacoes")

    assert props["modalidade"]["enum"] == [m.value for m in Modalidade]
    assert props["ordenar_por"]["enum"] == ["data_desc", "data_asc", "valor_desc", "valor_asc"]
    assert props["ordenar_por"]["default"] == "data_desc"


def test_limite_goes_from_1_to_20_with_default_10():
    limite = _propriedades("consultar_licitacoes")["limite"]

    assert (limite["type"], limite["minimum"], limite["maximum"], limite["default"]) == (
        "integer",
        1,
        20,
        10,
    )


def test_dates_are_strings_in_date_format():
    for ferramenta in ("buscar_trechos", "consultar_licitacoes"):
        for campo in ("desde", "ate"):
            assert _propriedades(ferramenta)[campo]["type"] == "string"
            assert _propriedades(ferramenta)[campo]["format"] == "date"


def test_only_the_essential_arguments_are_required():
    assert _spec("buscar_trechos").parameters["required"] == ["consulta"]
    assert "required" not in _spec("consultar_licitacoes").parameters
    assert _spec("ler_trecho").parameters["required"] == ["fonte"]


def test_the_argument_models_are_the_source_of_the_schemas():
    assert set(_propriedades("buscar_trechos")) == set(BuscarTrechosArgs.model_fields)
    assert set(_propriedades("consultar_licitacoes")) == set(ConsultarLicitacoesArgs.model_fields)
    assert set(_propriedades("ler_trecho")) == set(LerTrechoArgs.model_fields)


# --- invalid arguments never raise and never touch the database ----------------------------------


def _erro(resultado) -> str:
    assert list(resultado) == ["erro"], resultado
    assert isinstance(resultado["erro"], str) and resultado["erro"]
    return resultado["erro"]


def test_unknown_tool():
    erro = _erro(_invalido("apagar_tudo", {}))

    assert "apagar_tudo" in erro
    assert "buscar_trechos" in erro and "ler_trecho" in erro  # tells the model what exists


def test_an_absurdly_long_tool_name_is_cut_in_the_error():
    assert len(_erro(_invalido("x" * 5000, {}))) < 400


@pytest.mark.parametrize(
    ("nome", "args", "trecho_do_erro"),
    [
        ("buscar_trechos", {}, "consulta"),
        ("buscar_trechos", {"consulta": ""}, "vazi"),
        ("buscar_trechos", {"consulta": "   "}, "vazi"),
        ("buscar_trechos", {"consulta": "x" * 501}, "500"),
        ("buscar_trechos", {"consulta": "a", "cidade": "São Paulo"}, "Contagem"),
        ("buscar_trechos", {"consulta": "a", "desde": "novembro"}, "AAAA-MM-DD"),
        ("buscar_trechos", {"consulta": "a", "ate": "2026-13-45"}, "AAAA-MM-DD"),
        (
            "buscar_trechos",
            {"consulta": "a", "desde": "2026-12-01", "ate": "2026-11-01"},
            "desde",
        ),
        ("buscar_trechos", {"consulta": "a", "limite": 5}, "limite"),
        ("buscar_trechos", {"consulta": 123}, "texto"),
        # Postgres rejects a NUL in a text parameter; that must not become a database error.
        ("buscar_trechos", {"consulta": "merenda\x00escolar"}, "nulo"),
        ("consultar_licitacoes", {"texto_objeto": "merenda\x00"}, "nulo"),
        ("consultar_licitacoes", {"cidade": "Rio"}, "Betim"),
        ("consultar_licitacoes", {"modalidade": "leilao"}, "pregao"),
        ("consultar_licitacoes", {"ordenar_por": "valor_desc; DROP TABLE licitacoes"}, "data_asc"),
        ("consultar_licitacoes", {"limite": 0}, "mínimo 1"),
        ("consultar_licitacoes", {"limite": 21}, "máximo 20"),
        ("consultar_licitacoes", {"limite": "muitos"}, "inteiro"),
        ("consultar_licitacoes", {"limite": 2.5}, "inteiro"),
        ("consultar_licitacoes", {"desde": "2026-12-01", "ate": "2026-11-01"}, "desde"),
        ("consultar_licitacoes", {"texto_objeto": ""}, "vazi"),
        ("consultar_licitacoes", {"valor_minimo": 1000}, "valor_minimo"),
        ("ler_trecho", {}, "fonte"),
        ("ler_trecho", {"fonte": 0}, "mínimo 1"),
        ("ler_trecho", {"fonte": "a"}, "inteiro"),
        ("ler_trecho", {"fonte": 1, "trecho_id": str(uuid.uuid4())}, "trecho_id"),
    ],
)
def test_invalid_arguments_come_back_as_an_error_in_portuguese(nome, args, trecho_do_erro):
    erro = _erro(_invalido(nome, args))

    assert trecho_do_erro in erro


def test_the_error_of_an_unknown_argument_lists_the_valid_ones():
    erro = _erro(_invalido("consultar_licitacoes", {"valor_minimo": 1000}))

    assert "texto_objeto" in erro and "ordenar_por" in erro


def test_the_error_of_a_text_with_a_nul_names_the_argument():
    erro = _erro(_invalido("buscar_trechos", {"consulta": "a\x00b"}))

    assert "`consulta`" in erro and "nulo" in erro


def test_the_error_lists_every_problem_at_once_so_the_model_fixes_them_in_one_round():
    erro = _erro(_invalido("consultar_licitacoes", {"limite": 99, "cidade": "Rio"}))

    assert "limite" in erro and "cidade" in erro


def test_a_filter_sent_as_null_means_no_filter(db_session):
    resultado = _executar(
        "consultar_licitacoes",
        {"cidade": None, "modalidade": None, "desde": None, "texto_objeto": None},
        session=db_session,
    )

    assert "erro" not in resultado


# --- buscar_trechos --------------------------------------------------------------------------


def test_buscar_trechos_returns_numbered_chunks_with_city_date_and_text(seed, db_session):
    diario = seed.diario(cidade_ibge=BETIM, data=date(2026, 10, 2), url_pdf="https://x.test/b.pdf")
    chunk = seed.chunk(diario, "Pregão para merenda escolar.", embedding=vetor(1.0))
    fontes = Fontes()

    resultado = _executar(
        "buscar_trechos", {"consulta": "merenda escolar"}, session=db_session, fontes=fontes
    )

    assert resultado == {
        "trechos": [
            {
                "fonte": 1,
                "cidade": "Betim",
                "data": "2026-10-02",
                "texto": "Pregão para merenda escolar.",
            }
        ]
    }
    fonte = fontes.get(1)
    assert fonte is not None
    assert (fonte.trecho_id, fonte.cidade, fonte.data, fonte.url_pdf) == (
        chunk.id,
        "Betim",
        date(2026, 10, 2),
        "https://x.test/b.pdf",
    )


def test_buscar_trechos_numbers_the_chunks_in_ranking_order(seed, db_session):
    diario = seed.diario()
    longe = seed.chunk(diario, "Assunto qualquer.", ordem=0, embedding=vetor(0.0, 1.0))
    perto = seed.chunk(diario, "Outro assunto.", ordem=1, embedding=vetor(1.0))
    fontes = Fontes()

    resultado = _executar("buscar_trechos", {"consulta": "zzz"}, session=db_session, fontes=fontes)

    assert [t["fonte"] for t in resultado["trechos"]] == [1, 2]
    assert [t["texto"] for t in resultado["trechos"]] == ["Outro assunto.", "Assunto qualquer."]
    fonte_1, fonte_2 = fontes.get(1), fontes.get(2)
    assert fonte_1 is not None and fonte_1.trecho_id == perto.id
    assert fonte_2 is not None and fonte_2.trecho_id == longe.id


def test_the_same_chunk_keeps_its_number_across_calls_and_new_ones_continue_the_count(
    seed, db_session
):
    diario = seed.diario()
    a = seed.chunk(diario, "Merenda escolar.", ordem=0, embedding=vetor(1.0))
    seed.chunk(diario, "Pavimentação de ruas.", ordem=1, embedding=vetor(0.0, 1.0))
    fontes = Fontes()

    primeira = _executar(
        "buscar_trechos", {"consulta": "merenda"}, session=db_session, fontes=fontes
    )
    segunda = _executar(
        "buscar_trechos", {"consulta": "pavimentação"}, session=db_session, fontes=fontes
    )

    numeros = {t["texto"]: t["fonte"] for t in primeira["trechos"] + segunda["trechos"]}
    assert numeros == {"Merenda escolar.": 1, "Pavimentação de ruas.": 2}
    fonte = fontes.get(1)
    assert fonte is not None and fonte.trecho_id == a.id
    assert len(fontes) == 2


def test_buscar_trechos_embeds_the_question_as_a_query(seed, db_session):
    seed.chunk(seed.diario())
    embedder = EmbedderFixo(vetor(1.0))

    _executar(
        "buscar_trechos", {"consulta": "merenda escolar"}, session=db_session, embedder=embedder
    )

    assert embedder.consultas == ["merenda escolar"]


def test_buscar_trechos_finds_the_chunk_even_with_a_word_that_is_in_no_chunk(seed, db_session):
    diario = seed.diario()
    seed.chunk(diario, "Nomeação de servidores.", ordem=0, embedding=vetor(1.0))
    seed.chunk(diario, "Texto sobre outro assunto.", ordem=1, embedding=vetor(0.9, 0.4))
    # The vector leg puts this chunk last (distance 1.0). Only the full-text leg can lift it, and
    # only if one unknown word ("zzzzzz") does not empty the full-text result.
    seed.chunk(
        diario, "Aviso de pavimentação asfáltica das ruas.", ordem=2, embedding=vetor(0.0, 1.0)
    )

    resultado = _executar(
        "buscar_trechos",
        {"consulta": "licitações de pavimentação em novembro zzzzzz"},
        session=db_session,
    )

    textos = [t["texto"] for t in resultado["trechos"]]
    assert textos[0] == "Aviso de pavimentação asfáltica das ruas."


def test_buscar_trechos_fuses_full_text_and_vector_rankings(seed, db_session):
    diario = seed.diario()
    seed.chunk(
        diario,
        "Pavimentação das ruas. Pavimentação do bairro.",
        ordem=0,
        embedding=vetor(0.9, 0.44),
    )
    seed.chunk(diario, "Pavimentação de uma avenida.", ordem=1, embedding=vetor(0.0, 1.0))
    seed.chunk(diario, "Nomeação de servidores.", ordem=2, embedding=vetor(1.0))

    resultado = _executar("buscar_trechos", {"consulta": "pavimentação"}, session=db_session)

    assert [t["texto"] for t in resultado["trechos"]] == [
        "Pavimentação das ruas. Pavimentação do bairro.",
        "Pavimentação de uma avenida.",
        "Nomeação de servidores.",
    ]


def test_buscar_trechos_returns_at_most_eight(seed, db_session):
    seed.chunks_em_massa(seed.diario(), [vetor(1.0, i / 100) for i in range(15)])

    resultado = _executar("buscar_trechos", {"consulta": "trecho"}, session=db_session)

    assert len(resultado["trechos"]) == 8


def test_buscar_trechos_filters_by_city_name_and_dates(seed, db_session):
    seed.chunk(
        seed.diario(cidade_ibge=CONTAGEM, data=date(2026, 11, 5)), "Merenda.", embedding=vetor(1.0)
    )
    seed.chunk(
        seed.diario(cidade_ibge=BETIM, data=date(2026, 9, 5)),
        "Merenda antiga.",
        embedding=vetor(1.0),
    )
    seed.chunk(
        seed.diario(cidade_ibge=BETIM, data=date(2026, 11, 5)),
        "Merenda nova.",
        embedding=vetor(1.0),
    )

    so_betim = _executar(
        "buscar_trechos", {"consulta": "merenda", "cidade": "Betim"}, session=db_session
    )
    recentes = _executar(
        "buscar_trechos",
        {"consulta": "merenda", "desde": "2026-10-01", "ate": "2026-11-30"},
        session=db_session,
    )

    assert {t["texto"] for t in so_betim["trechos"]} == {"Merenda antiga.", "Merenda nova."}
    assert {t["cidade"] for t in so_betim["trechos"]} == {"Betim"}
    assert {t["texto"] for t in recentes["trechos"]} == {"Merenda.", "Merenda nova."}


def test_buscar_trechos_on_an_empty_database(db_session):
    assert _executar("buscar_trechos", {"consulta": "merenda"}, session=db_session) == {
        "trechos": []
    }


def test_buscar_trechos_runs_a_sql_injection_attempt_as_plain_text(seed, db_session):
    seed.chunk(seed.diario(), "Nomeação de servidores.", embedding=vetor(1.0))

    resultado = _executar(
        "buscar_trechos", {"consulta": "'; DROP TABLE chunks; --"}, session=db_session
    )

    assert "erro" not in resultado
    assert db_session.execute(text("SELECT count(*) FROM chunks")).scalar_one() == 1


# --- consultar_licitacoes --------------------------------------------------------------------


def _semear_licitacoes(seed):
    contagem = seed.diario(
        cidade_ibge=CONTAGEM, data=date(2026, 11, 3), url_pdf="https://x.test/c.pdf"
    )
    betim = seed.diario(cidade_ibge=BETIM, data=date(2026, 11, 20), url_pdf="https://x.test/b.pdf")
    c0, b0 = seed.chunk(contagem), seed.chunk(betim)
    seed.licitacao(
        c0,
        modalidade="pregao",
        numero="10/2026",
        objeto="Aquisição de gêneros para a merenda escolar",
        valor=Decimal("1500.50"),
    )
    seed.licitacao(
        c0,
        modalidade="concorrencia",
        numero="11/2026",
        objeto="Pavimentação asfáltica de vias urbanas",
        valor=Decimal("9000000.00"),
    )
    seed.licitacao(
        b0,
        modalidade="dispensa",
        numero="12/2026",
        objeto="Contratação de serviço de limpeza",
        valor=None,
    )
    return c0, b0


def test_consultar_licitacoes_returns_rows_with_their_source_and_a_summary(seed, db_session):
    c0, b0 = _semear_licitacoes(seed)
    fontes = Fontes()

    resultado = _executar("consultar_licitacoes", {}, session=db_session, fontes=fontes)

    assert resultado["resumo"] == {
        "total": 3,
        "com_valor": 2,
        "soma_valor": "9001500.50",
        "maior_valor": "9000000.00",
        "menor_valor": "1500.50",
    }
    assert resultado["licitacoes"] == [
        {
            "fonte": 1,
            "cidade": "Betim",
            "data": "2026-11-20",
            "modalidade": "dispensa",
            "numero": "12/2026",
            "objeto": "Contratação de serviço de limpeza",
            "valor": None,
        },
        {
            "fonte": 2,
            "cidade": "Contagem",
            "data": "2026-11-03",
            "modalidade": "concorrencia",
            "numero": "11/2026",
            "objeto": "Pavimentação asfáltica de vias urbanas",
            "valor": "9000000.00",
        },
        {
            "fonte": 2,
            "cidade": "Contagem",
            "data": "2026-11-03",
            "modalidade": "pregao",
            "numero": "10/2026",
            "objeto": "Aquisição de gêneros para a merenda escolar",
            "valor": "1500.50",
        },
    ]
    # Two licitacoes from the same chunk share one source number.
    fonte_1, fonte_2 = fontes.get(1), fontes.get(2)
    assert fonte_1 is not None and fonte_1.trecho_id == b0.id
    assert fonte_2 is not None and fonte_2.trecho_id == c0.id
    assert (fonte_2.cidade, fonte_2.data, fonte_2.url_pdf) == (
        "Contagem",
        date(2026, 11, 3),
        "https://x.test/c.pdf",
    )
    assert len(fontes) == 2


def test_money_is_text_with_two_decimals_and_missing_values_are_null(seed, db_session):
    chunk = seed.chunk(seed.diario())
    seed.licitacao(chunk, valor=Decimal("0.10"))
    seed.licitacao(chunk, valor=Decimal("0.20"))

    resultado = _executar("consultar_licitacoes", {}, session=db_session)

    # 0.10 + 0.20 is exact in a decimal, and stays a text: no float rounding reaches the model.
    assert resultado["resumo"]["soma_valor"] == "0.30"
    assert all(isinstance(item["valor"], str) for item in resultado["licitacoes"])


def test_consultar_licitacoes_applies_the_filters(seed, db_session):
    _semear_licitacoes(seed)

    por_cidade = _executar("consultar_licitacoes", {"cidade": "Betim"}, session=db_session)
    por_modalidade = _executar(
        "consultar_licitacoes", {"modalidade": "concorrencia"}, session=db_session
    )
    por_data = _executar(
        "consultar_licitacoes", {"desde": "2026-11-10", "ate": "2026-11-30"}, session=db_session
    )
    por_texto = _executar("consultar_licitacoes", {"texto_objeto": "merenda"}, session=db_session)

    assert [i["numero"] for i in por_cidade["licitacoes"]] == ["12/2026"]
    assert [i["numero"] for i in por_modalidade["licitacoes"]] == ["11/2026"]
    assert [i["numero"] for i in por_data["licitacoes"]] == ["12/2026"]
    assert [i["numero"] for i in por_texto["licitacoes"]] == ["10/2026"]
    assert por_texto["resumo"]["total"] == 1


def test_consultar_licitacoes_orders_by_value_with_nulls_last(seed, db_session):
    _semear_licitacoes(seed)

    maiores = _executar("consultar_licitacoes", {"ordenar_por": "valor_desc"}, session=db_session)
    menores = _executar("consultar_licitacoes", {"ordenar_por": "valor_asc"}, session=db_session)
    antigas = _executar("consultar_licitacoes", {"ordenar_por": "data_asc"}, session=db_session)

    assert [i["numero"] for i in maiores["licitacoes"]] == ["11/2026", "10/2026", "12/2026"]
    assert [i["numero"] for i in menores["licitacoes"]] == ["10/2026", "11/2026", "12/2026"]
    assert antigas["licitacoes"][-1]["numero"] == "12/2026"


def test_consultar_licitacoes_default_limit_is_ten_and_the_summary_covers_all_rows(
    seed, db_session
):
    chunk = seed.chunk(seed.diario())
    for i in range(12):
        seed.licitacao(chunk, numero=f"{i}/2026", valor=Decimal("100.00"))

    padrao = _executar("consultar_licitacoes", {}, session=db_session)
    tres = _executar("consultar_licitacoes", {"limite": 3}, session=db_session)

    assert len(padrao["licitacoes"]) == 10
    assert len(tres["licitacoes"]) == 3
    assert padrao["resumo"]["total"] == tres["resumo"]["total"] == 12
    assert tres["resumo"]["soma_valor"] == "1200.00"


def test_consultar_licitacoes_with_no_match(seed, db_session):
    _semear_licitacoes(seed)

    resultado = _executar(
        "consultar_licitacoes", {"texto_objeto": "helicóptero"}, session=db_session
    )

    assert resultado == {
        "resumo": {
            "total": 0,
            "com_valor": 0,
            "soma_valor": None,
            "maior_valor": None,
            "menor_valor": None,
        },
        "licitacoes": [],
    }


def test_consultar_licitacoes_runs_a_sql_injection_attempt_as_plain_text(seed, db_session):
    _semear_licitacoes(seed)

    resultado = _executar(
        "consultar_licitacoes",
        {"texto_objeto": "'; DROP TABLE licitacoes; --"},
        session=db_session,
    )

    assert resultado["resumo"]["total"] == 0
    assert db_session.execute(text("SELECT count(*) FROM licitacoes")).scalar_one() == 3


# --- ler_trecho ------------------------------------------------------------------------------


def _diario_com_tres_trechos(seed):
    diario = seed.diario(cidade_ibge=BETIM, data=date(2026, 10, 2))
    return [seed.chunk(diario, f"Trecho {i}.", ordem=i, embedding=vetor(1.0)) for i in range(3)]


def test_ler_trecho_returns_the_chunk_and_its_neighbours_with_source_numbers(seed, db_session):
    c0, c1, c2 = _diario_com_tres_trechos(seed)
    fontes = Fontes()
    n = fontes.registrar(c1.id, cidade="Betim", data=date(2026, 10, 2), url_pdf="u")

    resultado = _executar("ler_trecho", {"fonte": n}, session=db_session, fontes=fontes)

    assert resultado == {
        "fonte": 1,
        "cidade": "Betim",
        "data": "2026-10-02",
        "texto": "Trecho 1.",
        "anterior": {"fonte": 2, "cidade": "Betim", "data": "2026-10-02", "texto": "Trecho 0."},
        "proximo": {"fonte": 3, "cidade": "Betim", "data": "2026-10-02", "texto": "Trecho 2."},
    }
    # The neighbours can be cited: they are registered.
    fonte_2, fonte_3 = fontes.get(2), fontes.get(3)
    assert fonte_2 is not None and fonte_2.trecho_id == c0.id
    assert fonte_3 is not None and fonte_3.trecho_id == c2.id


def test_ler_trecho_at_the_edges_of_the_gazette(seed, db_session):
    c0, _, c2 = _diario_com_tres_trechos(seed)
    fontes = Fontes()
    primeiro = fontes.registrar(c0.id, cidade="Betim", data=date(2026, 10, 2), url_pdf="u")
    ultimo = fontes.registrar(c2.id, cidade="Betim", data=date(2026, 10, 2), url_pdf="u")

    no_inicio = _executar("ler_trecho", {"fonte": primeiro}, session=db_session, fontes=fontes)
    no_fim = _executar("ler_trecho", {"fonte": ultimo}, session=db_session, fontes=fontes)

    assert no_inicio["anterior"] is None and no_inicio["proximo"]["texto"] == "Trecho 1."
    assert no_fim["proximo"] is None and no_fim["anterior"]["texto"] == "Trecho 1."


def test_a_neighbour_keeps_its_number_when_a_search_returns_it_later(seed, db_session):
    _, c1, _ = _diario_com_tres_trechos(seed)
    fontes = Fontes()
    n = fontes.registrar(c1.id, cidade="Betim", data=date(2026, 10, 2), url_pdf="u")
    lido = _executar("ler_trecho", {"fonte": n}, session=db_session, fontes=fontes)

    busca = _executar("buscar_trechos", {"consulta": "trecho"}, session=db_session, fontes=fontes)

    numeros = {t["texto"]: t["fonte"] for t in busca["trechos"]}
    assert numeros["Trecho 0."] == lido["anterior"]["fonte"]
    assert numeros["Trecho 1."] == 1


def test_ler_trecho_with_a_number_that_no_tool_returned(seed, db_session):
    _diario_com_tres_trechos(seed)
    fontes = Fontes()

    sem_nenhuma = _executar("ler_trecho", {"fonte": 1}, session=db_session, fontes=fontes)
    fontes.registrar(uuid.uuid4(), cidade="Betim", data=date(2026, 10, 2), url_pdf="u")
    inexistente = _executar("ler_trecho", {"fonte": 7}, session=db_session, fontes=fontes)

    assert "buscar_trechos" in _erro(sem_nenhuma)
    erro = _erro(inexistente)
    assert "7" in erro and "1" in erro  # says which number is wrong and which ones exist


def test_ler_trecho_when_the_chunk_is_gone_from_the_database(db_session):
    fontes = Fontes()
    n = fontes.registrar(uuid.uuid4(), cidade="Betim", data=date(2026, 10, 2), url_pdf="u")

    erro = _erro(_executar("ler_trecho", {"fonte": n}, session=db_session, fontes=fontes))

    assert "não está mais disponível" in erro
