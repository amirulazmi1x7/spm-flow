"""Login rate limit: at most MAX_FAILURES wrong passwords per email in WINDOW (design-notes §11).

Kept in memory: the API runs as one uvicorn process (see the Dockerfile), so every
login request sees the same counters. Counters are lost on restart, which is fine for
a basic limit. If the API ever runs several processes, move this to a database table.

Keyed by email, not IP: at the expo everyone shares one network, and behind the proxy
every request may come from the same address. The cost: anyone can lock a known
account for up to WINDOW by typing wrong passwords.
"""

import threading
import time
from collections import deque
from collections.abc import Callable

MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60


class LoginRateLimiter:
    def __init__(self, max_failures: int = MAX_FAILURES, window_seconds: float = WINDOW_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self.clock = clock
        self._failures: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        """The key's failures still inside the window (older ones are dropped). Hold the lock."""
        failures = self._failures.get(key)
        if failures is None:
            return deque()
        while failures and failures[0] <= now - self.window_seconds:
            failures.popleft()
        if not failures:
            del self._failures[key]
        return failures

    def is_locked(self, key: str) -> bool:
        with self._lock:
            return len(self._recent(key, self.clock())) >= self.max_failures

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = self.clock()
            self._recent(key, now)
            self._failures.setdefault(key, deque()).append(now)

    def clear(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def reset(self) -> None:
        """Forget every counter (tests)."""
        with self._lock:
            self._failures.clear()


login_limiter = LoginRateLimiter()
