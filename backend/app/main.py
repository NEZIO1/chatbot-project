from typing import Literal

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel

from app.api import cidades, conversas, trechos
from app.auth import require_client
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

    # Authentication sits on the whole /v1 router, so a route added later cannot forget it.
    # /healthz stays outside on purpose (the contract marks it `security: []`).
    v1 = APIRouter(prefix="/v1", dependencies=[Depends(require_client)])
    v1.include_router(cidades.router)
    v1.include_router(conversas.router)
    v1.include_router(trechos.router)
    app.include_router(v1)

    return app


app = create_app()
