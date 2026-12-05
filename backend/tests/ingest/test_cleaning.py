from app.ingest.cleaning import clean_text

SIGNATURE_MARKER = "assinado digitalmente"


def test_removes_signature_paragraph_repeated_in_real_gazette(contagem_txt):
    # The fixture keeps 24 pages' worth of the notice, above the default threshold of 20.
    assert contagem_txt.count(SIGNATURE_MARKER) >= 20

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


def test_paragraph_repeated_20_times_is_removed_from_every_position():
    boiler = "Aviso legal repetido em toda página."
    unique = [f"Ato {i}" for i in range(5)]
    text = "\n\n".join(unique + [boiler] * 20)

    assert clean_text(text) == "\n\n".join(unique)


def test_paragraph_repeated_19_times_is_kept():
    # Act text can legitimately repeat (page letterheads, signatures): below 20 it survives.
    repeated = "Procuradoria-Geral do Município"
    text = "\n\n".join([repeated] * 19 + ["Outro ato"])

    assert clean_text(text) == text


def test_signature_lines_of_acts_survive_the_default_threshold():
    # Measured on the 2026-11-25 gazettes: names and titles under acts repeat up to 16 times.
    text = "\n\n".join(["Prefeito Municipal", "DECRETA:"] * 16)

    assert clean_text(text) == text


def test_paragraph_repeated_below_threshold_is_kept_with_a_custom_threshold():
    text = "Repetido.\n\nUnico.\n\nRepetido."

    assert clean_text(text, min_repeats=3) == "Repetido.\n\nUnico.\n\nRepetido."


def test_repeated_paragraphs_match_despite_whitespace_differences():
    text = (
        "Mesmo   texto\ncom quebra\n\nX\n\nMesmo texto \t com quebra\n\nY\n\nMesmo texto com quebra"
    )

    assert clean_text(text, min_repeats=3) == "X\n\nY"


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
