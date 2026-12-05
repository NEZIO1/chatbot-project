import pytest
from sqlalchemy.orm import Session

from app.db.models import Mensagem

PATH = "/v1/mensagens/{mensagem_id}/feedback"
MISSING_ID = "a1b2c3d4-0000-4000-8000-000000000000"


@pytest.fixture
def resposta(caller, factories) -> Mensagem:
    conversa = factories.conversa(caller)
    factories.mensagem(conversa, conteudo="Pergunta?")
    return factories.mensagem(conversa, papel="assistente", conteudo="Resposta [1].")


def post_feedback(http, headers, mensagem_id, **body):
    return http.post(f"/v1/mensagens/{mensagem_id}/feedback", headers=headers, json=body)


def reload(db_session: Session, mensagem: Mensagem) -> Mensagem:
    db_session.refresh(mensagem)
    return mensagem


def test_positive_feedback_returns_204_with_no_body(http, contract, caller, resposta, db_session):
    response = post_feedback(http, caller.headers, resposta.id, nota="positivo")

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 204
    assert response.content == b""
    stored = reload(db_session, resposta)
    assert stored.feedback == "positivo"
    assert stored.feedback_comentario is None


def test_negative_feedback_with_comment_is_stored(http, contract, caller, resposta, db_session):
    response = post_feedback(
        http, caller.headers, resposta.id, nota="negativo", comentario="Citou o diário errado."
    )

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 204
    stored = reload(db_session, resposta)
    assert stored.feedback == "negativo"
    assert stored.feedback_comentario == "Citou o diário errado."


def test_a_later_feedback_replaces_the_earlier_one(http, caller, resposta, db_session):
    post_feedback(http, caller.headers, resposta.id, nota="negativo", comentario="Ruim.")

    response = post_feedback(http, caller.headers, resposta.id, nota="positivo")

    assert response.status_code == 204
    stored = reload(db_session, resposta)
    assert stored.feedback == "positivo"
    # The comment belonged to the old rating, so it goes away with it.
    assert stored.feedback_comentario is None


def test_comment_of_exactly_500_characters_is_accepted(http, contract, caller, resposta):
    response = post_feedback(
        http, caller.headers, resposta.id, nota="positivo", comentario="a" * 500
    )

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 204


def test_another_clients_message_is_indistinguishable_from_a_missing_one(
    http, contract, caller, other_caller, factories, db_session
):
    theirs = factories.mensagem(factories.conversa(other_caller), papel="assistente")

    foreign = post_feedback(http, caller.headers, theirs.id, nota="positivo")
    missing = post_feedback(http, caller.headers, MISSING_ID, nota="positivo")

    contract.assert_response(foreign, "POST", PATH)
    assert foreign.status_code == missing.status_code == 404
    assert foreign.headers["content-type"] == missing.headers["content-type"]
    assert foreign.json() == missing.json()
    assert foreign.json()["detail"] == "Mensagem não encontrada."
    assert reload(db_session, theirs).feedback is None


def test_only_assistant_messages_accept_feedback(http, contract, caller, factories, db_session):
    pergunta = factories.mensagem(factories.conversa(caller), papel="usuario")

    response = post_feedback(http, caller.headers, pergunta.id, nota="positivo")

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 422
    assert response.json()["detail"] == "Só respostas do assistente podem ser avaliadas."
    assert reload(db_session, pergunta).feedback is None


def test_ownership_is_checked_before_the_role(http, caller, other_caller, factories):
    # Someone else's user message must be a plain 404, not a 422 that reveals it exists.
    theirs = factories.mensagem(factories.conversa(other_caller), papel="usuario")

    response = post_feedback(http, caller.headers, theirs.id, nota="positivo")

    assert response.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {},  # nota is required
        {"nota": "neutro"},  # not in the enum
        {"nota": "positivo", "comentario": "a" * 501},  # over maxLength
        {"nota": "positivo", "comentario": 123},  # wrong type
    ],
    ids=["no-nota", "bad-enum", "comment-too-long", "comment-not-a-string"],
)
def test_invalid_body_is_422(http, contract, caller, resposta, db_session, body):
    response = post_feedback(http, caller.headers, resposta.id, **body)

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 422
    assert reload(db_session, resposta).feedback is None


@pytest.mark.parametrize("mensagem_id", ["nao-e-um-uuid", "123"])
def test_malformed_id_is_404(http, contract, caller, mensagem_id):
    response = post_feedback(http, caller.headers, mensagem_id, nota="positivo")

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 404
    assert response.json()["detail"] == "Mensagem não encontrada."


def test_requires_authentication(http, contract, resposta, db_session):
    response = http.post(f"/v1/mensagens/{resposta.id}/feedback", json={"nota": "positivo"})

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 401
    assert reload(db_session, resposta).feedback is None
