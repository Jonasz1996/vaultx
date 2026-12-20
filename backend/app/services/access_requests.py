"""Toegang aanvragen en tijdelijke toegang (F4).

Een gebruiker ziet op *Mijn apps* ook de apps waar Authentik hem niet binnenlaat, en kan er
toegang voor vragen. Een beheerder van de organisatie keurt goed of af. Goedkeuren zet de
Authentik-gebruiker in een groep die aan de app gebonden is (zie access_overview.py), met of zonder
einddatum. De planner haalt hem er na de einddatum weer uit, tenzij hij al in die groep zat.

Alles staat in de auditlog (`access_request.*`). VaultX koppelt aan de Authentik-gebruiker via de
OIDC-subject (authentik_username), nooit via e-mail.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.db import get_sessionmaker
from app.core.errors import ConflictError, InvalidOperationError, NotFoundError, UpstreamError
from app.core.i18n import _
from app.models import AccessRequest, Application
from app.repositories import MembershipRepository
from app.services import job_runs
from app.services.access_overview import MyAppsService, _Directory, authentik_username
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.linked_identities import subjects_of
from app.services.principal import Actor, Principal

log = logging.getLogger(__name__)
MAX_DAYS = 365
CHECK_SECONDS = 600


@dataclass(slots=True)
class GroupOption:
    name: str
    pk: str


def app_groups(directory: _Directory, row: Any) -> list[GroupOption]:
    """De groepen die (niet-genegeerd) aan de Authentik-deuren van een app gebonden zijn."""
    by_name = {str(g.get("name")): str(pk) for pk, g in directory.groups.items()}
    out: list[GroupOption] = []
    for door in row.doors:
        for name in door.groups:
            if name.startswith("niet: ") or name not in by_name:
                continue
            if all(o.name != name for o in out):
                out.append(GroupOption(name, by_name[name]))
    return out


class AccessRequestService(MyAppsService):
    def _client(self) -> AuthentikClient:
        return self.authentik_factory()

    async def _row(self, org_id: UUID, app_id: UUID, directory: _Directory | None):  # type: ignore[no-untyped-def]
        for row in await self._org_rows(org_id, directory):
            if row.application_id == app_id:
                return row
        raise NotFoundError(_("App not found"))

    async def _fresh(self, req_id: UUID) -> AccessRequest:
        req = await self.db.get(AccessRequest, req_id, populate_existing=True)
        assert req is not None
        return req

    async def create(self, p: Principal, app_id: UUID, reason: str | None) -> AccessRequest:
        app = await self.db.get(Application, app_id)
        if app is None or app.organization_id not in p.org_roles:
            raise NotFoundError(_("App not found"))
        req = AccessRequest(
            organization_id=app.organization_id,
            application_id=app.id,
            user_id=p.user.id,
            reason=(reason or "").strip()[:500] or None,
            status="pending",
            was_member=False,
        )
        self.db.add(req)
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ConflictError(
                _("You already asked for access to this app; an administrator is looking at it.")
            ) from exc
        await self.audit.record(
            "access_request.create",
            p.actor,
            organization_id=app.organization_id,
            target_type="application",
            target_id=app.id,
            details={"application": app.name, "reason": req.reason},
        )
        await self.db.commit()
        return await self._fresh(req.id)

    async def mine(self, p: Principal) -> list[AccessRequest]:
        return list(
            (
                await self.db.scalars(
                    select(AccessRequest)
                    .where(AccessRequest.user_id == p.user.id)
                    .order_by(AccessRequest.created_at.desc())
                    .limit(50)
                )
            ).all()
        )

    async def _manage(self, p: Principal, org_id: UUID, action: str) -> None:
        if not p.can_manage_org(org_id):
            raise await self.audit.deny(
                f"access_request.{action}",
                p.actor,
                organization_id=org_id,
                target_type="organization",
                target_id=org_id,
            )

    async def for_org(self, p: Principal, org_id: UUID) -> dict[str, Any]:
        """Openstaande aanvragen met de groepen om uit te kiezen, en lopende tijdelijke toegang."""
        await self._manage(p, org_id, "list")
        q = (
            select(AccessRequest)
            .where(AccessRequest.organization_id == org_id, AccessRequest.status.in_(("pending", "approved")))
            .order_by(AccessRequest.created_at)
        )
        has_pending = any(r.status == "pending" for r in (await self.db.scalars(q)).all())
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        options: dict[UUID, list[GroupOption]] = {}
        error = None
        if has_pending:
            directory, error = await self._directory()
            if directory is not None:
                for app_row in await self._org_rows(org_id, directory):
                    options[app_row.application_id] = app_groups(directory, app_row)
        rows = list((await self.db.scalars(q.execution_options(populate_existing=True))).all())
        return {"requests": rows, "groups": options, "error": error}

    async def _get(self, org_id: UUID, req_id: UUID) -> AccessRequest:
        req = await self.db.get(AccessRequest, req_id)
        if req is None or req.organization_id != org_id:
            raise NotFoundError(_("Request not found"))
        return req

    async def decide(
        self,
        p: Principal,
        org_id: UUID,
        req_id: UUID,
        *,
        approve: bool,
        group: str | None = None,
        days: int | None = None,
    ) -> AccessRequest:
        await self._manage(p, org_id, "decide")
        req = await self._get(org_id, req_id)
        if req.status != "pending":
            raise InvalidOperationError(_("This request has already been decided."))
        details: dict[str, Any] = {"application": req.application.name, "user": req.user.username}
        if not approve:
            req.status = "denied"
            req.decided_by, req.decided_at = p.actor.label, datetime.now(UTC)
            await self.audit.record(
                "access_request.deny",
                p.actor,
                organization_id=org_id,
                target_type="application",
                target_id=req.application_id,
                details=details,
            )
            await self.db.commit()
            return await self._fresh(req_id)
        members = await MembershipRepository(self.db).for_user(req.user_id)
        if not req.user.is_active or all(m.organization_id != org_id for m in members):
            raise InvalidOperationError(
                _(
                    "{username} is not (or no longer) active in this organization: decline the request.",
                    username=req.user.username,
                )
            )
        if days is not None and not 1 <= days <= MAX_DAYS:
            raise InvalidOperationError(
                _("Choose an end date between 1 and {MAX_DAYS} days.", MAX_DAYS=MAX_DAYS)
            )
        user, app_id = req.user, req.application_id
        # Webcheck 13/12: ook een gekoppeld Authentik-account (eigen identiteit eerst).
        subjects = await subjects_of(self.db, user, self.settings.oidc_issuer)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        if not self.settings.authentik_api_enabled:
            raise InvalidOperationError(_("The Authentik API is not set up (Integrations > Authentik API)."))
        directory, error = await self._directory()
        if directory is None:
            raise UpstreamError(f"Authentik: {error}")
        username = authentik_username(directory, subjects)
        ak_user = (
            next((u for u in directory.users if u.get("username") == username), None) if username else None
        )
        if ak_user is None:
            raise InvalidOperationError(
                _(
                    (
                        "{username} never logged in through Authentik: VaultX knows no Authentik account "
                        "for this user."
                    ),
                    username=user.username,
                )
            )
        options = app_groups(directory, await self._row(org_id, app_id, directory))
        chosen = next((o for o in options if o.name == group), None)
        if chosen is None:
            names = ", ".join(o.name for o in options) or _("none")
            raise InvalidOperationError(
                _(
                    (
                        "Choose a group that is bound to the app ({names}). If the app has no group "
                        "binding, first bind a group in Authentik or through Teams to Authentik."
                    ),
                    names=names,
                )
            )
        g = directory.groups.get(chosen.pk) or {}
        direct = {str(u.get("username")) for u in g.get("users_obj") or [] if isinstance(u, dict)}
        direct |= {directory.humans.get(int(u), "") for u in g.get("users") or [] if str(u).isdigit()}
        was_member = username in direct
        try:
            if not was_member:
                async with self._client() as client:
                    await client.add_user_to_group(chosen.pk, int(ak_user["pk"]))
        except AuthentikError as exc:
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        req = await self._get(org_id, req_id)
        now = datetime.now(UTC)
        req.status = "approved"
        req.group_name, req.group_pk = chosen.name, chosen.pk
        req.authentik_user_pk = int(ak_user["pk"])
        req.was_member = was_member
        req.expires_at = now + timedelta(days=days) if days else None
        req.decided_by, req.decided_at = p.actor.label, now
        req.message = (
            _("{username} was already in {name}.", username=username, name=chosen.name)
            if was_member
            else None
        )
        await self.audit.record(
            "access_request.approve",
            p.actor,
            organization_id=org_id,
            target_type="application",
            target_id=req.application_id,
            details=details
            | {
                "group": chosen.name,
                "expires_at": req.expires_at and req.expires_at.isoformat(),
                "was_member": was_member,
            },
        )
        await self.db.commit()
        return await self._fresh(req_id)

    async def revoke(self, p: Principal, org_id: UUID, req_id: UUID) -> AccessRequest:
        await self._manage(p, org_id, "revoke")
        req = await self._get(org_id, req_id)
        if req.status != "approved":
            raise InvalidOperationError(_("This access is not (or no longer) active."))
        await self.db.commit()
        await end_access(self.db, req_id, self._client, "revoked", p.actor)
        return await self._fresh(req_id)


async def end_access(db, req_id: UUID, client_factory, status: str, actor: Actor) -> bool:  # type: ignore[no-untyped-def]
    """Haalt de gebruiker uit de groep (tenzij hij er al in zat) en sluit de aanvraag af.

    Claimt de aanvraag eerst atomair (status approved -> ending), zodat twee nodes of een
    intrekking tijdens de planner het niet dubbel doen.
    """
    claimed = await db.execute(
        update(AccessRequest)
        .where(AccessRequest.id == req_id, AccessRequest.status == "approved")
        .values(status="ending")
        .returning(AccessRequest.id)
    )
    if claimed.scalar_one_or_none() is None:
        await db.rollback()
        return False
    await db.commit()
    req = await db.get(AccessRequest, req_id)
    error = None
    if not req.was_member and req.group_pk and req.authentik_user_pk is not None:
        try:
            async with client_factory() as client:
                await client.remove_user_from_group(req.group_pk, req.authentik_user_pk)
        except AuthentikError as exc:
            error = exc.message
    req = await db.get(AccessRequest, req_id)
    if error:
        req.status = "approved"  # opnieuw proberen bij de volgende ronde
        req.message = _("Removing from the group failed: {error}", error=error)
    else:
        req.status = status
        req.ended_at = datetime.now(UTC)
        req.message = None if not req.was_member else req.message
    await AuditService(db).record(
        f"access_request.{'expire' if status == 'expired' else 'revoke'}",
        actor,
        outcome="failure" if error else "success",
        organization_id=req.organization_id,
        target_type="application",
        target_id=req.application_id,
        details={
            "application": req.application.name,
            "user": req.user.username,
            "group": req.group_name,
            "kept_in_group": req.was_member,
            **({"error": error} if error else {}),
        },
    )
    await db.commit()
    return error is None


async def expire_due(settings: Settings, client_factory=None) -> int:  # type: ignore[no-untyped-def]
    """Haalt verlopen tijdelijke toegang weg. Geeft het aantal afgesloten aanvragen terug."""
    if not settings.authentik_api_enabled:
        return 0

    def default() -> AuthentikClient:
        token = settings.authentik_api_token
        return AuthentikClient(
            settings.authentik_base_url,
            token.get_secret_value() if token else "",
            verify_tls=settings.authentik_verify_tls,
            timeout=settings.authentik_http_timeout_seconds,
        )

    factory = client_factory or default
    async with get_sessionmaker()() as db:
        due = (
            await db.scalars(
                select(AccessRequest.id).where(
                    AccessRequest.status == "approved",
                    AccessRequest.expires_at.is_not(None),
                    AccessRequest.expires_at <= datetime.now(UTC),
                )
            )
        ).all()
        done = 0
        for req_id in due:
            try:
                if await end_access(db, req_id, factory, "expired", Actor.system("access-expiry")):
                    done += 1
            except Exception:
                log.exception("Ending temporary access %s failed", req_id)
                await db.rollback()
    return done


async def _run(settings: Settings, client_factory=None) -> None:  # type: ignore[no-untyped-def]
    await asyncio.sleep(60)
    while True:
        try:
            from app import plugins

            if not await plugins.skip_round("authentik", settings):
                async with job_runs.track("tijdelijke-toegang"):
                    await expire_due(settings, client_factory)
        except Exception:
            log.exception("Temporary access: round failed")
        await asyncio.sleep(CHECK_SECONDS)


def start_expirer(settings: Settings, client_factory=None) -> asyncio.Task:  # type: ignore[no-untyped-def]
    return asyncio.create_task(_run(settings, client_factory), name="access-expiry")


async def stop_expirer(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
