import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.errors import ProblemError
from app.main import create_app

PROBLEM_JSON = "application/problem+json"


class Payload(BaseModel):
    pergunta: str


@pytest.fixture
def app() -> FastAPI:
    app = create_app()

    # These routes exist only inside the tests, to exercise the error handlers.
    @app.get("/_test/problem")
    def raise_problem():
        raise ProblemError(404, "Conversa não encontrada.")

    @app.get("/_test/problem-custom-title")
    def raise_problem_with_title():
        raise ProblemError(429, "Muitas perguntas. Tente de novo em instantes.", title="Slow down")

    @app.get("/_test/problem-headers")
    def raise_problem_with_headers():
        raise ProblemError(401, "Chave inválida.", headers={"WWW-Authenticate": "Bearer"})

    @app.post("/_test/validate")
    def validate(payload: Payload):
        return {"pergunta": payload.pergunta}

    @app.get("/_test/boom")
    def boom():
        raise RuntimeError("secret internal failure")

    @app.get("/_test/http-string-detail")
    def http_string_detail():
        raise HTTPException(401, "Chave de API inválida.", headers={"WWW-Authenticate": "Bearer"})

    @app.get("/_test/http-structured-detail")
    def http_structured_detail():
        raise HTTPException(400, {"campo": "valor"})

    return app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    # raise_server_exceptions=False: let the 500 handler answer, as it would in production.
    return TestClient(app, raise_server_exceptions=False)


def test_problem_error_returns_problem_json(client: TestClient):
    response = client.get("/_test/problem")

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "Conversa não encontrada.",
    }


def test_problem_error_accepts_custom_title(client: TestClient):
    response = client.get("/_test/problem-custom-title")

    assert response.status_code == 429
    assert response.headers["content-type"] == PROBLEM_JSON
    body = response.json()
    assert body["title"] == "Slow down"
    assert body["status"] == 429
    assert body["detail"] == "Muitas perguntas. Tente de novo em instantes."


def test_problem_error_sends_custom_headers(client: TestClient):
    response = client.get("/_test/problem-headers")

    assert response.status_code == 401
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["detail"] == "Chave inválida."


def test_problem_error_exposes_attributes():
    error = ProblemError(404, "Conversa não encontrada.")

    assert error.status == 404
    assert error.detail == "Conversa não encontrada."
    assert error.title is None
    assert error.headers == {}


def test_invalid_body_returns_422_problem_json(client: TestClient):
    response = client.post("/_test/validate", json={"campo_errado": 1})

    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM_JSON
    body = response.json()
    assert body["type"] == "about:blank"
    assert body["status"] == 422
    assert isinstance(body["title"], str) and body["title"]
    assert isinstance(body["detail"], str) and body["detail"]


def test_unhandled_exception_returns_500_without_stack_trace(client: TestClient):
    response = client.get("/_test/boom")

    assert response.status_code == 500
    assert response.headers["content-type"] == PROBLEM_JSON
    body = response.json()
    assert body["type"] == "about:blank"
    assert body["title"] == "Internal Server Error"
    assert body["status"] == 500
    assert body["detail"]
    # Nothing about the failure may leak to the client.
    assert "Traceback" not in response.text
    assert "secret internal failure" not in response.text
    assert "RuntimeError" not in response.text


def test_unknown_path_returns_404_problem_json(client: TestClient):
    response = client.get("/_test/nao-existe")

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "Recurso não encontrado.",
    }


def test_wrong_method_returns_405_problem_json_with_allow_header(client: TestClient):
    response = client.post("/healthz")

    assert response.status_code == 405
    assert response.headers["content-type"] == PROBLEM_JSON
    assert "GET" in response.headers["allow"]
    assert response.json() == {
        "type": "about:blank",
        "title": "Method Not Allowed",
        "status": 405,
        "detail": "Método não permitido para este recurso.",
    }


def test_http_exception_with_string_detail_keeps_detail_and_headers(client: TestClient):
    response = client.get("/_test/http-string-detail")

    assert response.status_code == 401
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.headers["www-authenticate"] == "Bearer"
    body = response.json()
    assert body["title"] == "Unauthorized"
    assert body["detail"] == "Chave de API inválida."


def test_http_exception_with_non_string_detail_falls_back_to_status_phrase(client: TestClient):
    response = client.get("/_test/http-structured-detail")

    assert response.status_code == 400
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json()["detail"] == "Bad Request"
