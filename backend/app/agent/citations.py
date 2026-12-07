"""Citation validation: which `[n]` markers of the answer point to a source of this question.

The model cites with `[n]`, the `fonte` number a tool gave it (spec, section 7). The text has
already been streamed to the client when this runs, so nothing here changes the text. A marker
whose number came from a tool in this question (it is in `Fontes`) becomes a citation. Any other
number (invented, or copied from an earlier question, whose numbering is gone) is not a citation:
the caller logs the number and the front shows the marker as plain text.
"""

import re

from app.agent.fontes import Fontes
from app.agent.runner import CitationEvent

# One number per bracket, ASCII digits only (`\d` would accept Arabic-Indic digits and the like).
# At most 9 digits: a source number never gets near it, and it keeps `int()` away from a string of
# thousands of digits (Python refuses those), which a model fed with gazette text could produce.
_MARKER = re.compile(r"\[([0-9]{1,9})\]")


def extrair_citacoes(texto: str, fontes: Fontes) -> tuple[list[CitationEvent], list[int]]:
    """Find the `[n]` markers in the finished answer `texto`.

    Returns the valid citations, one per distinct number, in order of first appearance in the text,
    and the numbers that do not exist in `fontes` (distinct, same order). A marker for a source
    that exists is a citation however many times it appears.
    """
    citacoes: list[CitationEvent] = []
    invalidos: list[int] = []
    vistos: set[int] = set()
    for correspondencia in _MARKER.finditer(texto):
        n = int(correspondencia.group(1))
        if n in vistos:
            continue
        vistos.add(n)
        fonte = fontes.get(n)
        if fonte is None:
            invalidos.append(n)
            continue
        citacoes.append(
            CitationEvent(
                n=fonte.n,
                trecho_id=fonte.trecho_id,
                cidade=fonte.cidade,
                data=fonte.data,
                url_pdf=fonte.url_pdf,
            )
        )
    return citacoes, invalidos
