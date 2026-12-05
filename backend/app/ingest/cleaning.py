"""Text cleaning applied to the .txt of a gazette before chunking (spec, section 6, item 3)."""

import re
from collections import Counter

# Every kind of whitespace except the newline: tabs, form feeds, non-breaking spaces.
_HORIZONTAL_SPACE = re.compile(r"[^\S\n]+")


def clean_text(texto: str, min_repeats: int = 3) -> str:
    """Drop boilerplate paragraphs and normalize whitespace.

    A paragraph is a block of text between blank lines. Contagem prints a long digital-signature
    notice at the top of every page (99 times in one gazette), so any paragraph that appears
    `min_repeats` times or more in the same document is boilerplate and every copy is removed.
    Paragraphs that appear once or twice are kept: a legal text may legitimately repeat itself.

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
