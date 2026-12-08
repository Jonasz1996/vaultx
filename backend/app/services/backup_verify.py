"""`python -m app.cli verify-backup <dump>`: een back-up écht terugzetten en controleren (backlog 31).

Een dump die niet terug te zetten is, is geen back-up. Deze controle:

1. leest de dump (`pg_restore --list`): leesbaar, van wanneer, niet te oud;
2. zet hem terug in een **tijdelijke database** op dezelfde PostgreSQL-server
   (`vaultx_verify_<tijd>`, achteraf weer verwijderd) of in een bestaande database waarvan de naam
   met `vaultx_verify` begint (`--into`), nooit in de echte database;
3. controleert het schema tegenover deze code, telt gebruikers, kluizen, items, notities en links,
   kijkt of alle kluisitems er versleuteld uitzien en of de huidige ``VAULTX_SECRET_KEY`` de
   geheimen in de dump kan openen (anders is de dump zonder de bijhorende .env niet bruikbaar);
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

from app.core.security import open_secret
from app.services.doctor import BACKEND_DIR, FAIL, INFO, OK, WARN, Finding, known_migrations

PREFIX = "vaultx_verify"
DEFAULT_MAX_AGE_HOURS = 48
# Ook items in de prullenbak en versies: alles wat de server bewaart moet versleuteld zijn.
ENC_STRING = r"^[0-9]+\."

COUNTS = [
    ("gebruikers", "SELECT count(*) FROM users"),
    ("kluizen", "SELECT count(*) FROM vault_accounts"),
    ("kluisitems", "SELECT count(*) FROM vault_ciphers WHERE deleted_at IS NULL"),
    ("bijlagen", "SELECT count(*) FROM vault_attachments"),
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
            f"`{name}` niet gevonden. Installeer de PostgreSQL-clienttools (postgresql-client)."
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
        raise VerifyError(f"{dump}: bestand niet gevonden")
    cmd = [_tool("pg_restore"), "--list", str(dump)]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)  # noqa: S603
    if res.returncode != 0:
        msg = (res.stderr.strip().splitlines() or ["onleesbaar"])[-1]
        raise VerifyError(f"{dump.name} is geen leesbare pg_dump (-Fc): {msg}")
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
                f"Terugzetten enkel in een database die met {PREFIX} begint, nooit in {self.live.database}."
            )

    def _create(self, name: str) -> None:
        try:
            with psycopg.connect(_conninfo(self.admin), autocommit=True) as conn:
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        except psycopg.errors.InsufficientPrivilege as exc:
            raise VerifyError(
                f"De databasegebruiker {self.admin.username} mag geen database aanmaken. Ofwel eenmalig "
                f"`ALTER ROLE {self.admin.username} CREATEDB;`, ofwel een lege database `{PREFIX}` aanmaken "
                f"met eigenaar {self.admin.username} en `--into {PREFIX}` gebruiken."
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
            msg = (res.stderr.strip().splitlines() or ["onbekende fout"])[-1]
            raise VerifyError(f"Terugzetten mislukt: {msg}")

    # --- controles -------------------------------------------------------------------------

    def _check_schema(self, conn: psycopg.Connection) -> set[str]:
        try:
            current = {r[0] for r in conn.execute("SELECT version_num FROM alembic_version").fetchall()}
        except psycopg.errors.UndefinedTable:
            conn.rollback()
            current = set()
        heads, known = known_migrations()
        if not current:
            self._add("schema", FAIL, "Geen VaultX-schema in de dump (alembic_version ontbreekt)")
        elif current == heads:
            self._add("schema", OK, f"Op de nieuwste migratie van deze code ({', '.join(sorted(heads))})")
        elif current <= known:
            self._add(
                "schema",
                INFO,
                f"Staat op {', '.join(sorted(current))}, deze code verwacht {', '.join(sorted(heads))}. "
                "Bij terugzetten voert de update de ontbrekende migraties uit (test dat met --upgrade).",
            )
        else:
            self._add(
                "schema",
                WARN,
                f"Staat op {', '.join(sorted(current))}, nieuwer dan deze code. Zet hem terug met dezelfde "
                "of een nieuwere VaultX-versie.",
            )
        return current

    def _check_content(self, conn: psycopg.Connection) -> None:
        counts = []
        for label, query in COUNTS:
            try:
                counts.append(f"{conn.execute(query).fetchone()[0]} {label}")
            except psycopg.errors.UndefinedTable:
                conn.rollback()
        self._add("inhoud", OK if counts else FAIL, ", ".join(counts) or "Geen tabellen gevonden")
        users = conn.execute("SELECT count(*) FROM users").fetchone()[0] if counts else 0
        if counts and users == 0:
            self._add("inhoud", FAIL, "Geen enkele gebruiker in de dump")
        try:
            bad = conn.execute(
                "SELECT (SELECT count(*) FROM vault_ciphers WHERE coalesce(data->>'name', '') !~ %s)"
                " + (SELECT count(*) FROM vault_accounts WHERE user_key !~ %s)",
                (ENC_STRING, ENC_STRING),
            ).fetchone()[0]
        except psycopg.errors.UndefinedTable:
            conn.rollback()
            return
        if bad:
            self._add("versleuteling", FAIL, f"{bad} kluisitem(s) of sleutel(s) zien er niet versleuteld uit")
        else:
            self._add("versleuteling", OK, "Alle kluisitems en sleutels zijn versleuteld (EncString)")

    def _check_secret_key(self, conn: psycopg.Connection) -> None:
        try:
            rows = conn.execute("SELECT id, secret_ciphertext FROM npm_connections").fetchall()
        except psycopg.errors.UndefinedTable:
            conn.rollback()
            rows = []
        if not rows:
            self._add("geheime sleutel", INFO, "Geen NPM-koppelingen om VAULTX_SECRET_KEY mee te toetsen")
            return
        if not self.secret_key:
            self._add("geheime sleutel", WARN, "VAULTX_SECRET_KEY niet gezet: niet te controleren")
            return
        failed = 0
        for conn_id, ciphertext in rows:
            try:
                open_secret(self.secret_key, ciphertext, f"npm:{conn_id}")
            except Exception:  # noqa: BLE001 - InvalidTag: andere sleutel
                failed += 1
        if failed:
            self._add(
                "geheime sleutel",
                FAIL,
                f"{failed} van {len(rows)} NPM-wachtwoord(en) niet te openen met de huidige "
                "VAULTX_SECRET_KEY. "
                "Bewaar de .env van dezelfde nacht naast de dump (backup.sh doet dat).",
            )
        else:
            self._add("geheime sleutel", OK, "De huidige VAULTX_SECRET_KEY opent de geheimen in de dump")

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
            self._add("migraties", OK, "Migraties van deze code lopen zonder fout op de teruggezette data")
        else:
            msg = (res.stderr.strip().splitlines() or ["onbekende fout"])[-1]
            self._add("migraties", FAIL, f"Migreren van de teruggezette data mislukt: {msg[:300]}")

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
        when = f", gemaakt {created:%d/%m/%Y %H:%M} UTC" if created else ""
        self._add("dump", OK, f"{dump.name}: {size / 1_048_576:.1f} MiB, database {source or '?'}{when}")
        if created:
            age = ((now or datetime.now(UTC)) - created).total_seconds() / 3600
            if age > max_age_hours:
                self._add(
                    "dump",
                    WARN,
                    f"{age:.0f} uur oud (meer dan {max_age_hours}): draait de nachtelijke back-up?",
                )

        name = into or f"{PREFIX}_{datetime.now(UTC):%Y%m%d%H%M%S}"
        self._guard(name)
        if into:
            self._empty(name)
        else:
            self._create(name)
        try:
            self._restore(dump, name)
            self._add("terugzetten", OK, f"Teruggezet in database {name}")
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
                self._add("terugzetten", INFO, f"Database {name} blijft staan (--keep); verwijder hem zelf")
        return self.findings
