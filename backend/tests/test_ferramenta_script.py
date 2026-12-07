"""scripts/ferramenta.py: the dev tool that runs one agent tool from the terminal."""

import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest

from app.ingest.embeddings import FakeEmbedder
from tests.busca_seed import BETIM, vetor

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ferramenta.py"


@pytest.fixture(scope="module")
def ferramenta():
    spec = importlib.util.spec_from_file_location("ferramenta_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_prints_the_result_as_json_without_escaping_accents(ferramenta, seed, db_session, capsys):
    diario = seed.diario(cidade_ibge=BETIM, data=date(2026, 10, 2))
    chunk = seed.chunk(diario, "Pregão de merenda escolar.", embedding=vetor(1.0))

    codigo = ferramenta.main(
        ["buscar_trechos", '{"consulta": "merenda escolar", "cidade": "Betim"}'],
        session=db_session,
    )

    saida = capsys.readouterr()
    assert codigo == 0
    resultado = json.loads(saida.out)
    assert resultado["trechos"][0]["texto"] == "Pregão de merenda escolar."
    assert "Pregão" in saida.out  # ensure_ascii=False
    # The chunk behind each source number is shown on stderr, never in the JSON for the model.
    assert str(chunk.id) in saida.err
    assert str(chunk.id) not in saida.out


def test_warns_that_semantic_search_is_noise_without_a_gcp_project(
    ferramenta, seed, db_session, capsys
):
    seed.chunk(seed.diario())

    ferramenta.main(["buscar_trechos", '{"consulta": "merenda"}'], session=db_session)

    assert "embedder falso" in capsys.readouterr().err


def test_the_other_tools_do_not_warn_about_embeddings(ferramenta, db_session, capsys):
    ferramenta.main(["consultar_licitacoes", "{}"], session=db_session)

    assert "embedder" not in capsys.readouterr().err


def test_arguments_default_to_an_empty_object(ferramenta, db_session, capsys):
    assert ferramenta.main(["consultar_licitacoes"], session=db_session) == 0

    assert json.loads(capsys.readouterr().out)["resumo"]["total"] == 0


def test_a_tool_error_is_printed_and_gives_a_non_zero_exit_code(ferramenta, db_session, capsys):
    codigo = ferramenta.main(["consultar_licitacoes", '{"limite": 99}'], session=db_session)

    assert codigo == 1
    assert "máximo 20" in json.loads(capsys.readouterr().out)["erro"]


@pytest.mark.parametrize("args", ["{nao e json", "[1, 2]", '"texto"'])
def test_arguments_that_are_not_a_json_object_exit_with_2(ferramenta, db_session, capsys, args):
    assert ferramenta.main(["buscar_trechos", args], session=db_session) == 2

    assert capsys.readouterr().out == ""


def test_picks_the_fake_embedder_without_a_project(ferramenta):
    from app.config import Settings

    settings = Settings(database_url="postgresql+psycopg://unused", gcp_project_id=None)

    assert isinstance(ferramenta._embedder("buscar_trechos", settings), FakeEmbedder)
