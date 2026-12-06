"""Seed helpers shared by the tests of the search queries and of the agent tools.

The vectors are chosen by hand: `vetor(1.0)` is the query vector in most tests, `vetor(0.6, 0.8)`
sits at cosine distance 0.4 from it and `vetor(0.0, 1.0)` at distance 1.0. Components not given
are zero, so a vector can be padded to the width of the `embedding` column.
"""

import itertools
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Chunk, Diario, Licitacao

CONTAGEM = "3118601"
BETIM = "3106705"


def vetor(*componentes: float) -> list[float]:
    """A vector of the configured dimension that starts with `componentes` and is 0 after them."""
    dim = get_settings().embedding_dim
    assert 0 < len(componentes) <= dim
    return [*componentes, *([0.0] * (dim - len(componentes)))]


class EmbedderFixo:
    """Test embedder: every question gets the same vector, and the questions are recorded."""

    def __init__(self, consulta: list[float]) -> None:
        self._consulta = consulta
        self.consultas: list[str] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise AssertionError("the agent tools never embed documents")

    def embed_query(self, text: str) -> list[float]:
        self.consultas.append(text)
        return self._consulta


class Semeador:
    """Inserts gazettes, chunks and licitacoes in the test transaction (commit = savepoint)."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self._numeros = itertools.count(1)

    def _salvar[T](self, row: T) -> T:
        self.session.add(row)
        self.session.commit()
        return row

    def diario(self, **overrides: Any) -> Diario:
        n = next(self._numeros)
        values: dict[str, Any] = {
            "cidade_ibge": CONTAGEM,
            "data": date(2026, 11, 10),
            "edicao": str(3000 + n),
            "url_pdf": f"https://example.test/{n}/diario.pdf",
            "url_txt": f"https://example.test/{n}/diario.txt",
            "hash": f"hash-{n:04d}",
        }
        values.update(overrides)
        return self._salvar(Diario(**values))

    def chunk(
        self,
        diario: Diario,
        texto: str = "Texto sem relação com a busca.",
        *,
        ordem: int = 0,
        embedding: list[float] | None = None,
    ) -> Chunk:
        return self._salvar(
            Chunk(
                diario_id=diario.id,
                ordem=ordem,
                texto=texto,
                embedding=embedding if embedding is not None else vetor(0.0, 0.0, 1.0),
            )
        )

    def chunks_em_massa(self, diario: Diario, embeddings: list[list[float]]) -> list[uuid.UUID]:
        """Many chunks of one gazette in one insert; for the tests that need an index to matter."""
        rows = [
            Chunk(diario_id=diario.id, ordem=i, texto=f"trecho {i}", embedding=emb)
            for i, emb in enumerate(embeddings)
        ]
        self.session.add_all(rows)
        self.session.commit()
        return [row.id for row in rows]

    def licitacao(self, chunk: Chunk, **overrides: Any) -> Licitacao:
        diario = self.session.get(Diario, chunk.diario_id)
        assert diario is not None
        values: dict[str, Any] = {
            "chunk_id": chunk.id,
            "diario_id": diario.id,
            "cidade_ibge": diario.cidade_ibge,
            "data": diario.data,
            "modalidade": "pregao",
            "numero": "001/2026",
            "objeto": "Aquisição de material de escritório",
            "valor": Decimal("1000.00"),
        }
        values.update(overrides)
        return self._salvar(Licitacao(**values))
