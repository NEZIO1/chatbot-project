"""Runs one agent tool against the database in DATABASE_URL and prints its result as JSON.

Run from backend/:

    uv run python scripts/ferramenta.py buscar_trechos '{"consulta": "merenda", "cidade": "Betim"}'
    uv run python scripts/ferramenta.py consultar_licitacoes '{"modalidade": "pregao", "limite": 5}'

The result goes to stdout (pure JSON, so it can be piped to `jq`). The sources of the run (the
`fonte` number and the chunk behind it, which the model never sees) go to stderr.

Each run is one question, with its own numbering of sources. `ler_trecho` reads a source number
that an earlier tool call of the same question returned, so on its own it only answers "no sources
yet": to read a chunk with its neighbours, use the agent.

Embeddings: with GEMINI_API_KEY (Gemini Developer API) or GCP_PROJECT_ID (Vertex AI, with the
Application Default Credentials of `gcloud auth application-default login`) set, `buscar_trechos`
embeds the question with the real embedder (one call, a fraction of a cent). Without either, a fake
embedder is used and the semantic half of the search is
noise: only the full-text half means anything. Use it with data ingested by the same kind of
embedder, otherwise the vectors are not comparable.
"""

import argparse
import json
import logging
import sys
import warnings
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agent.fontes import Fontes
from app.agent.tools import executar_ferramenta
from app.config import Settings, get_settings
from app.ingest.embeddings import Embedder, FakeEmbedder
from app.llm.base import LLMError


def _embedder(nome: str, settings: Settings) -> Embedder:
    """The real embedder when a project is set; the fake one (with a warning) when not.

    Only `buscar_trechos` embeds anything, so the other tools never build the real client (which
    would look for Google credentials for nothing).
    """
    if nome != "buscar_trechos":
        return FakeEmbedder(settings.embedding_dim)
    if settings.real_providers_enabled:
        from app.llm.vertex_embeddings import VertexEmbedder

        return VertexEmbedder.from_settings(settings)
    print(
        "AVISO: GEMINI_API_KEY e GCP_PROJECT_ID não definidos. Usando o embedder falso: a busca "
        "por significado devolve ruído, só a busca por palavras vale.",
        file=sys.stderr,
    )
    return FakeEmbedder(settings.embedding_dim)


def _print_fontes(fontes: Fontes) -> None:
    for n in range(1, len(fontes) + 1):
        fonte = fontes.get(n)
        if fonte is not None:
            print(
                f"fonte {n}: trecho {fonte.trecho_id} | {fonte.cidade} {fonte.data} | "
                f"{fonte.url_pdf}",
                file=sys.stderr,
            )


def main(argv: list[str] | None = None, *, session: Session | None = None) -> int:
    """Runs the tool. `session` is for the tests; by default a session of the app's engine."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("nome", help="buscar_trechos, consultar_licitacoes ou ler_trecho")
    parser.add_argument(
        "args", nargs="?", default="{}", help="argumentos da ferramenta, em JSON (objeto)"
    )
    opcoes = parser.parse_args(argv)

    try:
        args: Any = json.loads(opcoes.args)
    except json.JSONDecodeError as exc:
        print(f"Erro: o segundo argumento não é um JSON válido ({exc.msg}).", file=sys.stderr)
        return 2
    if not isinstance(args, dict):
        print(
            'Erro: os argumentos precisam ser um objeto JSON, como \'{"consulta": "x"}\'.',
            file=sys.stderr,
        )
        return 2

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    # Expected on a laptop (ADC has no quota project); the project is passed to the SDK explicitly.
    warnings.filterwarnings("ignore", message=".*without a quota project.*")
    logging.getLogger("google.auth._default").setLevel(logging.ERROR)

    settings = get_settings()
    fontes = Fontes()
    try:
        embedder = _embedder(opcoes.nome, settings)
        if session is not None:
            resultado = executar_ferramenta(
                opcoes.nome, args, session=session, embedder=embedder, fontes=fontes
            )
        else:
            from app.db.session import SessionLocal

            with SessionLocal() as nova_sessao:
                resultado = executar_ferramenta(
                    opcoes.nome, args, session=nova_sessao, embedder=embedder, fontes=fontes
                )
    except SQLAlchemyError as exc:
        # The class name is enough to tell a refused connection from a bad query; the message
        # may carry the connection string.
        print(
            f"Erro de banco de dados: {type(exc).__name__}. Confira o DATABASE_URL.",
            file=sys.stderr,
        )
        return 1
    except LLMError as exc:
        print(f"Erro no provedor de embeddings: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    _print_fontes(fontes)
    return 1 if "erro" in resultado else 0


if __name__ == "__main__":
    sys.exit(main())
