"""Meldingen via ntfy (plugin ``ntfy``, docs/ntfy.md).

Waarheen: NTFY_URL, NTFY_TOKEN en NTFY_TOPIC (zoals ClusterForge ze zet), VAULTX_NTFY_* of
Instellingen > Integraties > Meldingen (ntfy). Zonder token en zonder eigen topic-URL staat melden
uit, en zonder server ook (er is geen vaste server). Onder ClusterForge zet die NTFY_URL naar de
centrale ntfy; topic standaard ``vaultx``; het app-account ``app-vaultx`` mag enkel schrijven op
``vaultx`` en ``vaultx-*``.

Regels uit de ntfy-handleiding (8/12), voor elke melding:

- **standalone**: ntfy plat of geen token, dan werkt VaultX gewoon verder. Hoogstens 5 seconden,
  en nooit een request of achtergrondtaak laten falen op een melding (:func:`event`,
  :func:`problem` en :func:`resolved` gooien nooit). Wat niet weg kon, gaat in een wachtrij
  (``ntfy_outbox``) en wordt later opnieuw geprobeerd, hoogstens een dag lang;
- **prioriteit**: de vaste tabel van het centrale meldingsysteem (8/12), voor alle apps dezelfde:
  5 dienst plat/dataverlies, 4 degraded/back-up mislukt, 3 waarschuwing, 2 info, 1 gelukt/ruis.
  Lager dan de ingestelde minimale prioriteit gaat niet weg;
- **probleem-ID**: elke melding draagt een vaste ID (ntfy ``sequence_id``, ``vaultx-...``); *Opgelost*
  heeft dezelfde ID, zodat de gsm en het centrale overzicht in media de melding vervangen of sluiten.
  Herhalingen krijgen dezelfde ID (gebundeld) en tellen mee in de volgende melding;
- **rolverdeling**: VaultX meldt enkel eigen functionele zaken. Infra (dienst up/down, back-ups,
  certificaten van hosts, LDAP-outpost) meldt ClusterForge; dat staat in VaultX uit, tenzij
  ``VAULTX_NTFY_INFRA`` aan staat (VaultX zonder ClusterForge, standalone);
- **geen ruis**: dezelfde melding (dezelfde ``key``) hoogstens één keer per uur, over alle nodes
  heen (``ntfy_states``). Een probleem meldt VaultX één keer (en opnieuw als het erger wordt) en
  daarna één keer *Opgelost*;
- **Click**: elke melding opent de juiste pagina in VaultX;
- **geen geheimen of persoonsgegevens** in titel of tekst: meldingen staan 72 uur in de cache van
  ntfy en gaan via de gsm. De aanroepers zetten er enkel soort, aantallen en namen van apps of
  toestellen in; :func:`scrub` haalt e-mailadressen en tokens er voor de zekerheid nog uit.

De achtergrondtaak (:func:`run_scheduler`) probeert de wachtrij opnieuw en meldt de functionele
waarschuwingen van het dashboard (apps zonder Authentik, toegangsaanvragen, sync met media) als
probleem, met *Opgelost* zodra het weg is.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import re
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.background import Background
from app.core.config import Settings
from app.core.i18n import N_, _
from app.services import job_runs

log = logging.getLogger(__name__)

PLUGIN = "ntfy"
# Geen vaste server meer (publieke release): zonder NTFY_URL of Integraties > Meldingen staat melden uit.
DEFAULT_URL = ""
DEFAULT_TOPIC = "vaultx"
TIMEOUT = 5.0
REPEAT = timedelta(hours=1)
# De vaste prioriteitentabel van het centrale meldingsysteem (8/12), voor alle apps dezelfde.
PLAT, DEGRADED, WAARSCHUWING, INFO, GELUKT = 5, 4, 3, 2, 1
URGENT, HIGH, DEFAULT, LOW, MIN = PLAT, DEGRADED, WAARSCHUWING, INFO, GELUKT  # oude namen
PRIORITY_LABELS = {
    1: N_("success/noise"),
    2: N_("info"),
    3: N_("warning"),
    4: N_("degraded/backup failed"),
    5: N_("service down/data loss"),
}
# Opgelost: zichtbaar maar zonder geluid (ntfy 2), ook onder de minimale prioriteit.
RESOLVED_PRIORITY = INFO
ID_PREFIX = "vaultx"
HANDOVER = N_("VaultX no longer reports this: this is infrastructure, ClusterForge reports that.")
TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# Wachtrij: zolang na de vorige poging opnieuw proberen (daarna telkens het laatste), opgeven na een dag.
RETRY_AFTER = (
    timedelta(minutes=1),
    timedelta(minutes=2),
    timedelta(minutes=5),
    timedelta(minutes=15),
    timedelta(minutes=30),
    timedelta(hours=1),
)
GIVE_UP = timedelta(hours=24)
OUTBOX_MAX = 500

# Op de achtergrond (later()): dezelfde key binnen zoveel seconden op deze node meteen overslaan,
# zodat een golf foute logins geen golf databankwerk wordt. De database ontdubbelt per uur.
LOCAL_GUARD_SECONDS = 60.0

# Tests zetten hier een httpx.MockTransport.
TRANSPORT: httpx.AsyncBaseTransport | None = None


class NtfyError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# --- waarheen --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    base: str  # https://ntfy.example.org (zonder topic, zonder slash op het einde)
    topic: str
    token: str

    @property
    def topic_url(self) -> str:
        return f"{self.base}/{self.topic}"


def resolve_target(
    settings: Settings, *, url: str | None = None, token: str | None = None, topic: str | None = None
) -> Target:
    """Waar meldingen heen gaan. ``url``/``token``/``topic`` gaan voor op de instellingen (de
    testknop met wat in het formulier staat). Gooit NtfyError als melden uit staat of iets niet klopt.

    Zonder token staat melden uit ("leeg = melden uit"), behalve met een URL met een pad
    (``https://ntfy.sh/mijn-geheim-topic``): dat is een volledige topic-URL zolang er geen topic
    ingesteld is, zoals vroeger, en een open topic heeft geen token nodig."""
    raw = (url if url is not None else settings.ntfy_url) or ""
    raw = raw.strip().rstrip("/")
    if token is None:
        token = settings.ntfy_token.get_secret_value() if settings.ntfy_token else ""
    token = (token or "").strip()
    chosen = ((topic if topic is not None else settings.ntfy_topic) or "").strip()
    if not raw and not DEFAULT_URL:
        raise NtfyError(_("Notifications are off: no server (NTFY_URL or Integrations > Notifications)"))
    parts = urlsplit(raw or DEFAULT_URL)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise NtfyError(_("Invalid ntfy URL: use an address that starts with http:// or https://"))
    base = f"{parts.scheme}://{parts.netloc}"
    path = parts.path.rstrip("/")
    if not token and not path:
        raise NtfyError(_("Notifications are off: no token (NTFY_TOKEN or Integrations > Notifications)"))
    if path and not chosen:
        prefix, _unused, chosen = path.rpartition("/")
        base += prefix
    else:
        base += path
    chosen = chosen or DEFAULT_TOPIC
    if not TOPIC_RE.match(chosen):
        raise NtfyError(
            _("Invalid topic '{value}': only letters, digits, - and _ (at most 64)", value=chosen[:64])
        )
    return Target(base, chosen, token)


def target(settings: Settings) -> Target | None:
    try:
        return resolve_target(settings)
    except NtfyError:
        return None


def plugin_on(settings: Settings) -> bool:
    from app import plugins

    return plugins.is_enabled(PLUGIN, settings)


def active(settings: Settings) -> bool:
    """Plugin aan en ingesteld (token, of een eigen topic-URL)."""
    try:
        return plugin_on(settings) and target(settings) is not None
    except Exception:  # noqa: BLE001 - nooit falen op een melding
        return False


def wanted(settings: Settings, priority: int) -> bool:
    """Gaat een melding met deze prioriteit nu weg? (plugin aan, ingesteld, niet te laag)"""
    return priority >= settings.ntfy_min_priority and active(settings)


# --- de melding zelf -------------------------------------------------------------------------


@dataclass(frozen=True)
class Message:
    title: str
    text: str
    priority: int = DEFAULT
    tags: tuple[str, ...] = ()
    click: str | None = None
    id: str | None = None  # probleem-ID (ntfy sequence_id)

    def as_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "message": self.text,
            "priority": self.priority,
            "tags": list(self.tags),
            "click": self.click,
            "id": self.id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Message:
        return cls(
            str(data.get("title") or "VaultX"),
            str(data.get("message") or ""),
            int(data.get("priority") or DEFAULT),
            tuple(str(t) for t in data.get("tags") or ()),
            data.get("click"),
            data.get("id"),
        )


_ID_CHARS = re.compile(r"[^A-Za-z0-9_-]+")


def _slug(part: str) -> str:
    return _ID_CHARS.sub("-", part).strip("-").lower()


def problem_id(key: str, *, bundle: bool = False) -> str:
    """Vaste probleem-ID voor ``key``: ``vaultx-<soort>-<hash>``, geldig als ntfy ``sequence_id``
    (letters, cijfers, - en _, hoogstens 64). Dezelfde key geeft altijd dezelfde ID, ook na een
    herstart of op een andere node; *Opgelost* gebruikt hem ook. Zonder persoonsgegevens: enkel de
    soort is leesbaar. ``bundle``: één ID per soort (gebeurtenissen: herhalingen vanaf andere adressen
    of toestellen vervangen elkaar op de gsm in plaats van op te stapelen)."""
    parts = key.split(":")
    kind = parts[0]
    if kind == "dashboard" and len(parts) > 1:
        kind = f"{parts[0]}-{parts[1]}"
    kind = _slug(kind)[:32] or "melding"
    if bundle:
        return f"{ID_PREFIX}-{kind}"
    return f"{ID_PREFIX}-{kind}-{hashed(key)[:12]}"


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_ASSIGNED = re.compile(
    r"(?i)\b(token|secret|password|wachtwoord|api[_-]?key|passphrase|wachtzin)(\s*[:=]\s*)[^\s,;]+"
)
_BEARER = re.compile(r"(?i)\bbearer\s+[^\s,;]+")
_LONG = re.compile(r"[A-Za-z0-9_+=-]{32,}")


def scrub(text: str) -> str:
    """Voor de zekerheid: e-mailadressen, tokens en lange willekeurige reeksen eruit."""
    text = _EMAIL.sub("[email address]", text)
    text = _ASSIGNED.sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", text)
    text = _BEARER.sub("Bearer [redacted]", text)
    return _LONG.sub("[redacted]", text)


def click_url(settings: Settings, click: str | None) -> str | None:
    if not click:
        return None
    if click.startswith(("https://", "http://")):
        return click
    if click.startswith("/"):
        return settings.public_url.rstrip("/") + click
    return None


def _payload(settings: Settings, t: Target, msg: Message) -> dict[str, Any]:
    body: dict[str, Any] = {
        "topic": t.topic,
        # A constant title (N_) is translated here, in the language of the installation; a text that
        # was translated when the notification was made stays as it is.
        "title": scrub(_(msg.title))[:250],
        "message": scrub(_(msg.text))[:4000],
        "priority": min(URGENT, max(MIN, int(msg.priority))),
    }
    if msg.id:
        body["sequence_id"] = msg.id  # ntfy >= 2.16: vervangt/sluit de melding met dezelfde ID
    if msg.tags:
        body["tags"] = [str(tag)[:40] for tag in msg.tags[:5]]
    link = click_url(settings, msg.click)
    if link:
        body["click"] = link
    return body


async def send(
    settings: Settings,
    msg: Message,
    *,
    to: Target | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Eén melding versturen (JSON naar de ntfy-server, zo blijven é en ë heel). Gooit NtfyError;
    hoogstens TIMEOUT seconden in totaal. Het token komt nooit in een foutmelding of log."""
    t = to or resolve_target(settings)
    headers = {"Authorization": f"Bearer {t.token}"} if t.token else {}
    try:
        async with asyncio.timeout(TIMEOUT):
            async with httpx.AsyncClient(timeout=TIMEOUT, transport=transport or TRANSPORT) as client:
                r = await client.post(f"{t.base}/", json=_payload(settings, t, msg), headers=headers)
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise NtfyError(
            _(
                "No connection with {topic_url} (timeout after {TIMEOUT} s)",
                topic_url=t.topic_url,
                TIMEOUT=f"{TIMEOUT:g}",
            )
        ) from exc
    except httpx.HTTPError as exc:
        raise NtfyError(
            _("No connection with {topic_url} ({name__})", topic_url=t.topic_url, name__=type(exc).__name__)
        ) from exc
    if r.status_code in (401, 403):
        raise NtfyError(
            _(
                "ntfy refuses ({status_code}): token invalid or not allowed to write to topic '{topic}'",
                status_code=r.status_code,
                topic=t.topic,
            )
        )
    if r.status_code == 429:
        raise NtfyError(_("ntfy refuses (429): too many notifications, VaultX tries again later"))
    if r.status_code >= 400:
        raise NtfyError(_("ntfy answered {status_code}", status_code=r.status_code))


async def _deliver(settings: Settings, msg: Message) -> bool:
    """Versturen; lukt het niet, dan in de wachtrij. Gooit nooit."""
    t = target(settings)
    if t is None:
        return False
    try:
        await send(settings, msg, to=t)
        return True
    except NtfyError as exc:
        log.warning("ntfy notification '%s' not sent: %s", msg.title[:80], exc.message)
        await _enqueue(msg, exc.message)
    except Exception as exc:  # noqa: BLE001
        log.warning("ntfy notification '%s' not sent: %s", msg.title[:80], type(exc).__name__)
        await _enqueue(msg, type(exc).__name__)
    return False


# --- ontdubbelen (ntfy_states) ---------------------------------------------------------------


def hashed(*parts: object) -> str:
    """Korte hash voor een key (bv. van een IP-adres): wel ontdubbelen, niets leesbaars bewaren."""
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


async def _with_state(key: str, decide: Callable[[Any, datetime], Any], *, create: bool = True) -> Any:
    """De rij van ``key`` vergrendelen (en aanmaken als ``create``), ``decide(rij, nu)`` laten beslissen
    en bewaren. Twee nodes tegelijk wachten op elkaar, zodat er maar één verstuurt."""
    from sqlalchemy import select
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.core.db import get_sessionmaker
    from app.models import NtfyState

    if len(key) > 200:  # bv. een lange certificaatnaam: kort maar uniek
        key = f"{key[:150]}:{hashed(key)}"
    now = datetime.now(UTC)
    async with get_sessionmaker()() as db:
        async with db.begin():
            if create:
                await db.execute(
                    pg_insert(NtfyState)
                    .values(
                        key=key,
                        open=False,
                        notified=False,
                        priority=DEFAULT,
                        title="",
                        suppressed=0,
                        updated_at=now,
                    )
                    .on_conflict_do_nothing(index_elements=["key"])
                )
            row = await db.scalar(select(NtfyState).where(NtfyState.key == key).with_for_update())
            if row is None:
                return None
            result = decide(row, now)
            row.updated_at = now
        return result


def _due(row: Any, now: datetime) -> bool:
    return row.last_sent_at is None or now - row.last_sent_at >= REPEAT


async def event(
    settings: Settings,
    key: str,
    title: str,
    text: str,
    *,
    priority: int = DEFAULT,
    tags: tuple[str, ...] = (),
    click: str | None = None,
) -> bool:
    """Een gebeurtenis (login van buitenaf, nieuw toestel, account vergrendeld). Dezelfde ``key``
    hoogstens één keer per uur; de volgende melding zegt hoe vaak het intussen nog gebeurde. De
    probleem-ID is er één per soort (gebundeld), zodat herhalingen elkaar vervangen.
    True als de melding weg is. Gooit nooit."""
    try:
        if not wanted(settings, priority):
            return False

        def decide(row: Any, now: datetime) -> int | None:
            if not _due(row, now):
                row.suppressed += 1
                return None
            extra, row.suppressed = row.suppressed, 0
            row.last_sent_at, row.priority, row.title, row.click = now, priority, title[:200], click
            return extra

        extra = await _with_state(key, decide)
        if extra is None:
            return False
        if extra:
            text += _("\nSince the previous notification this happened {extra}× more.", extra=extra)
        pid = problem_id(key, bundle=True)
        return await _deliver(settings, Message(title, text, priority, (*tags, "melding"), click, pid))
    except Exception as exc:  # noqa: BLE001 - nooit falen op een melding
        log.warning("ntfy notification '%s' skipped: %s", title[:80], type(exc).__name__)
        return False


async def problem(
    settings: Settings,
    key: str,
    title: str,
    text: str,
    *,
    priority: int = HIGH,
    tags: tuple[str, ...] = ("warning",),
    click: str | None = None,
    renotify: bool = False,
) -> bool:
    """Een probleem dat weer kan verdwijnen (back-up mislukt, outpost plat). Mag zo vaak als je wil
    aangeroepen worden: de eerste keer een melding, daarna enkel nog als het erger wordt (hogere
    prioriteit), en nooit vaker dan één keer per uur. ``renotify``: de beller weet zelf dat er iets
    nieuws te melden is (bv. een volgende herinnering), ook bij dezelfde prioriteit. :func:`resolved`
    meldt *Opgelost*. Gooit nooit."""
    try:
        if not wanted(settings, priority):
            return False

        def decide(row: Any, now: datetime) -> tuple[str | None] | None:
            if row.open and row.notified:
                if (priority <= row.priority and not renotify) or not _due(row, now):
                    return None  # al gemeld en niet erger
            else:
                if not row.open:
                    row.open, row.notified = True, False
                if not _due(row, now):  # net opgelost en meteen terug: wacht het uur af
                    return None
            row.notified, row.last_sent_at = True, now
            row.priority, row.title, row.click = priority, title[:200], click or row.click
            return (row.click,)

        found = await _with_state(key, decide)
        if found is None:
            return False
        pid = problem_id(key)
        text = _("{text}\nProblem ID: {pid}", text=text, pid=pid)
        return await _deliver(settings, Message(title, text, priority, (*tags, "probleem"), found[0], pid))
    except Exception as exc:  # noqa: BLE001
        log.warning("ntfy notification '%s' skipped: %s", title[:80], type(exc).__name__)
        return False


async def resolved(
    settings: Settings, key: str, text: str | None = None, *, click: str | None = None
) -> bool:
    """Het probleem van ``key`` is weg. Enkel als er een melding over ging, volgt één *Opgelost*
    (ook onder de minimale prioriteit: wie het probleem kreeg, krijgt ook het einde). Gooit nooit."""
    try:
        if not active(settings):
            return False

        def decide(row: Any, now: datetime) -> tuple[str, int, str | None] | None:
            if not row.open:
                return None
            row.open = False
            if not row.notified:
                return None
            row.notified, row.last_sent_at = False, now
            return row.title, row.priority, row.click

        found = await _with_state(key, decide, create=False)
        if found is None:
            return False
        title, _priority, old_click = found
        pid = problem_id(key)
        msg = Message(
            # De titel is bewaard zoals de beller ze gaf (vaak een N_()-constante, Engels): eerst vertalen.
            _("Resolved: {title}", title=_(title)),
            _("{value}\nProblem ID: {pid}", value=text or _("The problem is gone."), pid=pid),
            RESOLVED_PRIORITY,
            ("white_check_mark", "opgelost"),
            click or old_click,
            pid,
        )
        return await _deliver(settings, msg)
    except Exception as exc:  # noqa: BLE001
        log.warning("ntfy notification 'resolved' skipped: %s", type(exc).__name__)
        return False


# --- op de achtergrond, vanuit een request ---------------------------------------------------

_background = Background("ntfy")
_recent: dict[str, float] = {}


def later(
    settings: Settings,
    key: str,
    title: str,
    text: str,
    *,
    priority: int = DEFAULT,
    tags: tuple[str, ...] = (),
    click: str | None = None,
) -> None:
    """:func:`event` op de achtergrond: voor code midden in een request of transactie. De request
    wacht nooit op ntfy. Doet niets als melden uit staat."""
    try:
        if not wanted(settings, priority):
            return
        now = time.monotonic()
        if now - _recent.get(key, float("-inf")) < LOCAL_GUARD_SECONDS:
            return
        if len(_recent) > 1000:
            for k, at in list(_recent.items()):
                if now - at >= LOCAL_GUARD_SECONDS:
                    del _recent[k]
        _recent[key] = now
        asyncio.get_running_loop()  # zonder loop: overslaan, hieronder gelogd
        _background.spawn(event(settings, key, title, text, priority=priority, tags=tags, click=click))
    except Exception as exc:  # noqa: BLE001
        log.warning("ntfy notification '%s' skipped: %s", title[:80], type(exc).__name__)


# Volledige exports (backlog 137): soort -> (titel, wat, auditfilter voor de Click-link).
EXPORTS: dict[str, tuple[str, str, str]] = {
    "configs": (N_("Whole Configs vault exported"), N_("the whole Configs vault"), "vault.config.export"),
    "notities": (N_("All notes exported"), N_("all notes"), "vault.note.export"),
    "noodkit": (
        N_("Emergency kit created"),
        N_("an emergency kit (the whole vault, encrypted)"),
        "vault.export",
    ),
    "kluis": (N_("Vault exported"), N_("the whole vault"), "vault.export"),
}


def export_done(settings: Settings, kind: str, user_id: object, amount: str) -> None:
    """Een volledige export, zoals de browser ze meldt: een struikeldraad als iemand anders een
    sessie gebruikt. Zonder naam of inhoud (ntfy-regel); wie en vanwaar staat in de auditlog. Per
    account en soort hoogstens één keer per uur. Doet niets als het uit staat; gooit nooit."""
    try:
        if not settings.ntfy_exports or kind not in EXPORTS:
            return
        title, what, action = EXPORTS[kind]
        later(
            settings,
            f"export-{kind}:{user_id}",
            title,
            _(
                (
                    "Someone exported {what} ({amount}) in the browser. Wasn't that you? Sign out all "
                    "sessions and change your password. Who and from where is in the audit log."
                ),
                what=what,
                amount=amount,
            ),
            priority=WAARSCHUWING,
            tags=("warning", "outbox_tray"),
            click=f"/audit?action={action}",
        )
    except Exception as exc:  # noqa: BLE001 - nooit falen op een melding
        log.warning("ntfy notification about an export skipped: %s", type(exc).__name__)


def in_background(work: Coroutine[Any, Any, Any]) -> None:
    """Een :func:`problem` of :func:`resolved` op de achtergrond, voor code in een request: de
    request wacht nooit op ntfy. Gooit nooit."""
    try:
        asyncio.get_running_loop()  # zonder loop: overslaan, hieronder gelogd
        _background.spawn(work)
    except Exception as exc:  # noqa: BLE001
        work.close()
        log.warning("ntfy notification skipped: %s", type(exc).__name__)


async def drain() -> None:
    """Wachten tot de meldingen op de achtergrond weg zijn (tests, afsluiten); zie
    :class:`~app.core.background.Background`."""
    await _background.drain()


def reset() -> None:
    """Voor tests: de bescherming per node vergeten."""
    _recent.clear()


# --- wachtrij (ntfy_outbox) ------------------------------------------------------------------


async def _enqueue(msg: Message, error: str) -> None:
    from sqlalchemy import func, select

    from app.core.db import get_sessionmaker
    from app.models import NtfyOutbox

    try:
        async with get_sessionmaker()() as db:
            waiting = await db.scalar(select(func.count()).select_from(NtfyOutbox))
            if (waiting or 0) >= OUTBOX_MAX:
                log.warning("ntfy queue full (%s): notification '%s' dropped", waiting, msg.title[:80])
                return
            now = datetime.now(UTC)
            db.add(
                NtfyOutbox(
                    payload=msg.as_dict(),
                    attempts=1,
                    created_at=now,
                    next_attempt_at=now + RETRY_AFTER[0],
                    last_error=error[:300],
                )
            )
            await db.commit()
    except Exception as exc:  # noqa: BLE001
        log.warning("ntfy notification not queued: %s", type(exc).__name__)


def _delayed(msg: Message, created_at: datetime, now: datetime) -> Message:
    if now - created_at < timedelta(minutes=2):
        return msg
    when = created_at.astimezone().strftime("%d/%m %H:%M")
    return Message(
        msg.title,
        _("{text}\n(Delayed: actually from {when}.)", text=msg.text, when=when),
        msg.priority,
        msg.tags,
        msg.click,
        msg.id,
    )


async def flush_outbox(settings: Settings, *, limit: int = 50) -> int:
    """Wachtende meldingen opnieuw proberen, oudste eerst. Lukt er één niet, dan stopt de ronde
    (ntfy is nog plat). Twee nodes tegelijk nemen nooit dezelfde rij (SKIP LOCKED)."""
    from sqlalchemy import select

    from app.core.db import get_sessionmaker
    from app.models import NtfyOutbox

    t = target(settings)
    if t is None or not active(settings):
        return 0
    sent = 0
    now = datetime.now(UTC)
    async with get_sessionmaker()() as db:
        rows = (
            await db.scalars(
                select(NtfyOutbox)
                .where(NtfyOutbox.next_attempt_at <= now)
                .order_by(NtfyOutbox.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for row in rows:
            msg = Message.from_dict(row.payload)
            if now - row.created_at > GIVE_UP:
                log.warning("ntfy notification '%s' given up after %s attempts", msg.title[:80], row.attempts)
                await db.delete(row)
                continue
            try:
                await send(settings, _delayed(msg, row.created_at, now), to=t)
            except NtfyError as exc:
                row.attempts += 1
                row.last_error = exc.message[:300]
                row.next_attempt_at = now + RETRY_AFTER[min(row.attempts - 1, len(RETRY_AFTER) - 1)]
                break
            await db.delete(row)
            sent += 1
        await db.commit()
    return sent


async def outbox_status() -> dict[str, Any]:
    """Voor doctor en Integraties: hoeveel wachten er, sinds wanneer, laatste fout."""
    from sqlalchemy import func, select

    from app.core.db import get_sessionmaker
    from app.models import NtfyOutbox

    async with get_sessionmaker()() as db:
        count, oldest = (
            await db.execute(select(func.count(), func.min(NtfyOutbox.created_at)).select_from(NtfyOutbox))
        ).one()
        last_error = await db.scalar(
            select(NtfyOutbox.last_error).order_by(NtfyOutbox.next_attempt_at.desc()).limit(1)
        )
    return {"waiting": int(count or 0), "oldest": oldest, "last_error": last_error}


# --- dashboardwaarschuwingen als problemen ---------------------------------------------------

WATCH_EVERY = 5 * 60
WATCH_LOCK_KEY = 7_302_450  # pg_try_advisory_xact_lock: één node tegelijk

# Soort waarschuwing (DashboardWarning.kind) -> plugin waar ze bij hoort, titel, prioriteit.
# Enkel wat VaultX zelf doet (Authentik voor apps zetten via NPM, toegangsaanvragen, sync met media).
KINDS: dict[str, tuple[str | None, str, int]] = {
    "host_drift": ("npm", N_("App no longer behind Authentik"), DEGRADED),
    "host_unprotected": ("npm", N_("App reachable without Authentik"), DEGRADED),
    "access_request": ("authentik", N_("Access request waiting"), WAARSCHUWING),
    "media_sync": ("media-sync", N_("Sync with media: attention"), DEGRADED),
    # Infra: meldt ClusterForge (rolverdeling 8/12). Enkel met VAULTX_NTFY_INFRA (zonder ClusterForge).
    "ldap_outpost": ("ldap", N_("LDAP outpost doesn't answer"), DEGRADED),
    "certificate_expiring": ("npm", N_("Certificate expires"), WAARSCHUWING),
    "config_export": ("config-backup", N_("Nightly config export failed"), DEGRADED),
    "nodes": (None, N_("Nodes run different versions"), WAARSCHUWING),
    "clock": (None, N_("Clock of a node is off"), WAARSCHUWING),
}
OTHER_HOST = ("npm", N_("App not reachable"), DEGRADED)  # host_error, host_unreachable, ...
# Infra-meldingen: dienst up/down, back-ups, certificaten van hosts, de LDAP-outpost. Die meldt
# ClusterForge naar het kanaal van de app; VaultX dupliceert ze niet.
INFRA_KINDS = frozenset({"ldap_outpost", "certificate_expiring", "config_export", "nodes", "clock"})
FUNCTIONAL_HOST_KINDS = frozenset({"host_drift", "host_unprotected"})
# Die meldt de dagelijkse controle van de SSO-plugins zelf, per toestel (en certificate_expiring het
# verloopoverzicht, als die plugin aan staat).
SKIP_KINDS = frozenset({"sso_plugins"})


def infra_on(settings: Settings) -> bool:
    """Meldt VaultX ook infra (enkel zonder ClusterForge, VAULTX_NTFY_INFRA / Integraties)?"""
    return bool(getattr(settings, "ntfy_infra", False))


def is_infra(kind: str) -> bool:
    """Dashboardwaarschuwing die bij ClusterForge hoort (dienst plat, certificaat, back-up, outpost)."""
    return kind in INFRA_KINDS or (kind.startswith("host_") and kind not in FUNCTIONAL_HOST_KINDS)


def dashboard_key(kind: str, ref: object) -> str:
    return f"dashboard:{kind}:{ref}"


MEDIA_KEY = dashboard_key("media_sync", "media")
BACKUP_KEY = "backup:verify-backup"


async def watch_round(settings: Settings) -> dict[str, int]:
    """De waarschuwingen van het dashboard (instantiebeheerder) als problemen melden, en wat weg is
    als *Opgelost*. Waarschuwingen van een plugin die uit staat, tellen niet."""
    from sqlalchemy import select, text

    from app import plugins
    from app.core.db import get_sessionmaker
    from app.models import NtfyState
    from app.services.audit_query import AuditQueryService

    if not active(settings):
        return {}
    async with get_sessionmaker()() as db:
        if not await db.scalar(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": WATCH_LOCK_KEY}):
            return {}
        warnings = await AuditQueryService(db).instance_warnings()
        open_keys = set(
            (
                await db.scalars(
                    select(NtfyState.key).where(NtfyState.open.is_(True), NtfyState.key.like("dashboard:%"))
                )
            ).all()
        )
        skipped = set(SKIP_KINDS)
        if plugins.is_enabled("verloopoverzicht", settings):
            skipped.add("certificate_expiring")  # dat meldt het verloopoverzicht, met 30/7/1 dagen
        infra = infra_on(settings)
        current: dict[str, tuple[str, str, int, str | None]] = {}
        for w in warnings:
            if w.kind in skipped or (not infra and is_infra(w.kind)):
                continue
            plugin, title, priority = KINDS.get(w.kind) or (
                OTHER_HOST if w.kind.startswith("host_") else (None, _("Attention"), DEFAULT)
            )
            if plugin and not plugins.is_enabled(plugin, settings):
                continue
            key = dashboard_key(w.kind, w.ref or w.organization_id or "-")
            current.setdefault(key, (title, w.message, priority, w.link))
        opened = closed = 0
        for key, (title, message, priority, link) in current.items():
            if await problem(settings, key, title, message, priority=priority, click=link or "/"):
                opened += 1
        for key in sorted(open_keys - current.keys()):
            kind = key.split(":")[1]
            if kind in skipped:
                continue  # een ander meldt dit nu: niet als opgelost melden
            # Infra die nog openstond van voor de rolverdeling: één keer sluiten, met wie het nu meldt.
            text = _(HANDOVER) if not infra and is_infra(kind) else None
            if await resolved(settings, key, text):
                closed += 1
        await db.commit()
    return {"warnings": len(current), "sent": opened, "resolved": closed}


async def run_scheduler(settings: Settings) -> None:
    from app import plugins
    from app.services import integrations

    await asyncio.sleep(60)  # laat de app eerst opstarten
    last_watch = float("-inf")
    while True:
        try:
            await integrations.refresh(settings)
            if not await plugins.skip_round(PLUGIN, settings) and target(settings) is not None:
                async with job_runs.track("ntfy"):
                    await flush_outbox(settings)
                    if time.monotonic() - last_watch >= WATCH_EVERY:
                        last_watch = time.monotonic()
                        await watch_round(settings)
        except Exception as exc:  # noqa: BLE001
            log.warning("ntfy round failed: %s", type(exc).__name__)
        await asyncio.sleep(60)


def start_scheduler(settings: Settings) -> asyncio.Task:
    return asyncio.create_task(run_scheduler(settings), name="ntfy")


async def stop_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
