"""Split a cleaned gazette into overlapping chunks (spec, section 6, item 4)."""

import re

_PARAGRAPH_BREAK = "\n\n"
_BREAK_LEN = len(_PARAGRAPH_BREAK)
_BLANK_LINE = re.compile(r"\n\s*\n")
_WHITESPACE = re.compile(r"\s+")


def chunk_text(
    texto: str, alvo_caracteres: int = 2000, sobreposicao_caracteres: int = 250
) -> list[str]:
    """Cut `texto` into chunks of at most `alvo_caracteres`, preferably at paragraph boundaries.

    The defaults come from the input limit of the embedding model (spec, sections 6 and 8):
    gemini-embedding-001 silently cuts a text past 2,048 tokens, and table-heavy gazette text
    measured 1.1 characters per token, so 2,000 characters stay under it even then. Ordinary text
    (2 to 3 characters per token) gives 700 to 1,000 tokens per chunk. The overlap keeps the same
    1/8 of the chunk as before.
    Paragraphs are packed whole into a chunk until the next one would not fit. A paragraph that is
    too big for a chunk is split at a line break, a sentence end or a space, in that order of
    preference. Each chunk after the first starts with the last `sobreposicao_caracteres` of the
    previous one (snapped forward to a word start), so a sentence cut at the border shows up
    complete in one of the two chunks.

    No chunk is longer than `alvo_caracteres`, the overlap included, which is stricter than the
    "1.5x the target" ceiling in the task definition.
    """
    if alvo_caracteres <= 0 or sobreposicao_caracteres < 0:
        raise ValueError(
            "alvo_caracteres must be positive and sobreposicao_caracteres not negative"
        )
    if sobreposicao_caracteres * 2 >= alvo_caracteres:
        raise ValueError("sobreposicao_caracteres must be less than half of alvo_caracteres")
    # A chunk is overlap + separator + at least one unit, and must still fit in the target.
    max_unit = alvo_caracteres - sobreposicao_caracteres - _BREAK_LEN
    if max_unit < 1:
        raise ValueError("alvo_caracteres is too small for this overlap")

    chunks: list[str] = []
    parts: list[str] = []  # overlap (if any) followed by the units of the chunk being built
    size = 0
    has_units = False  # False while `parts` only holds the overlap

    for unit in _units(texto, max_unit):
        extra = len(unit) + (_BREAK_LEN if parts else 0)
        if has_units and size + extra > alvo_caracteres:
            chunk = _PARAGRAPH_BREAK.join(parts)
            chunks.append(chunk)
            overlap = _overlap_tail(chunk, sobreposicao_caracteres)
            parts = [overlap] if overlap else []
            size = len(overlap)
            has_units = False
            extra = len(unit) + (_BREAK_LEN if parts else 0)
        parts.append(unit)
        size += extra
        has_units = True

    if has_units:
        chunks.append(_PARAGRAPH_BREAK.join(parts))
    return chunks


def _units(texto: str, max_unit: int) -> list[str]:
    """Paragraphs of `texto`, with the ones longer than `max_unit` split into smaller pieces."""
    units: list[str] = []
    for paragraph in _BLANK_LINE.split(texto):
        paragraph = paragraph.strip()
        if len(paragraph) <= max_unit:
            if paragraph:
                units.append(paragraph)
        else:
            units.extend(_split_paragraph(paragraph, max_unit))
    return units


def _split_paragraph(paragraph: str, max_len: int) -> list[str]:
    pieces: list[str] = []
    rest = paragraph
    while len(rest) > max_len:
        cut = _best_cut(rest, max_len)
        pieces.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    if rest:
        pieces.append(rest)
    return pieces


def _best_cut(text: str, max_len: int) -> int:
    """Index where to cut `text` so that the first piece has at most `max_len` characters.

    Looks for a line break, then a sentence end, then a space, in the second half of the window
    (cutting earlier would leave a tiny piece). With none of them, cuts in the middle of a word.
    """
    floor = max_len // 2
    for separator in ("\n", ". ", " "):
        position = text.rfind(separator, floor, max_len)
        if position != -1:
            return position + len(separator)
    return max_len


def _overlap_tail(chunk: str, size: int) -> str:
    """Last `size` characters of `chunk`, moved forward so they start at the beginning of a word."""
    if size <= 0:
        return ""
    if len(chunk) <= size:
        return chunk
    start = len(chunk) - size
    tail = chunk[start:]
    if not chunk[start - 1].isspace():  # the cut landed inside a word: skip its remaining letters
        match = _WHITESPACE.search(tail)
        tail = tail[match.end() :] if match else ""
    return tail
