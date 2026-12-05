from datetime import date

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings, get_settings

PATH = "/v1/cidades"


def test_without_diarios_lists_both_cities_with_zero_and_null(http, contract, caller):
    response = http.get(PATH, headers=caller.headers)

    contract.assert_response(response, "GET", PATH)
    assert response.status_code == 200
    assert response.json() == {
        "cidades": [
            {
                "ibge": "3118601",
                "nome": "Contagem",
                "uf": "MG",
                "total_diarios": 0,
                "ultimo_diario": None,
            },
            {
                "ibge": "3106705",
                "nome": "Betim",
                "uf": "MG",
                "total_diarios": 0,
                "ultimo_diario": None,
            },
        ]
    }


def test_counts_diarios_and_finds_the_latest_date_per_city(http, contract, caller, factories):
    factories.diario(cidade_ibge="3118601", data=date(2026, 10, 14))
    factories.diario(cidade_ibge="3118601", data=date(2026, 12, 3))
    factories.diario(cidade_ibge="3118601", data=date(2026, 11, 1))
    factories.diario(cidade_ibge="3106705", data=date(2026, 12, 4))

    response = http.get(PATH, headers=caller.headers)

    contract.assert_response(response, "GET", PATH)
    by_ibge = {c["ibge"]: c for c in response.json()["cidades"]}
    assert by_ibge["3118601"]["total_diarios"] == 3
    assert by_ibge["3118601"]["ultimo_diario"] == "2026-12-03"
    assert by_ibge["3106705"]["total_diarios"] == 1
    assert by_ibge["3106705"]["ultimo_diario"] == "2026-12-04"


def test_a_city_without_diarios_stays_at_zero_while_the_other_has_some(
    http, contract, caller, factories
):
    factories.diario(cidade_ibge="3106705", data=date(2026, 12, 4))

    response = http.get(PATH, headers=caller.headers)

    contract.assert_response(response, "GET", PATH)
    by_ibge = {c["ibge"]: c for c in response.json()["cidades"]}
    assert by_ibge["3118601"]["total_diarios"] == 0
    assert by_ibge["3118601"]["ultimo_diario"] is None


def test_ignores_diarios_of_cities_that_are_not_configured(http, caller, factories):
    factories.diario(cidade_ibge="3550308", data=date(2026, 12, 4))  # Sao Paulo

    response = http.get(PATH, headers=caller.headers)

    assert [c["ibge"] for c in response.json()["cidades"]] == ["3118601", "3106705"]
    assert all(c["total_diarios"] == 0 for c in response.json()["cidades"])


def test_one_entry_per_configured_city_in_configured_order(app: FastAPI, caller):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, cidades_ibge=["3106705", "3118601"]
    )

    response = TestClient(app).get(PATH, headers=caller.headers)

    assert [c["nome"] for c in response.json()["cidades"]] == ["Betim", "Contagem"]


def test_requires_authentication(http, contract):
    response = http.get(PATH)

    contract.assert_response(response, "GET", PATH)
    assert response.status_code == 401
