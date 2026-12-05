"""Administration commands: `uv run chatbot --help`."""

from typing import Annotated

import typer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import generate_key, hash_key
from app.db.models import ApiClient
from app.db.session import SessionLocal

NOME_MAX_LENGTH = 64  # matches the api_clients.nome column

# pretty_exceptions_show_locals=False: Typer's rich tracebacks print local variables, and a
# command that fails after generating a key would print that key on screen.
app = typer.Typer(
    help="Comandos de administração do chatbot.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)

# Ingestion commands are registered here by the ingest task, as a one-liner:
#   from app.ingest.cli import ingest_app
#   app.add_typer(ingest_app, name="ingest")

NomeOption = Annotated[str, typer.Option("--nome", help="Nome do cliente da API (ex.: postman).")]


def _fail(message: str) -> typer.Exit:
    """Print an error on stderr and return the exit the caller must raise."""
    typer.echo(f"Erro: {message}", err=True)
    return typer.Exit(code=1)


def _clean_nome(nome: str) -> str:
    nome = nome.strip()
    if not nome:
        raise _fail("o nome não pode ser vazio.")
    if len(nome) > NOME_MAX_LENGTH:
        raise _fail(f"o nome pode ter no máximo {NOME_MAX_LENGTH} caracteres.")
    return nome


def _name_taken(session: Session, nome: str) -> typer.Exit:
    existing = session.scalar(select(ApiClient).where(ApiClient.nome == nome))
    revoked = existing is not None and not existing.ativo
    hint = " (revogado: o nome não pode ser reutilizado)" if revoked else ""
    return _fail(f"já existe um cliente chamado '{nome}'{hint}. Escolha outro nome.")


@app.command("criar-chave")
def criar_chave(nome: NomeOption) -> None:
    """Cria um cliente e mostra a chave de API. A chave aparece uma única vez."""
    nome = _clean_nome(nome)
    key = generate_key()

    with SessionLocal() as session:
        session.add(ApiClient(nome=nome, key_hash=hash_key(key)))
        try:
            session.commit()
        except IntegrityError:
            # `nome` is unique. Catching the violation (instead of checking first) is also safe
            # when two commands run at the same time.
            session.rollback()
            raise _name_taken(session, nome) from None

    # The guidance goes to stderr and the key alone to stdout, so a script can capture it:
    #   KEY=$(uv run chatbot criar-chave --nome postman)
    typer.echo(
        f"Cliente '{nome}' criado. Guarde a chave abaixo: ela é mostrada uma única vez.",
        err=True,
    )
    typer.echo(key)


@app.command("revogar-chave")
def revogar_chave(nome: NomeOption) -> None:
    """Revoga a chave de um cliente. Depois disso, a API responde 401 para ela."""
    nome = _clean_nome(nome)

    with SessionLocal() as session:
        client = session.scalar(select(ApiClient).where(ApiClient.nome == nome))
        if client is None:
            raise _fail(f"cliente '{nome}' não encontrado.")
        if not client.ativo:
            # Running the command twice is not an error: the end state is what was asked for.
            typer.echo(f"Cliente '{nome}' já estava revogado.", err=True)
            return
        client.ativo = False
        session.commit()

    typer.echo(f"Cliente '{nome}' revogado.", err=True)
