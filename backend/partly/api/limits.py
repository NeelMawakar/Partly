"""Per-client rate limiting for /api/*.

In-memory and per process: a backstop, not the real limit. On Vercel each function instance
keeps its own counts, so also configure a Vercel Firewall rate-limit rule for /api/*.
"""
from __future__ import annotations

import math
import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    max_keys = 10_000

    def __init__(self, limit: int, window: float = 60.0, clock=time.monotonic):
        self.limit, self.window, self.clock = limit, window, clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._last_sweep = clock()

    def check(self, key: str) -> float:
        """Record a hit for `key`. Returns 0 if allowed, else seconds until it would be."""
        now = self.clock()
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return hits[0] + self.window - now
            hits.append(now)
            # Forget idle clients so the table can't grow without bound. At most once per window:
            # under a flood of distinct clients a sweep on every request would itself be the DoS.
            if len(self._hits) > self.max_keys and now - self._last_sweep >= self.window:
                self._last_sweep = now
                for k in [k for k, v in self._hits.items() if not v or v[-1] <= now - self.window]:
                    del self._hits[k]
            return 0.0


def retry_after(seconds: float) -> str:
    return str(max(1, math.ceil(seconds)))
