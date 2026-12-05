"""Fixtures for the endpoint tests.

Every response body is checked against the schemas of `contracts/openapi.yaml` (the repo-root
contract), not against what the handler happens to return. If the code and the contract drift
apart, these tests fail.
"""

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012
from sqlalchemy.orm import Session

from app.auth import generate_key, hash_key
from app.config import get_settings
from app.db.models import ApiClient, Chunk, Conversa, Diario, Mensagem
from app.db.session import get_session
from app.main import create_app
from app.ratelimit import SlidingWindowRateLimiter

CONTRACT_PATH = Path(__file__).resolve().parents[3] / "contracts" / "openapi.yaml"
CONTRACT_URI = "urn:chatbot:openapi"
PROBLEM_JSON = "application/problem+json"
HTTP_METHODS = {"get", "put", "post", "delete", "patch", "head", "options"}


# --- contract validation -----------------------------------------------------------------------


def _build_format_checker() -> FormatChecker:
    """FormatChecker that really checks `date-time` and `uri`.

    jsonschema only checks those two formats when optional packages are installed. Without them
    a malformed timestamp would pass silently, so they are implemented here with the stdlib.
    """
    checker = FormatChecker()

    @checker.checks("date-time", raises=ValueError)
    def _is_date_time(value: object) -> bool:
        if not isinstance(value, str):
            return True
        # RFC 3339 requires an explicit offset (or Z): a naive timestamp is ambiguous.
        return datetime.fromisoformat(value).tzinfo is not None

    @checker.checks("uri", raises=ValueError)
    def _is_uri(value: object) -> bool:
        if not isinstance(value, str):
            return True
        parsed = urlparse(value)
        return bool(parsed.scheme and parsed.netloc)

    return checker


class Contract:
    """The OpenAPI 3.1 document, with a validator for the responses of each operation.

    OpenAPI 3.1 schemas are JSON Schema 2020-12, so `jsonschema` validates them directly. The
    whole document is registered as one resource: a `$ref` like `#/components/schemas/Citacao`
    then resolves against it, however deep it sits.
    """

    def __init__(self, path: Path) -> None:
        self.document: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
        resource = Resource.from_contents(self.document, default_specification=DRAFT202012)
        self._registry = Registry().with_resource(CONTRACT_URI, resource)
        self._formats = _build_format_checker()

    def _resolve(self, node: dict[str, Any]) -> dict[str, Any]:
        """Follow a top-level `$ref` such as `#/components/responses/NaoEncontrado`."""
        while "$ref" in node:
            pointer = node["$ref"]
            assert pointer.startswith("#/"), f"unsupported $ref {pointer}"
            target: Any = self.document
            for part in pointer.removeprefix("#/").split("/"):
                target = target[part]
            node = target
        return node

    def operation(self, method: str, path: str) -> dict[str, Any]:
        assert path in self.document["paths"], f"{path} is not in the contract"
        item = self.document["paths"][path]
        assert method.lower() in item and method.lower() in HTTP_METHODS, (
            f"{method} {path} is not in the contract"
        )
        return item[method.lower()]

    def validate_schema(self, schema_name: str, instance: object) -> None:
        """Validate `instance` against `components/schemas/<schema_name>`."""
        schema = {"$ref": f"{CONTRACT_URI}#/components/schemas/{schema_name}"}
        validator = Draft202012Validator(
            schema, registry=self._registry, format_checker=self._formats
        )
        validator.validate(instance)

    def assert_response(self, response, method: str, path: str) -> None:
        """Assert that `response` is one the contract documents for `method path`.

        `path` is the template from the contract (e.g. `/v1/conversas/{conversa_id}`), not the
        URL that was called. Checks status code, media type and body schema.
        """
        responses = self.operation(method, path)["responses"]
        status = str(response.status_code)
        assert status in responses, (
            f"{method} {path} answered {status}, which the contract does not document "
            f"(documented: {sorted(responses)}). Body: {response.text[:200]}"
        )
        documented = self._resolve(responses[status])
        content = documented.get("content")
        if content is None:
            assert response.content == b"", f"{status} must have an empty body"
            return

        media_type = response.headers["content-type"].split(";")[0].strip()
        assert media_type in content, (
            f"{status} came as {media_type}; the contract documents {sorted(content)}"
        )
        # The schema is usually a local `$ref`; rebase it so it resolves inside the contract.
        schema = _rebase(content[media_type]["schema"])
        validator = Draft202012Validator(
            schema, registry=self._registry, format_checker=self._formats
        )
        validator.validate(response.json())


