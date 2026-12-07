import pytest

from app.ingest.chunking import chunk_text
from app.ingest.cleaning import clean_text


def _words(n: int) -> str:
    return " ".join(f"w{i:05d}" for i in range(n))  # 6 chars + space, every word is unique


def _paragraphs(n: int, size: int = 300) -> list[str]:
    # Each paragraph is unique and `size` characters long.
    return [f"P{i:03d} " + "x" * (size - 5) for i in range(n)]


def _overlap_len(previous: str, following: str) -> int:
    """Length of the longest prefix of `following` that is also a suffix of `previous`."""
    for size in range(min(len(previous), len(following)), 0, -1):
        if previous.endswith(following[:size]):
            return size
    return 0


def test_empty_text_returns_empty_list():
    assert chunk_text("") == []
    assert chunk_text("  \n\n  ") == []


def test_short_text_is_a_single_chunk():
    assert chunk_text("Um texto curto.\n\nCom dois parágrafos.") == [
        "Um texto curto.\n\nCom dois parágrafos."
    ]


def test_cuts_on_paragraph_boundaries_when_possible():
    paragraphs = _paragraphs(40)
    text = "\n\n".join(paragraphs)

    chunks = chunk_text(text, alvo_caracteres=3200, sobreposicao_caracteres=400)

    assert len(chunks) > 1
    known = set(paragraphs)
    for chunk in chunks:
        # No paragraph is cut: every piece between blank lines is a whole original paragraph,
        # except for the word-aligned overlap at the start of the chunk.
        pieces = chunk.split("\n\n")
        assert all(piece in known for piece in pieces[1:])
        assert pieces[-1] in known


def test_no_text_is_lost():
    paragraphs = _paragraphs(40)

    chunks = chunk_text("\n\n".join(paragraphs))

    for paragraph in paragraphs:
        assert any(paragraph in chunk for chunk in chunks)


def test_consecutive_chunks_overlap():
    text = "\n\n".join(_paragraphs(40))

    chunks = chunk_text(text, alvo_caracteres=3200, sobreposicao_caracteres=400)

    for previous, following in zip(chunks, chunks[1:], strict=False):
        overlap = _overlap_len(previous, following)
        assert 0 < overlap <= 400


def test_chunks_respect_the_target_size():
    text = "\n\n".join(_paragraphs(60, size=700))

    chunks = chunk_text(text, alvo_caracteres=3200, sobreposicao_caracteres=400)

    assert all(len(chunk) <= 1.5 * 3200 for chunk in chunks)
    assert all(len(chunk) <= 3200 for chunk in chunks)  # the implementation is stricter than 1.5x


def test_oversized_paragraph_is_split_without_losing_words():
    text = _words(3000)  # ~21 KB with no blank line at all

    chunks = chunk_text(text, alvo_caracteres=3200, sobreposicao_caracteres=400)

    assert len(chunks) > 5
    assert all(len(chunk) <= 1.5 * 3200 for chunk in chunks)
    seen = {word for chunk in chunks for word in chunk.split()}
    assert seen == set(text.split())


def test_unbreakable_token_is_hard_cut():
    chunks = chunk_text("x" * 10_000, alvo_caracteres=1000, sobreposicao_caracteres=100)

    assert len(chunks) >= 10
    assert all(len(chunk) <= 1500 for chunk in chunks)


def test_custom_sizes():
    text = "\n\n".join(_paragraphs(20, size=100))

    chunks = chunk_text(text, alvo_caracteres=500, sobreposicao_caracteres=0)

    assert len(chunks) > 3
    assert all(len(chunk) <= 500 for chunk in chunks)
    # Without overlap, each paragraph lands in exactly one chunk.
    joined = "\n\n".join(chunks)
    assert joined == text


@pytest.mark.parametrize(
    ("alvo", "sobreposicao"),
    [(0, 0), (-5, 0), (1000, -1), (1000, 600)],
)
def test_invalid_sizes_raise(alvo, sobreposicao):
    with pytest.raises(ValueError):
        chunk_text("texto", alvo_caracteres=alvo, sobreposicao_caracteres=sobreposicao)


def test_real_gazette_after_cleaning(contagem_txt):
    chunks = chunk_text(clean_text(contagem_txt))

    assert len(chunks) >= 2
    assert all(chunk.strip() == chunk and chunk for chunk in chunks)
    assert all(len(chunk) <= 4800 for chunk in chunks)
    assert "assinado digitalmente" not in "".join(chunks)


def test_default_chunks_fit_the_embedding_model_input_limit():
    # gemini-embedding-001 silently cuts a text past 2,048 tokens, and table-heavy gazette text
    # measured 1.1 characters per token (spec, section 8). 2,000 characters keep even that under it.
    texto = "\n\n".join(
        f"Item {i}: R$ 1.234,{i % 100:02d} CNPJ 12.345.678/0001-{i % 100:02d}" for i in range(400)
    )

    chunks = chunk_text(texto)

    assert len(chunks) > 1
    assert max(len(c) for c in chunks) <= 2000
