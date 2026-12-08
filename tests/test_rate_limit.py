"""Rate limiting behavior on query entrypoints."""

from __future__ import annotations

from noema.api.rate_limit import RateLimiter


def test_limiter_disabled_when_zero() -> None:
    limiter = RateLimiter(per_minute=0)
    assert all(limiter.allow("u") for _ in range(100))


def test_limiter_sliding_window() -> None:
    limiter = RateLimiter(per_minute=2)
    assert limiter.allow("u", now=1.0)
    assert limiter.allow("u", now=2.0)
    assert not limiter.allow("u", now=3.0)
    # 窗口滑过后重新放行
    assert limiter.allow("u", now=61.0)


def test_limiter_per_user_isolation() -> None:
    limiter = RateLimiter(per_minute=1)
    assert limiter.allow("a", now=1.0)
    assert not limiter.allow("a", now=2.0)
    assert limiter.allow("b", now=2.0)
