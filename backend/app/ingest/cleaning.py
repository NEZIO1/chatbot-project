"""Text cleaning applied to the .txt of a gazette before chunking (spec, section 6, item 3)."""

import re
from collections import Counter

# Every kind of whitespace except the newline: tabs, form feeds, non-breaking spaces.
_HORIZONTAL_SPACE = re.compile(r"[^\S\n]+")


def clean_text(texto: str, min_repeats: int = 20) -> str:
    """Drop boilerplate paragraphs and normalize whitespace.

    A paragraph is a block of text between blank lines. Any paragraph that appears `min_repeats`
    times or more in the same document is page boilerplate and every copy is removed.

    The threshold is 20 because of what the real gazettes of 2026-11-25 show. Boilerplate repeats
    once per page: Contagem's digital-signature notice 99 times, Betim's two header lines ("Órgão
    Oficial", "Betim/MG, Quarta-feira, ... Edição 3538") 62 times each. Legitimate act text also
    repeats, but less: Betim's letterhead lines 19 times, signature names 16, "Prefeito
    Municipal" 12, "DECRETA:" 10, a Contagem contract clause 5. Losing act text is worse than
    keeping some noise, since the chatbot has to find and cite it, so the threshold sits above
    the act text and below the page boilerplate (a narrow margin next to the letterhead).

    Whitespace is normalized so that copies that differ only in spacing still match: runs of
    spaces/tabs collapse to one space, lines are stripped, and any run of blank lines becomes one.
    NUL characters are dropped because Postgres cannot store them in a text column.
    """
    texto = texto.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [_HORIZONTAL_SPACE.sub(" ", line).strip() for line in texto.split("\n")]

    paragraphs: list[str] = []
    current: list[str] = []
    for line in lines:
        if line:
            current.append(line)
        elif current:
            paragraphs.append("\n".join(current))
            current = []
    if current:
        paragraphs.append("\n".join(current))

    # Line breaks inside a paragraph do not matter for deciding whether two paragraphs are equal.
    counts = Counter(" ".join(paragraph.split()) for paragraph in paragraphs)
    kept = [p for p in paragraphs if counts[" ".join(p.split())] < min_repeats]
    return "\n\n".join(kept)
