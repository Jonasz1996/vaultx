"""Equivalente domeinen, zoals Bitwarden (backlog 192, plugin ``domeinen``).

Een groep domeinen of IP-adressen geldt bij het invullen als één site: met de groep
``["example.com", "192.168.1.10"]`` stellen de Bitwarden-apps een item van
``https://vault.example.com`` ook voor op ``https://192.168.1.10``. De apps vergelijken het
hoofddomein (``example.com``) of het IP-adres; VaultX Invuller kent daarnaast ook volledige hostnamen
(``vault.example.com``) voor een strengere koppeling.

Bitwarden heeft ook een vaste lijst van grote sites (google.com = youtube.com, ...). Die levert VaultX
niet mee: ``globalEquivalentDomains`` is altijd leeg, en wat de apps daarover sturen
(``excludedGlobalEquivalentDomains``) wordt aanvaard en genegeerd.
"""

from __future__ import annotations

import ipaddress
import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins
from app.core.errors import VaultXError
from app.core.i18n import _
from app.models import VaultAccount
from app.services.audit import AuditService
from app.services.principal import Actor
from app.services.vault_push import PushType, publish

MAX_GROUPS = 100
MAX_PER_GROUP = 50
_LABEL = re.compile(r"^[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?$")


def normalize_entry(raw: str) -> str:
    """Eén domein of IP-adres zoals de apps het vergelijken: kleine letters, zonder schema, pad,
    poort of punt achteraan; internationale namen als punycode. Ongeldig = ValueError."""
    s = (raw or "").strip().lower()
    if not s:
        raise ValueError("leeg")
    if "://" in s:
        host = urlsplit(s).hostname or ""
    else:
        host = s.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
        if host.startswith("["):
            host = host[1 : host.find("]")] if "]" in host else ""
        elif host.count(":") == 1:
            host = host.split(":", 1)[0]
    host = host.rstrip(".")
    if not host or len(host) > 253:
        raise ValueError(_("no domain"))
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError(_("not a valid domain name")) from exc
    if not all(_LABEL.match(label) for label in host.split(".")):
        raise ValueError(_("not a valid domain name"))
    # Cijfers achteraan is geen domein maar een onvolledig IP-adres (bv. 192.168.1).
    if host.rsplit(".", 1)[-1].isdigit():
        raise ValueError(_("not a valid IP address"))
    return host


def normalize_groups(groups: list[list[str]] | None) -> list[list[str]]:
    """Groepen opschonen: dubbele en lege weg, minstens twee per groep, met een duidelijke fout."""
    out: list[list[str]] = []
    for n, group in enumerate(groups or [], start=1):
        seen: list[str] = []
        for raw in group or []:
            if not str(raw).strip():
                continue
            try:
                entry = normalize_entry(str(raw))
            except ValueError as exc:
                raise VaultXError(
                    _("Group {n}: '{value}' is {exc}", n=n, value=str(raw)[:80], exc=exc)
                ) from None
            if entry not in seen:
                seen.append(entry)
        if not seen:
            continue
        if len(seen) < 2:
            raise VaultXError(
                _("Group {n} has only one domain ({value}); a group has at least two", n=n, value=seen[0])
            )
        if len(seen) > MAX_PER_GROUP:
            raise VaultXError(
                _("Group {n} has more than {MAX_PER_GROUP} domains", n=n, MAX_PER_GROUP=MAX_PER_GROUP)
            )
        out.append(seen)
    if len(out) > MAX_GROUPS:
        raise VaultXError(_("At most {MAX_GROUPS} groups", MAX_GROUPS=MAX_GROUPS))
    return out


def groups_of(account: VaultAccount) -> list[list[str]]:
    """De groepen van dit account; leeg als de plugin uit staat (ze blijven wel bewaard)."""
    if not plugins.is_enabled("domeinen"):
        return []
    return [list(g) for g in account.equivalent_domains or [] if isinstance(g, list)]


def domains_json(account: VaultAccount) -> dict:
    """Zoals ``DomainsResponseModel`` van Bitwarden (in /api/sync en /api/settings/domains)."""
    return {"equivalentDomains": groups_of(account), "globalEquivalentDomains": [], "object": "domains"}


async def save_groups(
    db: AsyncSession,
    account: VaultAccount,
    groups: list[list[str]] | None,
    actor: Actor,
    *,
    now: datetime,
    context: str | None = None,
) -> list[list[str]]:
    """Bewaart de groepen. De apps horen het (SyncSettings) en halen ze bij de volgende sync op:
    daarom schuift de revisiedatum van het account op, zoals Bitwarden doet."""
    clean = normalize_groups(groups)
    if clean == (account.equivalent_domains or []):
        return clean
    before = len(account.equivalent_domains or [])
    account.equivalent_domains = clean or None
    account.revision_date = max(now, account.revision_date + timedelta(microseconds=1))
    await AuditService(db).record(
        "vault.domains.update",
        actor,
        target_type="vault",
        target_id=account.user_id,
        details={"groepen": len(clean), "voor": before, "domeinen": sum(len(g) for g in clean)},
    )
    await publish(
        db, account.user_id, PushType.SYNC_SETTINGS, revision=account.revision_date, context=context
    )
    await db.commit()
    return clean
