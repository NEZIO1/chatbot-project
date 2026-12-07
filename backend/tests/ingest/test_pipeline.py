import copy
import logging
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.db.models import Chunk, Diario, Licitacao
from app.ingest.chunking import chunk_text
from app.ingest.cleaning import clean_text
from app.ingest.embeddings import FakeEmbedder
from app.ingest.extraction import is_candidate
from app.ingest.pipeline import (
    IngestReport,
    next_ingest_start,
    run_incremental,
    run_ingest,
)
from app.llm.fake import FakeLLMClient

CONTAGEM = "3118601"
BETIM = "3106705"
CIDADES = [CONTAGEM, BETIM]
DIM = 768


def count(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


def expected_chunks(text: str) -> int:
    return len(chunk_text(clean_text(text)))


def test_first_run_stores_every_gazette_with_its_chunks(db_session, gazette_api, contagem_txt):
    report = run_ingest(
        db_session, gazette_api.client(), FakeEmbedder(DIM), CIDADES, date(2026, 11, 25)
    )

    contagem_chunks = expected_chunks(contagem_txt)
    betim_chunks = expected_chunks(gazette_api.betim_text)
    assert contagem_chunks >= 2  # the fixture is big enough to exercise multi-chunk gazettes
    assert report == IngestReport(novos=4, pulados=0, chunks=2 * contagem_chunks + 2 * betim_chunks)
    assert count(db_session, Diario) == 4
    assert count(db_session, Chunk) == report.chunks


def test_gazette_fields_are_mapped(db_session, gazette_api):
    run_ingest(db_session, gazette_api.client(), FakeEmbedder(DIM), [CONTAGEM], date(2026, 11, 25))

    diario = db_session.scalars(select(Diario).where(Diario.data == date(2026, 11, 25))).one()
    assert diario.cidade_ibge == CONTAGEM
    assert diario.edicao == "6418"
    assert diario.edicao_extra is False
    assert diario.hash == "271856e769bc516b6772f5184383c55dbe0a9609"
    assert diario.url_pdf.endswith("/271856e769bc516b6772f5184383c55dbe0a9609.pdf")
    # Stored exactly as the API returned it (old data.queridodiario.ok.org.br host included).
    assert diario.url_txt == gazette_api.txt_url(CONTAGEM, "2026-11-25")
    assert diario.url_txt.startswith("https://data.queridodiario.ok.org.br/")


def test_chunks_are_cleaned_ordered_and_embedded(db_session, gazette_api):
    run_ingest(db_session, gazette_api.client(), FakeEmbedder(DIM), [CONTAGEM], date(2026, 11, 25))

    diario = db_session.scalars(select(Diario).where(Diario.data == date(2026, 11, 25))).one()
    chunks = db_session.scalars(
        select(Chunk).where(Chunk.diario_id == diario.id).order_by(Chunk.ordem)
    ).all()
    assert [c.ordem for c in chunks] == list(range(len(chunks)))
    assert all("assinado digitalmente" not in c.texto for c in chunks)

    embedder = FakeEmbedder(DIM)
    for chunk in chunks:
        # The vector stored for a chunk is the one computed from that chunk's own text.
        assert len(chunk.embedding) == DIM
        assert list(chunk.embedding) == pytest.approx(embedder.embed([chunk.texto])[0], abs=1e-6)


def test_second_run_stores_nothing_and_does_not_download_again(db_session, gazette_api):
    client = gazette_api.client()
    embedder = FakeEmbedder(DIM)
    first = run_ingest(db_session, client, embedder, CIDADES, date(2026, 11, 25))
    downloads_after_first = len(gazette_api.txt_requests)

    second = run_ingest(db_session, client, embedder, CIDADES, date(2026, 11, 25))

    assert first.novos == 4
    assert second == IngestReport(novos=0, pulados=4, chunks=0)
    assert second.pulados == first.novos  # skipped equals the total
    assert len(gazette_api.txt_requests) == downloads_after_first
    assert count(db_session, Diario) == 4
    assert count(db_session, Chunk) == first.chunks


def test_desde_limits_the_gazettes(db_session, gazette_api):
    report = run_ingest(
        db_session, gazette_api.client(), FakeEmbedder(DIM), CIDADES, date(2026, 11, 26)
    )

    assert report.novos == 2
    assert set(db_session.scalars(select(Diario.data))) == {date(2026, 11, 26)}


def test_gazette_without_txt_url_is_skipped(db_session, gazette_api):
    for item in gazette_api.items:
        if item["territory_id"] == BETIM:
            item["txt_url"] = None

    report = run_ingest(
        db_session, gazette_api.client(), FakeEmbedder(DIM), [BETIM], date(2026, 11, 25)
    )

    assert report == IngestReport(novos=0, pulados=2, chunks=0)
    assert count(db_session, Diario) == 0


def test_gazette_with_empty_text_is_stored_without_chunks(db_session, gazette_api):
    gazette_api.txt_override[gazette_api.txt_url(BETIM, "2026-11-25")] = "  \n\n  "

    report = run_ingest(
        db_session, gazette_api.client(), FakeEmbedder(DIM), [BETIM], date(2026, 11, 25)
    )

    # Stored anyway, so the next run does not download it again.
    assert report.novos == 2
    assert count(db_session, Diario) == 2
    assert report.chunks == expected_chunks(gazette_api.betim_text)


def test_download_failure_keeps_earlier_gazettes_and_the_next_run_resumes(
    db_session, gazette_api, caplog
):
    failing = gazette_api.txt_url(CONTAGEM, "2026-11-26")
    gazette_api.txt_status[failing] = 503
    client = gazette_api.client()
    embedder = FakeEmbedder(DIM)

    with caplog.at_level(logging.ERROR, logger="app.ingest.pipeline"):
        report = run_ingest(db_session, client, embedder, CIDADES, date(2026, 11, 25))

    # Contagem stopped at its second gazette, Betim was ingested anyway.
    assert report.cidades_com_falha == (CONTAGEM,)
    assert report.novos == 3
    stored = db_session.execute(select(Diario.cidade_ibge, Diario.data)).all()
    assert sorted(stored) == [
        (BETIM, date(2026, 11, 25)),
        (BETIM, date(2026, 11, 26)),
        (CONTAGEM, date(2026, 11, 25)),
    ]
    # The error names the city and the URL that failed.
    assert any(CONTAGEM in r.getMessage() and failing in r.getMessage() for r in caplog.records)

    del gazette_api.txt_status[failing]
    again = run_ingest(db_session, client, embedder, CIDADES, date(2026, 11, 25))

    assert again.cidades_com_falha == ()
    assert again.novos == 1
    assert again.pulados == 3
    assert count(db_session, Diario) == 4


def test_a_failing_city_does_not_stop_the_others(db_session, gazette_api):
    gazette_api.search_status[CONTAGEM] = 500  # the search itself fails, after the retries

    report = run_ingest(
        db_session, gazette_api.client(), FakeEmbedder(DIM), CIDADES, date(2026, 11, 25)
    )

    assert report.cidades_com_falha == (CONTAGEM,)
    assert report.novos == 2
    assert set(db_session.scalars(select(Diario.cidade_ibge))) == {BETIM}


def test_failures_of_several_cities_are_all_reported(db_session, gazette_api):
    gazette_api.search_status[CONTAGEM] = 500
    gazette_api.search_status[BETIM] = 500

    report = run_ingest(
        db_session, gazette_api.client(), FakeEmbedder(DIM), CIDADES, date(2026, 11, 25)
    )

    assert report == IngestReport(cidades_com_falha=(CONTAGEM, BETIM))


def test_embedding_failure_leaves_no_partial_gazette(db_session, gazette_api):
    class FlakyEmbedder:
        """Works for the first gazette, then fails."""

        def __init__(self) -> None:
            self.calls = 0

        def embed(self, texts: list[str]) -> list[list[float]]:
            self.calls += 1
            if self.calls > 1:
                raise RuntimeError("embedding service down")
            return FakeEmbedder(DIM).embed(texts)

    with pytest.raises(RuntimeError, match="embedding service down"):
        run_ingest(
            db_session, gazette_api.client(), FlakyEmbedder(), [CONTAGEM], date(2026, 11, 25)
        )

    assert count(db_session, Diario) == 1
    first = db_session.scalars(select(Diario)).one()
    assert count(db_session, Chunk) == len(first.chunks) > 0


def test_embeddings_are_requested_in_batches(db_session, gazette_api, monkeypatch):
    import app.ingest.pipeline as pipeline

    monkeypatch.setattr(pipeline, "EMBED_BATCH_SIZE", 1)
    sizes: list[int] = []

    class RecordingEmbedder:
        def embed(self, texts: list[str]) -> list[list[float]]:
            sizes.append(len(texts))
            return FakeEmbedder(DIM).embed(texts)

    report = run_ingest(
        db_session, gazette_api.client(), RecordingEmbedder(), [CONTAGEM], date(2026, 11, 25)
    )

    assert report.chunks > 2
    assert set(sizes) == {1}
    assert len(sizes) == report.chunks


def test_report_addition():
    total = IngestReport(1, 2, 3, ("a",)) + IngestReport(10, 20, 30, ("b",))

    assert total == IngestReport(11, 22, 33, ("a", "b"))


# --- incremental run ---------------------------------------------------------------------------


def add_diario(session, ibge: str, day: date, hash_: str) -> None:
    session.add(
        Diario(
            cidade_ibge=ibge,
            data=day,
            url_pdf=f"https://x.test/{hash_}.pdf",
            url_txt=f"https://x.test/{hash_}.txt",
            hash=hash_,
        )
    )
    session.flush()


def test_next_start_is_the_default_when_the_city_has_no_gazette(db_session):
    default = date(2026, 9, 1)

    assert next_ingest_start(db_session, CONTAGEM, default, janela_releitura_dias=7) == default


def test_next_start_goes_back_by_the_window_from_the_last_stored_gazette_of_that_city(db_session):
    add_diario(db_session, CONTAGEM, date(2026, 11, 20), "a")
    add_diario(db_session, CONTAGEM, date(2026, 11, 25), "b")
    add_diario(db_session, BETIM, date(2026, 11, 10), "c")
    default = date(2026, 9, 1)

    assert next_ingest_start(db_session, CONTAGEM, default, 7) == date(2026, 11, 18)
    assert next_ingest_start(db_session, BETIM, default, 7) == date(2026, 11, 3)
    assert next_ingest_start(db_session, CONTAGEM, default, 0) == date(2026, 11, 25)


def test_next_start_never_goes_before_the_default(db_session):
    add_diario(db_session, CONTAGEM, date(2026, 9, 3), "a")

    assert next_ingest_start(db_session, CONTAGEM, date(2026, 9, 1), 7) == date(2026, 9, 1)


def test_run_incremental_resumes_each_city_from_its_own_last_gazette(db_session, gazette_api):
    # Contagem is already up to 2026-11-25; Betim has nothing yet.
    add_diario(db_session, CONTAGEM, date(2026, 11, 25), "271856e769bc516b6772f5184383c55dbe0a9609")

    report = run_incremental(
        db_session,
        gazette_api.client(),
        FakeEmbedder(DIM),
        CIDADES,
        default_desde=date(2026, 11, 25),
        janela_releitura_dias=7,
    )

    # Contagem: 11-25 is re-read and skipped by hash, 11-26 is new. Betim: both, from the default.
    assert report.novos == 3
    assert report.pulados == 1
    stored = db_session.execute(select(Diario.cidade_ibge, Diario.data)).all()
    assert sorted(stored) == [
        (BETIM, date(2026, 11, 25)),
        (BETIM, date(2026, 11, 26)),
        (CONTAGEM, date(2026, 11, 25)),
        (CONTAGEM, date(2026, 11, 26)),
    ]


def add_late_gazette(gazette_api, ibge: str, day: str, hash_: str) -> None:
    """A gazette of `day` that the API lists, with a txt_url that ends in `hash_.txt`."""
    item = copy.deepcopy(next(i for i in gazette_api.items if i["territory_id"] == ibge))
    item["date"] = day
    item["txt_url"] = f"https://data.queridodiario.ok.org.br/{ibge}/{day}/{hash_}.txt"
    gazette_api.items.append(item)


def test_run_incremental_picks_up_a_gazette_published_late(db_session, gazette_api):
    # Real case: the Contagem gazette of 2026-11-26 was scraped on 2026-12-02, after the one of
    # 2026-11-27 (scraped on 2026-11-29). With 11-27 already stored, 11-26 must still come in.
    hash_1127 = "8ef5ecfe2cfd6c358958e44c39d3bb0ee5854547"
    add_late_gazette(gazette_api, CONTAGEM, "2026-11-27", hash_1127)
    add_diario(db_session, CONTAGEM, date(2026, 11, 27), hash_1127)
    client = gazette_api.client()
    fetched: list[str] = []
    original_fetch = client.fetch_text
    client.fetch_text = lambda gazette: fetched.append(gazette.hash) or original_fetch(gazette)

    report = run_incremental(
        db_session,
        client,
        FakeEmbedder(DIM),
        [CONTAGEM],
        default_desde=date(2026, 9, 1),
        janela_releitura_dias=1,  # starts on 11-26
    )

    assert report.novos == 1
    assert report.pulados == 1
    assert set(db_session.scalars(select(Diario.data))) == {date(2026, 11, 26), date(2026, 11, 27)}
    # The gazette already stored is skipped by hash before its text is downloaded.
    assert fetched == ["9dc5f33946be745c39c525fb59d0ed5625e4816c"]
    assert hash_1127 not in " ".join(gazette_api.txt_requests)


def test_run_incremental_is_a_noop_when_up_to_date(db_session, gazette_api):
    client = gazette_api.client()
    embedder = FakeEmbedder(DIM)
    kwargs = {"default_desde": date(2026, 11, 25), "janela_releitura_dias": 7}
    run_incremental(db_session, client, embedder, CIDADES, **kwargs)
    downloads = len(gazette_api.txt_requests)

    again = run_incremental(db_session, client, embedder, CIDADES, **kwargs)

    # The window makes it re-read the 4 gazettes; all are skipped by hash, none is downloaded.
    assert again == IngestReport(novos=0, pulados=4, chunks=0)
    assert len(gazette_api.txt_requests) == downloads


def test_run_incremental_keeps_going_when_a_city_fails(db_session, gazette_api):
    gazette_api.search_status[CONTAGEM] = 502

    report = run_incremental(
        db_session,
        gazette_api.client(),
        FakeEmbedder(DIM),
        CIDADES,
        default_desde=date(2026, 11, 25),
        janela_releitura_dias=7,
    )

    assert report.cidades_com_falha == (CONTAGEM,)
    assert report.novos == 2


# --- licitacao extraction ----------------------------------------------------------------------

ITEM_PREGAO = (
    '{"modalidade": "pregao", "numero": "12/2026", "objeto": "material escolar", "valor": 1500.5}'
)
ITEM_DISPENSA = '{"modalidade": "dispensa", "numero": null, "objeto": "reforma da creche"}'
NO_LICITACOES = '{"licitacoes": []}'


def reply(*items: str) -> str:
    return '{"licitacoes": [' + ", ".join(items) + "]}"


def candidate_count(text: str) -> int:
    return sum(is_candidate(chunk) for chunk in chunk_text(clean_text(text)))


def test_only_candidate_chunks_call_the_llm(db_session, gazette_api, contagem_txt):
    all_contagem = chunk_text(clean_text(contagem_txt))
    assert 0 < candidate_count(contagem_txt) < len(all_contagem)  # the fixture mixes both kinds
    calls_expected = 2 * candidate_count(contagem_txt) + 2 * candidate_count(gazette_api.betim_text)
    llm = FakeLLMClient([NO_LICITACOES] * calls_expected)

    run_ingest(
        db_session, gazette_api.client(), FakeEmbedder(DIM), CIDADES, date(2026, 11, 25), llm=llm
    )

    assert len(llm.calls) == calls_expected
    for chunk in db_session.scalars(select(Chunk)):
        times_sent = sum(chunk.texto in call.user for call in llm.calls)
        assert (times_sent > 0) == is_candidate(chunk.texto)


def test_licitacoes_are_saved_with_chunk_gazette_city_and_date(db_session, gazette_api):
    llm = FakeLLMClient([reply(ITEM_PREGAO, ITEM_DISPENSA)])

    report = run_ingest(
        db_session, gazette_api.client(), FakeEmbedder(DIM), [BETIM], date(2026, 11, 26), llm=llm
    )

    diario = db_session.scalars(select(Diario)).one()
    chunk = db_session.scalars(select(Chunk)).one()
    rows = db_session.scalars(select(Licitacao).order_by(Licitacao.id)).all()
    assert report.licitacoes == 2
    assert [(r.modalidade, r.numero, r.objeto, r.valor) for r in rows] == [
        ("pregao", "12/2026", "material escolar", Decimal("1500.50")),
        ("dispensa", None, "reforma da creche", None),
    ]
    for row in rows:
        assert row.chunk_id == chunk.id
        assert row.diario_id == diario.id
        assert row.cidade_ibge == BETIM
        assert row.data == date(2026, 11, 26)


def test_licitacoes_come_from_the_real_gazette_text(db_session, gazette_api, contagem_txt):
    # The real Contagem excerpt has one "inexigibilidade de licitação" extract.
    llm = FakeLLMClient(
        [reply('{"modalidade": "inexigibilidade", "numero": "038/2026", "objeto": "contrato"}')]
        * candidate_count(contagem_txt)
    )

    report = run_ingest(
        db_session, gazette_api.client(), FakeEmbedder(DIM), [CONTAGEM], date(2026, 11, 26), llm=llm
    )

    assert report.novos == 1
    assert report.licitacoes == candidate_count(contagem_txt)
    assert all("inexigibilidade" in call.user.lower() for call in llm.calls)


def test_without_an_llm_client_extraction_is_skipped(db_session, gazette_api):
    report = run_ingest(
        db_session, gazette_api.client(), FakeEmbedder(DIM), CIDADES, date(2026, 11, 25)
    )

    assert report.novos == 4
    assert report.licitacoes == 0
    assert count(db_session, Licitacao) == 0
    assert count(db_session, Chunk) == report.chunks


def test_the_llm_runs_after_the_chunks_are_written_in_the_same_transaction(db_session, gazette_api):
    seen: list[tuple[int, int]] = []

    class InspectingLLM(FakeLLMClient):
        def complete_json(self, system, user, schema):
            seen.append((count(db_session, Diario), count(db_session, Chunk)))
            return super().complete_json(system, user, schema)

    llm = InspectingLLM([reply(ITEM_PREGAO)])
    run_ingest(
        db_session, gazette_api.client(), FakeEmbedder(DIM), [BETIM], date(2026, 11, 26), llm=llm
    )

    assert seen == [(1, 1)]  # the gazette and its chunk were already visible to the session


def test_second_run_neither_calls_the_llm_nor_duplicates_licitacoes(db_session, gazette_api):
    client = gazette_api.client()
    first_llm = FakeLLMClient([reply(ITEM_PREGAO)] * 2)
    first = run_ingest(
        db_session, client, FakeEmbedder(DIM), [BETIM], date(2026, 11, 25), llm=first_llm
    )
    second_llm = FakeLLMClient([])  # any call would raise

    second = run_ingest(
        db_session, client, FakeEmbedder(DIM), [BETIM], date(2026, 11, 25), llm=second_llm
    )

    assert first.licitacoes == 2
    assert second == IngestReport(novos=0, pulados=2, chunks=0, licitacoes=0)
    assert second_llm.calls == []
    assert count(db_session, Licitacao) == 2


def two_candidate_chunks_text() -> str:
    filler = "texto de enchimento sem palavra-chave " * 30  # ~1140: one paragraph per chunk
    return f"Aviso de pregão nº 1/2026. {filler}\n\nDispensa de licitação nº 2/2026. {filler}"


def test_a_chunk_that_fails_twice_is_logged_and_the_rest_goes_on(db_session, gazette_api, caplog):
    gazette_api.txt_override[gazette_api.txt_url(BETIM, "2026-11-26")] = two_candidate_chunks_text()
    # Chunk 0: two invalid answers. Chunk 1: a valid one.
    llm = FakeLLMClient(["not json", "not json", reply(ITEM_DISPENSA)])

    with caplog.at_level(logging.WARNING, logger="app.ingest.extraction"):
        report = run_ingest(
            db_session,
            gazette_api.client(),
            FakeEmbedder(DIM),
            [BETIM],
            date(2026, 11, 26),
            llm=llm,
        )

    first, second = db_session.scalars(select(Chunk).order_by(Chunk.ordem)).all()
    assert report.novos == 1
    assert report.licitacoes == 1
    assert db_session.scalars(select(Licitacao.chunk_id)).all() == [second.id]
    assert any(str(first.id) in r.getMessage() for r in caplog.records)
    assert all(first.texto[:40] not in r.getMessage() for r in caplog.records)


def test_a_failing_llm_leaves_no_partial_gazette(db_session, gazette_api):
    class DownLLM:
        def complete_json(self, system, user, schema):
            raise ConnectionError("provider unreachable")

    with pytest.raises(ConnectionError):
        run_ingest(
            db_session,
            gazette_api.client(),
            FakeEmbedder(DIM),
            [CONTAGEM],
            date(2026, 11, 25),
            llm=DownLLM(),
        )

    # Chunks and the gazette were rolled back together: the next run starts the gazette over.
    assert count(db_session, Diario) == 0
    assert count(db_session, Chunk) == 0
    assert count(db_session, Licitacao) == 0


# Neighbouring chunks overlap by 400 characters, so one notice can come back from both of them.


def run_two_chunk_gazette(db_session, gazette_api, first: str, second: str):
    gazette_api.txt_override[gazette_api.txt_url(BETIM, "2026-11-26")] = two_candidate_chunks_text()
    return run_ingest(
        db_session,
        gazette_api.client(),
        FakeEmbedder(DIM),
        [BETIM],
        date(2026, 11, 26),
        llm=FakeLLMClient([first, second]),
    )


def stored_licitacoes(session) -> list[Licitacao]:
    return list(session.scalars(select(Licitacao).order_by(Licitacao.id)))


def test_the_same_notice_from_two_neighbouring_chunks_is_stored_once(db_session, gazette_api):
    again = ITEM_PREGAO.replace('"12/2026"', '" 12/2026 "')  # the model may add stray spaces

    report = run_two_chunk_gazette(db_session, gazette_api, reply(ITEM_PREGAO), reply(again))

    first_chunk = db_session.scalars(select(Chunk).order_by(Chunk.ordem)).first()
    (row,) = stored_licitacoes(db_session)
    assert report.licitacoes == 1
    assert row.chunk_id == first_chunk.id  # the first occurrence is the one kept


def test_the_same_notice_twice_in_one_answer_is_stored_once(db_session, gazette_api):
    report = run_two_chunk_gazette(
        db_session, gazette_api, reply(ITEM_PREGAO, ITEM_PREGAO), NO_LICITACOES
    )

    assert report.licitacoes == 1
    assert len(stored_licitacoes(db_session)) == 1


def test_same_numero_with_a_different_modalidade_is_kept_as_two(db_session, gazette_api):
    dispensa = '{"modalidade": "dispensa", "numero": "12/2026", "objeto": "reforma"}'

    report = run_two_chunk_gazette(db_session, gazette_api, reply(ITEM_PREGAO), reply(dispensa))

    assert report.licitacoes == 2
    assert [r.modalidade for r in stored_licitacoes(db_session)] == ["pregao", "dispensa"]


def test_licitacoes_without_numero_are_never_merged(db_session, gazette_api):
    report = run_two_chunk_gazette(
        db_session, gazette_api, reply(ITEM_DISPENSA, ITEM_DISPENSA), reply(ITEM_DISPENSA)
    )

    assert report.licitacoes == 3
    assert len(stored_licitacoes(db_session)) == 3


def test_the_same_numero_in_two_different_gazettes_is_kept_in_both(db_session, gazette_api):
    llm = FakeLLMClient([reply(ITEM_PREGAO)] * 2)

    report = run_ingest(
        db_session, gazette_api.client(), FakeEmbedder(DIM), [BETIM], date(2026, 11, 25), llm=llm
    )

    # Betim has two gazettes with the same text: dedupe works inside one gazette only.
    assert report.novos == 2
    assert len(stored_licitacoes(db_session)) == 2
    assert len({r.diario_id for r in stored_licitacoes(db_session)}) == 2


def test_run_incremental_passes_the_llm_through(db_session, gazette_api):
    llm = FakeLLMClient([reply(ITEM_PREGAO)] * 2)

    report = run_incremental(
        db_session,
        gazette_api.client(),
        FakeEmbedder(DIM),
        [BETIM],
        default_desde=date(2026, 11, 25),
        janela_releitura_dias=7,
        llm=llm,
    )

    assert report.licitacoes == 2
    assert count(db_session, Licitacao) == 2


def test_report_addition_sums_licitacoes():
    total = IngestReport(licitacoes=2) + IngestReport(licitacoes=3)

    assert total.licitacoes == 5
