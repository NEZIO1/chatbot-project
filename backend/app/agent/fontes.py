"""The sources of one question: the link between the short numbers the model sees and the chunks.

The model never sees a chunk id. Every chunk a tool returns gets a source number (`fonte: 1`, 2, 3,
...), valid for the current question only, and the server keeps the number -> chunk relation here.
The model cites with `[n]` and `app/agent/citations.py` resolves each `n` back through `Fontes.get`.
A short number is easier to copy right than a UUID and costs fewer tokens.

One `Fontes` per question, never shared: the numbering starts over at 1 on every question.
"""

import uuid
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Fonte:
    """A numbered source: the chunk it points to and what a citation of it shows."""

    n: int
    trecho_id: uuid.UUID
    cidade: str  # display name ("Contagem"), the same value the API puts in a citation
    data: date  # date of the gazette
    url_pdf: str


class Fontes:
    """Registry of the sources a question used, numbered from 1 in order of first appearance."""

    def __init__(self) -> None:
        self._por_numero: dict[int, Fonte] = {}
        self._por_trecho: dict[uuid.UUID, int] = {}

    def registrar(self, trecho_id: uuid.UUID, *, cidade: str, data: date, url_pdf: str) -> int:
        """Return the number of the chunk, registering it with the next number if it is new.

        The same chunk always keeps its first number, even when it shows up again in another tool
        result, so the model can cite it consistently. The data of the first registration is kept.
        """
        existente = self._por_trecho.get(trecho_id)
        if existente is not None:
            return existente
        n = len(self._por_numero) + 1
        self._por_numero[n] = Fonte(
            n=n, trecho_id=trecho_id, cidade=cidade, data=data, url_pdf=url_pdf
        )
        self._por_trecho[trecho_id] = n
        return n

    def get(self, n: int) -> Fonte | None:
        """The source with number `n`, or None if no tool returned a chunk with that number."""
        return self._por_numero.get(n)

    def __len__(self) -> int:
        return len(self._por_numero)
