from typing import Literal

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel

from app.api import cidades, conversas, mensagens, trechos
from app.auth import require_client
from app.errors import register_error_handlers
from app.openapi import install_contract_openapi
from app.ratelimit import SlidingWindowRateLimiter


class HealthResponse(BaseModel):
    status: Literal["ok"]


def create_app() -> FastAPI:
    app = FastAPI(title="Chatbot dos Diários Oficiais")

    # No CORS middleware on purpose: no browser calls this API directly (spec, section 4).
    register_error_handlers(app)
    install_contract_openapi(app)

    # One limiter per app, in memory (spec, section 4). Tests replace it to control the clock.
    app.state.rate_limiter = SlidingWindowRateLimiter()

    # Not /healthz: Cloud Run reserves paths ending in "z" and answers 404 itself.
    @app.get("/health", operation_id="health", tags=["saude"])
    def health() -> HealthResponse:
        return HealthResponse(status="ok")

    # Authentication sits on the whole /v1 router, so a route added later cannot forget it.
    # /health stays outside on purpose (the contract marks it `security: []`).
    v1 = APIRouter(prefix="/v1", dependencies=[Depends(require_client)])
    v1.include_router(cidades.router)
    v1.include_router(conversas.router)
    v1.include_router(mensagens.router)
    v1.include_router(trechos.router)
    app.include_router(v1)

    return app


app = create_app()
