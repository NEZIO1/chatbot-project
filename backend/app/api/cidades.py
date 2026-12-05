"""GET /v1/cidades: covered cities and the state of the collection."""

from typing import Annotated, NamedTuple

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.api.common import SessionDep, problem_responses
from app.api.schemas import Cidade, ListaCidades
from app.config import Settings, get_settings
from app.db.models import Diario

router = APIRouter(tags=["cidades"])


class CidadeInfo(NamedTuple):
    nome: str
    uf: str


# Name and state of each city, by IBGE code. Settings.cidades_ibge says which cities are collected;
# this says how to show them. Adding a city to the settings means adding it here too.
CIDADES: dict[str, CidadeInfo] = {
    "3118601": CidadeInfo("Contagem", "MG"),
    "3106705": CidadeInfo("Betim", "MG"),
}


def nome_da_cidade(ibge: str) -> str:
    """Display name of a city; falls back to the code for a city missing from `CIDADES`."""
    info = CIDADES.get(ibge)
    return info.nome if info else ibge


@router.get(
    "/cidades",
    operation_id="listarCidades",
    summary="Cidades cobertas e situação da coleta",
    responses=problem_responses(401),
)
def listar_cidades(
    session: SessionDep, settings: Annotated[Settings, Depends(get_settings)]
) -> ListaCidades:
    # One aggregate query for all cities. A city with no gazette has no row here and gets zero
    # and null below, so it still shows up in the answer.
    rows = session.execute(
        select(Diario.cidade_ibge, func.count(Diario.id), func.max(Diario.data))
        .where(Diario.cidade_ibge.in_(settings.cidades_ibge))
        .group_by(Diario.cidade_ibge)
    ).all()
    stats = {ibge: (total, ultimo) for ibge, total, ultimo in rows}

    cidades = []
    for ibge in settings.cidades_ibge:  # the configured order is the answer order
        info = CIDADES[ibge]
        total, ultimo = stats.get(ibge, (0, None))
        cidades.append(
            Cidade(
                ibge=ibge,
                nome=info.nome,
                uf=info.uf,
                total_diarios=total,
                ultimo_diario=ultimo,
            )
        )
    return ListaCidades(cidades=cidades)
