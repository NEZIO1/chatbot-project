import copy
import logging
from datetime import date

import httpx
import pytest

from app.ingest.querido_diario import Gazette, QueridoDiarioClient, QueridoDiarioError

CONTAGEM = "3118601"
BETIM = "3106705"
BASE_URL = "https://api.example.test"
PAGE_URL = BASE_URL + "/gazettes"


class SleepRecorder:
    """Stands in for time.sleep, so retry tests are instant."""

    def __init__(self) -> None:
        self.delays: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def make_client(handler, sleep=None, **kwargs) -> QueridoDiarioClient:
    return QueridoDiarioClient(
        BASE_URL,
        transport=httpx.MockTransport(handler),
        sleep=sleep or SleepRecorder(),
        **kwargs,
    )


def gazette_page(items: list[dict], total: int | None = None) -> httpx.Response:
    return httpx.Response(
        200, json={"total_gazettes": len(items) if total is None else total, "gazettes": items}
    )


def numbered_items(template: dict, count: int) -> list[dict]:
    """`count` distinct gazettes derived from a recorded one (distinct txt_url and date)."""
    items = []
    for i in range(count):
        item = copy.deepcopy(template)
        item["date"] = f"2026-10-{i + 1:02d}"
        item["txt_url"] = f"https://data.example.test/{item['territory_id']}/file{i}.txt"
        items.append(item)
    return items


def test_parses_a_recorded_response(recorded_gazettes):
    items = recorded_gazettes[CONTAGEM]
    client = make_client(lambda request: gazette_page(items))

    gazettes = list(client.iter_gazettes(CONTAGEM, date(2026, 11, 25)))

    assert len(gazettes) == 2
    first = gazettes[0]
    assert first == Gazette(
        territory_id="3118601",
        date=date(2026, 11, 25),
        edition="6418",
        is_extra_edition=False,
        url_pdf=(
            "https://data.queridodiario.ok.org.br/3118601/2026-11-25/"
            "271856e769bc516b6772f5184383c55dbe0a9609.pdf"
        ),
        txt_url=(
            "https://data.queridodiario.ok.org.br/3118601/2026-11-25/"
            "271856e769bc516b6772f5184383c55dbe0a9609.txt"
        ),
    )
    # The hash is the .txt file name without extension (spec, section 6).
    assert first.hash == "271856e769bc516b6772f5184383c55dbe0a9609"


def test_sends_the_documented_query_parameters(recorded_gazettes):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return gazette_page(recorded_gazettes[BETIM])

    client = make_client(handler, page_size=100)

    list(client.iter_gazettes(BETIM, date(2026, 11, 25), date(2026, 11, 30)))

    assert len(seen) == 1
    assert seen[0].url.path == "/gazettes"
    params = dict(seen[0].url.params)
    assert params == {
        "territory_ids": BETIM,
        "published_since": "2026-11-25",
        "published_until": "2026-11-30",
        "size": "100",
        "offset": "0",
        # Oldest first: a failed run leaves a contiguous prefix stored, as `ingest run` assumes.
        "sort_by": "ascending_date",
    }


def test_omits_published_until_when_not_given(recorded_gazettes):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return gazette_page(recorded_gazettes[BETIM])

    list(make_client(handler).iter_gazettes(BETIM, date(2026, 11, 25)))

    assert "published_until" not in seen[0].url.params


def test_paginates_with_offset_until_total_is_reached(recorded_gazettes):
    items = numbered_items(recorded_gazettes[CONTAGEM][0], 5)
    offsets: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params["offset"])
        size = int(request.url.params["size"])
        offsets.append(offset)
        return gazette_page(items[offset : offset + size], total=len(items))

    client = make_client(handler, page_size=2)

    gazettes = list(client.iter_gazettes(CONTAGEM, date(2026, 10, 1)))

    assert [g.date.day for g in gazettes] == [1, 2, 3, 4, 5]
    assert offsets == [0, 2, 4]


def test_stops_on_an_empty_page_even_if_total_says_more(recorded_gazettes):
    items = numbered_items(recorded_gazettes[CONTAGEM][0], 2)
    offsets: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params["offset"])
        offsets.append(offset)
        return gazette_page(items[offset:], total=99)

    gazettes = list(make_client(handler, page_size=2).iter_gazettes(CONTAGEM, date(2026, 10, 1)))

    assert len(gazettes) == 2
    assert offsets == [0, 2]


def test_empty_result():
    client = make_client(lambda request: gazette_page([]))

    assert list(client.iter_gazettes(CONTAGEM, date(2026, 12, 31))) == []


