from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from app.errors import register_error_handlers


class HealthResponse(BaseModel):
    status: Literal["ok"]


def create_app() -> FastAPI:
    app = FastAPI(title="Chatbot dos Diários Oficiais")

    # No CORS middleware on purpose: no browser calls this API directly (spec, section 4).
    register_error_handlers(app)

    @app.get("/healthz", operation_id="healthz", tags=["saude"])
    def healthz() -> HealthResponse:
        return HealthResponse(status="ok")

    return app


app = create_app()
