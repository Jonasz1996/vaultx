"""SSO-plugins: register van eigen SSO-scripts per app en uitrol via SSH (zie app.services.sso_plugins).

Enkel instantiebeheerders. Het SSH-wachtwoord zit enkel in de aanvraag van één uitrol.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from sqlalchemy import select

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.api.v1.stats import StatsPrincipal
from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError, UpstreamError
from app.models import SsoMigration, SsoPluginTarget
from app.services import sso_plugins as sp
from app.services.audit import AuditService
from app.services.principal import Principal

router = APIRouter(prefix="/sso-plugins", tags=["sso-plugins"])


async def _admin(p: Principal, db, action: str) -> None:
    if not p.is_admin:
        raise await AuditService(db).deny(f"sso_plugin.{action}", p.actor)


def _plugin_out(plugin: sp.PluginDef) -> dict[str, Any]:
    a = plugin.manifest.get("authentik", {})
    extern = sp.is_extern(plugin)
    return {
        "key": plugin.key,
        "name": plugin.name,
        "description": plugin.description,
        "version": plugin.version,
        "source": plugin.source,
        "platform": plugin.platform,
        # "ssh": VaultX rolt uit; "extern": iemand anders (bv. ClusterForge), VaultX controleert enkel.
        "deploy": "extern" if extern else "ssh",
        "deploy_note": plugin.manifest.get("deploy_note"),
        # De hash van de bundel (SHA-256 van SHA256SUMS), zoals in de audit en op het toestel.
        "bundle_sha256": None if extern else sp.bundle_sha256(plugin),
        # Bestanden die afwijken van de pinnen in plugin.json (leeg = in orde).
        "integrity": sp.integrity(plugin),
        "domain_only": bool(plugin.manifest.get("domain_only")),
        "defaults": {"client_id": a.get("slug") or "", "required_group": a.get("group") or ""},
    }


def _target_out(t: SsoPluginTarget, settings: Settings) -> dict[str, Any]:
    plugin = sp.registry().get(t.plugin_key)
    fp = None
    if t.host_key:
        try:
            fp = sp.fingerprint(t.host_key)
        except Exception:  # noqa: BLE001 - een kapotte sleutel toont gewoon geen vingerafdruk
            fp = None
    return {
        "id": str(t.id),
        "plugin_key": t.plugin_key,
        "name": t.name,
        "host": t.host,
        "ssh_port": t.ssh_port,
        "ssh_user": t.ssh_user,
        "web_url": t.web_url,
        "application_id": str(t.application_id) if t.application_id else None,
        "host_key_fingerprint": fp,
        "settings": t.settings or {},
        "installed_version": t.installed_version,
        "installed_sha256": t.installed_sha256,
        # Backlog 124: bestanden die op het toestel afwijken van de bundel (None = nog niet nagekeken).
        "device_changes": t.device_changes,
        "device_checked_at": t.device_checked_at,
        "available_version": plugin.version if plugin else None,
        "available_sha256": sp.bundle_sha256(plugin) if plugin and not sp.is_extern(plugin) else None,
        "status": sp.status_of(t, plugin) if plugin else t.status,
        "last_action_at": t.last_action_at,
        "last_checked_at": t.last_checked_at,
        "last_error": t.last_error,
        "last_log": t.last_log,
        "authentik": sp.authentik_hint(plugin, t.web_url, t.settings or {}) if plugin else None,
    }


class TargetIn(BaseModel):
    plugin_key: str
    name: str = Field(min_length=1, max_length=128)
    host: str = Field(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9.:\-\[\]]+$")
    ssh_port: int = Field(22, ge=1, le=65535)
    ssh_user: str = Field("root", min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
    web_url: str = Field(min_length=1, max_length=512)
    application_id: UUID | None = None
    settings: dict[str, Any] = Field(default_factory=dict)
    # Staat de plugin er al (bv. met de hand geïnstalleerd, gevonden via Authentik op SSO > Overzicht)?
    # Dan geen "nieuw" maar meteen controleren; de versie is onbekend tot VaultX hem zelf uitrolt.
    already_installed: bool = False

    @field_validator("web_url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if not v.startswith(("https://", "http://")):
            raise ValueError("begin met https://")
        return v


async def _get(db, target_id: UUID) -> SsoPluginTarget:
    t = await db.get(SsoPluginTarget, target_id)
    if t is None:
        raise NotFoundError("Doel niet gevonden")
    return t


@router.get("", summary="Register van SSO-plugins en de toestellen waarop ze staan")
async def overview(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    await _admin(p, db, "list")
    rows = (await db.execute(select(SsoPluginTarget).order_by(SsoPluginTarget.name))).scalars().all()
    return {
        "plugins": [_plugin_out(x) for x in sp.registry().values()],
        "targets": [_target_out(t, settings) for t in rows],
    }


def _safe(name: str) -> str:
    import re

    return re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-")[:60] or "toestel"


def _tar_response(plugin: sp.PluginDef, data: bytes, name: str) -> Response:
    return Response(
        data,
        media_type="application/gzip",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-VaultX-Plugin": plugin.key,
            "X-VaultX-Plugin-Version": plugin.version,
            # SHA-256 van dit bestand (de download), en de hash van de bundel zelf (SHA256SUMS):
            # die laatste is dezelfde voor elk toestel, staat in de audit en op het toestel.
            "X-VaultX-Bundle-SHA256": hashlib.sha256(data).hexdigest(),
            "X-VaultX-Plugin-SHA256": sp.bundle_sha256(plugin),
            "Cache-Control": "no-store",
        },
    )


@router.get(
    "/{key}/bundle",
    summary="De bundel van een SSO-plugin als tar.gz (voor ClusterForge of een uitrol met de hand)",
    description=(
        "Met een API-sleutel van een instantiebeheerder (`Authorization: Bearer vxk_...`) of de "
        "webinterface. Dezelfde bestanden die VaultX zelf via SSH uitrolt; uitpakken en "
        "`sh <key>/vaultx-install.sh install`. De SHA-256 van de download staat in "
        "`X-VaultX-Bundle-SHA256`, de hash van de bundel (SHA-256 van `SHA256SUMS`) in "
        "`X-VaultX-Plugin-SHA256`."
    ),
    response_class=Response,
)
async def plugin_bundle(key: str, p: StatsPrincipal, db: DbSession) -> Response:
    await _admin(p, db, "bundle")
    plugin = sp.get_plugin(key)
    sp.refuse_extern(plugin, "een bundel downloaden")
    sp.refuse_damaged(plugin)
    return _tar_response(plugin, sp.bundle_tar(plugin), f"{plugin.key}-{plugin.version}.tar.gz")


@router.get(
    "/targets/{target_id}/bundle",
    summary="Bundel plus config.json voor één toestel (zonder geheimen)",
    response_class=Response,
)
async def target_bundle(target_id: UUID, p: StatsPrincipal, db: DbSession, settings: SettingsDep) -> Response:
    await _admin(p, db, "bundle")
    target = await db.get(SsoPluginTarget, target_id)
    if target is None:
        raise NotFoundError("Toestel niet gevonden")
    plugin = sp.get_plugin(target.plugin_key)
    sp.refuse_extern(plugin, "een bundel downloaden")
    sp.refuse_damaged(plugin)
    cfg = sp.config_json(plugin, sp.clean_settings(plugin, target.settings or {}, settings))
    name = f"{plugin.key}-{plugin.version}-{_safe(target.name)}.tar.gz"
    return _tar_response(plugin, sp.bundle_tar(plugin, cfg), name)


@router.post("/targets", status_code=status.HTTP_201_CREATED, summary="Toestel toevoegen")
async def create_target(body: TargetIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    await _admin(p, db, "create")
    plugin = sp.get_plugin(body.plugin_key)
    sp.check_address(plugin, body.web_url)
    # Een externe plugin (bv. Home Assistant via ClusterForge) staat er al: registreren en controleren.
    extern = sp.is_extern(plugin)
    installed = body.already_installed or extern
    t = SsoPluginTarget(
        plugin_key=plugin.key,
        name=body.name.strip(),
        host=body.host,
        ssh_port=body.ssh_port,
        ssh_user=body.ssh_user,
        web_url=body.web_url,
        application_id=body.application_id,
        settings=sp.clean_settings(plugin, body.settings, settings),
        status="geinstalleerd" if installed else "nieuw",
        installed_version=plugin.version if extern else ("onbekend" if installed else None),
        created_by_user_id=p.user.id,
    )
    db.add(t)
    await db.flush()
    if installed:
        await sp.check(t, plugin)
    await AuditService(db).record(
        "sso_plugin.target_created",
        p.actor,
        target_type="sso_plugin_target",
        target_id=t.id,
        details={
            "plugin": plugin.key,
            "host": t.host,
            "name": t.name,
            "al_geinstalleerd": installed,
        },
    )
    await db.commit()
    return _target_out(t, settings)


@router.put("/targets/{target_id}", summary="Toestel wijzigen (een ander adres vraagt de host key opnieuw)")
async def update_target(
    target_id: UUID, body: TargetIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> dict:
    await _admin(p, db, "update")
    t = await _get(db, target_id)
    plugin = sp.get_plugin(t.plugin_key)
    sp.check_address(plugin, body.web_url)
    if (body.host, body.ssh_port) != (t.host, t.ssh_port):
        t.host_key = None
    t.name, t.host, t.ssh_port, t.ssh_user = body.name.strip(), body.host, body.ssh_port, body.ssh_user
    t.web_url, t.application_id = body.web_url, body.application_id
    t.settings = sp.clean_settings(plugin, body.settings, settings)
    await AuditService(db).record(
        "sso_plugin.target_updated", p.actor, target_type="sso_plugin_target", target_id=t.id
    )
    await db.commit()
    return _target_out(t, settings)


@router.delete("/targets/{target_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Uit de lijst halen")
async def delete_target(target_id: UUID, p: CurrentPrincipal, db: DbSession) -> None:
    await _admin(p, db, "delete")
    t = await _get(db, target_id)
    await AuditService(db).record(
        "sso_plugin.target_deleted",
        p.actor,
        target_type="sso_plugin_target",
        target_id=t.id,
        details={
            "host": t.host,
            "name": t.name,
            "installed_version": t.installed_version,
            "installed_sha256": t.installed_sha256,
        },
    )
    await db.delete(t)
    await db.commit()


@router.post("/targets/{target_id}/host-key", summary="Host key van het toestel ophalen (nog niet bewaren)")
async def scan_host_key(target_id: UUID, p: CurrentPrincipal, db: DbSession) -> dict:
    await _admin(p, db, "host_key")
    t = await _get(db, target_id)
    sp.refuse_extern(sp.get_plugin(t.plugin_key), "SSH")
    found = await sp.fetch_host_key(t.host, t.ssh_port)
    return {**found, "known": t.host_key == found["host_key"]}


class HostKeyIn(BaseModel):
    host_key: str = Field(min_length=20, max_length=8192)


@router.put("/targets/{target_id}/host-key", summary="Host key bevestigen")
async def confirm_host_key(
    target_id: UUID, body: HostKeyIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> dict:
    await _admin(p, db, "host_key")
    t = await _get(db, target_id)
    sp.refuse_extern(sp.get_plugin(t.plugin_key), "SSH")
    try:
        fp = sp.fingerprint(body.host_key.strip())
    except Exception as exc:  # noqa: BLE001
        raise InvalidOperationError("Geen geldige publieke sleutel") from exc
    t.host_key = body.host_key.strip()
    await AuditService(db).record(
        "sso_plugin.host_key_confirmed",
        p.actor,
        target_type="sso_plugin_target",
        target_id=t.id,
        details={"host": t.host, "fingerprint": fp},
    )
    await db.commit()
    return _target_out(t, settings)


class SshLoginIn(BaseModel):
    # Wachtwoord en/of private key (met passphrase): enkel voor deze ene aanvraag, nooit bewaard.
    password: SecretStr | None = Field(None, max_length=1024)
    private_key: SecretStr | None = Field(None, max_length=16384)
    passphrase: SecretStr | None = Field(None, max_length=1024)

    @model_validator(mode="after")
    def _one_login(self) -> SshLoginIn:
        if not (self.password and self.password.get_secret_value()) and not (
            self.private_key and self.private_key.get_secret_value().strip()
        ):
            raise ValueError("Geef een SSH-wachtwoord of een private key")
        return self

    def login(self) -> sp.SshLogin:
        def val(x: SecretStr | None) -> str | None:
            return (x.get_secret_value() or None) if x is not None else None

        return sp.SshLogin(
            password=val(self.password), private_key=val(self.private_key), passphrase=val(self.passphrase)
        )

    def __repr__(self) -> str:  # nooit het wachtwoord of de sleutel, ook niet in een traceback
        return f"{type(self).__name__}()"


class RolloutIn(SshLoginIn):
    action: str = Field("install", pattern="^(install|uninstall)$")
    breakglass_confirmed: bool = False

    def __repr__(self) -> str:
        return f"RolloutIn(action={self.action!r})"


async def _breakglass_ok(db, t: SsoPluginTarget, confirmed: bool) -> None:
    if t.application_id:
        mig = (
            await db.execute(select(SsoMigration).where(SsoMigration.application_id == t.application_id))
        ).scalar_one_or_none()
        if mig is not None:
            if mig.breakglass_tested_at is None:
                raise InvalidOperationError(
                    "Test eerst het break-glass account van deze app op de SSO-migratiepagina"
                )
            return
    if not confirmed:
        raise InvalidOperationError(
            "Bevestig dat je met een lokaal (break-glass) account op het toestel binnenkomt"
        )


@router.post("/targets/{target_id}/rollout", summary="Plugin uitrollen of verwijderen via SSH")
async def rollout(
    target_id: UUID, body: RolloutIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> dict:
    await _admin(p, db, "rollout")
    t = await _get(db, target_id)
    plugin = sp.get_plugin(t.plugin_key)
    sp.refuse_extern(plugin, "uitrollen of verwijderen")
    if body.action == "install":
        await _breakglass_ok(db, t, body.breakglass_confirmed)
    error: str | None = None
    result: dict[str, Any] = {"ok": False}
    try:
        result = await sp.rollout(t, plugin, settings, body.login(), body.action)
    except (UpstreamError, InvalidOperationError) as exc:
        error = str(exc)
    await AuditService(db).record(
        f"sso_plugin.{body.action}",
        p.actor,
        outcome="success" if result.get("ok") else "failure",
        target_type="sso_plugin_target",
        target_id=t.id,
        details={
            "plugin": plugin.key,
            "version": plugin.version,
            # Welke bundel VaultX stuurde, en wat er daarna op het toestel staat (leeg na verwijderen).
            "bundle_sha256": sp.bundle_sha256(plugin),
            "installed_sha256": t.installed_sha256,
            "host": t.host,
            "status": t.status,
            "error": error or t.last_error,
        },
    )
    await db.commit()
    _notify_changes(settings, t)
    return {
        "ok": bool(result.get("ok")),
        "error": error,
        "web": result.get("web"),
        "target": _target_out(t, settings),
    }


def _notify_changes(settings: Settings, t: SsoPluginTarget) -> None:
    """ntfy op de achtergrond: wijzigingen op het toestel (probleem) of weer in orde (*Opgelost*)."""
    from app.services import ntfy

    ntfy.in_background(sp.notify_changes(settings, t.id, t.name, t.host, t.device_changes))


@router.post(
    "/targets/{target_id}/inspect",
    summary="Via SSH nakijken wat er op het toestel staat (installeert niets)",
    description=(
        "Kopieert de bundel naar `/root/vaultx-sso/<plugin>/` zoals een uitrol en draait "
        "`vaultx-install.sh status`: versie, bundel en welke geplaatste bestanden niet meer kloppen "
        "met de geïnstalleerde bundel (`device_changes`). Daarna dezelfde controle als *Controleren*. "
        "Het wachtwoord of de sleutel geldt enkel voor deze aanvraag."
    ),
)
async def inspect_target(
    target_id: UUID, body: SshLoginIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> dict:
    await _admin(p, db, "inspect")
    t = await _get(db, target_id)
    plugin = sp.get_plugin(t.plugin_key)
    error: str | None = None
    try:
        await sp.inspect(t, plugin, settings, body.login())
    except (UpstreamError, InvalidOperationError) as exc:
        error = str(exc)
    await AuditService(db).record(
        "sso_plugin.inspect",
        p.actor,
        outcome="failure" if error else "success",
        target_type="sso_plugin_target",
        target_id=t.id,
        details={
            "plugin": plugin.key,
            "host": t.host,
            "version": t.installed_version,
            "installed_sha256": t.installed_sha256,
            "changes": t.device_changes,
            "error": error,
        },
    )
    await db.commit()
    if not error:
        _notify_changes(settings, t)
    return {"ok": error is None, "error": error, "target": _target_out(t, settings)}


class DeviceChangeIn(BaseModel):
    path: str = Field(max_length=255)
    state: str = Field(pattern="^(gewijzigd|ontbreekt)$")


class DeviceStatusIn(BaseModel):
    """De JSON van ``vaultx-install.sh status``, zoals deploy/sso-plugin-install.sh hem doorgeeft."""

    installed: bool
    config: bool = False
    version: str = Field("", max_length=32, pattern=r"^[0-9A-Za-z.+_-]*$")
    bundle: str = Field("", max_length=32)
    sha256: str = Field("", pattern="^([0-9a-f]{64})?$")
    checked: bool = False
    changes: list[DeviceChangeIn] = Field(default_factory=list, max_length=64)


@router.post(
    "/targets/{target_id}/report",
    summary="Het toestel meldt zijn stand (deploy/sso-plugin-install.sh, zonder SSH vanuit VaultX)",
    description=(
        "Met een API-sleutel van een instantiebeheerder. Body = de JSON van `vaultx-install.sh status`. "
        "VaultX bewaart versie, bundel en gewijzigde bestanden; de loginpagina controleert de "
        "dagelijkse controle of de knop *Controleren*."
    ),
)
async def report_target(
    target_id: UUID, body: DeviceStatusIn, p: StatsPrincipal, db: DbSession, settings: SettingsDep
) -> dict:
    await _admin(p, db, "report")
    t = await _get(db, target_id)
    plugin = sp.get_plugin(t.plugin_key)
    sp.refuse_extern(plugin, "een stand melden")
    known = set(sp.plugin_dests(plugin))
    unknown = [c.path for c in body.changes if c.path not in known]
    if unknown:
        raise InvalidOperationError(f"Geen bestand van deze plugin: {', '.join(unknown[:3])}")
    sp.apply_device_status(t, plugin, body.model_dump())
    await AuditService(db).record(
        "sso_plugin.report",
        p.actor,
        target_type="sso_plugin_target",
        target_id=t.id,
        details={
            "plugin": plugin.key,
            "host": t.host,
            "installed": body.installed,
            "version": t.installed_version,
            "installed_sha256": t.installed_sha256,
            "changes": t.device_changes,
        },
    )
    await db.commit()
    _notify_changes(settings, t)
    return _target_out(t, settings)


@router.post("/targets/{target_id}/check", summary="Loginpagina en SSO-knop controleren (zonder SSH)")
async def check_target(target_id: UUID, p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    await _admin(p, db, "check")
    t = await _get(db, target_id)
    web = await sp.check(t, sp.get_plugin(t.plugin_key))
    await db.commit()
    return {"web": web, "target": _target_out(t, settings), "checked_at": datetime.now().isoformat()}
