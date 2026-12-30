"""What every client with one token shares: Canvas limits requests per token, not
per connection. Each task has its own client (Canvas.clone), so its cancel and
its counts are its own; the pause after "slow down" and the number of requests
in the air at once belong here, for all of them together.
"""
from __future__ import annotations

from contextlib import contextmanager
import threading

from painter.config import DEFAULT_REQUESTS

CHECK_EVERY = 0.25                 # seconds between looks at "stop" while waiting a turn


class Allowance:
    def __init__(self, limit: int = DEFAULT_REQUESTS):
        self._turn = threading.Condition()
        self._limit = max(1, limit)
        self._busy = 0
        # When one thread is told to slow down, the others hold off until then
        # instead of hammering Canvas meanwhile.
        self._resume_at = 0.0
        self._owner: int | None = None     # the thread told so waits on its own

    @property
    def limit(self) -> int:
        return self._limit

    def set_limit(self, limit: int) -> None:
        """Requests already in the air finish; the next ones follow the new limit."""
        with self._turn:
            self._limit = max(1, limit)
            self._turn.notify_all()

    @contextmanager
    def request(self, check_stop=None):
        """Hold one of the places while a request is in the air. check_stop() is
        called while waiting for one, and may raise to give up."""
        with self._turn:
            while self._busy >= self._limit:
                if check_stop is not None:
                    check_stop()
                self._turn.wait(CHECK_EVERY)
            self._busy += 1
        try:
            yield
        finally:
            with self._turn:
                self._busy -= 1
                self._turn.notify()

    def hold_off(self, until: float) -> None:
        with self._turn:
            self._resume_at = max(self._resume_at, until)
            self._owner = threading.get_ident()

    def delay(self, now: float) -> float:
        """Seconds this thread should wait before its next request."""
        with self._turn:
            if self._owner == threading.get_ident():
                return 0.0
            return self._resume_at - now
