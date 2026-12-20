"""`python -m app.cli verify-backup <dump>`: een back-up écht terugzetten en controleren (backlog 31).

Een dump die niet terug te zetten is, is geen back-up. Deze controle:

1. leest de dump (`pg_restore --list`): leesbaar, van wanneer, niet te oud;
2. zet hem terug in een **tijdelijke database** op dezelfde PostgreSQL-server
   (`vaultx_verify_<tijd>`, achteraf weer verwijderd) of in een bestaande database waarvan de naam
   met `vaultx_verify` begint (`--into`), nooit in de echte database;
3. controleert het schema tegenover deze code, telt gebruikers, kluizen, items, notities en links,
   kijkt of alles wat end-to-end versleuteld hoort er versleuteld uitziet (kluis, notities,
   Configs-kluis, Sends, VaultX-profiel, noodtoegang, gedeelde kluizen, ontgrendelen met Authentik,
   bestanden) en of de huidige ``VAULTX_SECRET_KEY`` de geheimen in de dump kan openen (anders is
   de dump zonder de bijhorende .env niet bruikbaar);
4. met ``--upgrade`` voert hij ook de migraties van deze code uit op de teruggezette data: zo weet
   je vóór een update dat die op je echte data werkt.

De live database wordt nooit gewijzigd. Exitcode 1 bij een fout, zodat een ClusterForge-taak of
systemd-timer erop kan alarmeren. Geheimen en kluisinhoud komen nooit in de uitvoer. Met de plugin
ntfy stuurt ``python -m app.cli verify-backup`` daarna ook een melding bij een fout (en *Opgelost*
als het weer lukt); daarvoor bewaart hij enkel de meldingenstatus (tabel ``ntfy_states``).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from sqlalchemy.engine import URL, make_url

from app.core.i18n import N_, _
from app.core.security import open_secret
from app.services.doctor import BACKEND_DIR, FAIL, INFO, OK, WARN, Finding, known_migrations

PREFIX = "vaultx_verify"
DEFAULT_MAX_AGE_HOURS = 48
# Ook items in de prullenbak en versies: alles wat de server bewaart moet versleuteld zijn. Een
# EncString begint met zijn type ("2." AES-CBC-HMAC, "4." RSA, "7." COSE, ...).
ENC_STRING = r"^[0-9]+\."

# Backlog 222: wat end-to-end versleuteld hoort, per onderdeel: (label, tabel, verplichte kolommen,
# andere kolommen). Een verplichte waarde moet er zijn (de naam van een kluisitem, ook in de prullenbak,
# en de user key van een kluis). Een andere lege of ontbrekende waarde telt niet (een Send zonder
# notities, een vraag om in te loggen met een apparaat zonder antwoord); elke gezette waarde moet een
# EncString zijn. Vaste tekst uit de code, geen invoer: veilig in de query.
_LOGIN = ("data->>'notes'", "data#>>'{login,username}'", "data#>>'{login,password}'", "data#>>'{login,totp}'")
E2E_TEXT: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    (N_("vault items"), "vault_ciphers", ("data->>'name'",), _LOGIN),
    (N_("versions of vault items"), "vault_cipher_versions", (), ("data->>'name'", *_LOGIN)),
    (N_("vault keys"), "vault_accounts", ("user_key",), ("private_key",)),
    (N_("folders"), "vault_folders", (), ("name",)),
    (N_("attachments"), "vault_attachments", (), ("file_name", "key")),
    ("notities", "vault_notes", (), ("content",)),
    (N_("note versions"), "vault_note_versions", (), ("content",)),
    (N_("note attachments"), "vault_note_files", (), ("name",)),
    (N_("Configs vault"), "vault_config_files", (), ("content",)),
    (N_("versions in the Configs vault"), "vault_config_versions", (), ("content",)),
    ("Sends", "vault_sends", (), ("name", "key", "text", "notes", "file_name")),
    ("VaultX-profiel", "browser_profile_versions", (), ("data",)),
    ("noodtoegang", "vault_emergency_access", (), ("key_encrypted",)),
    ("organisatiesleutels", "vault_org_keys", (), ("key",)),
    (N_("collections"), "vault_collections", (), ("name",)),
    (N_("unlock with Authentik"), "vault_device_unlock", (), ("blob",)),
    (N_("log in with device"), "vault_auth_requests", (), ("key",)),
)
# Versleutelde bestanden (EncArrayBuffer): de eerste byte is het type (0 tot 7; Bitwarden gebruikt 2).
# Een pdf, afbeelding, zip of tekst begint met een hogere byte. Enkel die ene byte wordt gelezen.
E2E_FILES: tuple[tuple[str, str, str], ...] = (
    (N_("attachments (content)"), "vault_attachments", "data"),
    (N_("note attachments (content)"), "vault_note_files", "data"),
    (N_("Send files"), "vault_sends", "file_data"),
)

COUNTS = [
    (N_("users"), "SELECT count(*) FROM users"),
    (N_("vaults"), "SELECT count(*) FROM vault_accounts"),
    (N_("vault items"), "SELECT count(*) FROM vault_ciphers WHERE deleted_at IS NULL"),
    (N_("attachments"), "SELECT count(*) FROM vault_attachments"),
    ("Sends", "SELECT count(*) FROM vault_sends"),
    ("notities", "SELECT count(*) FROM vault_notes"),
    # Bestanden en mappen samen: wat wat is, staat in de versleutelde inhoud.
    ("configs", "SELECT count(*) FROM vault_config_files WHERE deleted_at IS NULL"),
    ("links", "SELECT count(*) FROM links"),
]


class VerifyError(Exception):
    """Fout vóór er iets te controleren valt (geen pg_restore, geen rechten ...)."""


def _tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise VerifyError(
            _("`{name}` not found. Install the PostgreSQL client tools (postgresql-client).", name=name)
        )
    return found


def _conninfo(url: URL, database: str | None = None, *, password: bool = True) -> str:
    """libpq-verbindingsstring uit de SQLAlchemy-URL van VaultX. Voor pg_restore zonder wachtwoord
    (dat gaat via PGPASSWORD, zodat het niet in de proceslijst staat)."""
    host = url.host or url.query.get("host")
    parts = {
        "host": host if isinstance(host, str) else None,
        "port": url.port,
        "user": url.username,
        "password": url.password if password else None,
        "dbname": database or url.database,
    }
    return make_conninfo(**{k: str(v) for k, v in parts.items() if v})


def read_archive(dump: Path) -> tuple[datetime | None, str | None]:
    """(gemaakt op, naam van de bron-database) uit de kop van een pg_dump -Fc-bestand."""
    if not dump.is_file():
        raise VerifyError(_("{dump}: file not found", dump=dump))
    cmd = [_tool("pg_restore"), "--list", str(dump)]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)  # noqa: S603
    if res.returncode != 0:
        msg = (res.stderr.strip().splitlines() or ["onleesbaar"])[-1]
        raise VerifyError(_("{name} is not a readable pg_dump (-Fc): {msg}", name=dump.name, msg=msg))
    created = source = None
    for line in res.stdout.splitlines():
        if m := re.match(r";\s+Archive created at (.+)$", line):
            try:
                created = datetime.strptime(m.group(1).strip(), "%Y-%m-%d %H:%M:%S %Z").replace(tzinfo=UTC)
            except ValueError:
                created = None
        elif m := re.match(r";\s+dbname: (.+)$", line):
            source = m.group(1).strip()
    return created, source


class BackupVerifier:
    def __init__(self, database_url: str, secret_key: str | None, *, admin_url: str | None = None) -> None:
        self.live = make_url(database_url)
        self.admin = make_url(admin_url) if admin_url else self.live
        self.secret_key = secret_key
        self.findings: list[Finding] = []

    def _add(self, check: str, level: str, message: str) -> None:
        self.findings.append(Finding(check, level, message))

    # --- tijdelijke database ---------------------------------------------------------------

    def _guard(self, name: str) -> None:
        if not name.startswith(PREFIX) or name == self.live.database:
            raise VerifyError(
                _(
                    "Restore only into a database whose name starts with {PREFIX}, never into {database}.",
                    PREFIX=PREFIX,
                    database=self.live.database,
                )
            )

    def _create(self, name: str) -> None:
        try:
            with psycopg.connect(_conninfo(self.admin), autocommit=True) as conn:
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        except psycopg.errors.InsufficientPrivilege as exc:
            raise VerifyError(
                _(
                    (
                        "The database user {username} may not create a database. Either once `ALTER ROLE "
                        "{username} CREATEDB;`, or create an empty database `{PREFIX}` owned by {username} "
                        "and use `--into {PREFIX}`."
                    ),
                    username=self.admin.username,
                    PREFIX=PREFIX,
                )
            ) from exc

    def _empty(self, name: str) -> None:
        """Bestaande controledatabase leegmaken (enkel een naam met het juiste voorvoegsel)."""
        self._guard(name)
        with psycopg.connect(_conninfo(self.admin, name), autocommit=True) as conn:
            conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
            conn.execute("CREATE SCHEMA public")

    def _drop(self, name: str) -> None:
        self._guard(name)
        with psycopg.connect(_conninfo(self.admin), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))

    def _restore(self, dump: Path, name: str) -> None:
        cmd = [
            _tool("pg_restore"),
            "--no-owner",
            "--no-privileges",
            "--exit-on-error",
            "--dbname",
            _conninfo(self.admin, name, password=False),
            str(dump),
        ]
        env = {**os.environ}
        if self.admin.password:
            env["PGPASSWORD"] = str(self.admin.password)
        res = subprocess.run(cmd, capture_output=True, text=True, check=False, env=env)  # noqa: S603
        if res.returncode != 0:
            msg = (res.stderr.strip().splitlines() or [_("unknown error")])[-1]
            raise VerifyError(_("Restore failed: {msg}", msg=msg))

    # --- controles -------------------------------------------------------------------------

    def _check_schema(self, conn: psycopg.Connection) -> set[str]:
        try:
            current = {r[0] for r in conn.execute("SELECT version_num FROM alembic_version").fetchall()}
        except psycopg.errors.UndefinedTable:
            conn.rollback()
            current = set()
        heads, known = known_migrations()
        if not current:
            self._add("schema", FAIL, _("No VaultX schema in the dump (alembic_version is missing)"))
        elif current == heads:
            self._add(
                "schema", OK, _("At this code's newest migration ({value})", value=", ".join(sorted(heads)))
            )
        elif current <= known:
            self._add(
                "schema",
                INFO,
                _(
                    (
                        "At {value}, this code expects {value2}. On restore the update runs the missing "
                        "migrations (test that with --upgrade)."
                    ),
                    value=", ".join(sorted(current)),
                    value2=", ".join(sorted(heads)),
                ),
            )
        else:
            self._add(
                "schema",
                WARN,
                _(
                    "At {value}, newer than this code. Restore it with the same or a newer VaultX version.",
                    value=", ".join(sorted(current)),
                ),
            )
        return current

    def _check_content(self, conn: psycopg.Connection) -> None:
        counts = []
        for label, query in COUNTS:
            try:
                counts.append(f"{conn.execute(query).fetchone()[0]} {_(label)}")
            except psycopg.errors.UndefinedTable:
                conn.rollback()
        self._add("inhoud", OK if counts else FAIL, ", ".join(counts) or _("No tables found"))
        users = conn.execute("SELECT count(*) FROM users").fetchone()[0] if counts else 0
        if counts and users == 0:
            self._add("inhoud", FAIL, _("Not a single user in the dump"))
        self._check_encryption(conn)

    def _count(self, conn: psycopg.Connection, query: str, params: tuple = ()) -> int | None:
        """Aantal, of None als de tabel of kolom (nog) niet bestaat in een oudere dump."""
        try:
            return conn.execute(query, params).fetchone()[0]  # type: ignore[index]
        except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn):
            conn.rollback()
            return None

    def _check_encryption(self, conn: psycopg.Connection) -> None:
        """Backlog 222: alles wat end-to-end versleuteld hoort, ziet er versleuteld uit. Telt rijen per
        onderdeel; toont nooit een waarde. Een tabel die een oudere dump nog niet heeft, slaat hij over."""
        bad: dict[str, int] = {}
        for label, table, required, optional in E2E_TEXT:
            conds = [f"coalesce({c}, '') !~ %s" for c in required]
            conds += [f"(coalesce({c}, '') <> '' AND ({c}) !~ %s)" for c in optional]
            query = f"SELECT count(*) FROM {table} WHERE " + " OR ".join(conds)  # noqa: S608
            n = self._count(conn, query, (ENC_STRING,) * len(conds))
            if n is None and table == "vault_ciphers":
                return  # geen kluis in de dump: niets na te kijken (de controle inhoud meldt het al)
            if n is not None:
                bad[label] = n
        for label, table, column in E2E_FILES:
            first = f"get_byte(substring({column} from 1 for 1), 0)"
            query = f"SELECT count(*) FROM {table} WHERE octet_length({column}) > 0 AND {first} > 7"  # noqa: S608
            n = self._count(conn, query)
            if n is not None:
                bad[label] = n
        problems = [f"{_(label)}: {n}" for label, n in bad.items() if n]
        if problems:
            self._add(
                "versleuteling",
                FAIL,
                _("Doesn't look encrypted (number of rows): ")
                + "; ".join(problems)
                + _(
                    ". A client or script wrote something there without "
                    "EncString; check who last changed those parts."
                ),
            )
        else:
            self._add(
                "versleuteling",
                OK,
                _(
                    (
                        "Everything that should be end-to-end encrypted is encrypted ({value} parts: "
                        "vault, notes, Configs vault, Sends, VaultX profile, emergency access, shared "
                        "vaults, unlock with Authentik and files)"
                    ),
                    value=len(bad),
                ),
            )

    def _check_secret_key(self, conn: psycopg.Connection) -> None:
        """Gaat wat VaultX met VAULTX_SECRET_KEY versleutelde open (dezelfde soorten als de doctor-controle
        geheime-sleutel, backlog 221)? Niets = de dump hoort bij een andere sleutel (FOUT); een deel = die
        waarden gaan ook op de server niet open (LET OP, zie doctor). Toont nooit een waarde."""
        from sqlalchemy.dialects import postgresql

        from app.services.secret_check import KINDS

        total = 0
        unreadable: list[str] = []
        failed = 0
        for kind in KINDS:
            query = kind.query().compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
            try:
                rows = conn.execute(str(query)).fetchall()
            except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn):
                conn.rollback()
                continue
            if not rows or not self.secret_key:
                total += len(rows)
                continue
            bad = 0
            for key, sealed in rows:
                try:
                    open_secret(self.secret_key, bytes(sealed), kind.context(key))
                except Exception:  # noqa: BLE001 - SealedSecretError: andere sleutel
                    bad += 1
            total += len(rows)
            failed += bad
            if bad:
                unreadable.append(
                    _("{label}: {bad} of {value}", label=_(kind.label), bad=bad, value=len(rows))
                )
        if not total:
            self._add(
                "geheime sleutel",
                INFO,
                _("No encrypted secrets in the dump to test VAULTX_SECRET_KEY with"),
            )
        elif not self.secret_key:
            self._add("geheime sleutel", WARN, _("VAULTX_SECRET_KEY not set: cannot be checked"))
        elif failed == total:
            self._add(
                "geheime sleutel",
                FAIL,
                _(
                    (
                        "None of the {total} secrets in the dump opens with the current VAULTX_SECRET_KEY. "
                        "Keep the .env of the same night next to the dump (backup.sh does that)."
                    ),
                    total=total,
                ),
            )
        elif failed:
            self._add(
                "geheime sleutel",
                WARN,
                _(
                    (
                        "{failed} of {total} secrets don't open with the current VAULTX_SECRET_KEY "
                        "({value}); the rest do. Those then don't open on the server either: see doctor "
                        "--only geheime-sleutel and docs/backup.md."
                    ),
                    failed=failed,
                    total=total,
                    value="; ".join(unreadable),
                ),
            )
        else:
            self._add(
                "geheime sleutel",
                OK,
                _(("The current VAULTX_SECRET_KEY opens all {total} secrets in the dump"), total=total),
            )

    def _upgrade(self, name: str) -> None:
        url = self.admin.set(database=name).render_as_string(hide_password=False)
        env = {**os.environ, "VAULTX_DATABASE_URL": url}
        res = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            self._add("migraties", OK, _("This code's migrations run without errors on the restored data"))
        else:
            msg = (res.stderr.strip().splitlines() or [_("unknown error")])[-1]
            self._add("migraties", FAIL, _("Migrating the restored data failed: {value}", value=msg[:300]))

    # --- alles samen -----------------------------------------------------------------------

    def run(
        self,
        dump: Path,
        *,
        into: str | None = None,
        keep: bool = False,
        upgrade: bool = False,
        max_age_hours: int = DEFAULT_MAX_AGE_HOURS,
        now: datetime | None = None,
    ) -> list[Finding]:
        created, source = read_archive(dump)
        size = dump.stat().st_size
        when = _(", created {created} UTC", created=f"{created:%d/%m/%Y %H:%M}") if created else ""
        self._add("dump", OK, f"{dump.name}: {size / 1_048_576:.1f} MiB, database {source or '?'}{when}")
        if created:
            age = ((now or datetime.now(UTC)) - created).total_seconds() / 3600
            if age > max_age_hours:
                self._add(
                    "dump",
                    WARN,
                    _(
                        "{age} hours old (more than {max_age_hours}): is the nightly backup running?",
                        age=f"{age:.0f}",
                        max_age_hours=max_age_hours,
                    ),
                )

        name = into or f"{PREFIX}_{datetime.now(UTC):%Y%m%d%H%M%S}"
        self._guard(name)
        if into:
            self._empty(name)
        else:
            self._create(name)
        try:
            self._restore(dump, name)
            self._add("terugzetten", OK, _("Restored into database {name}", name=name))
            with psycopg.connect(_conninfo(self.admin, name)) as conn:
                self._check_schema(conn)
                self._check_content(conn)
                self._check_secret_key(conn)
            if upgrade:
                self._upgrade(name)
        except VerifyError as exc:
            self._add("terugzetten", FAIL, str(exc))
        finally:
            if not into and not keep:
                self._drop(name)
            elif keep and not into:
                self._add(
                    "terugzetten", INFO, _("Database {name} stays (--keep); delete it yourself", name=name)
                )
        return self.findings
