import pytest
from google.auth.exceptions import DefaultCredentialsError

from app.llm import _vertex_common
from app.llm.base import LLMProviderError


def test_missing_credentials_become_an_actionable_provider_error(monkeypatch):
    def no_credentials(**kwargs):
        raise DefaultCredentialsError("Your default credentials were not found. SECRET-DETAIL")

    monkeypatch.setattr(_vertex_common.genai, "Client", no_credentials)

    with pytest.raises(LLMProviderError, match="gcloud auth application-default login") as excinfo:
        _vertex_common.new_genai_client(project="p", location="global", timeout_s=5)

    assert "SECRET-DETAIL" not in str(excinfo.value)


def test_the_client_is_built_for_vertex_with_explicit_project_location_and_timeout(monkeypatch):
    seen = {}
    monkeypatch.setattr(_vertex_common.genai, "Client", lambda **kwargs: seen.update(kwargs))

    _vertex_common.new_genai_client(project="meu-projeto", location="us-central1", timeout_s=12.5)

    assert seen["vertexai"] is True
    assert seen["project"] == "meu-projeto"
    assert seen["location"] == "us-central1"
    assert seen["http_options"].timeout == 12_500  # milliseconds in the SDK
    assert "api_key" not in seen  # never an API key: ADC only


def test_only_the_billing_gate_403_is_retryable_not_any_403():
    from google.genai import errors

    gate = errors.ClientError(
        403,
        {
            "error": {
                "code": 403,
                "message": "Access requires an eligible paid billing account in a supported region",
            }
        },
    )
    other = errors.ClientError(
        403, {"error": {"code": 403, "message": "Permission denied on resource"}}
    )

    assert _vertex_common.is_retryable(gate) is True
    assert _vertex_common.is_retryable(other) is False


# --- which client is built ----------------------------------------------------------------------


def settings_with(**overrides):
    from app.config import Settings

    return Settings(_env_file=None, **overrides)


@pytest.fixture
def built_with(monkeypatch):
    """The keyword arguments `genai.Client` received (the SDK is never really constructed)."""
    seen: dict = {}
    monkeypatch.setattr(_vertex_common.genai, "Client", lambda **kwargs: seen.update(kwargs))
    return seen


def test_with_an_api_key_the_client_talks_to_the_gemini_developer_api(built_with):
    settings = settings_with(gemini_api_key="chave-de-teste")

    _vertex_common.genai_client_from_settings(settings, location="global", timeout_s=7.5)

    assert built_with["api_key"] == "chave-de-teste"
    assert built_with["vertexai"] is False  # explicit: an env var must not flip it to Vertex
    assert built_with["http_options"].timeout == 7_500
    assert "project" not in built_with  # the project and the location mean nothing here
    assert "location" not in built_with


def test_the_api_key_wins_when_a_project_is_set_too(built_with):
    settings = settings_with(gemini_api_key="chave-de-teste", gcp_project_id="meu-projeto")

    _vertex_common.genai_client_from_settings(settings, location="global", timeout_s=5)

    assert built_with["api_key"] == "chave-de-teste"
    assert "project" not in built_with


def test_with_only_a_project_the_client_talks_to_vertex_with_the_given_location(built_with):
    settings = settings_with(gcp_project_id="meu-projeto")

    _vertex_common.genai_client_from_settings(settings, location="us-central1", timeout_s=5)

    assert built_with["vertexai"] is True
    assert built_with["project"] == "meu-projeto"
    assert built_with["location"] == "us-central1"
    assert "api_key" not in built_with


def test_without_a_key_or_a_project_no_client_is_built(built_with):
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        _vertex_common.genai_client_from_settings(settings_with(), location="global", timeout_s=5)

    assert built_with == {}
