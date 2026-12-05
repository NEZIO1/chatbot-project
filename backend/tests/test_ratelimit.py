from app.ratelimit import SlidingWindowRateLimiter

LIMIT = 3


def hit_n(limiter, key, n, limit=LIMIT):
    return [limiter.hit(key, limit) for _ in range(n)]


def test_allows_up_to_the_limit_then_blocks(clock):
    limiter = SlidingWindowRateLimiter(clock=clock)

    results = hit_n(limiter, "a", LIMIT + 1)

    assert results[:LIMIT] == [None] * LIMIT
    assert results[LIMIT] is not None


def test_retry_after_is_the_time_until_the_oldest_hit_leaves_the_window(clock):
    limiter = SlidingWindowRateLimiter(window_s=60, clock=clock)
    limiter.hit("a", LIMIT)  # t = 0
    clock.advance(10)
    hit_n(limiter, "a", LIMIT - 1)  # t = 10

    retry_after = limiter.hit("a", LIMIT)  # t = 10, window is full

    # The oldest hit (t = 0) leaves the window at t = 60, which is 50 seconds from now.
    assert retry_after == 50


def test_a_blocked_attempt_does_not_extend_the_wait(clock):
    limiter = SlidingWindowRateLimiter(window_s=60, clock=clock)
    hit_n(limiter, "a", LIMIT)
    clock.advance(30)
    assert limiter.hit("a", LIMIT) == 30

    clock.advance(30)  # t = 60: the first three hits are exactly one window old

    assert limiter.hit("a", LIMIT) is None


def test_the_window_slides_instead_of_resetting_all_at_once(clock):
    limiter = SlidingWindowRateLimiter(window_s=60, clock=clock)
    limiter.hit("a", LIMIT)  # t = 0
    clock.advance(40)
    hit_n(limiter, "a", LIMIT - 1)  # t = 40
    assert limiter.hit("a", LIMIT) is not None

    clock.advance(21)  # t = 61: only the hit of t = 0 expired

    assert limiter.hit("a", LIMIT) is None  # one slot is free again
    assert limiter.hit("a", LIMIT) is not None  # and only one


def test_keys_have_independent_buckets(clock):
    limiter = SlidingWindowRateLimiter(clock=clock)
    hit_n(limiter, ("web", "mensagens"), LIMIT)

    assert limiter.hit(("web", "mensagens"), LIMIT) is not None
    assert limiter.hit(("web", "conversas"), LIMIT) is None
    assert limiter.hit(("evals", "mensagens"), LIMIT) is None


def test_the_limit_is_read_on_every_call(clock):
    limiter = SlidingWindowRateLimiter(clock=clock)
    hit_n(limiter, "a", 2, limit=5)

    assert limiter.hit("a", 2) is not None  # a lower limit applies at once
    assert limiter.hit("a", 5) is None


def test_a_limit_of_zero_blocks_everything(clock):
    limiter = SlidingWindowRateLimiter(window_s=60, clock=clock)

    assert limiter.hit("a", 0) == 60


def test_defaults_to_the_real_monotonic_clock():
    limiter = SlidingWindowRateLimiter()

    assert limiter.hit("a", 1) is None
    assert limiter.hit("a", 1) is not None
