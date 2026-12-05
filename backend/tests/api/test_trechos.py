from datetime import date

import pytest

PATH = "/v1/trechos/{trecho_id}"


def test_returns_the_text_and_the_gazette_data(http, contract, caller, factories):
    diario = factories.diario(
        cidade_ibge="3118601",
        data=date(2026, 10, 14),
        edicao="3921",
        url_pdf="https://data.queridodiario.ok.org.br/3118601/2026-10-14/abc.pdf",
    )
    chunk = factories.chunk(diario, texto="Fica aberta a licitação 12/2026 para merenda escolar.")

    response = http.get(f"/v1/trechos/{chunk.id}", headers=caller.headers)

    contract.assert_response(response, "GET", PATH)
    assert response.status_code == 200
    assert response.json() == {
        "id": str(chunk.id),
        "texto": "Fica aberta a licitação 12/2026 para merenda escolar.",
        "diario": {
            "cidade": "Contagem",
            "data": "2026-10-14",
            "edicao": "3921",
            "url_pdf": "https://data.queridodiario.ok.org.br/3118601/2026-10-14/abc.pdf",
        },
    }


def test_city_name_comes_from_the_ibge_code(http, caller, factories):
    diario = factories.diario(cidade_ibge="3106705")
    chunk = factories.chunk(diario)

    response = http.get(f"/v1/trechos/{chunk.id}", headers=caller.headers)

    assert response.json()["diario"]["cidade"] == "Betim"


def test_edition_may_be_null(http, contract, caller, factories):
    diario = factories.diario(edicao=None)
    chunk = factories.chunk(diario)

    response = http.get(f"/v1/trechos/{chunk.id}", headers=caller.headers)

    contract.assert_response(response, "GET", PATH)
    assert response.json()["diario"]["edicao"] is None


def test_picks_the_requested_chunk_among_the_chunks_of_a_gazette(http, caller, factories):
    diario = factories.diario()
    factories.chunk(diario, texto="primeiro", ordem=0)
    second = factories.chunk(diario, texto="segundo", ordem=1)

    response = http.get(f"/v1/trechos/{second.id}", headers=caller.headers)

    assert response.json()["texto"] == "segundo"


def test_any_authenticated_client_can_read_a_chunk(http, caller, other_caller, factories):
    # Gazette text is public: unlike conversations, chunks do not belong to a client.
    chunk = factories.chunk(factories.diario())

    assert http.get(f"/v1/trechos/{chunk.id}", headers=caller.headers).status_code == 200
    assert http.get(f"/v1/trechos/{chunk.id}", headers=other_caller.headers).status_code == 200


@pytest.mark.parametrize(
    "trecho_id",
    ["a1b2c3d4-0000-4000-8000-000000000000", "nao-e-um-uuid", "123"],
    ids=["unknown", "malformed", "numeric"],
)
def test_unknown_or_malformed_id_is_404(http, contract, caller, trecho_id):
    response = http.get(f"/v1/trechos/{trecho_id}", headers=caller.headers)

    contract.assert_response(response, "GET", PATH)
    assert response.status_code == 404
    assert response.json()["detail"] == "Trecho não encontrado."


def test_requires_authentication(http, contract, factories):
    chunk = factories.chunk(factories.diario())

    response = http.get(f"/v1/trechos/{chunk.id}")

    contract.assert_response(response, "GET", PATH)
    assert response.status_code == 401
