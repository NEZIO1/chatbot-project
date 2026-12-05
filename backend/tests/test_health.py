from fastapi.testclient import TestClient

from app.main import create_app


def test_health_returns_ok_without_auth():
    client = TestClient(create_app())

    response = client.get("/health")  # no Authorization header on purpose

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_app_registers_no_cors_middleware():
    app = create_app()
    client = TestClient(app)

    middleware_names = [m.cls.__name__ for m in app.user_middleware]
    assert "CORSMiddleware" not in middleware_names

    # Behavioural check: a browser-style request gets no CORS headers back.
    response = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers
    preflight = client.options(
        "/health",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert preflight.status_code == 405
    assert "access-control-allow-origin" not in preflight.headers


def test_no_route_ends_in_z():
    # Cloud Run reserves paths ending in "z" (e.g. /healthz) and answers 404 before the
    # request reaches the container. Such a route would work locally and fail deployed.
    paths = [route.path for route in create_app().routes if hasattr(route, "path")]

    assert [p for p in paths if p.rstrip("/").endswith("z")] == []
