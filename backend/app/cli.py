"""Beheer vanaf de commandolijn, voor als niemand meer kan inloggen (bv. Authentik ligt plat).

    python -m app.cli create-user --username jonas --email jonas@example.com --admin
    python -m app.cli set-password jonas
    python -m app.cli reset-vault-2fa jonas@example.com    # telefoon, sleutels en herstelcode kwijt
    python -m app.cli reset-login-2fa jonas                # sleutel voor het wachtwoordlogin kwijt
    python -m app.cli reset-account '<herstelcode>'          # kan niet inloggen: code van de loginpagina
    python -m app.cli item-history jonas@example.com      # vorige versies van kluisitems
    python -m app.cli item-restore jonas@example.com 42   # versie 42 terugzetten als extra item
    python -m app.cli import-linkwarden --dsn postgresql://linkwarden@db/linkwarden --to jonas
    python -m app.cli audit-prune --days 365 --dry-run    # oude auditregels opruimen
    python -m app.cli audit-check                         # elke auditketen nu narekenen
    python -m app.cli purge-trash --days 30 --dry-run     # prullenbak van de kluizen legen
    python -m app.cli verify-backup /var/backups/vaultx/vaultx-20261201-031500.dump --upgrade

Het wachtwoord wordt gevraagd (twee keer, zonder echo) of met --password-stdin van stdin gelezen.
Op de Debian-CT, als root (zie docs/accounts.md):
    set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend
    /opt/vaultx/venv/bin/python -m app.cli set-password jonas
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import logging
import os
import socket
import sys
from dataclasses import dataclass
from datetime import datetime

from app.core.config import get_settings
from app.core.context import RequestMeta
from app.core.db import dispose_engine, get_sessionmaker
from app.core.errors import VaultXError
from app.core.i18n import _
from app.models import User
from app.repositories import UserRepository
from app.services.audit import AuditService
from app.services.password_login import (
    TEMPORARY_PASSWORD_MINUTES,
    check_password_policy,
    clear_login_totp,
    new_temporary_password,
    set_password,
    set_temporary_password,
)
from app.services.principal import Actor
from app.services.sessions import SessionService

log = logging.getLogger("app.cli")


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass(_("New password: "))
    if getpass.getpass(_("Again: ")) != first:
        raise VaultXError(_("The passwords do not match"))
    return first


async def create_user(username: str, email: str, name: str | None, admin: bool, password: str) -> User:
    settings = get_settings()
    async with get_sessionmaker()() as db:
        users = UserRepository(db)
        if await users.login_name_taken({username, email.lower()}):
            raise VaultXError(_("This username or email address is already in use"))
        user = User(
            username=username,
            email=email.lower(),
            email_verified=False,
            display_name=name,
            idp_groups=[],
            admin_granted=admin,
            is_admin=admin,
            is_active=True,
        )
        check_password_policy(settings, password, user)
        set_password(user, password)
        users.add(user)
        await db.flush()
        await AuditService(db).record(
            "user.created",
            Actor.system("cli", RequestMeta()),
            target_type="user",
            target_id=user.id,
            details={"username": username, "email": user.email, "is_admin": admin, "method": "password"},
        )
        await db.commit()
        return user


async def reset_password(login: str, password: str) -> User:
    """Zet het wachtwoord van een account (gebruikersnaam of e-mail, ook een Authentik-account)."""
    settings = get_settings()
    name = login.strip().lower()
    async with get_sessionmaker()() as db:
        users = UserRepository(db)
        matches = [
            u
            for u in (await users.search(query=name, limit=50, offset=0))[0]
            if name in {(u.username or "").lower(), (u.email or "").lower()}
        ]
        if len(matches) != 1:
            raise VaultXError(_("No unique account found for {login}", login=f"{login!r}"))
        user = matches[0]
        check_password_policy(settings, password, user)
        had_password = user.has_password
        set_password(user, password)
        user.is_active = True
        revoked = await SessionService(db, settings).revoke_password_sessions(user.id, "password_reset")
        await AuditService(db).record(
            "user.password_reset" if had_password else "user.password_set",
            Actor.system("cli", RequestMeta()),
            target_type="user",
            target_id=user.id,
            details={"sessions_revoked": revoked},
        )
        await db.commit()
        return user


async def reset_vault_two_factor(email: str) -> str:
    """Tweestapsverificatie van een kluis uitzetten; het master password blijft nodig."""
    from app.repositories import VaultAccountRepository
    from app.services.vault_auth import clear_vault_two_factor, normalize_email

    async with get_sessionmaker()() as db:
        found = await VaultAccountRepository(db).by_email(normalize_email(email))
        account = await VaultAccountRepository(db).lock(found.user_id) if found else None
        if account is None or not account.two_factor_enabled:
            raise VaultXError(_("No vault with two-step login for {email}", email=f"{email!r}"))
        await clear_vault_two_factor(db, get_settings(), account)
        await AuditService(db).record(
            "vault.2fa.disable",
            Actor.system("cli", RequestMeta()),
            target_type="vault",
            target_id=account.user_id,
            details={"via": "cli"},
        )
        await db.commit()
        return account.email


async def delete_empty_user(login: str) -> str:
    """Een account zonder kluis en zonder links verwijderen (bv. een per ongeluk aangemaakt
    Authentik-account). Een account met inhoud weigert het."""
    from sqlalchemy import func, or_, select

    from app.models import User
    from app.services.identity import IdentityService

    name = login.strip().lower()
    async with get_sessionmaker()() as db:
        users = list(
            await db.scalars(
                select(User).where(or_(func.lower(User.email) == name, func.lower(User.username) == name))
            )
        )
        if len(users) != 1:
            raise VaultXError(
                _(
                    "{value} accounts match {login}; give the exact email address or name.",
                    value=len(users),
                    login=f"{login!r}",
                )
            )
        user = users[0]
        if not await IdentityService(db, get_settings()).is_empty(user):
            raise VaultXError(
                _(
                    "{login} has a vault or links; this command does not delete that account.",
                    login=f"{login!r}",
                )
            )
        label = user.email or user.username or str(user.id)
        await AuditService(db).record(
            "user.deleted",
            Actor.system("cli", RequestMeta()),
            target_type="user",
            target_id=user.id,
            details={"email": user.email, "username": user.username, "reason": _("empty account")},
        )
        await db.delete(user)
        await db.commit()
        return label


async def reset_login_two_factor(login: str) -> str:
    """Tweede stap voor het wachtwoordlogin weghalen (sleutels en authenticator-app); het
    wachtwoord blijft nodig."""
    from app.services.password_login import LoginSecurityKeyService

    async with get_sessionmaker()() as db:
        user = await _find_user(db, login)
        svc = LoginSecurityKeyService(db, get_settings())
        if not await svc.keys(user.id) and user.login_totp_secret is None:
            raise VaultXError(_("{login} has no second step for the password login", login=f"{login!r}"))
        await svc.reset(user, Actor.system("cli", RequestMeta()))
        return user.username or user.email or str(user.id)


@dataclass(slots=True)
class AccountReset:
    user: User
    password: str
    valid_until: datetime
    login_keys: int
    vault_two_factor: bool
    sessions_revoked: int
    reactivated: bool
    requested_at: datetime | None = None
    requested_from: str | None = None


async def reset_account(
    login: str | None = None,
    *,
    code: str | None = None,
    password: str | None = None,
    minutes: int = TEMPORARY_PASSWORD_MINUTES,
    keep_vault_2fa: bool = False,
) -> AccountReset:
    """Accountherstel: MFA van het VaultX-login (en standaard van de kluis) weg, alle sessies
    in, en een tijdelijk wachtwoord dat bij de eerste login vervangen moet worden.

    De kluisversleuteling (master password) blijft altijd onaangeroerd: die kan een beheerder
    niet resetten zonder dat de kluisinhoud verloren gaat.

    Met ``code``: de herstelcode die de gebruiker op de loginpagina kreeg (eenmalig, 24 uur
    geldig); het account volgt uit het openstaande verzoek. Zonder code: ``login`` rechtstreeks.
    """
    from app.models import VaultAccount
    from app.services import account_reset
    from app.services.vault_auth import clear_vault_two_factor
    from app.services.webauthn import SCOPE_LOGIN, WebAuthnService

    if minutes < 5 or minutes > 7 * 24 * 60:
        raise VaultXError(_("The validity must be between 5 minutes and 7 days"))
    settings = get_settings()
    temp = password if password is not None else new_temporary_password()
    check_password_policy(settings, temp)
    if (code is None) == (login is None):
        raise VaultXError(_("Give a recovery code or (with --login) a username or email address"))
    async with get_sessionmaker()() as db:
        request = await account_reset.redeem(db, code) if code is not None else None
        try:
            found = await _find_user(db, request.login if request else login)
        except VaultXError:
            if request is None:
                raise
            # De code was echt, maar bij die login hoort geen (eenduidig) account. Code is op.
            await db.commit()
            raise VaultXError(
                _(
                    (
                        "The code is valid, but there is no unique VaultX account for {login}. Nothing was "
                        "changed."
                    ),
                    login=f"{request.login!r}",
                )
            ) from None
        user = await db.get(User, found.id, with_for_update=True)
        assert user is not None
        webauthn = WebAuthnService(db, settings)
        login_keys = len(await webauthn.credentials(user.id, SCOPE_LOGIN))
        await webauthn.delete_all(user.id, SCOPE_LOGIN)
        clear_login_totp(user)
        user.login_recovery_code_hash = None
        vault_2fa = False
        account = await db.get(VaultAccount, user.id, with_for_update=True)
        if account is not None and account.two_factor_enabled and not keep_vault_2fa:
            await clear_vault_two_factor(db, settings, account)
            vault_2fa = True
        had_password = user.has_password
        valid_until = set_temporary_password(user, temp, minutes)
        reactivated = not user.is_active
        user.is_active = True
        # Alle sessies, ook die via Authentik: wie het account misbruikte, ligt eruit.
        revoked = await SessionService(db, settings).revoke_for_user(user.id, "account_reset")
        actor = Actor.system("cli", RequestMeta())
        if vault_2fa:
            await AuditService(db).record(
                "vault.2fa.disable",
                actor,
                target_type="vault",
                target_id=user.id,
                details={"via": _("account recovery (cli)")},
            )
        await AuditService(db).record(
            "user.account_reset",
            actor,
            target_type="user",
            target_id=user.id,
            details={
                "had_password": had_password,
                "temporary_until": valid_until.isoformat(),
                "login_keys_removed": login_keys,
                "vault_2fa_reset": vault_2fa,
                "sessions_revoked": revoked,
                "reactivated": reactivated,
                "password_chosen_by_admin": password is not None,
                "via": "herstelcode" if request else "login",
                **(
                    {
                        "request_id": str(request.id),
                        "requested_at": request.created_at.isoformat(),
                        "requested_from": request.ip_address,
                    }
                    if request
                    else {}
                ),
            },
        )
        await db.commit()
        return AccountReset(
            user,
            temp,
            valid_until,
            login_keys,
            vault_2fa,
            revoked,
            reactivated,
            request.created_at if request else None,
            request.ip_address if request else None,
        )


async def _vault_account(db, email: str):
    from app.repositories import VaultAccountRepository
    from app.services.vault_auth import normalize_email

    account = await VaultAccountRepository(db).by_email(normalize_email(email))
    if account is None:
        raise VaultXError(_("No vault for {email}", email=f"{email!r}"))
    return account


def _present(data: dict) -> str:
    """Welke velden ingevuld zijn (namen, geen inhoud: alles is versleuteld)."""
    login = data.get("login") if isinstance(data.get("login"), dict) else {}
    marks = [
        name
        for name, value in (
            (_("user"), login.get("username")),
            (_("password"), login.get("password")),
            ("totp", login.get("totp")),
            ("uris", login.get("uris")),
            ("passkey", login.get("fido2Credentials")),
            (_("notes"), data.get("notes")),
            (_("fields"), data.get("fields")),
            (_("history"), data.get("passwordHistory")),
        )
        if value
    ]
    return ",".join(marks) or "-"


async def item_history(email: str, item: str | None, limit: int) -> int:
    from uuid import UUID

    from app.repositories import VaultCipherVersionRepository

    async with get_sessionmaker()() as db:
        account = await _vault_account(db, email)
        rows = await VaultCipherVersionRepository(db).for_user(
            account.user_id, UUID(item) if item else None, limit
        )
    if not rows:
        print(_("No saved versions."))
        return 0
    print(_("version\titem\treplaced on (local)\treason\tby\tversion was from\tfilled in"))
    for v in rows:
        print(
            f"{v.id}\t{v.cipher_id}\t{v.replaced_at.astimezone():%Y-%m-%d %H:%M:%S}\t{v.reason}\t"
            f"{v.replaced_by or '-'}\t{v.revision_date.astimezone():%Y-%m-%d %H:%M:%S}\t{_present(v.data)}"
        )
    return 0


async def item_restore(email: str, version_id: int) -> str:
    from app.services.vault import VaultService

    async with get_sessionmaker()() as db:
        account = await _vault_account(db, email)
        copy = await VaultService(db).restore_version_as_copy(
            account.user_id, version_id, Actor.system("cli", RequestMeta())
        )
        return str(copy.id)


async def _find_user(db, login: str) -> User:
    name = login.strip().lower()
    matches = [
        u
        for u in (await UserRepository(db).search(query=name, limit=50, offset=0))[0]
        if name in {(u.username or "").lower(), (u.email or "").lower()}
    ]
    if len(matches) != 1:
        raise VaultXError(_("No unique VaultX account found for {login}", login=f"{login!r}"))
    return matches[0]


async def import_linkwarden(args: argparse.Namespace) -> int:
    """Links importeren uit een Linkwarden-database, een Linkwarden-export of browserbladwijzers."""
    from pathlib import Path

    from app import plugins
    from app.services.link_import import LinkImporter, parse_bookmarks_html, parse_linkwarden_json
    from app.services.linkwarden_db import LinkwardenDatabase

    missing = 0
    if args.dsn:
        with LinkwardenDatabase(args.dsn) as lw:
            if args.list_users:
                for u in lw.users():
                    print(
                        _(
                            "{id}\t{value}\t{value2}\t{collections} collections",
                            id=u.id,
                            value=u.username or "-",
                            value2=u.email or "-",
                            collections=u.collections,
                        )
                    )
                return 0
            lw_user = lw.pick_user(args.source_user)
            data = lw.read(lw_user, Path(args.files) if args.files else None)
            print(_("Linkwarden user {value}: ", value=lw_user.username or lw_user.email), end="")
            # De bestanden worden pas bij het importeren gelezen; tel ontbrekende achteraf.
            importer_db = lw
    else:
        raw = await asyncio.to_thread(Path(args.file).read_text, encoding="utf-8-sig")
        data = (
            parse_bookmarks_html(raw)
            if args.file.lower().endswith((".html", ".htm"))
            else parse_linkwarden_json(raw)
        )
        importer_db = None
    print(
        _("{value} collections and {value2} links read.", value=len(data.collections), value2=len(data.links))
    )
    if args.dry_run:
        for w in data.warnings:
            print(_("  note: {w}", w=w))
        return 0
    if not args.to:
        raise VaultXError(_("Give with --to the VaultX account (username or email) the links go to"))
    try:
        async with get_sessionmaker()() as db:
            await plugins.load(db)  # markeringen enkel als de plugin aan staat
            user = await _find_user(db, args.to)
            res = await LinkImporter(db).apply(user.id, Actor.system("cli", RequestMeta()), data)
    finally:
        if importer_db is not None:
            missing = importer_db.missing_files
    print(
        _(
            (
                "OK for {value}: {collections_created} collections and {links_created} links created, "
                "{links_updated} existing links completed, {tags_created} new tags, {archives_added} "
                "archives, "
            ),
            value=user.username or user.email,
            collections_created=res.collections_created,
            links_created=res.links_created,
            links_updated=res.links_updated,
            tags_created=res.tags_created,
            archives_added=res.archives_added,
        )
        + (
            _("{highlights_added} highlights, ", highlights_added=res.highlights_added)
            if res.highlights_added
            else ""
        )
        + _("{skipped} skipped.", skipped=res.skipped)
    )
    if missing:
        print(
            _(
                "  note: {missing} archive files are in the database but not in {files}",
                missing=missing,
                files=args.files,
            )
        )
    for w in res.warnings:
        print(_("  note: {w}", w=w))
    return 0


def _print_account_reset(res: AccountReset) -> None:
    u = res.user
    until = res.valid_until.astimezone().strftime("%d-%m-%Y %H:%M")
    print(f"Account {u.username or u.email} ({u.email or '-'}) is gereset.")
    if res.requested_at is not None:
        when = res.requested_at.astimezone().strftime("%d-%m-%Y %H:%M")
        print(
            _(
                "Recovery code requested on {when} from {value}.",
                when=when,
                value=res.requested_from or _("unknown address"),
            )
        )
    print()
    print(_("  Temporary password:  {password}", password=res.password))
    print(_("  Valid until:           {until} (reset again after that)", until=until))
    print()
    print(_("Give this password to the user in person. At the first login the user immediately picks"))
    print(_("their own password; the temporary one gives no access to VaultX by itself."))
    print()
    print(_("  - security keys for the password login removed: {login_keys}", login_keys=res.login_keys))
    print(
        _("  - two-step login of the vault (authenticator app, keys, recovery code): ")
        + (_("turned off") if res.vault_two_factor else _("was not on or deliberately kept"))
    )
    print(_("  - VaultX sessions revoked: {sessions_revoked}", sessions_revoked=res.sessions_revoked))
    if res.reactivated:
        print(_("  - the account was deactivated and is active again"))
    print()
    print(_("Not reset: the master password of the vault. The vault is encrypted with it; an"))
    print(_("administrator cannot reset it without losing the vault contents. Lost? Then the only option"))
    print(_("left is to create the vault again (My vault), losing the items."))
    print(_("After logging in, the user sets up a security key and the two-step login of the vault"))
    print(_("again. Everything is in the audit log (user.account_reset)."))


async def export_config(out: str | None) -> int:
    from app.services.config_export import ConfigExportService

    async with get_sessionmaker()() as db:
        row = await ConfigExportService(db, get_settings()).create("manual")
        summary = row.summary or {}
        print(f"Export {row.id}: {row.status}")
        print(
            _(
                "  NPM connections: {value}, objects: {value2}",
                value=summary.get("npm_connections", 0),
                value2=summary.get("npm", {}),
            )
        )
        print(f"  Authentik: {summary.get('authentik', {}) or _('not set up')}")
        for err in row.errors or []:
            print(_("  error: {err}", err=err))
        if out:
            fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(row.data, fh, indent=2, ensure_ascii=False, default=str)
            print(_("  written to {out}", out=out))
        return 0 if row.status != "failed" else 1


async def doctor(as_json: bool, only: list[str] | None = None) -> int:
    from pydantic import ValidationError

    from app.services.doctor import exit_code, parse_only, render, report, run_checks

    try:
        wanted = parse_only(only)
    except ValueError as exc:
        print(_("Error: {exc}", exc=exc), file=sys.stderr)
        return 2

    try:
        settings = get_settings()
    except ValidationError as exc:
        missing = ", ".join("VAULTX_" + str(e["loc"][0]).upper() for e in exc.errors() if e.get("loc"))
        msg = _("Invalid or missing in the environment: {missing}", missing=missing)
        if as_json:
            print(
                json.dumps(
                    {
                        "status": "fail",
                        "ready": False,
                        "findings": [{"check": "instellingen", "level": "fail", "message": msg}],
                    },
                    ensure_ascii=False,
                )
            )
        else:
            print(_("FAIL    instellingen  {msg}", msg=msg))
        return 1
    try:
        async with get_sessionmaker()() as db:
            findings = await run_checks(db, settings, only=wanted)
    finally:
        await dispose_engine()
    if as_json:
        print(json.dumps(report(findings), ensure_ascii=False, indent=2))
    else:
        print(render(findings))
    return exit_code(findings)


async def audit_prune(days: int | None, dry_run: bool) -> int:
    from app.services.audit_retention import AuditRetention

    settings = get_settings()
    days = days or settings.audit_retention_days
    if not days:
        print(_("Error: give --days or set VAULTX_AUDIT_RETENTION_DAYS"), file=sys.stderr)
        return 1
    async with get_sessionmaker()() as db:
        svc = AuditRetention(db)
        if dry_run:
            preview = await svc.preview(days)
            for chain, n in sorted(preview.items()):
                print(_("{chain}: {n} entry(ies) older than {days} days", chain=chain, n=n, days=days))
            print(_("{value} entry(ies) in total; nothing deleted (--dry-run).", value=sum(preview.values())))
            return 0
        results = await svc.prune(days, Actor.system("cli"))
    for r in results:
        if r.refused:
            print(_("{chain}: NOT cleaned up, {refused}", chain=r.chain, refused=r.refused))
        else:
            print(
                _(
                    "{chain}: {deleted} entry(ies) deleted (up to #{until_id})",
                    chain=r.chain,
                    deleted=r.deleted,
                    until_id=r.until_id,
                )
            )
    if not results:
        print(_("Nothing older than {days} days.", days=days))
    return 1 if any(r.refused for r in results) else 0


async def audit_check() -> int:
    """Backlog 198: elke keten nu narekenen (zoals de dagelijkse taak) en het resultaat bewaren."""
    from app.services import audit_check as ac

    settings = get_settings()
    results = await ac.run_check(force=True)
    if results is None:
        print(_("Another node is verifying the chains right now; try again in a moment."))
        return 0
    await ac.notify(settings, results)
    for r in results:
        if r.valid:
            print(_("{chain}: correct ({checked} entry(ies))", chain=r.chain, checked=r.checked))
        else:
            print(
                _(
                    "{chain}: BROKEN at entry #{broken_at_id} ({reason})",
                    chain=r.chain,
                    broken_at_id=r.broken_at_id,
                    reason=r.reason,
                )
            )
    if not results:
        print(_("No audit entries yet."))
    return 1 if any(not r.valid for r in results) else 0


async def purge_trash(days: int | None, dry_run: bool) -> int:
    from app.services.vault_trash import VaultTrash

    settings = get_settings()
    days = days or settings.vault_trash_days
    if not days:
        print(_("Error: give --days or set VAULTX_VAULT_TRASH_DAYS"), file=sys.stderr)
        return 1
    async with get_sessionmaker()() as db:
        svc = VaultTrash(db)
        if dry_run:
            p = await svc.preview(days)
            print(
                _(
                    (
                        "{personal} personal and {organization} shared item(s) longer than {days} days in "
                        "the trash; nothing deleted (--dry-run)."
                    ),
                    personal=p["personal"],
                    organization=p["organization"],
                    days=days,
                )
            )
            return 0
        r = await svc.purge(days, Actor.system("cli"))
    print(
        _(
            (
                "{personal} personal and {organization} shared item(s) permanently deleted. An encrypted "
                "version is kept (item-history)."
            ),
            personal=r.personal,
            organization=r.organization,
        )
    )
    return 0


def verify_backup(args: argparse.Namespace) -> int:
    from pathlib import Path

    from app.services.backup_verify import BackupVerifier, VerifyError
    from app.services.doctor import FAIL, Finding, exit_code, render, report

    secret = os.environ.get("VAULTX_SECRET_KEY")
    database_url = os.environ.get("VAULTX_DATABASE_URL")
    if not database_url:
        print(_("Error: VAULTX_DATABASE_URL not set (load /etc/vaultx/vaultx.env first)"), file=sys.stderr)
        return 1
    verifier = BackupVerifier(database_url, secret, admin_url=args.admin_url)
    try:
        findings = verifier.run(
            Path(args.dump),
            into=args.into,
            keep=args.keep,
            upgrade=args.upgrade,
            max_age_hours=args.max_age_hours,
        )
    except VerifyError as exc:
        findings = [*verifier.findings, Finding("back-up", FAIL, str(exc))]
    if args.json:
        print(json.dumps(report(findings), ensure_ascii=False, indent=2))
    else:
        print(render(findings))
    try:
        asyncio.get_running_loop()
    except RuntimeError:  # gewoon vanaf de commandoregel (of de timer): ook naar ntfy

        async def run_notify() -> None:
            try:
                await asyncio.wait_for(backup_notify(findings), 30)
            finally:
                await dispose_engine()

        try:
            asyncio.run(run_notify())
        except Exception as exc:  # noqa: BLE001 - een melding mag de controle nooit laten falen
            log.warning("verify-backup not sent to ntfy: %s", type(exc).__name__)
    return exit_code(findings)


async def backup_notify(findings) -> bool:  # type: ignore[no-untyped-def]
    """verify-backup naar ntfy (plugin): een FOUT is een probleem, anders volgt *Opgelost* als er
    eerder een melding over ging. Enkel de meldingenstatus komt in de live database. Faalt nooit."""
    from app import plugins
    from app.services import integrations, ntfy
    from app.services.doctor import FAIL

    try:
        settings = get_settings()
        async with get_sessionmaker()() as db:
            await integrations.load(db, settings)
            await plugins.load(db)
        if not ntfy.infra_on(settings):
            # Back-ups zijn infra: die meldt ClusterForge (rolverdeling 8/12). Stond er nog een
            # probleem open van vroeger, dan één keer sluiten.
            return await ntfy.resolved(settings, ntfy.BACKUP_KEY, _(ntfy.HANDOVER))
        failed = [f for f in findings if f.level == FAIL]
        if failed:
            return await ntfy.problem(
                settings,
                ntfy.BACKUP_KEY,
                _("Backup cannot be restored"),
                _(
                    (
                        "{message}\nThe daily check (verify-backup) of the nightly dump failed. Run it "
                        "again on the node: python -m app.cli verify-backup <dump>."
                    ),
                    message=failed[0].message,
                ),
                priority=ntfy.DEGRADED,
                tags=("floppy_disk", "warning"),
                click="/",
            )
        return await ntfy.resolved(settings, ntfy.BACKUP_KEY, _("The nightly dump can be restored again."))
    except Exception as exc:  # noqa: BLE001
        log.warning("verify-backup not sent to ntfy: %s", type(exc).__name__)
        return False


async def ntfy_test() -> int:
    """Een testmelding vanaf deze node, met de instellingen van de node (env en Integraties)."""
    from app import plugins
    from app.services import integrations, ntfy

    settings = get_settings()
    async with get_sessionmaker()() as db:
        await integrations.load(db, settings)
        await plugins.load(db)
    if not plugins.is_enabled("ntfy", settings):
        print(_("Plugin ntfy is off (Settings > Plugins)."), file=sys.stderr)
        return 1
    try:
        target = ntfy.resolve_target(settings)
        await ntfy.send(
            settings,
            ntfy.Message(
                _("Test notification from VaultX"),
                _("Sent from node {value} with python -m app.cli ntfy-test.", value=socket.gethostname()),
                ntfy.DEFAULT,
                ("white_check_mark",),
                "/instellingen/integraties",
            ),
            to=target,
        )
    except ntfy.NtfyError as exc:
        print(_("Error: {message}", message=exc.message), file=sys.stderr)
        return 1
    how = _("with") if target.token else _("without")
    print(
        _(
            "OK: test notification to topic {topic} on {base} ({how} token).",
            topic=target.topic,
            base=target.base,
            how=how,
        )
    )
    return 0


async def media_command(args) -> int:  # type: ignore[no-untyped-def]
    """media-push / media-restore / media-verify: ook bruikbaar als de webinterface niet werkt."""
    from pathlib import Path

    from app.services import integrations, media_sync
    from app.services.principal import Actor

    settings = get_settings()
    actor = Actor.system("cli")
    async with get_sessionmaker()() as db:
        await integrations.load(db, settings)
        if args.command == "media-verify":
            from app.services.doctor import exit_code, render, report

            findings = await media_sync.verify(db, settings, actor, args.id)
            print(
                json.dumps(report(findings), ensure_ascii=False, indent=2) if args.json else render(findings)
            )
            return exit_code(findings)
        passphrase = (
            settings.media_sync_passphrase.get_secret_value() if settings.media_sync_passphrase else ""
        ) or getpass.getpass(_("Passphrase of the snapshot: "))
        if args.command == "media-push":
            if args.no_upload:
                payload = await media_sync.build_payload(db, settings)
                blob, header = media_sync.seal(payload, passphrase)
            else:
                result = await media_sync.push(db, settings, actor)
                print(_("To media: {id} ({size} bytes)", id=result["id"], size=result["size"]))
                blob = None
            if args.out:
                if blob is None:
                    blob, header = media_sync.seal(await media_sync.build_payload(db, settings), passphrase)
                await asyncio.to_thread(Path(args.out).write_bytes, blob)
                print(_("Saved: {out} ({value} bytes)", out=args.out, value=len(blob)))
            return 0
        if args.file:
            blob = await asyncio.to_thread(Path(args.file).read_bytes)
        else:
            blob = await media_sync.client_from(settings).get_snapshot(args.id)
        header, _unused, _unused = media_sync.read_header(blob)
        print(
            _(
                "Snapshot of {created_at} ({instance}): {users} vault(s), {items} items, {notes} notes.",
                created_at=header["created_at"],
                instance=header["instance"],
                users=header["users"],
                items=header["items"],
                notes=header["notes"],
            )
        )
        question = _("Restore? Type TERUGZETTEN: ")
        answer = "TERUGZETTEN" if args.yes else await asyncio.to_thread(input, question)
        if answer.strip() != "TERUGZETTEN":
            print(_("Nothing done."))
            return 1
        counts = await media_sync.restore(db, settings, media_sync.open_blob(blob, passphrase), actor)
        for name, n in counts.items():
            print(f"{name}\t{n}")
        return 0


async def preflight(target: str, as_json: bool) -> int:
    """Backlog 85: wat verandert er bij een update naar de checkout in ``target``?"""
    from pathlib import Path

    from sqlalchemy import text as sql

    from app.services import preflight as pf

    db_heads: set[str] | None = None
    try:
        async with get_sessionmaker()() as db:
            db_heads = {
                r[0] for r in (await db.execute(sql("SELECT version_num FROM alembic_version"))).all()
            }
    except Exception:  # noqa: BLE001 - zonder database gewoon zonder die regel
        db_heads = None
    try:
        report = await asyncio.to_thread(pf.compare, Path(target), db_heads=db_heads)
    except pf.PreflightError as exc:
        print(_("Error: {exc}", exc=exc), file=sys.stderr)
        return 1
    targets = pf.scan_targets(report)
    if db_heads is not None and targets:  # backlog 216: hoe lang duren de nieuwe migraties?
        try:
            async with get_sessionmaker()() as db:
                pf.apply_counts(report, await pf.count_rows(db, targets))
        except Exception:  # noqa: BLE001 - dan zonder schatting
            print(_("Note: the rows for the duration of the migrations were not counted."), file=sys.stderr)
    print(json.dumps(report, ensure_ascii=False, indent=2) if as_json else pf.render(report))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=_("Manage VaultX accounts"))
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("create-user", help=_("Create a regular account"))
    c.add_argument("--username", required=True)
    c.add_argument("--email", required=True)
    c.add_argument("--name")
    c.add_argument("--admin", action="store_true", help=_("Make an instance administrator"))
    c.add_argument("--password-stdin", action="store_true")
    s = sub.add_parser("set-password", help=_("Set the password of an account and activate the account"))
    s.add_argument("login", help=_("Username or email address"))
    s.add_argument("--password-stdin", action="store_true")
    de = sub.add_parser("delete-empty-user", help=_("Delete an account without a vault and without links"))
    de.add_argument("login", help=_("Email address or username"))
    t = sub.add_parser("reset-vault-2fa", help=_("Turn off two-step login of a vault"))
    t.add_argument("email", help=_("Email address of the vault (login in the Bitwarden apps)"))
    r = sub.add_parser(
        "reset-login-2fa",
        help=_("Remove the second step of the password login (keys and authenticator app)"),
    )
    r.add_argument("login", help=_("Username or email address"))
    ra = sub.add_parser(
        "reset-account",
        help=_("Account recovery: MFA removed and a temporary password, to be changed at the first login"),
    )
    ra.add_argument(
        "code",
        nargs="?",
        help=_("Recovery code the user got on the login page (login.XXXX-XXXX-XXXX-XXXX)"),
    )
    ra.add_argument("--login", help=_("Without a code: username or email address directly"))
    ra.add_argument(
        "--minutes",
        type=int,
        default=TEMPORARY_PASSWORD_MINUTES,
        help=_(
            "How long the temporary password works (default {TEMPORARY_PASSWORD_MINUTES})",
            TEMPORARY_PASSWORD_MINUTES=TEMPORARY_PASSWORD_MINUTES,
        ),
    )
    ra.add_argument(
        "--keep-vault-2fa",
        action="store_true",
        help=_("Keep two-step login of the vault (Bitwarden apps)"),
    )
    ra.add_argument(
        "--password-stdin",
        action="store_true",
        help=_("Give the temporary password yourself (stdin) instead of having one generated"),
    )
    ih = sub.add_parser("item-history", help=_("Show previous versions of vault items"))
    ih.add_argument("email", help=_("Email address of the vault"))
    ih.add_argument("--item", help=_("Only this item (id)"))
    ih.add_argument("--limit", type=int, default=100)
    ir = sub.add_parser(
        "item-restore", help=_("Restore a previous version as an extra item (overwrites nothing)")
    )
    ir.add_argument("email", help=_("Email address of the vault"))
    ir.add_argument("version", type=int, help=_("Version number from item-history"))
    li = sub.add_parser(
        "import-linkwarden",
        help=_("Import links from a Linkwarden database, Linkwarden export (JSON) or bookmarks (HTML)"),
    )
    src = li.add_mutually_exclusive_group(required=True)
    src.add_argument(
        "--dsn",
        help=_(
            "Linkwarden database, e.g. postgresql://linkwarden@192.168.1.193:5433/linkwarden "
            "(password through PGPASSWORD or ~/.pgpass)"
        ),
    )
    src.add_argument("--file", help=_("Linkwarden export (.json) or browser bookmarks (.html)"))
    li.add_argument("--to", help=_("VaultX account (username or email) that gets the links"))
    li.add_argument("--from", dest="source_user", help=_("Linkwarden user (id, username or email)"))
    li.add_argument("--files", help=_("Folder with the Linkwarden files (STORAGE_FOLDER, default data)"))
    li.add_argument("--list-users", action="store_true", help=_("Only show the Linkwarden users"))
    li.add_argument("--dry-run", action="store_true", help=_("Only read and count, import nothing"))
    ce = sub.add_parser(
        "export-config", help=_("Export the NPM and Authentik config to JSON now (without secrets)")
    )
    ce.add_argument("--out", help=_("Also write to this file (otherwise only to the database)"))
    dr = sub.add_parser(
        "doctor",
        help=_("Check whether the database, migrations, Authentik and NPM are fine (changes nothing)"),
    )
    dr.add_argument("--json", action="store_true", help=_("Output as JSON"))
    dr.add_argument(
        "--only",
        action="append",
        metavar=_("CHECK"),
        help=_("Only these check(s), e.g. media-sync or npm,authentik (repeatable)"),
    )
    ap = sub.add_parser(
        "audit-prune", help=_("Clean up audit entries older than the retention period (min. 90 days)")
    )
    ap.add_argument("--days", type=int, help=_("Default VAULTX_AUDIT_RETENTION_DAYS"))
    ap.add_argument("--dry-run", action="store_true", help=_("Only count"))
    sub.add_parser("audit-check", help=_("Verify every chain of the audit log now (as every day)"))
    pt = sub.add_parser("purge-trash", help=_("Delete items that have been in the trash of a vault too long"))
    pt.add_argument("--days", type=int, help=_("Default VAULTX_VAULT_TRASH_DAYS"))
    pt.add_argument("--dry-run", action="store_true", help=_("Only count"))
    vb = sub.add_parser(
        "verify-backup",
        help=_("Restore a dump into a temporary database and check it (live database stays untouched)"),
    )
    vb.add_argument("dump", help=_("pg_dump file (-Fc), e.g. /var/backups/vaultx/vaultx-<time>.dump"))
    vb.add_argument("--upgrade", action="store_true", help=_("Also run this code's migrations on it"))
    vb.add_argument(
        "--into", help=_("Existing empty database (name starts with vaultx_verify) instead of a new one")
    )
    vb.add_argument(
        "--keep", action="store_true", help=_("Keep the temporary database to inspect it yourself")
    )
    vb.add_argument("--admin-url", help=_("Other database user to create the temporary database"))
    vb.add_argument("--max-age-hours", type=int, default=48, help=_("Warn if the dump is older"))
    vb.add_argument("--json", action="store_true", help=_("Output as JSON"))
    mp = sub.add_parser("media-push", help=_("Send a snapshot to media (docs/media-sync.md)"))
    mp.add_argument("--out", help=_("Also (or only, with --no-upload) keep as a file"))
    mp.add_argument("--no-upload", action="store_true", help=_("Don't send to media, only --out"))
    mr = sub.add_parser(
        "media-restore", help=_("Restore a snapshot from media (or from a file) into this empty VaultX")
    )
    mr.add_argument("--file", help=_("Snapshot file instead of media"))
    mr.add_argument("--id", default="latest", help=_("Id of the snapshot on media (default the newest)"))
    mr.add_argument("--yes", action="store_true", help=_("Don't ask for confirmation"))
    mv = sub.add_parser(
        "media-verify",
        help=_(
            "Fetch a snapshot from media, open it and compare it with the live database (changes nothing)"
        ),
    )
    mv.add_argument("--id", default="latest", help=_("Id of the snapshot on media (default the newest)"))
    mv.add_argument("--json", action="store_true", help=_("Output as JSON (like doctor --json)"))
    pf = sub.add_parser(
        "preflight",
        help=_("Before an update: new migrations and Python dependencies (checkout of the new commit)"),
    )
    pf.add_argument("target", help=_("Folder with the new commit (git worktree or unpacked bundle)"))
    pf.add_argument(
        "--json", action="store_true", help=_("Output according to docs/contract/preflight.schema.json")
    )
    sub.add_parser(
        "ntfy-test", help=_("Test notification to ntfy from this node (plugin ntfy, docs/ntfy.md)")
    )
    pd = sub.add_parser("plugins-docs", help=_("Table of plugins for docs/plugins.md (from app/plugins.py)"))
    pd.add_argument("--write", action="store_true", help=_("Update docs/plugins.md right away"))
    aib = sub.add_parser(
        "authentik-invite-blueprint",
        help=_("Blueprint with the enrollment flow for invitations (plugin uitnodigen)"),
    )
    aib.add_argument("--lang", choices=("en", "nl"), default="en", help=_("Language of the form"))
    aib.add_argument(
        "--write", action="store_true", help=_("Update deploy/authentik/vaultx-uitnodiging.yaml (English)")
    )
    spp = sub.add_parser(
        "sso-plugin-pins",
        help=_("SSO plugins: do the files match the SHA-256 in plugin.json? Shows the hash of every bundle"),
    )
    spp.add_argument(
        "--write", action="store_true", help=_("Write the SHA-256 of every file into plugin.json")
    )
    args = parser.parse_args(argv)

    if args.command == "sso-plugin-pins":
        from app.services import sso_plugins as ssop

        if args.write:
            for plugin in ssop.registry().values():
                if not ssop.is_extern(plugin) and ssop.write_pins(plugin):
                    print(_("Updated: {value}", value=plugin.dir / "plugin.json"))
            ssop.registry.cache_clear()
        bad = 0
        for plugin in ssop.registry().values():
            if ssop.is_extern(plugin):
                print(
                    _(
                        "{key} {version}: rolled out outside VaultX, no bundle",
                        key=plugin.key,
                        version=plugin.version,
                    )
                )
                continue
            problems = ssop.integrity(plugin)
            bad += bool(problems)
            state = "; ".join(problems) if problems else _("in order")
            print(
                _(
                    "{key} {version}: {state}, bundle sha256 {value}",
                    key=plugin.key,
                    version=plugin.version,
                    state=state,
                    value=ssop.bundle_sha256(plugin),
                )
            )
        return 1 if bad else 0

    if args.command == "authentik-invite-blueprint":
        from pathlib import Path

        from app.services.authentik_invites import blueprint

        if not args.write:
            print(blueprint(args.lang), end="")
            return 0
        target = Path(__file__).resolve().parents[2] / "deploy" / "authentik" / "vaultx-uitnodiging.yaml"
        target.write_text(blueprint("en"))
        print(_("Updated: {target}", target=target))
        return 0

    if args.command == "plugins-docs":
        from pathlib import Path

        from app import plugins as plugin_registry

        if not args.write:
            print(plugin_registry.docs_table())
            return 0
        doc = Path(__file__).resolve().parents[2] / "docs" / "plugins.md"
        doc.write_text(plugin_registry.docs_replace(doc.read_text()))
        print(_("Updated: {doc}", doc=doc))
        return 0

    if args.command == "ntfy-test":

        async def run_ntfy_test() -> int:
            try:
                return await ntfy_test()
            finally:
                await dispose_engine()

        return asyncio.run(run_ntfy_test())

    if args.command == "preflight":

        async def run_preflight() -> int:
            try:
                return await preflight(args.target, args.json)
            finally:
                await dispose_engine()

        return asyncio.run(run_preflight())

    if args.command in ("media-push", "media-restore", "media-verify"):

        async def run_media() -> int:
            try:
                return await media_command(args)
            finally:
                await dispose_engine()

        try:
            return asyncio.run(run_media())
        except (VaultXError, OSError, ValueError) as exc:
            print(_("Error: {value}", value=getattr(exc, "message", exc)), file=sys.stderr)
            return 1

    if args.command == "doctor":
        return asyncio.run(doctor(args.json, args.only))

    if args.command == "audit-prune":

        async def run_prune() -> int:
            try:
                return await audit_prune(args.days, args.dry_run)
            finally:
                await dispose_engine()

        try:
            return asyncio.run(run_prune())
        except ValueError as exc:
            print(_("Error: {exc}", exc=exc), file=sys.stderr)
            return 1

    if args.command == "audit-check":

        async def run_audit_check() -> int:
            try:
                return await audit_check()
            finally:
                await dispose_engine()

        return asyncio.run(run_audit_check())

    if args.command == "purge-trash":

        async def run_trash() -> int:
            try:
                return await purge_trash(args.days, args.dry_run)
            finally:
                await dispose_engine()

        try:
            return asyncio.run(run_trash())
        except ValueError as exc:
            print(_("Error: {exc}", exc=exc), file=sys.stderr)
            return 1

    if args.command == "verify-backup":
        return verify_backup(args)

    if args.command == "export-config":

        async def run_export() -> int:
            try:
                return await export_config(args.out)
            finally:
                await dispose_engine()

        return asyncio.run(run_export())

    if args.command == "import-linkwarden":

        async def run_import() -> int:
            try:
                return await import_linkwarden(args)
            finally:
                await dispose_engine()

        try:
            return asyncio.run(run_import())
        except (VaultXError, OSError, ValueError) as exc:
            print(_("Error: {value}", value=getattr(exc, "message", exc)), file=sys.stderr)
            return 1

    if args.command in ("item-history", "item-restore"):

        async def run_items() -> int | str:
            try:
                if args.command == "item-history":
                    return await item_history(args.email, args.item, args.limit)
                return await item_restore(args.email, args.version)
            finally:
                await dispose_engine()

        try:
            result = asyncio.run(run_items())
        except (VaultXError, ValueError) as exc:
            print(_("Error: {value}", value=getattr(exc, "message", exc)), file=sys.stderr)
            return 1
        if args.command == "item-restore":
            print(
                _(
                    "OK: version {version} is back as new item {result}. Sync your apps.",
                    version=args.version,
                    result=result,
                )
            )
        return 0

    if args.command == "delete-empty-user":

        async def run_delete() -> str:
            try:
                return await delete_empty_user(args.login)
            finally:
                await dispose_engine()

        try:
            label = asyncio.run(run_delete())
        except VaultXError as exc:
            print(_("Error: {message}", message=exc.message), file=sys.stderr)
            return 1
        print(_("OK: account {label} deleted.", label=label))
        return 0

    if args.command == "reset-vault-2fa":

        async def run_reset() -> str:
            try:
                return await reset_vault_two_factor(args.email)
            finally:
                await dispose_engine()

        try:
            email = asyncio.run(run_reset())
        except VaultXError as exc:
            print(_("Error: {message}", message=exc.message), file=sys.stderr)
            return 1
        print(
            _("OK: {email} logs in to the Bitwarden apps with only the master password again.", email=email)
        )
        return 0

    if args.command == "reset-account":

        async def run_account_reset() -> AccountReset:
            try:
                given = _read_password(True) if args.password_stdin else None
                return await reset_account(
                    args.login,
                    code=args.code,
                    password=given,
                    minutes=args.minutes,
                    keep_vault_2fa=args.keep_vault_2fa,
                )
            finally:
                await dispose_engine()

        try:
            res = asyncio.run(run_account_reset())
        except VaultXError as exc:
            print(_("Error: {message}", message=exc.message), file=sys.stderr)
            return 1
        _print_account_reset(res)
        return 0

    if args.command == "reset-login-2fa":

        async def run_login_reset() -> str:
            try:
                return await reset_login_two_factor(args.login)
            finally:
                await dispose_engine()

        try:
            name = asyncio.run(run_login_reset())
        except VaultXError as exc:
            print(_("Error: {message}", message=exc.message), file=sys.stderr)
            return 1
        print(_("OK: {name} logs in with only the password again.", name=name))
        return 0

    async def run() -> User:
        try:
            password = _read_password(args.password_stdin)
            if args.command == "create-user":
                return await create_user(args.username, args.email, args.name, args.admin, password)
            return await reset_password(args.login, password)
        finally:
            await dispose_engine()

    try:
        user = asyncio.run(run())
    except VaultXError as exc:
        print(_("Error: {message}", message=exc.message), file=sys.stderr)
        return 1
    print(
        _("OK: {value} ({id}) can now log in with a password.", value=user.username or user.email, id=user.id)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
