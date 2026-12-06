import threading

import pytest

from app.llm.vertex_embeddings import TokenPacer, estimate_tokens


class FakeClock:
    """A clock that only moves when the pacer sleeps, so the schedule is exact."""

    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_pacer(tokens_per_minute: int = 600) -> tuple[TokenPacer, FakeClock]:
    clock = FakeClock()
    return TokenPacer(tokens_per_minute, clock=clock, sleep=clock.sleep), clock


def test_the_first_request_goes_at_once():
    pacer, clock = make_pacer()

    pacer.reserve(100)

    assert clock.sleeps == []


def test_requests_are_spread_so_the_rate_never_passes_the_quota():
    pacer, clock = make_pacer(tokens_per_minute=600)  # 10 tokens per second

    for _ in range(4):
        pacer.reserve(100)  # each one "uses" 10 seconds of quota

    assert clock.sleeps == [10.0, 10.0, 10.0]


def test_time_already_passed_counts_as_quota_available():
    pacer, clock = make_pacer(tokens_per_minute=600)
    pacer.reserve(100)

    clock.now += 25.0  # the caller was busy elsewhere for longer than the 10 s it owed
    pacer.reserve(100)

    assert clock.sleeps == []


def test_settling_with_more_real_tokens_pushes_the_next_request_later():
    pacer, clock = make_pacer(tokens_per_minute=600)
    pacer.reserve(100)

    pacer.settle(estimated=100, actual=300)  # the text cost 200 tokens more than estimated
    pacer.reserve(100)

    assert clock.sleeps == [30.0]


def test_settling_with_fewer_real_tokens_lets_the_next_request_go_sooner():
    pacer, clock = make_pacer(tokens_per_minute=600)
    pacer.reserve(100)

    pacer.settle(estimated=100, actual=40)
    pacer.reserve(100)

    assert clock.sleeps == [pytest.approx(4.0)]


def test_concurrent_reservations_never_share_a_slot():
    clock = FakeClock()
    lock = threading.Lock()
    waits: list[float] = []

    def record(seconds: float) -> None:
        with lock:
            waits.append(seconds)  # the clock stays still: each wait is measured from the same now

    pacer = TokenPacer(600, clock=clock, sleep=record)
    threads = [threading.Thread(target=pacer.reserve, args=(100,)) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(waits) == [10.0, 20.0, 30.0, 40.0]


def test_an_invalid_quota_is_rejected():
    with pytest.raises(ValueError):
        TokenPacer(0)


@pytest.mark.parametrize(
    ("text", "expected"),
    [("", 1), ("a", 1), ("x" * 25, 10), ("x" * 3200, 1280)],
)
def test_the_estimate_assumes_dense_text(text, expected):
    # Gazette text measured 1.5 to 3 characters per token on gemini-embedding-001 (tables, numbers,
    # CNPJs). 2.5 is the middle; `settle` corrects each estimate with the real count.
    assert estimate_tokens(text) == expected
