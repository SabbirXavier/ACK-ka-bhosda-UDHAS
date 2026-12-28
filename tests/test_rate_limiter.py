import time
import pytest

from core.rate_limiter import RateLimiter


def test_rate_limiter_initialization():
    limiter = RateLimiter(requests_per_second=5)

    assert limiter.interval == pytest.approx(0.2)


def test_invalid_rate_rejected():
    with pytest.raises(ValueError):
        RateLimiter(requests_per_second=0)


def test_retry_after_seconds():
    limiter = RateLimiter(max_backoff=60)

    limiter.notify_response(
        429,
        {"Retry-After": "3"}
    )

    assert limiter._blocked_until > time.monotonic()


def test_retry_after_case_insensitive():
    result = RateLimiter._get_retry_after(
        {"retry-after": "5"}
    )

    assert result == 5.0


def test_exponential_backoff():
    limiter = RateLimiter(max_backoff=60)

    limiter.notify_response(429)
    first_block = limiter._blocked_until

    limiter.notify_response(429)
    second_block = limiter._blocked_until

    assert second_block > first_block


def test_backoff_maximum():
    limiter = RateLimiter(max_backoff=10)

    limiter.notify_response(
        429,
        {"Retry-After": "100"}
    )

    remaining = limiter._blocked_until - time.monotonic()

    assert remaining <= 10
