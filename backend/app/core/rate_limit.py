"""Lightweight in-memory per-IP sliding-window rate limiter."""

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request


class SlidingWindowRateLimiter:
    """Thread-safe per-IP sliding-window rate limiter."""

    def __init__(self, max_requests: int, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, request: Request) -> None:
        """Raise HTTP 429 if the client IP exceeds the configured rate."""
        client_ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        cutoff = now - self.window_seconds

        with self._lock:
            if len(self._hits) > 512:
                stale_ips = [ip for ip, q in self._hits.items() if not q or q[-1] <= cutoff]
                for ip in stale_ips:
                    del self._hits[ip]
            timestamps = self._hits[client_ip]
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if len(timestamps) >= self.max_requests:
                raise HTTPException(
                    status_code=429,
                    detail="Rate limit exceeded. Please wait a moment before trying again.",
                )
            timestamps.append(now)


review_rate_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=60)
ask_rate_limiter = SlidingWindowRateLimiter(max_requests=30, window_seconds=60)
