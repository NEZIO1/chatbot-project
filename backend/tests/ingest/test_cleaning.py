from app.ingest.cleaning import clean_text

SIGNATURE_MARKER = "assinado digitalmente"


def test_removes_signature_paragraph_repeated_in_real_gazette(contagem_txt):
    assert contagem_txt.count(SIGNATURE_MARKER) >= 3  # the fixture really has the repeated block

    cleaned = clean_text(contagem_txt)

    assert SIGNATURE_MARKER not in cleaned
    assert "inviolabilidade" not in cleaned


def test_keeps_unique_paragraphs_of_real_gazette(contagem_txt):
    cleaned = clean_text(contagem_txt)

    for unique in (
        "LEI Nº 5.793, DE 25 DE NOVEMBRO DE 2026.",
        "LEI Nº 5.794, DE 25 DE NOVEMBRO DE 2026.",
        "LEI Nº 5.795, DE 25 DE NOVEMBRO DE 2026.",
        "Instituto de Desenvolvimento Humano e Social",
        "Página 2 de 99",  # page headers differ by page number, so they are not duplicates
    ):
        assert unique in cleaned


def test_paragraph_repeated_three_times_is_removed_from_every_position():
    boiler = "Aviso legal repetido em toda página."
    text = f"{boiler}\n\nA\n\n{boiler}\n\nB\n\n{boiler}\n\nC"

    assert clean_text(text) == "A\n\nB\n\nC"


def test_paragraph_repeated_twice_is_kept():
    text = "Repetido.\n\nUnico.\n\nRepetido."

    assert clean_text(text) == "Repetido.\n\nUnico.\n\nRepetido."


def test_repeated_paragraphs_match_despite_whitespace_differences():
    text = (
        "Mesmo   texto\ncom quebra\n\nX\n\nMesmo texto \t com quebra\n\nY\n\nMesmo texto com quebra"
    )

    assert clean_text(text) == "X\n\nY"


def test_normalizes_whitespace():
    text = "  Linha   com    espaços \t\r\n\r\n\r\n\r\n\r\nSegundo parágrafo   \n   \nTerceiro"

    assert clean_text(text) == "Linha com espaços\n\nSegundo parágrafo\n\nTerceiro"


def test_keeps_single_line_breaks_inside_a_paragraph():
    assert clean_text("Art. 1º Texto.\nArt. 2º Outro.") == "Art. 1º Texto.\nArt. 2º Outro."


def test_removes_nul_characters_that_postgres_rejects():
    assert clean_text("abc\x00def") == "abcdef"


def test_min_repeats_is_configurable():
    text = "R\n\nU\n\nR"

    assert clean_text(text, min_repeats=2) == "U"


def test_empty_and_blank_text():
    assert clean_text("") == ""
    assert clean_text(" \n\n\t \n") == ""
