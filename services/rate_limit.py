"""Tiny in-memory rate limiter (per process)."""
import threading
import time
from collections import defaultdict, deque

_hits = defaultdict(deque)
_lock = threading.Lock()


def allow(key, limit, per_seconds):
    """Record a hit for `key`; False when it already had `limit` hits in the window."""
    now = time.monotonic()
    with _lock:
        hits = _hits[key]
        while hits and now - hits[0] > per_seconds:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True
