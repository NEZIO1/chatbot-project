import base64
import hashlib
import logging
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import generate_key, hash_key, require_client
from app.db.models import ApiClient
from app.db.session import get_session
from app.main import create_app

PROBLEM_JSON = "application/problem+json"


@pytest.fixture
def app(db_session: Session) -> FastAPI:
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session

    # This route exists only inside the tests: the real /v1 routes come in a later task.
    @app.get("/_test/me")
    def me(client: Annotated[ApiClient, Depends(require_client)]):
        return {"nome": client.nome}

    return app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def make_client(db_session: Session, nome: str = "postman", ativo: bool = True) -> str:
    """Store an API client and return its plain key (which the database never sees)."""
    key = generate_key()
    db_session.add(ApiClient(nome=nome, key_hash=hash_key(key), ativo=ativo))
    db_session.commit()
    return key


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def assert_unauthorized(response) -> None:
    assert response.status_code == 401
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.headers["www-authenticate"] == "Bearer"
    body = response.json()
    assert body["type"] == "about:blank"
    assert body["title"] == "Unauthorized"
    assert body["status"] == 401
    assert body["detail"]


# --- generate_key / hash_key -------------------------------------------------------------------


def test_generate_key_has_prefix_and_32_random_bytes():
    key = generate_key()

    assert key.startswith("dck_")
    token = key.removeprefix("dck_")
    # urlsafe base64 without padding: restore it to decode.
    raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
    assert len(raw) == 32


def test_generate_key_is_unique_per_call():
    assert len({generate_key() for _ in range(50)}) == 50


def test_hash_key_is_sha256_hex():
    key = "dck_exemplo"

    assert hash_key(key) == hashlib.sha256(key.encode()).hexdigest()
    assert len(hash_key(key)) == 64
    assert hash_key(key) == hash_key(key)
    assert hash_key(key) != hash_key("dck_outra")


# --- require_client ----------------------------------------------------------------------------


def test_valid_key_returns_the_client(client: TestClient, db_session: Session):
    key = make_client(db_session, nome="postman")

    response = client.get("/_test/me", headers=bearer(key))

    assert response.status_code == 200
    assert response.json() == {"nome": "postman"}


def test_each_key_resolves_to_its_own_client(client: TestClient, db_session: Session):
    web_key = make_client(db_session, nome="web")
    evals_key = make_client(db_session, nome="evals")

    assert client.get("/_test/me", headers=bearer(web_key)).json() == {"nome": "web"}
    assert client.get("/_test/me", headers=bearer(evals_key)).json() == {"nome": "evals"}


def test_scheme_is_case_insensitive(client: TestClient, db_session: Session):
    key = make_client(db_session)

    response = client.get("/_test/me", headers={"Authorization": f"bearer {key}"})

    assert response.status_code == 200


def test_missing_header_returns_401(client: TestClient):
    response = client.get("/_test/me")

    assert_unauthorized(response)
    assert "Authorization" in response.json()["detail"]


@pytest.mark.parametrize(
    "header",
    [
        "Basic dXNlcjpwYXNz",  # another scheme
        "Bearer",  # no credentials
        "Bearer ",  # blank credentials
        "dck_semesquema",  # key without the scheme
        "",
    ],
)
def test_malformed_header_returns_401(client: TestClient, header: str):
    response = client.get("/_test/me", headers={"Authorization": header})

    assert_unauthorized(response)


def test_unknown_key_returns_401(client: TestClient, db_session: Session):
    make_client(db_session)

    response = client.get("/_test/me", headers=bearer(generate_key()))

    assert_unauthorized(response)


def test_inactive_client_returns_401(client: TestClient, db_session: Session):
    key = make_client(db_session, ativo=False)

    response = client.get("/_test/me", headers=bearer(key))

    assert_unauthorized(response)


def test_unknown_and_revoked_keys_get_the_same_answer(client: TestClient, db_session: Session):
    # The response must not reveal whether a key ever existed.
    revoked = make_client(db_session, ativo=False)

    unknown_body = client.get("/_test/me", headers=bearer(generate_key())).json()
    revoked_body = client.get("/_test/me", headers=bearer(revoked)).json()

    assert unknown_body == revoked_body


def test_only_the_hash_is_stored(db_session: Session):
    key = make_client(db_session)

    stored = db_session.scalars(select(ApiClient)).one()

    assert stored.key_hash == hash_key(key)
    assert key not in (stored.nome, stored.key_hash)


def test_healthz_stays_public(client: TestClient):
    assert client.get("/healthz").status_code == 200


def test_keys_never_reach_the_logs(
    client: TestClient, db_session: Session, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.DEBUG)
    revoked = make_client(db_session, nome="antiga", ativo=False)
    active = make_client(db_session, nome="ativa")
    unknown = generate_key()

    client.get("/_test/me", headers=bearer(revoked))
    client.get("/_test/me", headers=bearer(unknown))
    client.get("/_test/me", headers=bearer(active))

    for key in (revoked, active, unknown):
        assert key not in caplog.text
        assert hash_key(key) not in caplog.text
