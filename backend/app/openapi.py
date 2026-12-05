"""Makes the OpenAPI document that FastAPI generates tell the truth about this API.

FastAPI documents two things that are not what the API does:

- a 422 `HTTPValidationError` on every operation that has parameters. Our handler answers every
  validation error with Problem Details, so that schema is never emitted;
- errors as `application/json`, when they are `application/problem+json`.

`tests/test_contract.py` compares the result with `contracts/openapi.yaml`.
"""

import json
from typing import Any

from fastapi import FastAPI

HTTP_METHODS = {"get", "put", "post", "delete", "patch", "head", "options", "trace"}
_SCHEMAS = "#/components/schemas/"
_PROBLEM_JSON = "application/problem+json"


def _operations(schema: dict[str, Any]):
    for item in schema.get("paths", {}).values():
        for method, operation in item.items():
            if method in HTTP_METHODS:
                yield operation


def _schema_ref(response: dict[str, Any], media_type: str) -> str | None:
    return response.get("content", {}).get(media_type, {}).get("schema", {}).get("$ref")


def drop_default_validation_errors(schema: dict[str, Any]) -> None:
    """Remove FastAPI's automatic 422 and its schemas.

    Only the automatic response goes away. A 422 that a route declares itself (with the Problema
    model) stays: that is how an operation says it can really answer 422.
    """
    for operation in _operations(schema):
        response = operation["responses"].get("422")
        if response and _schema_ref(response, "application/json") == (
            _SCHEMAS + "HTTPValidationError"
        ):
            del operation["responses"]["422"]

    # Drop the two schemas too, unless something else still points at them. Order matters:
    # `ValidationError` is only used by `HTTPValidationError`.
    components = schema.get("components", {}).get("schemas", {})
    for name in ("HTTPValidationError", "ValidationError"):
        rest = {
            "paths": schema.get("paths", {}),
            "schemas": {key: value for key, value in components.items() if key != name},
        }
        if f'"{_SCHEMAS}{name}"' not in json.dumps(rest):
            components.pop(name, None)


def use_problem_media_type(schema: dict[str, Any]) -> None:
    """Document error responses that use the `Problema` model as `application/problem+json`."""
    for operation in _operations(schema):
        for status, response in operation["responses"].items():
            if status[0] not in "45":
                continue
            if _schema_ref(response, "application/json") == _SCHEMAS + "Problema":
                content = response["content"]
                content[_PROBLEM_JSON] = content.pop("application/json")


def install_contract_openapi(app: FastAPI) -> None:
    """Replace `app.openapi` by a version that applies the two fixes above, once."""
    default_openapi = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            schema = default_openapi()  # builds the document and caches it in app.openapi_schema
            drop_default_validation_errors(schema)
            use_problem_media_type(schema)
        assert app.openapi_schema is not None
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
