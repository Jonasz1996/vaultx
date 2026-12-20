"""Sync met media: een versleutelde, alleen-lezen snapshot van kluizen en notities op een tweede plek.

Waarom: is VaultX kapot, dan blijft media draaien. Daar open je de snapshot in de viewer (alleen
lezen, in de browser ontsleuteld), en een nieuwe VaultX kan hem terugzetten.

Wat erin zit: de rijen van de kluis zoals ze in de database staan (gebruikers, organisaties,
teams, lidmaatschappen, kluisaccounts, mappen, items met versies en bijlagen, gedeelde kluizen,
notities met versies en bijlagen, noodtoegang, beveiligingssleutels). De inhoud is al end-to-end
versleuteld met de sleutels van de gebruikers: de server (en dus ook deze snapshot) kan niets
lezen zonder master password. Sends en aangemelde apparaten zitten er bewust niet in.

Bovenop die kluisversleuteling gaat de hele snapshot door AES-256-GCM met een sleutel uit de
wachtzin (PBKDF2-SHA256, 600 000 iteraties), zodat media enkel een ondoorzichtige blob ziet:

    VXSNAP1\\n<kop als JSON>\\n<AES-GCM(gzip(JSON))>

De kop (aanmaakdatum, instantie, schema, grootte; geen geheimen) is de additional data van
AES-GCM: wie hem wijzigt, breekt de ontsleuteling.

Media bewaart de blobs en de viewer; het protocol staat in docs/media-sync.md.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import enum
import gzip
import hashlib
import json
import logging
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from sqlalchemy import LargeBinary, func, select, text
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.sqltypes import Date, DateTime, Enum, Uuid

from app import __version__
from app.core.config import Settings
from app.core.errors import InvalidOperationError
from app.core.i18n import _
from app.models import Base
from app.services import job_runs

log = logging.getLogger(__name__)

MAGIC = b"VXSNAP1\n"
FORMAT = "vaultx-snapshot"
KDF_ITERATIONS = 600_000
API = "/api/vaultx-sync/v1"
LOCK_KEY = 7_302_412  # pg_advisory_xact_lock: één node maakt de geplande snapshot
TIMEOUT = httpx.Timeout(60.0, connect=10.0)

# Volgorde = volgorde van terugzetten (eerst waar anderen naar verwijzen).
TABLES: tuple[str, ...] = (
    "users",
    "organizations",
    "teams",
    "memberships",
    "vault_accounts",
    "webauthn_credentials",
    "vault_folders",
    "vault_orgs",
    "vault_org_keys",
    "vault_collections",
    "vault_collection_access",
    "vault_ciphers",
    "vault_cipher_versions",
    "vault_attachments",
    "vault_cipher_collections",
    "vault_notes",
    "vault_note_versions",
    "vault_note_files",
    "vault_config_files",
    "vault_config_versions",
    "vault_emergency_access",
)

VIEWER = Path(__file__).resolve().parent.parent / "static" / "media_viewer.html"
ARGON2 = Path(__file__).resolve().parent.parent / "static" / "vendor" / "hash-wasm-argon2.umd.min.js"
# Zelfde Markdown als Notities (backlog 96); gebouwd met `npm run viewer-md` in frontend/.
MARKDOWN = Path(__file__).resolve().parent.parent / "static" / "vendor" / "vaultx-markdown.iife.js"


class MediaSyncError(InvalidOperationError):
    pass


# --------------------------------------------------------------------------- rijen <-> JSON


def _encode(value: Any) -> Any:
    if isinstance(value, bytes | bytearray | memoryview):
        return {"$b64": base64.b64encode(bytes(value)).decode()}
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, enum.Enum):
        return value.value
    return value


def _decode(column: Any, value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, dict) and set(value) == {"$b64"}:
        return base64.b64decode(value["$b64"])
    t = column.type
    if isinstance(t, Uuid):
        return uuid.UUID(value)
    if isinstance(t, DateTime):
        return datetime.fromisoformat(value)
    if isinstance(t, Date):
        return date.fromisoformat(value)
    if isinstance(t, Enum) and t.enum_class is not None:
        return t.enum_class(value)
    if isinstance(t, LargeBinary) and isinstance(value, str):
        return base64.b64decode(value)
    return value


def _schema_head() -> str:
    from app.services.doctor import migration_heads

    return ",".join(sorted(migration_heads()))


async def build_payload(db: AsyncSession, settings: Settings) -> dict[str, Any]:
    tables: dict[str, list[dict[str, Any]]] = {}
    for name in TABLES:
        table = Base.metadata.tables[name]
        rows = (await db.execute(select(table))).mappings().all()
        tables[name] = [{k: _encode(v) for k, v in row.items()} for row in rows]
    return {
        "format": FORMAT,
        "version": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "instance": settings.public_url,
        "vaultx_version": __version__,
        "schema": _schema_head(),
        "tables": tables,
    }


# --------------------------------------------------------------------------- envelop


def _key(passphrase: str, salt: bytes, iterations: int) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations)
    return kdf.derive(passphrase.encode())


def seal(payload: dict[str, Any], passphrase: str) -> tuple[bytes, dict[str, Any]]:
    if len(passphrase) < 12:
        raise MediaSyncError(_("The passphrase for media must have at least 12 characters"))
    plain = gzip.compress(json.dumps(payload, separators=(",", ":")).encode(), mtime=0)
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    counts = {k: len(v) for k, v in payload["tables"].items()}
    header = {
        "format": FORMAT,
        "version": 1,
        "created_at": payload["created_at"],
        "instance": payload["instance"],
        "vaultx_version": payload["vaultx_version"],
        "schema": payload["schema"],
        "users": counts.get("vault_accounts", 0),
        "items": counts.get("vault_ciphers", 0),
        "notes": counts.get("vault_notes", 0),
        "kdf": {
            "name": "PBKDF2-SHA256",
            "iterations": KDF_ITERATIONS,
            "salt": base64.b64encode(salt).decode(),
        },
        "cipher": {"name": "AES-256-GCM", "nonce": base64.b64encode(nonce).decode()},
    }
    head = json.dumps(header, separators=(",", ":")).encode()
    ct = AESGCM(_key(passphrase, salt, KDF_ITERATIONS)).encrypt(nonce, plain, head)
    return MAGIC + head + b"\n" + ct, header


def read_header(blob: bytes) -> tuple[dict[str, Any], bytes, bytes]:
    if not blob.startswith(MAGIC):
        raise MediaSyncError(_("No VaultX snapshot"))
    rest = blob[len(MAGIC) :]
    nl = rest.find(b"\n")
    if nl < 0:
        raise MediaSyncError("Beschadigde snapshot")
    head = rest[:nl]
    return json.loads(head), head, rest[nl + 1 :]


def describe(blob: bytes) -> dict[str, Any]:
    """De onversleutelde kop van een snapshot, zonder wachtzin: om de juiste te kiezen vóór
    het terugzetten. Met ``schema_ok``: past het databaseschema bij deze VaultX?"""
    header, _unused, _unused = read_header(blob)
    if header.get("format") != FORMAT:
        raise MediaSyncError(_("Unknown snapshot format"))
    keys = ("created_at", "instance", "vaultx_version", "schema", "users", "items", "notes")
    out: dict[str, Any] = {k: header.get(k) for k in keys}
    out["size"] = len(blob)
    out["current_schema"] = _schema_head()
    out["schema_ok"] = header.get("schema") == out["current_schema"]
    return out


def open_blob(blob: bytes, passphrase: str) -> dict[str, Any]:
    header, head, ct = read_header(blob)
    salt = base64.b64decode(header["kdf"]["salt"])
    nonce = base64.b64decode(header["cipher"]["nonce"])
    try:
        plain = AESGCM(_key(passphrase, salt, int(header["kdf"]["iterations"]))).decrypt(nonce, ct, head)
    except Exception as exc:
        raise MediaSyncError(_("Wrong passphrase or damaged snapshot")) from exc
    payload = json.loads(gzip.decompress(plain))
    if payload.get("format") != FORMAT:
        raise MediaSyncError(_("Unknown snapshot format"))
    return payload


# --------------------------------------------------------------------------- media


@dataclass
class MediaClient:
    url: str
    token: str
    transport: httpx.AsyncBaseTransport | None = None

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.url.rstrip("/") + API,
            headers={"Authorization": f"Bearer {self.token}", "User-Agent": f"VaultX/{__version__}"},
            timeout=TIMEOUT,
            transport=self.transport,
        )

    @staticmethod
    def _check(r: httpx.Response, what: str) -> None:
        if r.status_code >= 400:
            raise MediaSyncError(
                _(
                    "Media refused {what}: HTTP {status_code} {value}",
                    what=what,
                    status_code=r.status_code,
                    value=r.text[:200],
                )
            )

    async def put_snapshot(self, snap_id: str, blob: bytes, header: dict[str, Any]) -> dict[str, Any]:
        digest = hashlib.sha256(blob).hexdigest()
        async with self._client() as c:
            r = await c.put(
                f"/snapshots/{snap_id}",
                content=blob,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-VaultX-Sha256": digest,
                    "X-VaultX-Created-At": header["created_at"],
                    "X-VaultX-Instance": header["instance"],
                },
            )
            self._check(r, _("the snapshot"))
        return {"id": snap_id, "size": len(blob), "sha256": digest}

    async def put_viewer(self, html: str) -> None:
        async with self._client() as c:
            r = await c.put(
                "/viewer", content=html.encode(), headers={"Content-Type": "text/html; charset=utf-8"}
            )
            self._check(r, _("the viewer"))

    async def list_snapshots(self) -> list[dict[str, Any]]:
        async with self._client() as c:
            r = await c.get("/snapshots")
            self._check(r, _("the list"))
            data = r.json()
        return data["snapshots"] if isinstance(data, dict) else data

    async def delete_snapshot(self, snap_id: str) -> bool:
        """True als media hem verwijderde (of hij al weg was); False als media DELETE nog niet kent."""
        async with self._client() as c:
            r = await c.delete(f"/snapshots/{snap_id}")
        if r.status_code in (404, 200, 204):
            return True
        if r.status_code in (405, 501):
            return False
        self._check(r, _("deleting {snap_id}", snap_id=snap_id))
        return True

    async def get_snapshot(self, snap_id: str = "latest") -> bytes:
        async with self._client() as c:
            r = await c.get(f"/snapshots/{snap_id}")
            self._check(r, _("the download"))
            return r.content


def client_from(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> MediaClient:
    if not configured(settings):
        raise MediaSyncError(_("Sync with media is not set up (Integrations > Sync with media)"))
    return MediaClient(settings.media_sync_url, settings.media_sync_token.get_secret_value(), transport)  # type: ignore[arg-type,union-attr]


def configured(settings: Settings) -> bool:
    return bool(
        settings.media_sync_url
        and settings.media_sync_token
        and settings.media_sync_token.get_secret_value()
        and settings.media_sync_passphrase
        and settings.media_sync_passphrase.get_secret_value()
    )


def viewer_html() -> str:
    """De viewer als één HTML-bestand (met Argon2id voor kluizen die dat gebruiken)."""
    html = VIEWER.read_text(encoding="utf-8")
    html = html.replace("/*__ARGON2__*/", ARGON2.read_text(encoding="utf-8"))
    # "</script" in de bundel zou het scriptblok afsluiten.
    md = MARKDOWN.read_text(encoding="utf-8").replace("</script", "<\\/script")
    return html.replace("/*__MARKDOWN__*/", md)


def snapshot_id(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")


# --------------------------------------------------------------------------- push en terugzetten


_SNAP_ID = re.compile(r"^\d{8}T\d{6}Z$")


def _stamps(ids: list[str]) -> list[tuple[datetime, str]]:
    good = [i for i in ids if _SNAP_ID.match(i)]
    return sorted(((datetime.strptime(i, "%Y%m%dT%H%M%SZ"), i) for i in good), reverse=True)


def retention(ids: list[str], keep_last: int, weekly: int, monthly: int) -> dict[str, list[str]]:
    """Waarom elke snapshot blijft (backlog 105): ``laatste`` (bij de laatste ``keep_last``, de
    nieuwste altijd), ``week`` (nieuwste van zijn week, ``weekly`` weken) en ``maand`` (nieuwste van
    zijn maand, ``monthly`` maanden). Een lege lijst = weg bij de volgende push. ``keep_last`` 0 =
    opruimen uit: alles ``alles``; een id in een onbekend formaat raakt VaultX niet aan: ``onbekend``."""
    out: dict[str, list[str]] = {i: [_("unknown")] for i in ids if not _SNAP_ID.match(i)}
    stamps = _stamps(ids)
    if keep_last <= 0:
        return {**out, **{i: ["alles"] for _unused, i in stamps}}
    why: dict[str, list[str]] = {i: [] for _unused, i in stamps}
    for _unused, i in stamps[: max(1, keep_last)]:
        why[i].append("laatste")
    buckets = (
        ("week", weekly, lambda d: d.isocalendar()[:2]),
        ("maand", monthly, lambda d: (d.year, d.month)),
    )
    for reason, limit, bucket in buckets:
        seen: set[Any] = set()
        for when, i in stamps:
            b = bucket(when)
            if b in seen:
                continue
            if len(seen) >= limit:
                break
            seen.add(b)
            why[i].append(reason)
    return {**out, **why}


def prune_plan(ids: list[str], keep_last: int, weekly: int, monthly: int) -> list[str]:
    """Welke snapshots weg mogen (nieuwste eerst): alles zonder reden in :func:`retention`. Nooit
    de nieuwste, nooit een id in een onbekend formaat. ``keep_last`` 0 = niets."""
    why = retention(ids, keep_last, weekly, monthly)
    return [i for _unused, i in _stamps(ids) if not why[i]]


def retention_of(settings: Settings, ids: list[str]) -> dict[str, list[str]]:
    return retention(
        ids, settings.media_sync_keep_last, settings.media_sync_keep_weekly, settings.media_sync_keep_monthly
    )


async def prune(settings: Settings, client: MediaClient) -> dict[str, Any]:
    """Oude snapshots op media verwijderen volgens het bewaarbeleid; nooit een fout naar de push."""
    plan = prune_plan(
        [s.get("id", "") for s in await client.list_snapshots()],
        settings.media_sync_keep_last,
        settings.media_sync_keep_weekly,
        settings.media_sync_keep_monthly,
    )
    deleted: list[str] = []
    for snap_id in plan:
        if not await client.delete_snapshot(snap_id):
            return {"deleted": deleted, "supported": False}
        deleted.append(snap_id)
    return {"deleted": deleted, "supported": True}


async def push(db: AsyncSession, settings: Settings, actor, transport=None) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    from app.services.audit import AuditService

    client = client_from(settings, transport)
    payload = await build_payload(db, settings)
    blob, header = seal(payload, settings.media_sync_passphrase.get_secret_value())  # type: ignore[union-attr]
    result = await client.put_snapshot(snapshot_id(), blob, header)
    try:
        await client.put_viewer(viewer_html())
    except MediaSyncError as exc:  # de snapshot staat er; een oude viewer werkt nog
        log.warning("Media: viewer not updated: %s", exc)
    pruned: dict[str, Any] = {"deleted": [], "supported": True}
    try:
        pruned = await prune(settings, client)
    except (MediaSyncError, httpx.HTTPError, ValueError, KeyError) as exc:  # de snapshot staat er
        log.warning("Media: old snapshots not cleaned up: %s", exc)
        pruned = {"deleted": [], "supported": True, "error": str(exc)[:200]}
    if not pruned["supported"]:
        log.info("Media doesn't know DELETE /snapshots/{id} yet: cleanup skipped")
    await AuditService(db).record(
        "media_sync.push",
        actor,
        target_type="media_sync",
        target_id=result["id"],
        details={
            "size": result["size"],
            "users": header["users"],
            "items": header["items"],
            "notes": header["notes"],
            "pruned": len(pruned["deleted"]),
            # Welke (de eerste 50), zodat Integraties > Snapshots op media ze kan tonen.
            **({"pruned_ids": pruned["deleted"][:50]} if pruned["deleted"] else {}),
            **({"prune_unsupported": True} if not pruned["supported"] else {}),
            **({"prune_error": pruned["error"]} if "error" in pruned else {}),
        },
    )
    await db.commit()
    return {
        **result,
        **{k: header[k] for k in ("created_at", "users", "items", "notes")},
        "pruned": pruned["deleted"],
    }


async def restorable(db: AsyncSession) -> bool:
    return not await db.scalar(select(func.count()).select_from(Base.metadata.tables["vault_accounts"]))


async def restore(db: AsyncSession, settings: Settings, payload: dict[str, Any], actor) -> dict[str, int]:  # type: ignore[no-untyped-def]
    """Een snapshot in deze VaultX terugzetten. Enkel in een lege kluis (nog geen kluisaccounts):
    nooit iets overschrijven. Gebruikers, organisaties en teams die hier al bestaan (zelfde
    e-mailadres of slug) worden hergebruikt."""
    from app.services.audit import AuditService

    if payload.get("schema") != _schema_head():
        raise MediaSyncError(
            _(
                (
                    "Snapshot has database schema {value}, this VaultX has {value2}. First install a "
                    "VaultX version with the same schema (see the snapshot header)."
                ),
                value=payload.get("schema"),
                value2=_schema_head(),
            )
        )
    if not await restorable(db):
        raise MediaSyncError(
            _("This VaultX already has vaults: restoring is only possible into an empty vault")
        )

    data: dict[str, list[dict[str, Any]]] = payload["tables"]
    remap: dict[str, str] = {}
    users = Base.metadata.tables["users"]
    for row in data.get("users", []):
        email = (row.get("email") or "").lower()
        existing = (
            await db.scalar(select(users.c.id).where(func.lower(users.c.email) == email)) if email else None
        )
        if existing is not None and str(existing) != row["id"]:
            remap[row["id"]] = str(existing)
    orgs = Base.metadata.tables["organizations"]
    org_slugs: dict[str, str] = {}
    for row in data.get("organizations", []):
        existing = await db.scalar(select(orgs.c.id).where(orgs.c.slug == row["slug"]))
        if existing is not None and str(existing) != row["id"]:
            remap[row["id"]] = str(existing)
        org_slugs[row["id"]] = row["slug"]
    teams = Base.metadata.tables["teams"]
    for row in data.get("teams", []):
        org_id = uuid.UUID(remap.get(row["organization_id"], row["organization_id"]))
        existing = await db.scalar(
            select(teams.c.id).where(teams.c.organization_id == org_id, teams.c.slug == row["slug"])
        )
        if existing is not None and str(existing) != row["id"]:
            remap[row["id"]] = str(existing)

    counts: dict[str, int] = {}
    for name in TABLES:
        table = Base.metadata.tables[name]
        cols = {c.name: c for c in table.columns}
        rows = []
        for raw in data.get(name, []):
            if name in ("users", "organizations", "teams") and raw.get("id") in remap:
                continue  # bestaat hier al (zelfde e-mailadres of slug): hergebruiken
            row = {}
            for key, value in raw.items():
                if key not in cols:
                    continue
                if isinstance(value, str) and value in remap and isinstance(cols[key].type, Uuid):
                    value = remap[value]
                row[key] = _decode(cols[key], value)
            rows.append(row)
        if not rows:
            continue
        for i in range(0, len(rows), 200):
            pk = list(table.primary_key.columns)
            stmt = insert(table).values(rows[i : i + 200]).on_conflict_do_nothing().returning(*pk)
            res = await db.execute(stmt)
            counts[name] = counts.get(name, 0) + len(res.all())
        # Tabellen met een teller als sleutel: de teller na de hoogste id zetten.
        for col in table.primary_key.columns:
            if not isinstance(col.type, Uuid | JSONB) and col.autoincrement is not False:
                seq = await db.scalar(
                    text("SELECT pg_get_serial_sequence(:t, :c)"), {"t": name, "c": col.name}
                )
                if seq:
                    await db.execute(
                        text(f"SELECT setval(:s, (SELECT COALESCE(MAX({col.name}), 1) FROM {name}))"),  # noqa: S608
                        {"s": seq},
                    )
    await AuditService(db).record(
        "media_sync.restore",
        actor,
        target_type="media_sync",
        target_id=payload.get("created_at", "")[:64],
        details={"counts": counts, "instance": payload.get("instance")},
    )
    await db.commit()
    return counts


# --------------------------------------------------------------------------- controle


async def verify(db: AsyncSession, settings: Settings, actor, snap_id: str = "latest") -> list[Any]:  # type: ignore[no-untyped-def]
    """Haalt een snapshot van media, opent hem met de wachtzin en legt schema en aantallen naast
    de live database (backlog 83). Verandert niets aan de data; bewaart de uitkomst in de audit
    (``media_sync.verify``) voor doctor, dashboard en metrics. Geeft doctor-Findings terug."""
    from app.services.audit import AuditService
    from app.services.doctor import FAIL, INFO, OK, WARN, Finding

    name = "media-verify"
    findings: list[Any] = []
    details: dict[str, Any] = {"snapshot": snap_id}
    try:
        if not configured(settings):
            raise MediaSyncError(_("Sync with media is not set up (URL, token and passphrase)"))
        blob = await client_from(settings).get_snapshot(snap_id)
        header, _unused, _unused = read_header(blob)
        details.update(created_at=header.get("created_at"), size=len(blob))
        findings.append(
            Finding(
                name,
                OK,
                _(
                    "Snapshot {value} fetched ({value2} bytes)",
                    value=header.get("created_at"),
                    value2=len(blob),
                ),
            )
        )
        payload = open_blob(blob, settings.media_sync_passphrase.get_secret_value())  # type: ignore[union-attr]
        findings.append(Finding(name, OK, _("Opened with the passphrase of this VaultX")))
        tables = payload.get("tables") or {}
        counts = {t: len(tables.get(t) or []) for t in ("vault_accounts", "vault_ciphers", "vault_notes")}
        details["counts"] = counts
        claimed = {"vault_accounts": "users", "vault_ciphers": "items", "vault_notes": "notes"}
        wrong = [t for t, k in claimed.items() if header.get(k) != counts[t]]
        if wrong:
            raise MediaSyncError(
                _("Header and content differ ({value}): snapshot damaged", value=", ".join(wrong))
            )
        head = _schema_head()
        if payload.get("schema") == head:
            findings.append(Finding(name, OK, _("Database schema {head}, like this VaultX", head=head)))
        else:
            findings.append(
                Finding(
                    name,
                    WARN,
                    _(
                        "Snapshot has schema {value}, this VaultX {head}: restoring needs VaultX {value2}",
                        value=payload.get("schema"),
                        head=head,
                        value2=payload.get("vaultx_version"),
                    ),
                )
            )
        live = {
            t: int(await db.scalar(select(func.count()).select_from(Base.metadata.tables[t])) or 0)
            for t in counts
        }
        details["live"] = live
        label = {"vault_accounts": "kluizen", "vault_ciphers": "items", "vault_notes": "notities"}
        summary = ", ".join(f"{label[t]} {counts[t]} (live {live[t]})" for t in counts)
        # Een snapshot met (veel) minder dan nu live staat: iets ging verloren of hij is oud.
        lost = [t for t in counts if live[t] and counts[t] < live[t] * 0.5]
        findings.append(
            Finding(name, WARN, _("Much less than live: {summary}", summary=summary))
            if lost
            else Finding(name, OK, summary)
        )
        created = header.get("created_at")
        if created:
            age = (datetime.now(UTC) - datetime.fromisoformat(created)).total_seconds() / 3600
            details["age_hours"] = round(age, 1)
            interval = settings.media_sync_interval_hours
            if interval > 0 and age > 2 * interval + 1:
                findings.append(Finding(name, WARN, _("Snapshot is {age} hours old", age=f"{age:.0f}")))
            else:
                findings.append(Finding(name, INFO, _("Snapshot is {age} hours old", age=f"{age:.1f}")))
    except Exception as exc:  # noqa: BLE001 - elke fout is een uitkomst van de controle
        findings.append(Finding(name, FAIL, getattr(exc, "message", None) or str(exc) or type(exc).__name__))
    worst = (
        FAIL
        if any(f.level == FAIL for f in findings)
        else WARN
        if any(f.level == WARN for f in findings)
        else OK
    )
    details["level"] = worst
    if worst != OK:
        details["error"] = next(f.message for f in findings if f.level == worst)
    await AuditService(db).record(
        "media_sync.verify",
        actor,
        outcome="failure" if worst == FAIL else "success",
        target_type="media_sync",
        target_id=str(details.get("created_at") or snap_id)[:64],
        details=details,
    )
    await db.commit()
    return findings


# --------------------------------------------------------------------------- bewaking


async def health(db: AsyncSession, settings: Settings) -> dict[str, Any]:
    """Hoe staat de sync met media ervoor, zonder media zelf te contacteren (dashboard, doctor,
    metrics). ``stale``: ingesteld met een interval, maar al langer dan twee intervallen (+1 u)
    geen gelukte snapshot."""
    from app import plugins
    from app.models import AuditLog

    out: dict[str, Any] = {
        "enabled": plugins.is_enabled("media-sync", settings),
        "configured": configured(settings),
        "interval_hours": settings.media_sync_interval_hours,
        "last_attempt_at": None,
        "last_ok": None,
        "last_error": None,
        "last_success_at": None,
        "age_hours": None,
        "stale": False,
        # Laatste media-verify (backlog 83): snapshot gehaald, geopend en vergeleken.
        "last_verify_at": None,
        "last_verify_ok": None,
        "last_verify_level": None,
        "last_verify_error": None,
        "size_bytes": None,
        "size_warn_bytes": None,
        "too_big": False,
    }
    last = await db.scalar(
        select(AuditLog)
        .where(AuditLog.action == "media_sync.push")
        .order_by(AuditLog.occurred_at.desc())
        .limit(1)
    )
    if last is not None:
        out["last_attempt_at"] = last.occurred_at
        out["last_ok"] = last.outcome == "success"
        if not out["last_ok"]:
            out["last_error"] = str((last.details or {}).get("error") or _("unknown error"))
    ok = await db.scalar(
        select(AuditLog)
        .where(AuditLog.action == "media_sync.push", AuditLog.outcome == "success")
        .order_by(AuditLog.occurred_at.desc())
        .limit(1)
    )
    ok_at = ok.occurred_at if ok is not None else None
    out["last_success_at"] = ok_at
    # Grootte van de laatste gelukte snapshot (backlog 92): bijlagen laten hem groeien.
    size = (ok.details or {}).get("size") if ok is not None else None
    out["size_bytes"] = int(size) if isinstance(size, int | float) else None
    out["size_warn_bytes"] = int(settings.media_sync_warn_mb * 1024 * 1024)
    out["too_big"] = bool(
        out["size_bytes"] and settings.media_sync_warn_mb > 0 and out["size_bytes"] > out["size_warn_bytes"]
    )
    if ok_at is not None:
        out["age_hours"] = round((datetime.now(UTC) - ok_at).total_seconds() / 3600, 1)
    check = await db.scalar(
        select(AuditLog)
        .where(AuditLog.action == "media_sync.verify")
        .order_by(AuditLog.occurred_at.desc())
        .limit(1)
    )
    if check is not None:
        level = (check.details or {}).get("level") or ("ok" if check.outcome == "success" else "fail")
        out["last_verify_at"] = check.occurred_at
        out["last_verify_ok"] = level != "fail"
        out["last_verify_level"] = level
        out["last_verify_error"] = (check.details or {}).get("error")
    interval = settings.media_sync_interval_hours
    if out["enabled"] and out["configured"] and interval > 0:
        out["stale"] = out["age_hours"] is None or out["age_hours"] > 2 * interval + 1
    return out


# --------------------------------------------------------------------------- geplande push


async def scheduled_round(settings: Settings) -> dict[str, Any] | None:
    from app.core.db import get_sessionmaker
    from app.models import AuditLog
    from app.services.principal import Actor

    if not configured(settings) or settings.media_sync_interval_hours <= 0:
        return None
    from app.services.audit import AuditService

    actor = Actor.system("media-sync")
    async with get_sessionmaker()() as db:
        # Onder een lock een ronde "claimen" (media_sync.start), zodat met meerdere nodes er maar
        # één pusht; een mislukte ronde wordt na het interval opnieuw geprobeerd.
        async with db.begin():
            await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_KEY})
            last = await db.scalar(
                select(func.max(AuditLog.occurred_at)).where(
                    AuditLog.action.in_(("media_sync.push", "media_sync.start")),
                    AuditLog.outcome == "success",
                )
            )
            if (
                last
                and (datetime.now(UTC) - last).total_seconds() < settings.media_sync_interval_hours * 3600
            ):
                return None
            await AuditService(db).record("media_sync.start", actor, target_type="media_sync")
        try:
            return await push(db, settings, actor)
        except Exception as exc:
            await db.rollback()
            await AuditService(db).record(
                "media_sync.push",
                actor,
                outcome="failure",
                target_type="media_sync",
                details={"error": str(exc)[:300]},
            )
            await db.commit()
            from app.services import ntfy

            # Meteen melden; "Opgelost" volgt via de dashboardbewaking (zelfde sleutel) zodra de
            # waarschuwing weg is.
            await ntfy.problem(
                settings,
                ntfy.MEDIA_KEY,
                _("Sync with media failed"),
                _(
                    (
                        "The scheduled snapshot to media failed: {value}\nIntegrations > Sync with media "
                        "shows the last attempt."
                    ),
                    value=str(exc)[:300],
                ),
                priority=ntfy.DEGRADED,
                click="/instellingen/integraties",
            )
            raise


async def run_scheduler(settings: Settings) -> None:
    await asyncio.sleep(120)  # laat de app eerst opstarten
    while True:
        try:
            from app import plugins

            if not await plugins.skip_round("media-sync", settings):
                async with job_runs.track("media-sync"):
                    await scheduled_round(settings)
        except Exception as exc:  # noqa: BLE001
            log.warning("Sync with media failed: %s", exc)
        await asyncio.sleep(15 * 60)


def start_scheduler(settings: Settings) -> asyncio.Task | None:
    return asyncio.create_task(run_scheduler(settings), name="media-sync")


async def stop_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
