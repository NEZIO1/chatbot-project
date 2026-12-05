"""Every route under /v1 needs a valid key.

The test walks the routes the app really registers, so a future route that forgets the
authentication dependency fails here without anyone remembering to add a case.
"""

import uuid

import pytest

from app.main import create_app

# The generated OpenAPI lists every operation FastAPI will serve, whatever way the routers were
# nested (the router objects themselves are not a flat list of routes in recent FastAPI).
V1_ROUTES = [
    (method.upper(), path)
    for path, item in create_app().openapi()["paths"].items()
    if path.startswith("/v1")
    for method in item
]


def test_the_app_has_v1_routes():
    assert len(V1_ROUTES) >= 5


@pytest.mark.parametrize(("method", "path"), V1_ROUTES, ids=[f"{m} {p}" for m, p in V1_ROUTES])
def test_route_answers_401_without_a_key(http, method, path):
    url = path.format_map(_AnyUuid())

    response = http.request(method, url, json={"conteudo": "x", "nota": "positivo"})

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(("method", "path"), V1_ROUTES, ids=[f"{m} {p}" for m, p in V1_ROUTES])
def test_route_answers_401_with_an_unknown_key(http, method, path):
    url = path.format_map(_AnyUuid())

    response = http.request(
        method,
        url,
        headers={"Authorization": "Bearer dck_chave-que-nao-existe"},
        json={"conteudo": "x", "nota": "positivo"},
    )

    assert response.status_code == 401


class _AnyUuid(dict):
    """Fills every `{placeholder}` of a path template with a random UUID."""

    def __missing__(self, key: str) -> str:
        return str(uuid.uuid4())
