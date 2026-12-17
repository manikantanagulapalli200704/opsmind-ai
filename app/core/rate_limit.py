"""Lightweight in-memory sliding-window API rate limiter."""

from collections import deque
from threading import Lock
import time
from typing import Deque, Dict, Tuple


class SlidingWindowRateLimiter:
    """Thread-safe per-(client_key, bucket) sliding-window rate limiter."""

    def __init__(self, window_seconds: float = 60.0) -> None:
        self._window = window_seconds
        self._lock = Lock()
        self._buckets: Dict[Tuple[str, str], Deque[float]] = {}

    def check_and_record(self, client_key: str, bucket: str, limit: int) -> Tuple[bool, int]:
        """Return (allowed, retry_after_seconds). limit <= 0 disables limiting."""
        if limit <= 0:
            return True, 0

        now = time.monotonic()
        cutoff = now - self._window
        key = (client_key, bucket)

        with self._lock:
            dq = self._buckets.setdefault(key, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                retry_after = max(1, int(self._window - (now - dq[0])) + 1)
                return False, retry_after
            dq.append(now)
            return True, 0
