import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

PROBLEM_JSON = "application/problem+json"


class ProblemError(Exception):
    """Error that is rendered as an RFC 9457 Problem Details response.

    `detail` is shown to the end user, so it must be written in Portuguese.
    """

    def __init__(self, status: int, detail: str, title: str | None = None) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.title = title


def problem_response(status: int, detail: str, title: str | None = None) -> JSONResponse:
    body = {
        "type": "about:blank",
        # With type "about:blank", RFC 9457 says the title should be the HTTP status phrase.
        "title": title or HTTPStatus(status).phrase,
        "status": status,
        "detail": detail,
    }
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON)


async def handle_problem_error(request: Request, exc: ProblemError) -> JSONResponse:
    return problem_response(exc.status, exc.detail, exc.title)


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
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(Exception, handle_unexpected_error)
