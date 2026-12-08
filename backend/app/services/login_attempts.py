"""Foute aanmeldpogingen (of aanvragen) tellen per sleutel, in het geheugen van deze node.

Voor de LDAP-paden (testknop met een gebruiker, inloggen via LDAP): zonder deze rem is VaultX
een manier om wachtwoorden in Authentik te raden. Authentik telt zelf ook mee. Ook het token-endpoint
van de kluis (per IP) en, als snelheidsgrens, de prelogin van de Bitwarden-apps (backlog 148).

Een sleutel zonder poging in het grootste venster dat ooit gevraagd werd (minstens een uur)
verdwijnt bij een opruimbeurt, zodat het geheugen niet groeit met elk nieuw IP-adres.
"""

from __future__ import annotations

import time
from collections import deque
from threading import Lock


class Attempts:
    PRUNE_EVERY = 256
    """Om de hoeveel geregistreerde pogingen een opruimbeurt."""
    MIN_AGE = 3600.0
    """Een sleutel blijft minstens zo lang na zijn laatste poging (en minstens het grootste venster)."""
    MAX_KEYS = 50_000
    """Meer sleutels: de oudste gaan weg, ook als ze nog binnen het venster vallen."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._fails: dict[str, deque[float]] = {}
        self._calls = 0
        self._max_window = 0.0

    def __len__(self) -> int:
        return len(self._fails)

    def blocked(self, keys: list[str], limit: int, window: float) -> bool:
        now = time.monotonic()
        with self._lock:
            self._max_window = max(self._max_window, window)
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
            self._calls += 1
            if self._calls % self.PRUNE_EVERY == 0 or len(self._fails) > self.MAX_KEYS:
                self._prune(now)

    def allow(self, keys: list[str], limit: int, window: float) -> bool:
        """Snelheidsgrens: False als er al ``limit`` aanvragen in ``window`` seconden waren; anders
        telt deze aanvraag mee en is het True."""
        if self.blocked(keys, limit, window):
            return False
        self.fail(keys)
        return True

    def _prune(self, now: float) -> None:
        """Onder de lock: sleutels zonder recente poging weg, en hoogstens MAX_KEYS."""
        age = max(self.MIN_AGE, self._max_window)
        for k in [k for k, q in self._fails.items() if not q or now - q[-1] > age]:
            del self._fails[k]
        extra = len(self._fails) - self.MAX_KEYS
        if extra > 0:
            for k in sorted(self._fails, key=lambda k: self._fails[k][-1])[:extra]:
                del self._fails[k]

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


# Prelogin van de kluis (backlog 148, zoals Vaultwarden 1.37.3): zonder login te bevragen, dus een
# grens per IP-adres. Een app vraagt het één keer per aanmelding; 60 per minuut stoort dus niemand.
PRELOGIN_IP = Attempts()
PRELOGIN_IP_LIMIT = 60
PRELOGIN_IP_WINDOW = 60

# Inloggen met apparaat (backlog 194): aanvragen zonder token, per IP. Opnieuw versturen in de app is
# een nieuwe aanvraag; 10 per kwartier laat dat ruim toe.
AUTH_REQUEST_IP = Attempts()
AUTH_REQUEST_IP_LIMIT = 10
AUTH_REQUEST_IP_WINDOW = 15 * 60
# Het antwoord opvragen: de gsm-apps vragen elke 4 seconden, 15 minuten lang.
AUTH_RESPONSE_IP = Attempts()
AUTH_RESPONSE_IP_LIMIT = 120
AUTH_RESPONSE_IP_WINDOW = 60
