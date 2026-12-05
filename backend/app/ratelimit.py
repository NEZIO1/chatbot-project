"""In-memory rate limit per client and route (spec, section 4, "Limites").

Sliding window log: the limiter remembers when each recent request happened and allows a new one
only while fewer than `limit` happened in the last `window_s` seconds. A fixed window (counter
reset every minute) would allow `2 * limit` requests around the reset; the sliding window never
does.

State lives in the process, so with N instances the real limit is N times higher. The spec accepts
that for the MVP (at most 2 Cloud Run instances).
"""

import math
import threading
import time
from collections import deque
from collections.abc import Callable, Hashable
from typing import Annotated

from fastapi import Depends, Request

from app.auth import require_client
from app.config import Settings, get_settings
from app.db.models import ApiClient
from app.errors import ProblemError


class SlidingWindowRateLimiter:
    """Allows `limit` hits per `window_s` seconds for each key.

    `clock` returns seconds on a monotonic scale. It is injected so tests move time by hand
    instead of sleeping. The default (`time.monotonic`) never goes backwards, unlike the wall
    clock, which NTP can adjust.
    """

    def __init__(self, window_s: float = 60.0, clock: Callable[[], float] = time.monotonic) -> None:
        self._window_s = window_s
        self._clock = clock
        self._hits: dict[Hashable, deque[float]] = {}
        # Sync endpoints run in a thread pool, so two requests can reach `hit` at once.
        self._lock = threading.Lock()

    def hit(self, key: Hashable, limit: int) -> float | None:
        """Record a request for `key`.

        Returns None when it is allowed, or the seconds to wait before the next try when the
        limit is reached. A refused request is not recorded, so insisting does not extend the wait.
        `limit` is an argument (not a constructor setting) so a settings change applies at once.
        """
        with self._lock:
            now = self._clock()
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self._window_s:
                hits.popleft()
            if len(hits) < limit:
                hits.append(now)
                return None
            if not hits:  # limit <= 0: nothing to wait for, so wait a whole window
                return self._window_s
            return hits[0] + self._window_s - now


def rate_limited(route: str) -> Callable[..., None]:
    """Dependency factory: `dependencies=[Depends(rate_limited("name"))]` limits one route.

    Each route name has its own bucket per client, and every bucket allows
    `Settings.rate_limit_por_minuto` requests per minute. Requests count when they pass
    authentication, whatever their outcome, so invalid ones cannot be repeated for free. A request
    without a valid key is answered 401 before this runs, and no bucket exists to charge.
    """

    def check(
        request: Request,
        client: Annotated[ApiClient, Depends(require_client)],
        settings: Annotated[Settings, Depends(get_settings)],
    ) -> None:
        limiter: SlidingWindowRateLimiter = request.app.state.rate_limiter
        wait = limiter.hit((client.id, route), settings.rate_limit_por_minuto)
        if wait is None:
            return
        # Retry-After is a whole number of seconds (RFC 9110); round up so the client never
        # retries a moment too early.
        seconds = max(1, math.ceil(wait))
        unit = "segundo" if seconds == 1 else "segundos"
        raise ProblemError(
            429,
            f"Muitas requisições em pouco tempo. Tente novamente em {seconds} {unit}.",
            headers={"Retry-After": str(seconds)},
        )

    return check
