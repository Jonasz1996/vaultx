"""Backlog 221: gaat alles nog open wat VaultX met VAULTX_SECRET_KEY versleutelde?

Een handvol geheimen versleutelt VaultX zelf (AES-GCM met een sleutel afgeleid van VAULTX_SECRET_KEY, zie
:func:`app.core.security.seal_secret`). Na een nieuwe sleutel, een terugzetting met een andere env-file
of een node met een andere sleutel gaan die niet meer open. Deze controle probeert ze allemaal, toont en
wijzigt niets, en telt per soort hoeveel niet opengaan. Wat een andere sleutel wel overleeft (kluizen,
sessies, refresh tokens van de apps, herstelcodes) staat in docs/backup.md.

De contexten moeten dezelfde zijn als waar de geheimen bewaard worden; tests/test_secret_key_change.py
bewaart ze via de echte code en kijkt ze hier na.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import SealedSecretError, open_secret
from app.models import AppLogin, IntegrationSetting, LdapSetup, NpmConnection, User, VaultAccount, VaultSend


@dataclass(frozen=True, slots=True)
class Kind:
    key: str
    label: str
    fix: str
    query: Callable[[], Any]
    context: Callable[[Any], str]


KINDS: tuple[Kind, ...] = (
    Kind(
        "integraties",
        "Integraties",
        "vul ze opnieuw in bij Instellingen > Integraties",
        lambda: select(IntegrationSetting.key, IntegrationSetting.value_ciphertext),
        lambda key: f"integration:{key}",
    ),
    Kind(
        "npm",
        "NPM-koppelingen",
        "vul het wachtwoord opnieuw in bij de NPM-koppeling",
        lambda: select(NpmConnection.id, NpmConnection.secret_ciphertext),
        lambda key: f"npm:{key}",
    ),
    Kind(
        "automatische-login",
        "automatische login van apps",
        "haal die login weg en richt ze opnieuw in",
        lambda: select(AppLogin.id, AppLogin.client_secret_ciphertext),
        lambda key: f"app-login:{key}",
    ),
    Kind(
        "ldap-bind",
        "bindwachtwoord van de LDAP-outpost",
        "haal de LDAP-outpost weg en zet hem opnieuw op",
        lambda: select(LdapSetup.id, LdapSetup.bind_secret_ciphertext).where(
            func.length(LdapSetup.bind_secret_ciphertext) > 0
        ),
        lambda key: f"ldap-bind:{key}",
    ),
    Kind(
        "kluis-2fa",
        "authenticator-app van kluizen",
        "aanmelden met de herstelcode, of python -m app.cli reset-vault-2fa <e-mail>",
        lambda: select(VaultAccount.user_id, VaultAccount.totp_secret).where(
            VaultAccount.totp_secret.is_not(None)
        ),
        lambda key: f"vault-totp:{key}",
    ),
    Kind(
        "kluis-api-sleutel",
        "API-sleutels van kluizen (bw login --apikey)",
        "Vernieuwen in de webkluis",
        lambda: select(VaultAccount.user_id, VaultAccount.api_key).where(VaultAccount.api_key.is_not(None)),
        lambda key: f"vault-api-key:{key}",
    ),
    Kind(
        "login-2fa",
        "authenticator-app van VaultX-logins",
        "aanmelden met de herstelcode, of python -m app.cli reset-login-2fa <gebruiker>",
        lambda: select(User.id, User.login_totp_secret).where(User.login_totp_secret.is_not(None)),
        lambda key: f"login-totp:{key}",
    ),
)


@dataclass(slots=True)
class Tally:
    kind: Kind
    total: int = 0
    unreadable: int = 0


async def scan(db: AsyncSession, settings: Settings) -> list[Tally]:
    """Per soort: hoeveel geheimen er zijn en hoeveel niet opengaan. Toont nooit een waarde."""
    master = settings.secret_key.get_secret_value()
    out: list[Tally] = []
    for kind in KINDS:
        tally = Tally(kind)
        for key, sealed in (await db.execute(kind.query())).all():
            tally.total += 1
            try:
                open_secret(master, sealed, kind.context(key))
            except SealedSecretError:
                tally.unreadable += 1
        out.append(tally)
    return out


async def password_sends(db: AsyncSession) -> int:
    """Sends met een wachtwoord: dat staat als HMAC met een sleutel uit VAULTX_SECRET_KEY, en is niet
    na te kijken zonder het wachtwoord. Na een andere sleutel gaan ze niet meer open."""
    query = select(func.count()).select_from(VaultSend).where(VaultSend.password_hash.is_not(None))
    return int(await db.scalar(query) or 0)
