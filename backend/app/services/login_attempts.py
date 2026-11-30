"""Foute aanmeldpogingen tellen per sleutel, in het geheugen van deze node.

Voor de LDAP-paden (testknop met een gebruiker, inloggen via LDAP): zonder deze rem is VaultX
een manier om wachtwoorden in Authentik te raden. Authentik telt zelf ook mee.
"""

from __future__ import annotations

import time
from collections import deque
from threading import Lock


class Attempts:
    def __init__(self) -> None:
        self._lock = Lock()
        self._fails: dict[str, deque[float]] = {}

    def blocked(self, keys: list[str], limit: int, window: float) -> bool:
        now = time.monotonic()
        with self._lock:
            for k in keys:
                q = self._fails.get(k)
                while q and now - q[0] > window:
                    q.popleft()
                if q and len(q) >= limit:
                    return True
        return False

    def fail(self, keys: list[str]) -> None:
        now = time.monotonic()
        with self._lock:
            for k in keys:
                self._fails.setdefault(k, deque(maxlen=100)).append(now)

    def clear(self, keys: list[str]) -> None:
        with self._lock:
            for k in keys:
                self._fails.pop(k, None)

    def reset(self) -> None:
        with self._lock:
            self._fails.clear()


# Testknop van de LDAP-outpost met een gewone gebruiker: 5 fouten per gebruiker per kwartier.
LDAP_TEST = Attempts()
LDAP_TEST_LIMIT = 5
LDAP_TEST_WINDOW = 15 * 60


# Token-endpoint van de kluis (wachtwoord, API-sleutel, Send): naast de blokkering per account ook
# een grens per IP-adres, tegen raden over veel accounts of Sends heen.
IDENTITY_IP = Attempts()
IDENTITY_IP_LIMIT = 30
IDENTITY_IP_WINDOW = 15 * 60
