import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings, get_settings
from app.db.models import Conversa

COLLECTION = "/v1/conversas"
ITEM = "/v1/conversas/{conversa_id}"
MISSING_ID = "a1b2c3d4-0000-4000-8000-000000000000"
CITACAO = {
    "n": 1,
    "trecho_id": "7f1c2a9e-1b2d-4c3e-9f00-1a2b3c4d5e6f",
    "cidade": "Contagem",
    "data": "2026-10-14",
    "url_pdf": "https://data.queridodiario.ok.org.br/3118601/2026-10-14/exemplo.pdf",
}


def at(hour: int, minute: int = 0) -> datetime:
    """Fixed timestamps, so the order of messages never depends on the clock."""
    return datetime(2026, 12, 4, hour, minute, tzinfo=UTC)


# --- POST /v1/conversas ------------------------------------------------------------------------


def test_create_returns_201_with_location_and_a_contract_body(http, contract, caller):
    response = http.post(COLLECTION, headers=caller.headers)

    contract.assert_response(response, "POST", COLLECTION)
    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"id", "criada_em"}
    assert response.headers["location"] == f"/v1/conversas/{body['id']}"


def test_create_stores_a_conversation_owned_by_the_authenticated_client(
    http, caller, other_caller, db_session
):
    response = http.post(COLLECTION, headers=caller.headers)

    stored = db_session.scalars(select(Conversa)).one()
    assert str(stored.id) == response.json()["id"]
    assert stored.api_client_id == caller.row.id
    assert stored.api_client_id != other_caller.row.id


def test_create_timestamp_is_the_stored_one(http, caller, db_session):
    response = http.post(COLLECTION, headers=caller.headers)

    stored = db_session.scalars(select(Conversa)).one()
    assert datetime.fromisoformat(response.json()["criada_em"]) == stored.criada_em
    assert abs(datetime.now(UTC) - stored.criada_em) < timedelta(minutes=1)


def test_each_create_makes_a_new_conversation(http, caller, db_session):
    first = http.post(COLLECTION, headers=caller.headers).json()["id"]
    second = http.post(COLLECTION, headers=caller.headers).json()["id"]

    assert first != second
    assert len(db_session.scalars(select(Conversa)).all()) == 2


def test_create_requires_authentication(http, contract, db_session):
    response = http.post(COLLECTION)

    contract.assert_response(response, "POST", COLLECTION)
    assert response.status_code == 401
    assert db_session.scalars(select(Conversa)).all() == []


# --- GET /v1/conversas/{id} --------------------------------------------------------------------


def test_get_empty_conversation(http, contract, caller, factories):
    conversa = factories.conversa(caller)

    response = http.get(f"/v1/conversas/{conversa.id}", headers=caller.headers)

    contract.assert_response(response, "GET", ITEM)
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(conversa.id)
    assert body["mensagens"] == []
    assert datetime.fromisoformat(body["criada_em"]) == conversa.criada_em


def test_get_returns_messages_in_chronological_order(http, contract, caller, factories):
    conversa = factories.conversa(caller)
    # Inserted out of order on purpose: the API must sort by time, not by insertion or by id.
    # Six messages make a lucky pass of a wrong order very unlikely (1 in 720).
    for minute in (5, 0, 3, 1, 4, 2):
        factories.mensagem(conversa, conteudo=f"minuto {minute}", criada_em=at(10, minute))

    response = http.get(f"/v1/conversas/{conversa.id}", headers=caller.headers)

    contract.assert_response(response, "GET", ITEM)
    assert [m["conteudo"] for m in response.json()["mensagens"]] == [
        f"minuto {minute}" for minute in range(6)
    ]


