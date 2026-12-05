"""HTTP client for the Querido Diario public API (Open Knowledge Brasil).

Facts checked against https://api.queridodiario.org.br/openapi.json on 2026-12-05
(see spec, section 2):

- Base URL is `https://api.queridodiario.org.br`. The old `api.queridodiario.ok.org.br` fails TLS.
- `GET /gazettes` filters: `territory_ids` (repeatable, 7-digit IBGE code), `published_since` and
  `published_until` (both inclusive, `YYYY-MM-DD`), `sort_by` (`relevance` default,
  `ascending_date`, `descending_date`).
- Pagination is `size` (default 10) plus `offset` (default 0). There is no page number and no
  cursor. The docs state no maximum for `size`: in practice it works up to 10000 and 10001 answers
  HTTP 500. `offset` has the same ceiling (offset 10000 answers HTTP 500, OpenSearch's default
  `max_result_window`). Responses carry `total_gazettes`, the size of the whole result set.
  This client asks for 100 per page, which is a few hundred KB at most.
- The text of a gazette is at the `txt_url` of each item, which still points to the old
  `data.queridodiario.ok.org.br` host (it answers HTTP 200). It is requested exactly as returned.
"""

import logging
import time
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import PurePosixPath
from types import TracebackType
from typing import Any, Self
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

logger = logging.getLogger(__name__)

# Results past this position are not reachable (the API answers HTTP 500).
MAX_RESULT_WINDOW = 10_000


class QueridoDiarioError(Exception):
    """The API could not be reached or answered something unusable. The message names the URL."""


class Gazette(BaseModel):
    """One item of `GET /gazettes`, reduced to the fields the ingestion uses."""

    # populate_by_name: the PDF URL arrives as `url` but is better named `url_pdf` in our code.
    model_config = ConfigDict(frozen=True, populate_by_name=True)

    territory_id: str
    date: date
    edition: str | None = None
    is_extra_edition: bool | None = None
    url_pdf: str = Field(validation_alias="url")
    # Null for gazettes whose text was not extracted; those cannot be ingested.
    txt_url: str | None = None

    @property
    def hash(self) -> str | None:
        """Natural key of the gazette: the `.txt` file name without extension."""
        if self.txt_url is None:
            return None
        return PurePosixPath(urlparse(self.txt_url).path).stem


class _GazettePage(BaseModel):
    total_gazettes: int
    gazettes: list[Gazette]


class QueridoDiarioClient:
    """Synchronous client with retries.

    Network errors and HTTP 5xx are retried up to `max_attempts` times in total, waiting
    `backoff_s`, then twice that, and so on, between attempts. HTTP 4xx fails right away, since
    repeating the same request would not change the answer. When the attempts run out,
    `QueridoDiarioError` is raised and the URL is logged.

    `sleep` and `transport` exist so tests can run without waiting and without a network.
    """

    def __init__(
        self,
        base_url: str,
        *,
        page_size: int = 100,
        max_attempts: int = 3,
        backoff_s: float = 1.0,
        timeout_s: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._http = httpx.Client(base_url=base_url, timeout=timeout_s, transport=transport)
        self._page_size = page_size
        self._max_attempts = max_attempts
        self._backoff_s = backoff_s
        self._sleep = sleep

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def iter_gazettes(
        self, territory_id: str, published_since: date, published_until: date | None = None
    ) -> Iterator[Gazette]:
        """Gazettes of one city published in the date range, oldest first, fetched page by page.

        Oldest first means that if the run dies half way, what was processed is a contiguous
        prefix of the range, so the next incremental run resumes without leaving a gap.
        """
        offset = 0
        while True:
            params: dict[str, Any] = {
                "territory_ids": territory_id,
                "published_since": published_since.isoformat(),
                "size": self._page_size,
                "offset": offset,
                "sort_by": "ascending_date",
            }
            if published_until is not None:
                params["published_until"] = published_until.isoformat()
            response = self._get("/gazettes", params)
            try:
                page = _GazettePage.model_validate_json(response.content)
            except ValidationError as exc:
                raise QueridoDiarioError(
                    f"Unexpected response from {response.request.url}: {exc.error_count()} "
                    "validation error(s)"
                ) from exc

            yield from page.gazettes
            offset += len(page.gazettes)
            if not page.gazettes or offset >= page.total_gazettes:
                return
            if offset >= MAX_RESULT_WINDOW:
                raise QueridoDiarioError(
                    f"More than {MAX_RESULT_WINDOW} gazettes in the range for city {territory_id}: "
                    "the API cannot page that far. Use a narrower date range."
                )

    def fetch_text(self, gazette: Gazette) -> str:
        """Download the plain text of a gazette from its `txt_url`, untouched."""
        if gazette.txt_url is None:
            raise ValueError("gazette has no txt_url")
        response = self._get(gazette.txt_url)
        # Decode explicitly: the server may omit the charset and the files are UTF-8.
        return response.content.decode("utf-8", errors="replace")

    def _get(self, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        """GET with retries. `url` may be relative to the base URL or absolute (txt_url)."""
        request = self._http.build_request("GET", url, params=params)
        failure = ""
        for attempt in range(1, self._max_attempts + 1):
            try:
                response = self._http.send(request)
            except httpx.TransportError as exc:
                failure = f"{type(exc).__name__}: {exc}"
            else:
                if response.status_code < 500:
                    if response.is_error:
                        raise QueridoDiarioError(f"HTTP {response.status_code} from {request.url}")
                    return response
                failure = f"HTTP {response.status_code}"

            if attempt < self._max_attempts:
                delay = self._backoff_s * 2 ** (attempt - 1)
                logger.warning(
                    "Querido Diario request failed (%s), attempt %d/%d, retrying in %.1fs: %s",
                    failure,
                    attempt,
                    self._max_attempts,
                    delay,
                    request.url,
                )
                self._sleep(delay)

        logger.error(
            "Querido Diario request failed after %d attempts (%s): %s",
            self._max_attempts,
            failure,
            request.url,
        )
        raise QueridoDiarioError(
            f"{failure} from {request.url} after {self._max_attempts} attempts"
        )
