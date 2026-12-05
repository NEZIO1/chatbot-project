import logging
from collections.abc import Mapping
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)

PROBLEM_JSON = "application/problem+json"


class ProblemError(Exception):
    """Error that is rendered as an RFC 9457 Problem Details response.

    `detail` is shown to the end user, so it must be written in Portuguese.
    """

    def __init__(
        self,
        status: int,
        detail: str,
        title: str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.title = title
        # Extra response headers, e.g. `WWW-Authenticate` on 401 or `Retry-After` on 429.
        self.headers = dict(headers or {})


def _status_phrase(status: int) -> str:
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return "Error"


def problem_body(status: int, detail: str, title: str | None = None) -> dict[str, str | int]:
    """The Problem Details object (RFC 9457), also used as the payload of an SSE `error` event."""
    return {
        "type": "about:blank",
        # With type "about:blank", RFC 9457 says the title should be the HTTP status phrase.
        "title": title or _status_phrase(status),
        "status": status,
        "detail": detail,
    }


def problem_response(
    status: int,
    detail: str,
    title: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        problem_body(status, detail, title),
        status_code=status,
        headers=dict(headers or {}),
        media_type=PROBLEM_JSON,
    )


async def handle_problem_error(request: Request, exc: ProblemError) -> JSONResponse:
    return problem_response(exc.status, exc.detail, exc.title, exc.headers)


# Portuguese details for the framework errors users are most likely to hit.
_HTTP_ERROR_DETAILS = {
    404: "Recurso não encontrado.",
    405: "Método não permitido para este recurso.",
}


async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    # Covers errors raised by Starlette itself (unknown path, wrong method) and
    # fastapi.HTTPException, which subclasses it. Headers such as `Allow` are kept.
    if exc.status_code in _HTTP_ERROR_DETAILS:
        detail = _HTTP_ERROR_DETAILS[exc.status_code]
    elif isinstance(exc.detail, str):
        detail = exc.detail
    else:
        detail = _status_phrase(exc.status_code)
    return problem_response(exc.status_code, detail, headers=exc.headers)


async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return problem_response(422, "Requisição inválida. Confira os dados enviados.")


async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    # The stack trace goes to the server log only, never to the client.
    logger.error(
        "Unhandled exception on %s %s",
        request.method,
        request.url.path,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return problem_response(500, "Erro interno do servidor. Tente novamente em instantes.")


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ProblemError, handle_problem_error)
    app.add_exception_handler(StarletteHTTPException, handle_http_exception)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(Exception, handle_unexpected_error)