def test_gazette_without_txt_url_has_no_hash(recorded_gazettes):
    item = copy.deepcopy(recorded_gazettes[CONTAGEM][0])
    item["txt_url"] = None
    item["edition"] = None
    item["is_extra_edition"] = None
    client = make_client(lambda request: gazette_page([item]))

    (gazette,) = client.iter_gazettes(CONTAGEM, date(2026, 11, 25))

    assert gazette.txt_url is None
    assert gazette.hash is None


def test_unexpected_payload_raises_a_clear_error():
    client = make_client(lambda request: httpx.Response(200, json={"detail": "nope"}))

    with pytest.raises(QueridoDiarioError, match="Unexpected response"):
        list(client.iter_gazettes(CONTAGEM, date(2026, 11, 25)))


def test_fetch_text_uses_the_txt_url_exactly_as_returned(recorded_gazettes, contagem_txt):
    (gazette, _) = (
        Gazette.model_validate(item) for item in recorded_gazettes[CONTAGEM]
    )  # parsed straight from the recorded JSON
    requested: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url)
        return httpx.Response(200, content=contagem_txt.encode("utf-8"))

    text = make_client(handler).fetch_text(gazette)

    # The txt_url points to the old data.queridodiario.ok.org.br host and must not be rewritten.
    assert [str(url) for url in requested] == [gazette.txt_url]
    assert requested[0].host == "data.queridodiario.ok.org.br"
    assert text == contagem_txt


def test_fetch_text_decodes_utf8_even_without_charset_header():
    gazette = Gazette(
        territory_id=CONTAGEM,
        date=date(2026, 11, 25),
        url_pdf="https://data.example.test/a.pdf",
        txt_url="https://data.example.test/a.txt",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content="Prefeitura de Contagem – licitação".encode(),
            headers={"content-type": "text/plain"},
        )

    assert make_client(handler).fetch_text(gazette) == "Prefeitura de Contagem – licitação"


def test_fetch_text_requires_a_txt_url():
    gazette = Gazette(
        territory_id=CONTAGEM,
        date=date(2026, 11, 25),
        url_pdf="https://data.example.test/a.pdf",
        txt_url=None,
    )

    with pytest.raises(ValueError, match="txt_url"):
        make_client(lambda request: httpx.Response(200)).fetch_text(gazette)


# --- retries -------------------------------------------------------------------------------------


def test_retries_on_5xx_with_growing_backoff_and_then_succeeds(recorded_gazettes):
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(503)
        return gazette_page(recorded_gazettes[CONTAGEM])

    sleep = SleepRecorder()
    client = make_client(handler, sleep=sleep)

    gazettes = list(client.iter_gazettes(CONTAGEM, date(2026, 11, 25)))

    assert len(gazettes) == 2
    assert calls == 3
    assert sleep.delays == [1.0, 2.0]  # grows, and nothing really slept


def test_retries_on_network_errors():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("connection refused")
        return httpx.Response(200, content=b"texto")

    sleep = SleepRecorder()
    gazette = Gazette(
        territory_id=CONTAGEM,
        date=date(2026, 11, 25),
        url_pdf="https://data.example.test/a.pdf",
        txt_url="https://data.example.test/a.txt",
    )

    assert make_client(handler, sleep=sleep).fetch_text(gazette) == "texto"
    assert calls == 2
    assert sleep.delays == [1.0]


def test_gives_up_after_three_attempts_and_logs_the_url(caplog):
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(502)

    sleep = SleepRecorder()
    client = make_client(handler, sleep=sleep)

    with caplog.at_level(logging.ERROR, logger="app.ingest.querido_diario"):
        with pytest.raises(QueridoDiarioError) as excinfo:
            list(client.iter_gazettes(CONTAGEM, date(2026, 11, 25)))

    assert calls == 3
    assert sleep.delays == [1.0, 2.0]  # no wait after the last attempt
    assert PAGE_URL in str(excinfo.value)
    assert "HTTP 502" in str(excinfo.value)
    assert any(PAGE_URL in record.getMessage() for record in caplog.records)


def test_does_not_retry_client_errors():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404)

    sleep = SleepRecorder()
    client = make_client(handler, sleep=sleep)

    with pytest.raises(QueridoDiarioError, match="HTTP 404"):
        list(client.iter_gazettes(CONTAGEM, date(2026, 11, 25)))

    assert calls == 1
    assert sleep.delays == []


def test_text_download_failure_names_the_txt_url(caplog):
    gazette = Gazette(
        territory_id=CONTAGEM,
        date=date(2026, 11, 25),
        url_pdf="https://data.example.test/a.pdf",
        txt_url="https://data.example.test/a.txt",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with caplog.at_level(logging.ERROR, logger="app.ingest.querido_diario"):
        with pytest.raises(QueridoDiarioError, match=r"https://data\.example\.test/a\.txt"):
            make_client(handler).fetch_text(gazette)

    assert any("https://data.example.test/a.txt" in r.getMessage() for r in caplog.records)
