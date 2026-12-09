import math
import threading
import time
from collections import deque
from fastapi import HTTPException, Request


class RateLimiter:
    """Fenêtre glissante en mémoire (par processus). Multi-workers : à déplacer dans Redis."""

    def __init__(self, clock=time.monotonic):
        self._h: dict[str, deque] = {}
        self._lock = threading.Lock()
        self._clock = clock

    def check(self, key: str, limit: int, window: float = 60.0) -> float:
        """0 si autorisé, sinon secondes à attendre."""
        now = self._clock()
        with self._lock:
            if len(self._h) > 10000:
                self._h = {k: q for k, q in self._h.items() if q and q[-1] > now - window}
            q = self._h.setdefault(key, deque())
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return max(1.0, q[0] + window - now)
            q.append(now)
            return 0.0

    def reset(self):
        with self._lock:
            self._h.clear()


limiter = RateLimiter()


def enforce(key: str, limit: int, window: float = 60.0):
    wait = limiter.check(key, limit, window)
    if wait:
        raise HTTPException(429, "Trop de requêtes, réessayez dans un instant",
                            headers={"Retry-After": str(math.ceil(wait))})


def client_ip(req: Request, trust_proxy: bool = False) -> str:
    if trust_proxy and (xff := req.headers.get("x-forwarded-for")):
        return xff.split(",")[0].strip()
    return req.client.host if req.client else "unknown"