def test_get_message_fields_match_the_contract(http, contract, caller, factories):
    conversa = factories.conversa(caller)
    pergunta = factories.mensagem(conversa, conteudo="Qual a maior licitação?", criada_em=at(10))
    resposta = factories.mensagem(
        conversa,
        papel="assistente",
        conteudo="A maior foi X [1].",
        citacoes=[CITACAO],
        feedback="positivo",
        uso_tokens={"tokens_entrada": 1830, "tokens_saida": 142},
        criada_em=at(10, 1),
    )

    response = http.get(f"/v1/conversas/{conversa.id}", headers=caller.headers)

    contract.assert_response(response, "GET", ITEM)
    first, second = response.json()["mensagens"]
    assert first == {
        "id": str(pergunta.id),
        "papel": "usuario",
        "conteudo": "Qual a maior licitação?",
        "citacoes": [],
        "feedback": None,
        "criada_em": "2026-12-04T10:00:00Z",
    }
    assert second == {
        "id": str(resposta.id),
        "papel": "assistente",
        "conteudo": "A maior foi X [1].",
        "citacoes": [CITACAO],
        "feedback": "positivo",
        "uso": {"tokens_entrada": 1830, "tokens_saida": 142},
        "criada_em": "2026-12-04T10:01:00Z",
    }


def test_get_omits_uso_when_the_message_has_no_token_usage(http, caller, factories):
    # `uso` is optional but not nullable in the contract: null would be invalid, absent is fine.
    conversa = factories.conversa(caller)
    factories.mensagem(conversa, uso_tokens=None)

    message = http.get(f"/v1/conversas/{conversa.id}", headers=caller.headers).json()["mensagens"][
        0
    ]

    assert "uso" not in message


def test_get_only_returns_the_messages_of_that_conversation(http, caller, factories):
    mine = factories.conversa(caller)
    other = factories.conversa(caller)
    factories.mensagem(mine, conteudo="da minha")
    factories.mensagem(other, conteudo="da outra")

    response = http.get(f"/v1/conversas/{mine.id}", headers=caller.headers)

    assert [m["conteudo"] for m in response.json()["mensagens"]] == ["da minha"]


def test_get_another_clients_conversation_is_indistinguishable_from_a_missing_one(
    http, contract, caller, other_caller, factories
):
    theirs = factories.conversa(other_caller)
    factories.mensagem(theirs, conteudo="segredo")

    foreign = http.get(f"/v1/conversas/{theirs.id}", headers=caller.headers)
    missing = http.get(f"/v1/conversas/{MISSING_ID}", headers=caller.headers)

    contract.assert_response(foreign, "GET", ITEM)
    assert foreign.status_code == missing.status_code == 404
    assert foreign.headers["content-type"] == missing.headers["content-type"]
    assert foreign.json() == missing.json()
    assert foreign.json()["detail"] == "Conversa não encontrada."
    assert "segredo" not in foreign.text


def test_get_own_conversation_still_works_when_another_client_has_one(
    http, caller, other_caller, factories
):
    mine = factories.conversa(caller)
    factories.conversa(other_caller)

    assert http.get(f"/v1/conversas/{mine.id}", headers=caller.headers).status_code == 200


@pytest.mark.parametrize("conversa_id", ["nao-e-um-uuid", "123", str(uuid.UUID(int=0))[:-1]])
def test_get_malformed_id_is_404_like_a_missing_one(http, contract, caller, conversa_id):
    # The contract documents no 422 for this route, so a malformed id is "not found".
    response = http.get(f"/v1/conversas/{conversa_id}", headers=caller.headers)

    contract.assert_response(response, "GET", ITEM)
    assert response.status_code == 404
    assert response.json()["detail"] == "Conversa não encontrada."


def test_get_requires_authentication(http, contract, caller, factories):
    conversa = factories.conversa(caller)

    response = http.get(f"/v1/conversas/{conversa.id}")

    contract.assert_response(response, "GET", ITEM)
    assert response.status_code == 401


# --- rate limit of POST /v1/conversas ------------------------------------------------------------
# The full rate-limit behaviour (window, buckets, Retry-After) is covered in test_mensagens.py.


def test_create_is_429_after_the_per_minute_limit(app, caller):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, rate_limit_por_minuto=2
    )
    client = TestClient(app)

    codes = [client.post(COLLECTION, headers=caller.headers).status_code for _ in range(3)]

    assert codes == [201, 201, 429]
