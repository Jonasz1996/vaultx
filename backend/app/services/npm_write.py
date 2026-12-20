"""Authentik-bescherming zetten of weghalen op NPM proxy hosts, met controle en rollback.

Een mislukte schrijfactie zet een host in NPM meteen offline: NPM test de
nieuwe config met `nginx -t`, verwijdert ze bij een fout en antwoordt toch 200
(onderzoek 03, A9). Daarom gaat elke wijziging zo:

1. Live de host uit NPM lezen en controleren dat hij niet veranderde sinds het
   voorbeeld dat de gebruiker zag (modified_on).
2. Plan maken (npm_protect.py); weigeren bij elk blokkerend punt.
3. Controle vooraf: de host aanspreken zoals een bezoeker zonder sessie
   (npm_probe.py), zodat VaultX weet dat die controle werkt.
4. Wijziging schrijven en meteen `meta.nginx_online` in het antwoord nakijken.
5. Host opnieuw lezen en opnieuw aanspreken: zonder sessie hoort een bezoeker
   nu naar Authentik doorverwezen te worden.
6. Faalt 4 of 5: de momentopname van stap 1 terugschrijven en nagaan dat de
   host weer online is.

Elke stap staat in het journaal (npm_changes) en de uitkomst in de auditlog.

Fase 4: staat er een Authentik-outpost op de koppeling, dan maakt VaultX tussen
stap 3 en 4 ook de Authentik-kant aan (authentik_protect.py): provider,
applicatie, groepsbindingen en de toewijzing aan de outpost. Faalt daarna iets,
dan draait VaultX zowel NPM als Authentik terug. Bij weghalen ruimt VaultX na
een gelukte wijziging in NPM op wat het in Authentik aanmaakte.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    InvalidOperationError,
    NotFoundError,
    PermissionDeniedError,
    UpstreamError,
)
from app.core.i18n import _
from app.models import AuthentikProtection, DiscoveredHost, NpmChange, NpmChangeStatus, NpmConnection
from app.repositories import (
    ApplicationRepository,
    AuthentikProtectionRepository,
    DiscoveredHostRepository,
    NpmChangeRepository,
    OrganizationRepository,
    TeamRepository,
)
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.authentik_icons import IconFor
from app.services.authentik_protect import (
    AccessChanger,
    AccessPlan,
    AccessResult,
    AkPlan,
    AkState,
    AuthentikProtector,
    access_label,
)
from app.services.npm import ClientFactory, NpmService
from app.services.npm_client import NPMClient, NPMError
from app.services.npm_probe import Prober, ProbeResult, ProbeTarget, judge, make_prober
from app.services.npm_protect import Action, Plan, applied, make_plan, own_hosts
from app.services.principal import Actor, Principal

log = logging.getLogger(__name__)

# Een wijziging die zo lang op 'running' blijft staan, is onderbroken (node herstart).
STALE_AFTER = timedelta(minutes=10)
ROLLBACK_ATTEMPTS = 3
# nginx herlaadt asynchroon; geef de nieuwe workers even de tijd voor de controle.
PROBE_ATTEMPTS = 3
PROBE_DELAY_SECONDS = 1.0
# Een outpost laadt een nieuwe provider pas na een paar seconden, op een drukke host soms pas na
# een halve minuut (gezien in CI met de ingebouwde outpost). Daarom tot een minuut proberen.
PROBE_ATTEMPTS_AFTER_AUTHENTIK = 40
PROBE_DELAY_AFTER_AUTHENTIK = 1.5
MAX_NGINX_ERROR = 2000


AuthentikFactory = Callable[[], AuthentikClient]


@dataclass(slots=True)
class PlanView:
    plan: Plan
    domain: str
    probe: ProbeTarget | None
    # Fase 4: wat VaultX in Authentik doet (None = niets, Authentik staat niet op de koppeling).
    authentik: dict[str, Any] | None = None
    authentik_steps: list[str] = field(default_factory=list)

    @property
    def can_apply(self) -> bool:
        return self.plan.has_changes


def _domains(raw: dict[str, Any]) -> list[str]:
    return [d for d in raw.get("domain_names") or [] if isinstance(d, str) and "*" not in d]


def probe_target(conn: NpmConnection, raw: dict[str, Any]) -> ProbeTarget | None:
    domain = next(iter(_domains(raw)), None)
    if not domain:
        return None
    address = conn.probe_host or urlsplit(conn.base_url).hostname or ""
    https = bool(raw.get("certificate_id"))
    return ProbeTarget(
        scheme="https" if https else "http",
        address=address,
        port=conn.probe_https_port if https else conn.probe_http_port,
        domain=domain,
    )


@dataclass
class AccessView:
    """Backlog 247: voorbeeld of uitkomst van een wijziging van de toegang."""

    domain: str
    previous: str
    plan: AccessPlan
    org_slug: str
    application: str | None = None
    result: AccessResult | None = None


class _Abort(Exception):
    """Stopt de wijziging voor er iets in NPM veranderde."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NpmWriteService:
    def __init__(
        self,
        db: AsyncSession,
        settings: Settings,
        client_factory: ClientFactory | None = None,
        prober: Prober | None = None,
        authentik_factory: AuthentikFactory | None = None,
        icon_for: IconFor | None = None,
    ) -> None:
        self.icon_for = icon_for
        self.db = db
        self.settings = settings
        self.npm = NpmService(db, settings, client_factory)
        self.hosts = DiscoveredHostRepository(db)
        self.changes = NpmChangeRepository(db)
        self.prober = prober or make_prober(settings.npm_http_timeout_seconds)
        self.audit = self.npm.audit
        self.protections = AuthentikProtectionRepository(db)
        self.authentik_factory = authentik_factory or self._default_authentik_client

    def _default_authentik_client(self) -> AuthentikClient:
        token = self.settings.authentik_api_token
        return AuthentikClient(
            self.settings.authentik_base_url,
            token.get_secret_value() if token else "",
            verify_tls=self.settings.authentik_verify_tls,
            timeout=self.settings.authentik_http_timeout_seconds,
        )

    def _protector(self, client: AuthentikClient) -> AuthentikProtector:
        return AuthentikProtector(
            client,
            authorization_flow=self.settings.authentik_authorization_flow,
            invalidation_flow=self.settings.authentik_invalidation_flow,
            icon_for=self.icon_for,
        )

    # ------------------------------------------------------------ helpers

    async def _load(
        self, p: Principal, org_id: UUID, conn_id: UUID, host_id: UUID, action: str
    ) -> tuple[NpmConnection, DiscoveredHost]:
        conn = await self.npm.get_connection(p, org_id, conn_id)
        host = await self.hosts.in_connection(conn_id, host_id)
        if host is None:
            raise NotFoundError(_("Host not found"))
        if not p.can_manage_org(org_id):
            raise await self.audit.deny(
                f"npm_host.{action}",
                p.actor,
                organization_id=org_id,
                target_type="npm_host",
                target_id=host_id,
            )
        if host.removed_at is not None:
            raise InvalidOperationError(_("This host is no longer in NPM"))
        return conn, host

    async def _client(self, conn: NpmConnection) -> NPMClient:
        try:
            secret = self.npm._open(conn)
        except Exception as exc:  # InvalidTag, ValueError
            raise UpstreamError(_("The stored NPM password can't be decrypted. Fill it in again.")) from exc
        client = self.npm.client_factory(conn)
        try:
            await client.login(conn.identity, secret)
        except NPMError:
            await client.aclose()
            raise
        return client

    @staticmethod
    def _connection_checks(plan: Plan, conn: NpmConnection) -> None:
        if not conn.write_enabled:
            plan.block(
                "write_disabled",
                _(
                    "Writing to this NPM is off. Turn on 'VaultX may change' on the connection; the "
                    "NPM account then needs 'Proxy Hosts: Manage'."
                ),
            )

    # ------------------------------------------------------------ voorbeeld

    async def _ak_context(self, org_id: UUID, host: DiscoveredHost) -> dict[str, Any]:
        """Gegevens uit de database die het Authentik-plan nodig heeft (voor het netwerkverkeer)."""
        org = await OrganizationRepository(self.db).get(org_id)
        teams = await TeamRepository(self.db).list_for_org(org_id)
        app = await ApplicationRepository(self.db).get(host.application_id) if host.application_id else None
        previous = await self.protections.for_host(host.connection_id, host.npm_id)
        return {
            "org_slug": org.slug if org else "",
            "team_slugs": {t.slug for t in teams},
            "app_name": (app.name if app else None) or host.primary_domain,
            "previous": AkState.from_row(previous) if previous else None,
        }

    async def _ak_plan(
        self,
        client: AuthentikClient,
        conn: NpmConnection,
        raw: dict[str, Any],
        access: str,
        ctx: dict[str, Any],
    ) -> AkPlan:
        domains = _domains(raw)
        assert conn.authentik_outpost_pk
        return await self._protector(client).plan(
            domain=domains[0] if domains else None,
            https=bool(raw.get("certificate_id")),
            other_domains=domains[1:],
            app_name=ctx["app_name"],
            outpost_pk=conn.authentik_outpost_pk,
            access=access,
            org_slug=ctx["org_slug"],
            team_slugs=ctx["team_slugs"],
            group_prefix=self.settings.oidc_group_prefix,
            previous=ctx["previous"],
        )

    async def preview(
        self,
        p: Principal,
        org_id: UUID,
        conn_id: UUID,
        host_id: UUID,
        action: Action,
        access: str = "organization",
    ) -> PlanView:
        conn, host = await self._load(p, org_id, conn_id, host_id, action)
        ctx = await self._ak_context(org_id, host)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        try:
            client = await self._client(conn)
            async with client:
                raw = await client.proxy_host(host.npm_id)
        except NPMError as exc:
            raise UpstreamError(exc.message) from exc
        plan = make_plan(action, raw, conn.authentik_outpost_url, own_hosts(self.settings))
        self._connection_checks(plan, conn)
        target = probe_target(conn, raw)
        if target is None and not plan.blocked:
            plan.warn(
                "no_probe",
                _("The host only has wildcard domains; VaultX can't check the result itself."),
            )
        view = PlanView(plan=plan, domain=host.primary_domain, probe=target)
        if action == "protect":
            await self._preview_authentik(view, conn, raw, access, ctx)
        else:
            previous: AkState | None = ctx["previous"]
            if previous is not None:
                view.authentik_steps = previous.removal_steps()
                view.authentik = {"remove": previous.as_dict()}
                if view.authentik_steps and not self.settings.authentik_api_enabled:
                    plan.warn(
                        "authentik_api_missing",
                        _(
                            (
                                "The Authentik API is not set up (Integrations > Authentik API); VaultX "
                                "can't clean up the Authentik objects: {value}."
                            ),
                            value=previous.leftovers(),
                        ),
                    )
        plan.steps = view.authentik_steps + plan.steps
        return view

    async def _preview_authentik(
        self, view: PlanView, conn: NpmConnection, raw: dict[str, Any], access: str, ctx: dict[str, Any]
    ) -> None:
        plan = view.plan
        if not conn.authentik_outpost_pk:
            if plan.blocked:
                return
            plan.info(
                "authentik_manual",
                _(
                    "VaultX creates nothing in Authentik: provide a proxy provider in forward-auth "
                    "mode on your outpost yourself, or choose an outpost on the connection to let "
                    "VaultX do it."
                ),
            )
            return
        if not self.settings.authentik_api_enabled:
            plan.block(
                "authentik_api_missing",
                _(
                    "The connection has an Authentik outpost, but the Authentik API is not set up on "
                    "the VaultX server (Integrations > Authentik API)."
                ),
            )
            return
        try:
            async with self.authentik_factory() as client:
                ak = await self._ak_plan(client, conn, raw, access, ctx)
        except AuthentikError as exc:
            plan.block("authentik_error", f"Authentik: {exc.message}")
            return
        plan.checks.extend(ak.checks)
        view.authentik_steps = ak.steps
        view.authentik = {**ak.summary(), "access_label": access_label(access, ctx["org_slug"])}

    # ------------------------------------------------------------ uitvoeren

    async def apply(
        self,
        p: Principal,
        org_id: UUID,
        conn_id: UUID,
        host_id: UUID,
        action: Action,
        *,
        expected_modified_on: str | None,
        verify: bool = True,
        access: str = "organization",
    ) -> NpmChange:
        conn, host = await self._load(p, org_id, conn_id, host_id, action)
        actor = p.actor
        ctx = await self._ak_context(org_id, host)
        use_authentik = action == "protect" and bool(conn.authentik_outpost_pk)
        if use_authentik and not self.settings.authentik_api_enabled:
            raise InvalidOperationError(_("The Authentik API is not set up on the VaultX server"))
        ctx["use_authentik"] = use_authentik
        ctx["access"] = access
        if not conn.write_enabled:
            raise InvalidOperationError(_("Writing to this NPM is switched off on the connection"))

        now = datetime.now(UTC)
        for stale in await self.changes.stale_running(conn.id, host.npm_id, now - STALE_AFTER):
            stale.status = NpmChangeStatus.interrupted.value
            stale.finished_at = now
            stale.message = _("Interrupted (did VaultX restart during the change?). Check the host in NPM.")
        change = self.changes.add(
            NpmChange(
                organization_id=org_id,
                connection_id=conn.id,
                host_id=host.id,
                npm_id=host.npm_id,
                domain=host.primary_domain[:255],
                action=action,
                status=NpmChangeStatus.running.value,
                verified=verify,
                actor_user_id=p.user.id,
                actor_label=actor.label,
                before={},
                created_at=now,
            )
        )
        try:
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ConflictError(_("A change on this host is already running")) from exc
        change_id = change.id

        final_raw: dict[str, Any] | None = None
        result: dict[str, Any] = {}
        try:
            client = await self._client(conn)
            async with client:
                final_raw = await self._run(
                    client, conn, host.npm_id, action, expected_modified_on, verify, result, ctx
                )
        except _Abort as exc:
            result.setdefault("status", NpmChangeStatus.refused.value)
            result["message"] = exc.message
        except NPMError as exc:
            # Fout vóór er iets geschreven werd (aanmelden, lezen): niets veranderd.
            result.setdefault("status", NpmChangeStatus.refused.value)
            result["message"] = f"NPM: {exc.message}"
        except Exception:
            log.exception("NPM change %s went unexpectedly wrong", change_id)
            result["status"] = NpmChangeStatus.interrupted.value
            result["message"] = _("Unexpected error during the change. Check the host in NPM.")
            raise
        finally:
            await self._finish(change_id, conn.id, action, result, final_raw, actor)
        return await self._get_change(change_id)

    async def _run(
        self,
        client: NPMClient,
        conn: NpmConnection,
        npm_id: int,
        action: Action,
        expected_modified_on: str | None,
        verify: bool,
        result: dict[str, Any],
        ctx: dict[str, Any],
    ) -> dict[str, Any]:
        raw = await client.proxy_host(npm_id)
        if expected_modified_on and raw.get("modified_on") != expected_modified_on:
            raise _Abort(_("The host was changed in NPM since the preview. Review the preview again."))
        plan = make_plan(action, raw, conn.authentik_outpost_url, own_hosts(self.settings))
        result["before"] = plan.before
        if plan.blocked:
            raise _Abort(" ".join(c.message for c in plan.checks if c.level == "block"))
        if not plan.has_changes:
            raise _Abort(_("There is nothing to change."))
        result["after"] = plan.after
        result["steps"] = plan.steps

        target = probe_target(conn, raw)
        before_probe: ProbeResult | None = None
        if verify:
            if target is None:
                raise _Abort(_("VaultX can't check this host (only wildcard domains). Run without a check."))
            before_probe = await self.prober(target)
            result["probe_before"] = before_probe.as_dict()
            if before_probe.error:
                raise _Abort(
                    _(
                        (
                            "VaultX can't reach the host to check the result ({url}: {error}). Set the "
                            "check address on the connection, or run without a check."
                        ),
                        url=before_probe.url,
                        error=before_probe.error,
                    )
                )

        ak_client: AuthentikClient | None = None
        ak_state: AkState | None = None
        if ctx.get("use_authentik"):
            ak_client = self.authentik_factory()
        try:
            if ak_client is not None:
                ak_state = await self._apply_authentik(ak_client, conn, raw, ctx, result)
                result["steps"] = result["authentik"]["plan"]["steps"] + plan.steps

            async def rollback(reason: str) -> dict[str, Any]:
                restored = await self._rollback(client, npm_id, plan, reason, result, before_probe, target)
                if ak_client is not None and ak_state is not None:
                    await self._undo_authentik(ak_client, ak_state, result)
                return restored

            ak_plan = (result.get("authentik") or {}).get("plan") or {}
            changed_authentik = any(
                ak_plan.get(k) for k in ("create_provider", "create_application", "assign_outpost")
            )
            current = await self._write(
                client,
                npm_id,
                action,
                plan,
                result,
                before_probe,
                target,
                verify,
                rollback,
                slow_probe=changed_authentik,
            )
            if result.get("status") == NpmChangeStatus.applied.value and action == "unprotect":
                await self._cleanup_authentik(ctx, result)
            return current
        finally:
            if ak_client is not None:
                await ak_client.aclose()

    async def _apply_authentik(
        self,
        ak_client: AuthentikClient,
        conn: NpmConnection,
        raw: dict[str, Any],
        ctx: dict[str, Any],
        result: dict[str, Any],
    ) -> AkState:
        """Authentik-kant aanmaken; bij een fout terugdraaien en de wijziging stoppen (_Abort)."""
        try:
            ak_plan = await self._ak_plan(ak_client, conn, raw, ctx["access"], ctx)
        except AuthentikError as exc:
            raise _Abort(f"Authentik: {exc.message}") from exc
        result["authentik"] = {"plan": ak_plan.summary()}
        if ak_plan.blocked:
            raise _Abort(" ".join(c.message for c in ak_plan.checks if c.level == "block"))
        assert ak_plan.domain and ak_plan.external_host and conn.authentik_outpost_pk
        state = AkState(
            domain=ak_plan.domain,
            external_host=ak_plan.external_host,
            access=ctx["access"],
            outpost_pk=conn.authentik_outpost_pk,
        )
        try:
            await self._protector(ak_client).apply(ak_plan, state)
        except AuthentikError as exc:
            result["authentik"]["state"] = state.as_dict()
            await self._undo_authentik(ak_client, state, result)
            undo_error = result["authentik"].get("undo_error")
            if undo_error:
                result["status"] = NpmChangeStatus.rollback_failed.value
                raise _Abort(
                    _(
                        (
                            "Authentik: {message} Rolling back in Authentik failed ({undo_error}); delete "
                            "by hand: {value}. NPM was not changed."
                        ),
                        message=exc.message,
                        undo_error=undo_error,
                        value=state.leftovers(),
                    )
                ) from exc
            raise _Abort(
                _(
                    "Authentik: {message} What VaultX already created is gone again; NPM was not changed.",
                    message=exc.message,
                )
            ) from exc
        result["authentik"]["state"] = state.as_dict()
        return state

    async def _undo_authentik(
        self, ak_client: AuthentikClient, state: AkState, result: dict[str, Any]
    ) -> None:
        leftovers = state.leftovers()
        errors = await self._protector(ak_client).undo(state)
        ak = result.setdefault("authentik", {})
        ak["state"] = state.as_dict()
        if errors:
            ak["undo_error"] = "; ".join(errors)[:MAX_NGINX_ERROR]
            if result.get("status") == NpmChangeStatus.rolled_back.value:
                result["status"] = NpmChangeStatus.rollback_failed.value
                result["message"] += _(
                    " Rolling back in Authentik failed ({undo_error}); delete by hand: {leftovers}.",
                    undo_error=ak["undo_error"],
                    leftovers=leftovers,
                )
        elif leftovers:
            ak["undone"] = True
            if result.get("status") == NpmChangeStatus.rolled_back.value:
                result["message"] += _(
                    " What VaultX created in Authentik is gone again too ({leftovers}).", leftovers=leftovers
                )

    async def _cleanup_authentik(self, ctx: dict[str, Any], result: dict[str, Any]) -> None:
        """Na weghalen in NPM: opruimen wat VaultX in Authentik aanmaakte."""
        previous: AkState | None = ctx["previous"]
        if previous is None:
            return
        ak = result.setdefault("authentik", {})
        ak["remove"] = previous.as_dict()
        leftovers = previous.leftovers()
        if not leftovers:
            ak["removed"] = True
            return
        if not self.settings.authentik_api_enabled:
            ak["cleanup_error"] = _("Authentik API not set up")
        else:
            try:
                async with self.authentik_factory() as ak_client:
                    errors = await self._protector(ak_client).undo(previous)
            except AuthentikError as exc:
                errors = [exc.message]
            if errors:
                ak["cleanup_error"] = "; ".join(errors)[:MAX_NGINX_ERROR]
        if ak.get("cleanup_error"):
            result["message"] += _(
                " Cleaning up in Authentik failed ({cleanup_error}); delete by hand: {value}.",
                cleanup_error=ak["cleanup_error"],
                value=previous.leftovers(),
            )
        else:
            ak["removed"] = True
            result["message"] += _(" Deleted in Authentik: {leftovers}.", leftovers=leftovers)

    async def _write(
        self,
        client: NPMClient,
        npm_id: int,
        action: Action,
        plan: Plan,
        result: dict[str, Any],
        before_probe: ProbeResult | None,
        target: ProbeTarget | None,
        verify: bool,
        rollback: Callable[[str], Any],
        *,
        slow_probe: bool,
    ) -> dict[str, Any]:
        # Vanaf hier verandert NPM. Elke fout leidt tot terugzetten.
        try:
            saved = await client.update_proxy_host(npm_id, plan.after)
        except NPMError as exc:
            return await rollback(_("NPM refused the change: {message}", message=exc.message))
        meta = saved.get("meta") or {}
        if meta.get("nginx_online") is False:
            result["nginx_error"] = str(meta.get("nginx_err") or "")[:MAX_NGINX_ERROR]
            return await rollback(_("nginx in NPM refused the new config; the host was briefly offline."))
        try:
            current = await client.proxy_host(npm_id)
        except NPMError as exc:
            return await rollback(_("Host could not be read back: {message}", message=exc.message))
        drift = not applied(plan, current)

        if verify and target is not None:
            after_probe = await self._probe_until_ok(action, before_probe, target, slow=slow_probe)
            result["probe_after"] = after_probe.as_dict()
            reason = judge(action, before_probe, after_probe, provider_by_vaultx=slow_probe)
            if reason:
                return await rollback(reason)

        result["status"] = NpmChangeStatus.applied.value
        if action == "protect":
            result["message"] = _("Authentik protection is on.")
        else:
            result["message"] = _("Authentik protection was removed.")
        if not verify:
            result["message"] += _(" Not checked: VaultX didn't reach the host afterwards.")
        if drift:
            result["message"] += _(
                " Note: NPM doesn't show exactly what VaultX wrote; check the host in NPM."
            )
        return current

    async def _probe_until_ok(
        self, action: Action, before: ProbeResult | None, target: ProbeTarget, *, slow: bool = False
    ) -> ProbeResult:
        attempts = PROBE_ATTEMPTS_AFTER_AUTHENTIK if slow else PROBE_ATTEMPTS
        delay = PROBE_DELAY_AFTER_AUTHENTIK if slow else PROBE_DELAY_SECONDS
        result = await self.prober(target)
        for _unused in range(attempts - 1):
            if judge(action, before, result, provider_by_vaultx=slow) is None:
                break
            await asyncio.sleep(delay)
            result = await self.prober(target)
        return result

    async def _rollback(
        self,
        client: NPMClient,
        npm_id: int,
        plan: Plan,
        reason: str,
        result: dict[str, Any],
        before_probe: ProbeResult | None,
        target: ProbeTarget | None,
    ) -> dict[str, Any]:
        last_error = ""
        for attempt in range(ROLLBACK_ATTEMPTS):
            try:
                restored = await client.update_proxy_host(npm_id, plan.before)
            except NPMError as exc:
                last_error = exc.message
            else:
                if (restored.get("meta") or {}).get("nginx_online") is not False:
                    result["status"] = NpmChangeStatus.rolled_back.value
                    result["message"] = _("{reason} The previous config was restored.", reason=reason)
                    if before_probe is not None and target is not None:
                        restored_probe = await self.prober(target)
                        for _unused in range(PROBE_ATTEMPTS - 1):
                            if restored_probe.status == before_probe.status:
                                break
                            await asyncio.sleep(PROBE_DELAY_SECONDS)
                            restored_probe = await self.prober(target)
                        result["probe_restored"] = restored_probe.as_dict()
                        if restored_probe.status != before_probe.status:
                            result["message"] += _(
                                " After restoring, the host answers {value} (before: {value2}).",
                                value=restored_probe.summary(),
                                value2=before_probe.summary(),
                            )
                    return restored
                last_error = str((restored.get("meta") or {}).get("nginx_err") or "nginx-fout")[:300]
            await asyncio.sleep(0.5 * (attempt + 1))
        result["status"] = NpmChangeStatus.rollback_failed.value
        result["message"] = _(
            (
                "{reason} Restoring did NOT succeed ({last_error}). The host may be offline: restore "
                "the Advanced config and custom locations in NPM as in 'Before' of this change."
            ),
            reason=reason,
            last_error=last_error,
        )
        try:
            return await client.proxy_host(npm_id)
        except NPMError:
            return {}

    async def _finish(
        self,
        change_id: UUID,
        conn_id: UUID,
        action: str,
        result: dict[str, Any],
        final_raw: dict[str, Any] | None,
        actor: Actor,
    ) -> None:
        change = await self.changes.get(change_id)
        conn = await self.npm.connections.get(conn_id)
        if change is None or conn is None:
            return
        change.status = result.get("status", NpmChangeStatus.interrupted.value)
        change.message = result.get("message")
        change.before = result.get("before") or {}
        change.after = result.get("after")
        change.probe_before = result.get("probe_before")
        change.probe_after = result.get("probe_after")
        change.nginx_error = result.get("nginx_error")
        change.authentik = result.get("authentik")
        change.finished_at = datetime.now(UTC)
        await self._store_protection(change, result)
        if final_raw and final_raw.get("id") == change.npm_id:
            await self.npm.refresh_host(conn, final_raw)
        outcome = "success" if change.status == NpmChangeStatus.applied.value else "failure"
        await self.audit.record(
            f"npm_host.{action}",
            actor,
            outcome=outcome,
            organization_id=change.organization_id,
            target_type="npm_host",
            target_id=change.host_id,
            details={
                "domain": change.domain,
                "npm_id": change.npm_id,
                "connection": conn.name,
                "status": change.status,
                "verified": change.verified,
                "message": change.message,
                "steps": result.get("steps", []),
                "change_id": str(change.id),
                **({"authentik": _audit_authentik(result["authentik"])} if result.get("authentik") else {}),
            },
        )
        await self.db.commit()

    async def _store_protection(self, change: NpmChange, result: dict[str, Any]) -> None:
        """authentik_protections bijwerken na een gelukte (of half gelukte) wijziging."""
        ak = result.get("authentik") or {}
        row = await self.protections.for_host(change.connection_id, change.npm_id)
        if change.action == "protect" and change.status == NpmChangeStatus.applied.value and ak.get("state"):
            values = {k: v for k, v in ak["state"].items() if k in AkState.__slots__}  # type: ignore[attr-defined]
            if row is None:
                row = self.protections.add(
                    AuthentikProtection(
                        organization_id=change.organization_id,
                        connection_id=change.connection_id,
                        npm_id=change.npm_id,
                        **values,
                    )
                )
            else:
                for k, v in values.items():
                    setattr(row, k, v)
                row.cleanup_error = None
        elif change.action == "unprotect" and change.status == NpmChangeStatus.applied.value and row:
            if ak.get("cleanup_error"):
                row.cleanup_error = ak["cleanup_error"]
                for k, v in (ak.get("remove") or {}).items():
                    if k in ("outpost_assigned", "provider_created", "application_created"):
                        setattr(row, k, v)
            else:
                await self.protections.delete(row)
        elif (
            change.action == "protect"
            and row
            and ak.get("state")
            and change.status != NpmChangeStatus.applied.value
        ):
            # Teruggedraaid: wat er nog van VaultX in Authentik staat, volgt de toestand na het terugdraaien.
            for k in ("outpost_assigned", "provider_created", "application_created"):
                setattr(row, k, bool(getattr(row, k)) and bool(ak["state"].get(k)))

    # ------------------------------------------------------------ toegang wijzigen (backlog 247)

    async def _access_run(
        self, p: Principal, org_id: UUID, conn_id: UUID, host_id: UUID, access: str | None, *, apply: bool
    ) -> AccessView:
        conn, host = await self._load(p, org_id, conn_id, host_id, "access")
        row = await self.protections.for_host(conn.id, host.npm_id)
        if row is None:
            raise InvalidOperationError(_("VaultX didn't protect this host with Authentik"))
        ctx = await self._ak_context(org_id, host)
        state = AkState.from_row(row)
        access = access or state.access  # zonder keuze: de huidige toegang nalezen (en herstellen)
        view = AccessView(
            domain=host.primary_domain,
            previous=state.access,
            plan=AccessPlan(access=access, previous=state.access),
            org_slug=ctx["org_slug"],
            application=state.application_slug,
        )
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        if not self.settings.authentik_api_enabled:
            view.plan.block(
                "authentik_api_missing",
                _(
                    "The Authentik API is not set up (Integrations > Authentik API); VaultX can't "
                    "change the access."
                ),
            )
            return view
        try:
            async with self.authentik_factory() as client:
                changer = AccessChanger(client)
                view.plan = await changer.plan(
                    state,
                    access,
                    org_slug=ctx["org_slug"],
                    team_slugs=ctx["team_slugs"],
                    group_prefix=self.settings.oidc_group_prefix,
                )
                if apply and not view.plan.blocked and view.plan.changes:
                    view.result = await changer.apply(view.plan)
        except AuthentikError as exc:
            view.plan.block("authentik_error", f"Authentik: {exc.message}")
        return view

    async def preview_access(
        self, p: Principal, org_id: UUID, conn_id: UUID, host_id: UUID, access: str | None
    ) -> AccessView:
        """Wat VaultX in Authentik zou wijzigen om de toegang van een beschermde host te wijzigen.

        Zonder `access` vergelijkt het voorbeeld de huidige toegang met de bindingen in Authentik."""
        return await self._access_run(p, org_id, conn_id, host_id, access, apply=False)

    async def apply_access(
        self, p: Principal, org_id: UUID, conn_id: UUID, host_id: UUID, access: str
    ) -> AccessView:
        """De toegang wijzigen; de groepen die VaultX nu bindt, komen in authentik_protections."""
        view = await self._access_run(p, org_id, conn_id, host_id, access, apply=True)
        plan = view.plan
        if view.result is None:
            blocks = [c.message for c in plan.checks if c.level == "block"]
            view.result = (
                AccessResult("refused", " ".join(blocks))
                if blocks
                else AccessResult("unchanged", _("Nothing to change."))
            )
            if blocks:
                return view
        if view.result.status in ("applied", "rollback_failed"):
            host = await self.hosts.in_connection(conn_id, host_id)
            assert host is not None
            row = await self.protections.for_host(conn_id, host.npm_id)
            if row is not None and view.result.status == "applied":
                row.access = plan.access
                row.groups = view.result.groups
            elif row is not None:
                # Bindingen die VaultX maakte maar niet meer weg kreeg, blijven de zijne (zie apply).
                row.groups = sorted({*row.groups, *view.result.groups})
        if view.result.status != "unchanged":
            await self.audit.record(
                "npm_host.access",
                p.actor,
                outcome="success" if view.result.status == "applied" else "failure",
                organization_id=org_id,
                target_type="npm_host",
                target_id=host_id,
                details={
                    "domain": view.domain,
                    "van": view.previous,
                    "naar": plan.access,
                    "status": view.result.status,
                    "authentik": {
                        "application": view.application,
                        "added": [g["name"] for g in plan.add],
                        "removed": [b["name"] for b in plan.remove],
                        "groups": view.result.groups if view.result.status == "applied" else None,
                        "undone": view.result.status == "rolled_back",
                        "error": view.result.message if view.result.status == "rollback_failed" else None,
                        "left": view.result.groups if view.result.status == "rollback_failed" else None,
                    },
                },
            )
        await self.db.commit()
        return view

    async def _get_change(self, change_id: UUID) -> NpmChange:
        change = await self.changes.get(change_id)
        assert change is not None
        await self.db.refresh(change)
        return change

    # ------------------------------------------------------------ journaal

    async def list_changes(
        self, p: Principal, org_id: UUID, conn_id: UUID, host_id: UUID | None = None
    ) -> list[NpmChange]:
        await self.npm.get_connection(p, org_id, conn_id)
        # Het journaal bevat de volledige Advanced-config, met mogelijk geheimen erin.
        if not p.can_manage_org(org_id):
            raise PermissionDeniedError(_("Only administrators of the organization see the change journal"))
        npm_id = None
        if host_id is not None:
            host = await self.hosts.in_connection(conn_id, host_id)
            if host is None:
                raise NotFoundError(_("Host not found"))
            npm_id = host.npm_id
        return await self.changes.for_connection(conn_id, npm_id=npm_id)


def _audit_authentik(ak: dict[str, Any]) -> dict[str, Any]:
    state = ak.get("state") or ak.get("remove") or {}
    return {
        "provider": state.get("provider_name"),
        "application": state.get("application_slug"),
        "outpost": state.get("outpost_name"),
        "groups": state.get("groups"),
        "provider_created": state.get("provider_created"),
        "application_created": state.get("application_created"),
        "undone": ak.get("undone", False),
        "removed": ak.get("removed", False),
        "error": ak.get("undo_error") or ak.get("cleanup_error"),
    }
