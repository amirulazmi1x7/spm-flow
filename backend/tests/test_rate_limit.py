"""The login rate limiter on its own, with a fake clock."""

from app.auth.rate_limit import LoginRateLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def limiter(clock: FakeClock) -> LoginRateLimiter:
    return LoginRateLimiter(max_failures=3, window_seconds=60, clock=clock)


def test_locks_after_the_maximum_failures():
    limit = limiter(FakeClock())
    for _ in range(2):
        limit.record_failure("a@example.test")
    assert not limit.is_locked("a@example.test")
    limit.record_failure("a@example.test")
    assert limit.is_locked("a@example.test")


def test_other_keys_are_not_affected():
    limit = limiter(FakeClock())
    for _ in range(3):
        limit.record_failure("a@example.test")
    assert not limit.is_locked("b@example.test")


def test_unlocks_when_the_oldest_failure_leaves_the_window():
    clock = FakeClock()
    limit = limiter(clock)
    limit.record_failure("a@example.test")
    clock.now += 30
    limit.record_failure("a@example.test")
    limit.record_failure("a@example.test")
    assert limit.is_locked("a@example.test")
    clock.now += 30  # the first failure is now exactly 60 s old
    assert not limit.is_locked("a@example.test")


def test_clear_and_reset_forget_failures():
    limit = limiter(FakeClock())
    for _ in range(3):
        limit.record_failure("a@example.test")
        limit.record_failure("b@example.test")
    limit.clear("a@example.test")
    assert not limit.is_locked("a@example.test")
    assert limit.is_locked("b@example.test")
    limit.reset()
    assert not limit.is_locked("b@example.test")
