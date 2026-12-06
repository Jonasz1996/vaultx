"""Limiet voor VaultX Sync per toestel (backlog 102): een verkeerd ingestelde plugin (interval van
een seconde, een lus) mag de server niet overspoelen. Per node in het geheugen, glijdend venster van
een minuut. Een overschrijding komt hoogstens om de tien minuten per toestel in de audit, zodat de
Obsidian-dialoog ze kan tonen."""

from __future__ import annotations

import math
import time
from collections import deque

WINDOW = 60.0
AUDIT_EVERY = 600.0


class DeviceLimiter:
    def __init__(self) -> None:
        self.hits: dict[str, deque[float]] = {}
        self.audited: dict[str, float] = {}

    def check(self, key: str, per_minute: int, now: float | None = None) -> int | None:
        """None = doorlaten; anders het aantal seconden tot er weer plaats is."""
        if per_minute <= 0:
            return None
        now = time.monotonic() if now is None else now
        q = self.hits.setdefault(key, deque())
        while q and q[0] <= now - WINDOW:
            q.popleft()
        if len(q) >= per_minute:
            return max(1, math.ceil(q[0] + WINDOW - now))
        q.append(now)
        if len(self.hits) > 10_000:  # oude toestellen vergeten
            self.hits = {k: v for k, v in self.hits.items() if v and v[-1] > now - WINDOW}
        return None

    def should_audit(self, key: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        last = self.audited.get(key)
        if last is not None and now - last < AUDIT_EVERY:
            return False
        self.audited[key] = now
        return True


limiter = DeviceLimiter()