def _rebase(node: Any) -> Any:
    """Return a copy of `node` with every local `$ref` prefixed by the contract URI."""
    if isinstance(node, dict):
        return {
            key: CONTRACT_URI + value if key == "$ref" and value.startswith("#") else _rebase(value)
            for key, value in node.items()
        }
    if isinstance(node, list):
        return [_rebase(item) for item in node]
    return node


@pytest.fixture(scope="session")
def contract() -> Contract:
    return Contract(CONTRACT_PATH)


# --- app, client and callers -------------------------------------------------------------------


@pytest.fixture
def app(db_session: Session, clock) -> FastAPI:
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    # The rate limiter runs on a manual clock: no test depends on real time or has to sleep.
    app.state.rate_limiter = SlidingWindowRateLimiter(clock=clock)
    return app


@pytest.fixture
def http(app: FastAPI) -> TestClient:
    """Client with no credentials."""
    return TestClient(app)


@dataclass
class Caller:
    """An API client stored in the test database, with the headers that authenticate it."""

    row: ApiClient
    headers: dict[str, str] = field(default_factory=dict)


def _make_caller(db_session: Session, nome: str) -> Caller:
    key = generate_key()
    row = ApiClient(nome=nome, key_hash=hash_key(key))
    db_session.add(row)
    db_session.commit()
    return Caller(row=row, headers={"Authorization": f"Bearer {key}"})


@pytest.fixture
def caller(db_session: Session) -> Caller:
    return _make_caller(db_session, "web")


@pytest.fixture
def other_caller(db_session: Session) -> Caller:
    return _make_caller(db_session, "evals")


# --- data factories ----------------------------------------------------------------------------


class Factories:
    """Builds rows in the test transaction; each helper commits (a savepoint), returns the row."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._counter = 0

    def _next(self) -> int:
        self._counter += 1
        return self._counter

    def _save(self, row):
        self._session.add(row)
        self._session.commit()
        return row

    def diario(self, **overrides: Any) -> Diario:
        n = self._next()
        values: dict[str, Any] = {
            "cidade_ibge": "3118601",
            "data": date(2026, 10, 14),
            "edicao": "3921",
            "edicao_extra": False,
            "url_pdf": f"https://data.queridodiario.ok.org.br/3118601/2026-10-14/d{n}.pdf",
            "url_txt": f"https://data.queridodiario.ok.org.br/3118601/2026-10-14/d{n}.txt",
            "hash": f"hash-{n:04d}",
        }
        values.update(overrides)
        return self._save(Diario(**values))

    def chunk(self, diario: Diario, texto: str = "Texto do trecho.", ordem: int = 0) -> Chunk:
        dim = get_settings().embedding_dim
        embedding = [1.0] + [0.0] * (dim - 1)
        return self._save(Chunk(diario_id=diario.id, ordem=ordem, texto=texto, embedding=embedding))

    def conversa(self, owner: Caller | ApiClient, **overrides: Any) -> Conversa:
        row = owner.row if isinstance(owner, Caller) else owner
        return self._save(Conversa(api_client_id=row.id, **overrides))

    def mensagem(self, conversa: Conversa, **overrides: Any) -> Mensagem:
        values: dict[str, Any] = {"papel": "usuario", "conteudo": "Uma pergunta."}
        values.update(overrides)
        return self._save(Mensagem(conversa_id=conversa.id, **values))


@pytest.fixture
def factories(db_session: Session) -> Factories:
    return Factories(db_session)
