from fastapi.testclient import TestClient

from app.main import create_app


def test_healthz_returns_ok_without_auth():
    client = TestClient(create_app())

    response = client.get("/healthz")  # no Authorization header on purpose

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_app_registers_no_cors_middleware():
    app = create_app()
    client = TestClient(app)

    middleware_names = [m.cls.__name__ for m in app.user_middleware]
    assert "CORSMiddleware" not in middleware_names

    # Behavioural check: a browser-style request gets no CORS headers back.
    response = client.get("/healthz", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers
    preflight = client.options(
        "/healthz",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert preflight.status_code == 405
    assert "access-control-allow-origin" not in preflight.headers
