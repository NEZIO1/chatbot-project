"""Fixtures shared by the ingestion tests: recorded API responses and one real, trimmed .txt."""

import copy
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.ingest.querido_diario import QueridoDiarioClient

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def contagem_txt() -> str:
    """A real Contagem gazette (2026-11-25), cut to ~22 KB: page 1 whole, then the top of 23 pages.

    It keeps 24 copies of the digital-signature paragraph that Contagem repeats on every page,
    which is what `clean_text` has to remove (its threshold is 20 repetitions).
    """
    return (FIXTURES_DIR / "contagem_2026-11-25_trimmed.txt").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def recorded_gazettes() -> dict[str, list[dict[str, Any]]]:
    """Gazette items recorded from GET /gazettes, keyed by IBGE code (two per city)."""
    recorded = {}
    for ibge in ("3118601", "3106705"):
        payload = json.loads((FIXTURES_DIR / f"gazettes_{ibge}.json").read_text(encoding="utf-8"))
        recorded[ibge] = payload["gazettes"]
    return recorded


class GazetteAPIStub:
    """In-memory stand-in for the Querido Diario API, used through httpx.MockTransport.

    It serves the recorded gazettes (filtering by city and dates, with size/offset paging, like the
    real endpoint) and the .txt files: the real trimmed text for Contagem, a short made-up text for
    Betim. Tests never touch the network.
    """

    betim_text = (
        "Prefeitura de Betim. Aviso de pregão eletrônico para aquisição de material escolar.\n\n"
        "Extrato de contrato referente ao processo administrativo em epígrafe."
    )

    def __init__(self, recorded: dict[str, list[dict[str, Any]]], contagem_txt: str) -> None:
        # Deep copy: tests edit the items, and the recorded fixture is shared by the whole session.
        self.items = copy.deepcopy([item for items in recorded.values() for item in items])
        self.contagem_txt = contagem_txt
        self.requests: list[httpx.Request] = []
        # txt_url -> status code to answer with instead of the text.
        self.txt_status: dict[str, int] = {}
        # IBGE code -> status code to answer GET /gazettes with, to simulate a city that fails.
        self.search_status: dict[str, int] = {}
        self.txt_override: dict[str, str] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/gazettes":
            return self._search(request)
        return self._download(request)

    def _search(self, request: httpx.Request) -> httpx.Response:
        params = request.url.params
        for ibge in params.get_list("territory_ids"):
            if ibge in self.search_status:
                return httpx.Response(self.search_status[ibge])
        selected = [
            item
            for item in self.items
            if item["territory_id"] in params.get_list("territory_ids")
            and item["date"] >= params.get("published_since", "0000-01-01")
            and item["date"] <= params.get("published_until", "9999-12-31")
        ]
        selected.sort(key=lambda item: item["date"])
        offset = int(params.get("offset", 0))
        size = int(params.get("size", 10))
        return httpx.Response(
            200,
            json={"total_gazettes": len(selected), "gazettes": selected[offset : offset + size]},
        )

    def _download(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url in self.txt_status:
            return httpx.Response(self.txt_status[url])
        if url in self.txt_override:
            return httpx.Response(200, content=self.txt_override[url].encode("utf-8"))
        assert url.endswith(".txt"), f"unexpected request: {url}"
        text = self.contagem_txt if "/3118601/" in url else self.betim_text
        return httpx.Response(200, content=text.encode("utf-8"))

    @property
    def txt_requests(self) -> list[str]:
        return [str(r.url) for r in self.requests if r.url.path.endswith(".txt")]

    def txt_url(self, ibge: str, day: str) -> str:
        (url,) = [
            i["txt_url"] for i in self.items if i["territory_id"] == ibge and i["date"] == day
        ]
        return url

    def client(self) -> QueridoDiarioClient:
        return QueridoDiarioClient(
            "https://api.example.test", transport=httpx.MockTransport(self), sleep=lambda s: None
        )


@pytest.fixture
def gazette_api(recorded_gazettes, contagem_txt) -> GazetteAPIStub:
    return GazetteAPIStub(recorded_gazettes, contagem_txt)
