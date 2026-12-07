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
