"""Requests per minute per signed-in student, so one account (or a script using its sign-in) cannot flood the API
and slow the site for everyone. The daily limits (limits.py) count paid calls per day; this counts requests per
minute, paid or free.

    busy   POST /v1/recommendations(/stream), /v1/chat(/stream), /v1/career-outlook/research: each keeps the
           server's single worker busy for a second or more       api.rate_limit.busy_per_minute   (default 20)
    all    every signed-in /v1 request, the busy ones included     api.rate_limit.all_per_minute    (default 120)

Over a limit: 429 with Retry-After (seconds) and a plain message; a refused request is not counted, so a student
who waits is served again. 0 = no limit of that kind. Counts live in memory in this process (one API process per
server), so a restart starts them again. Without sign-in (development) the caller's address is the key.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Callable

from campusyamu.core import settings

DEFAULTS = {"busy": 20, "all": 120}
WINDOW_SECONDS = 60.0


class RateLimiter:
    def __init__(self, limits: dict[str, int] | None = None, window: float = WINDOW_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.limits = dict(DEFAULTS if limits is None else limits)
        self.window = window
        self.clock = clock
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()
        self._last_sweep = clock()

    @classmethod
    def from_settings(cls) -> "RateLimiter":
        return cls({kind: int(settings.get(f"api.rate_limit.{kind}_per_minute", default) or 0)
                    for kind, default in DEFAULTS.items()})

    def hit(self, kind: str, key: str) -> int | None:
        """Count one request of this kind for this key. None = allowed; otherwise the whole seconds to wait."""

        limit = self.limits.get(kind) or 0
        if limit <= 0:
            return None
        now = self.clock()
        with self._lock:
            hits = self._hits.setdefault((kind, key), deque())
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= limit:
                return max(1, math.ceil(hits[0] + self.window - now))
            hits.append(now)
            self._sweep(now)
            return None

    def _sweep(self, now: float) -> None:
        """Forget keys idle for a whole window (at most once a window), so the table does not grow without end."""

        if now - self._last_sweep < self.window:
            return
        self._last_sweep = now
        for key in [k for k, hits in self._hits.items() if not hits or hits[-1] <= now - self.window]:
            del self._hits[key]
