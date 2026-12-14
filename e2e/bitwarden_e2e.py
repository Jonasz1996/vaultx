"""End-to-end test: de officiële Bitwarden CLI tegen een echte VaultX-backend.

Start zelf een fake OIDC-provider (Authentik-gedrag, uit backend/tests) en de
VaultX-backend met uvicorn, activeert een kluis met exact de browsercode van de
webinterface (frontend/src/vault/crypto.ts via Node) en doet daarna met `bw`:
login, sync, items en mappen aanmaken, wijzigen, prullenbak, terugzetten,
definitief verwijderen, lock/unlock. Daarna vervangt de code van de webkluis de
sleutel van de kluis (backlog 217): `bw` is afgemeld en leest na een nieuwe login
alles (items, mappen, bijlagen, de gedeelde kluis) met de nieuwe sleutel. Tot slot
wordt de gebruiker in VaultX gedeactiveerd en moet `bw sync` en een nieuwe login falen.

    npm install -g --ignore-scripts @bitwarden/cli   # of: BW=/pad/naar/bw
    cd backend && python ../e2e/bitwarden_e2e.py

Vereist een lege PostgreSQL-database in VAULTX_DATABASE_URL (standaard die van de tests).
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import psycopg

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from tests.fake_oidc import FakeOIDCProvider  # noqa: E402

DB = os.environ.get(
    "VAULTX_DATABASE_URL",
    "postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_test",
)
BW = os.environ.get("BW", "bw")
EMAIL = "Jonas.E2E@Example.com"
PASSWORD = "een-heel-lang-master-password-42"
BOB_EMAIL = "bob.e2e@example.com"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def self_signed_cert(directory: str) -> tuple[str, str]:
    """De Bitwarden-clients weigeren http://, dus de backend draait met een eigen TLS-certificaat."""
    import datetime
    import ipaddress

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "vaultx-e2e")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = f"{directory}/cert.pem", f"{directory}/key.pem"
    Path(cert_path).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    Path(key_path).write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


PASSWORD_NOW = [PASSWORD]


def node_json(script: str, mode: str, data: object) -> dict:
    """Draait een stuk browsercode (frontend/src/vault/crypto.ts) via e2e/<script> in Node."""
    out = subprocess.run(
        [
            "node",
            "--experimental-strip-types",
            "--import",
            (ROOT / "e2e" / "ts_resolve.mjs").as_uri(),
            str(ROOT / "e2e" / script),
            mode,
        ],
        input=json.dumps(data),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out)


def step(msg: str) -> None:
    print(f"==> {msg}", flush=True)


class Bw:
    def __init__(self, appdata: str, ca_file: str) -> None:
        self.env = {
            **os.environ,
            "BITWARDENCLI_APPDATA_DIR": appdata,
            "BW_NOINTERACTION": "true",
            "NODE_EXTRA_CA_CERTS": ca_file,
        }
        # Een eventuele uitgaande proxy geldt niet voor de lokale testserver.
        for var in (
            "HTTPS_PROXY",
            "HTTP_PROXY",
            "https_proxy",
            "http_proxy",
            "ALL_PROXY",
            "all_proxy",
        ):
            self.env.pop(var, None)
        self.session: str | None = None

    def run(self, *args: str, check: bool = True, stdin: str | None = None) -> subprocess.CompletedProcess:
        env = dict(self.env)
        if self.session:
            env["BW_SESSION"] = self.session
        r = subprocess.run(
            [BW, *args, "--nointeraction"],
            env=env,
            capture_output=True,
            text=True,
            input=stdin,
            timeout=120,
        )
        if check and r.returncode != 0:
            raise SystemExit(f"bw {' '.join(args[:2])} faalde ({r.returncode}):\n{r.stdout}\n{r.stderr}")
        return r

    def json(self, *args: str) -> object:
        return json.loads(self.run(*args).stdout)

    def encode(self, obj: object) -> str:
        return self.run("encode", stdin=json.dumps(obj)).stdout.strip()


class LiveSync:
    """e2e/live_sync.mjs: de SignalR-client van de Bitwarden-apps, in een apart proces."""

    def __init__(self, url: str, token: str, ca_file: str) -> None:
        import queue
        import threading

        env = {**os.environ, "VAULTX_TOKEN": token, "NODE_EXTRA_CA_CERTS": ca_file}
        self.proc = subprocess.Popen(
            ["node", str(ROOT / "e2e" / "live_sync.mjs"), url],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )
        self.events: queue.Queue[dict] = queue.Queue()

        def read() -> None:
            assert self.proc.stdout is not None
            for line in self.proc.stdout:
                self.events.put(json.loads(line))

        threading.Thread(target=read, daemon=True).start()

    def __enter__(self) -> LiveSync:
        return self

    def __exit__(self, *exc: object) -> None:
        if self.proc.poll() is None:
            self.proc.kill()

    def expect(self, match, what: str, timeout: float = 20) -> dict:
        import queue

        deadline = time.monotonic() + timeout
        while True:
            try:
                event = self.events.get(timeout=max(0.1, deadline - time.monotonic()))
            except queue.Empty:
                raise SystemExit(f"live sync: geen {what} binnen {timeout:.0f} s") from None
            if event["event"] in ("failed", "closed") and not match(event):
                raise SystemExit(f"live sync: {event} terwijl {what} verwacht werd")
            if match(event):
                return event

    def message(self, type_: int) -> dict:
        event = self.expect(
            lambda e: e["event"] == "message" and e["data"]["Type"] == type_,
            f"melding van type {type_}",
        )
        return event["data"]


def login(
    client: httpx.Client,
    fake: FakeOIDCProvider,
    sub: str,
    email: str,
    groups: list[str],
) -> None:
    fake.next_claims = {
        "sub": sub,
        "email": email,
        "email_verified": True,
        "preferred_username": sub,
        "name": sub.title(),
        "groups": groups,
    }
    r = client.get("/auth/login", params={"next": "/"})
    assert r.status_code == 303, r.text
    r2 = httpx.get(r.headers["location"])
    assert r2.status_code == 302, r2.text
    cb = urlsplit(r2.headers["location"])
    r3 = client.get(f"{cb.path}?{cb.query}")
    assert r3.status_code == 303, r3.text


def shared_vault(
    base: str,
    cert: str,
    fake: FakeOIDCProvider,
    user: httpx.Client,
    admin: httpx.Client,
    bw: Bw,
    appdata: str,
) -> None:
    """Gedeelde kluis (idee 1): organisatie, collecties per team, items maken, delen en bewerken
    met bw, en een tweede lid dat enkel mag lezen."""
    from tests.bw_crypto import encrypt, wrap_for

    csrf = {"X-VaultX-CSRF": "1"}
    step("Gedeelde kluis: organisatie met team, sleutel per lid, collecties")
    org = admin.post("/api/v1/organizations", json={"slug": "e2e", "name": "E2E"}, headers=csrf).json()
    team = admin.post(
        f"/api/v1/organizations/{org['id']}/teams",
        json={"slug": "ops", "name": "Ops"},
        headers=csrf,
    ).json()
    login(user, fake, "jonas-e2e", EMAIL, ["vaultx:e2e:admin"])
    bob = httpx.Client(base_url=base, verify=cert)
    login(bob, fake, "bob-e2e", BOB_EMAIL, ["vaultx:e2e/ops"])
    payload = subprocess.run(
        [
            "node",
            "--experimental-strip-types",
            "--import",
            (ROOT / "e2e" / "ts_resolve.mjs").as_uri(),
            str(ROOT / "e2e" / "vault_enroll.mts"),
            BOB_EMAIL,
            PASSWORD,
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert (
        bob.post(
            "/api/v1/me/vault",
            content=payload,
            headers={**csrf, "Content-Type": "application/json"},
        ).status_code
        == 201
    )

    base_url = "/api/v1/me/vault/orgs"
    [view] = user.get(base_url).json()
    assert view["can_manage"] and not view["enabled"], view
    mine = next(m for m in view["members"] if m["email"].lower() == EMAIL.lower())
    org_key = os.urandom(64)

    def enc(text: str) -> str:
        return encrypt(text.encode(), org_key[:32], org_key[32:])

    r = user.post(
        f"{base_url}/{org['id']}",
        json={
            "key": wrap_for(mine["public_key"], org_key),
            "collection_name": enc("Algemeen"),
        },
        headers=csrf,
    )
    assert r.status_code == 204, r.text
    [view] = user.get(base_url).json()
    members = {m["email"].lower(): m for m in view["members"]}
    bob_row = members[BOB_EMAIL.lower()]
    r = user.post(
        f"{base_url}/{org['id']}/members/{bob_row['user_id']}/confirm",
        json={"key": wrap_for(bob_row["public_key"], org_key)},
        headers=csrf,
    )
    assert r.status_code == 204, r.text
    r = user.post(
        f"{base_url}/{org['id']}/collections",
        json={
            "name": enc("Servers"),
            "access": [{"team_id": team["id"], "read_only": True}],
        },
        headers=csrf,
    )
    assert r.status_code == 201, r.text
    servers = r.json()["id"]

    step("Gedeelde kluis: bw ziet de organisatie en ontsleutelt de collecties")
    bw.run("sync", "--force")
    orgs = bw.json("list", "organizations")
    assert [o["id"] for o in orgs] == [org["id"]], orgs
    names = sorted(c["name"] for c in bw.json("list", "collections"))
    assert names == ["Algemeen", "Servers"], names

    step("Gedeelde kluis: item maken in een collectie en een persoonlijk item delen (bw move)")
    template = bw.json("get", "template", "item")
    login_tpl = bw.json("get", "template", "item.login")
    item = {
        **template,
        "organizationId": org["id"],
        "collectionIds": [servers],
        "name": "pve root",
        "folderId": None,
        "login": {
            **login_tpl,
            "username": "root@pam",
            "password": "gedeeld-1",
            "totp": None,
        },
    }
    created = bw.json("create", "item", bw.encode(item))
    assert created["organizationId"] == org["id"] and created["collectionIds"] == [servers], created
    personal = bw.json(
        "create",
        "item",
        bw.encode(
            {
                **template,
                "name": "nas admin",
                "folderId": None,
                "login": {
                    **login_tpl,
                    "username": "admin",
                    "password": "nas-pw",
                    "totp": None,
                },
            }
        ),
    )
    assert not personal.get("organizationId"), personal
    # Met een bijlage: bw move versleutelt haar naam en sleutel opnieuw (attachments2).
    nas_src = Path(appdata) / "nas-backup.cfg"
    nas_src.write_bytes(b"nas config\n" + os.urandom(1024))
    bw.json("create", "attachment", "--file", str(nas_src), "--itemid", personal["id"])
    bw.run("move", personal["id"], org["id"], bw.encode([servers]))
    bw.run("sync", "--force")
    org_items = {i["name"]: i for i in bw.json("list", "items", "--organizationid", org["id"])}
    assert set(org_items) == {"pve root", "nas admin"}, org_items
    assert org_items["nas admin"]["login"]["password"] == "nas-pw"

    step("Gedeelde kluis: tweede lid (team Ops, alleen lezen) ziet de items maar kan niet bewerken")
    bob_dir = tempfile.mkdtemp(prefix="bw-e2e-bob-", dir=appdata)
    bob_bw = Bw(bob_dir, cert)
    bob_bw.run("config", "server", base)
    bob_bw.session = bob_bw.run("login", BOB_EMAIL, PASSWORD, "--raw").stdout.strip()
    bob_bw.run("sync")

    step("Vingerafdrukzin: de webkluis toont dezelfde vijf woorden als bw get fingerprint me (backlog 187)")
    official = bob_bw.run("get", "fingerprint", "me").stdout.strip()
    # Wat de beheerder ziet bij Bevestigen: uit de publieke sleutel die de server voor Bob geeft.
    for_admin = node_json(
        "vault_fingerprint.mts", "other", {"userId": bob_row["user_id"], "publicKey": bob_row["public_key"]}
    )
    assert for_admin["phrase"] == official, (for_admin, official)
    # Wat Bob zelf ziet in de webkluis: uit de eigen private key, niet uit de kopie op de server.
    enrolled = json.loads(payload)
    own = node_json(
        "vault_fingerprint.mts",
        "own",
        {
            "userId": bob_row["user_id"],
            "params": {
                "salt": enrolled["salt"],
                "kdf": enrolled["kdf"],
                "iterations": enrolled["kdf_iterations"],
            },
            "password": PASSWORD,
            "encUserKey": enrolled["user_key"],
            "encPrivateKey": enrolled["private_key"],
        },
    )
    assert own["phrase"] == official and own["publicKey"] == bob_row["public_key"], (own, official)
    print(f"    {official}")
    seen = {i["name"]: i for i in bob_bw.json("list", "items", "--organizationid", org["id"])}
    assert set(seen) == {"pve root", "nas admin"}, seen
    assert seen["pve root"]["login"]["password"] == "gedeeld-1"
    nas_out = Path(bob_dir) / "nas-terug.cfg"
    bob_bw.run(
        "get", "attachment", "nas-backup.cfg", "--itemid", seen["nas admin"]["id"], "--output", str(nas_out)
    )
    assert nas_out.read_bytes() == nas_src.read_bytes(), "gedeelde bijlage komt niet ongeschonden terug"
    assert [c["name"] for c in bob_bw.json("list", "collections")] == ["Servers"]
    change = {**seen["pve root"], "notes": "mag niet"}
    denied = bob_bw.run("edit", "item", change["id"], bob_bw.encode(change), check=False)
    assert denied.returncode != 0, "bewerken lukte met alleen lezen"

    step("Gedeelde kluis: beheerder wijzigt, het lid ziet de nieuwe waarde")
    got = bw.json("get", "item", created["id"])
    got["login"]["password"] = "gedeeld-2"
    bw.json("edit", "item", got["id"], bw.encode(got))
    bob_bw.run("sync", "--force")
    assert bob_bw.json("get", "item", created["id"])["login"]["password"] == "gedeeld-2"

    step("Gedeelde kluis: beheerder exporteert alles (bw export --organizationid), een lid niet")
    export_file = Path(appdata) / "org-export.json"
    bw.run("export", "--organizationid", org["id"], "--format", "json", "--output", str(export_file))
    exported = json.loads(export_file.read_text())
    assert sorted(i["name"] for i in exported["items"]) == ["nas admin", "pve root"], exported
    assert sorted(c["name"] for c in exported["collections"]) == ["Algemeen", "Servers"], exported
    pve = next(i for i in exported["items"] if i["name"] == "pve root")
    assert pve["login"]["password"] == "gedeeld-2" and pve["collectionIds"] == [servers], pve
    bob_export = str(Path(bob_dir) / "org-export.json")
    denied = bob_bw.run(
        "export", "--organizationid", org["id"], "--format", "json", "--output", bob_export, check=False
    )
    assert denied.returncode != 0 and not Path(bob_export).exists(), "een lid exporteerde de gedeelde kluis"
    bob_bw.run("logout", check=False)


def vault_params(user: httpx.Client) -> dict:
    st = user.get("/api/v1/me/vault").json()
    return {
        "salt": st["kdf_salt"],
        "kdf": st["kdf"],
        "iterations": st["kdf_iterations"],
        "memory": st["kdf_memory"],
        "parallelism": st["kdf_parallelism"],
    }


def bw_login_totp(bw: Bw, email: str, password: str, secret: str) -> str:
    """Aanmelden met een code die nog niet gebruikt is: VaultX aanvaardt een tijdstap maar één keer."""
    from app.services import totp

    for _ in range(3):
        code = totp.code_at(secret, time.time() + 30)
        r = bw.run("login", email, password, "--method", "0", "--code", code, "--raw", check=False)
        if r.returncode == 0:
            return r.stdout.strip()
        time.sleep(31 - time.time() % 30)  # die code was al gebruikt: wachten op de volgende
    raise SystemExit(f"bw login met tweestapsverificatie faalde:\n{r.stdout}\n{r.stderr}")


def key_rotation(base: str, cert: str, user: httpx.Client, bw: Bw, appdata: str, email: str, secret: str) -> None:
    """Backlog 217: de sleutel vervangen met de code van de webkluis; daarna leest bw alles opnieuw."""
    step("Sleutel van de kluis vervangen met de code van de webkluis: bw is afgemeld (backlog 217)")
    password = PASSWORD_NOW[0]
    src = Path(appdata) / "switch-backup.cfg"
    src.write_bytes(b"hostname switch\nvlan 10\n" + os.urandom(2048))
    proxmox_id = bw.json("list", "items", "--search", "Proxmox")[0]["id"]
    bw.json("create", "attachment", "--file", str(src), "--itemid", proxmox_id)
    bw.run("sync", "--force")

    def seen() -> tuple[dict, list[str]]:
        items = {
            i["id"]: (
                i["name"],
                i.get("notes"),
                (i.get("login") or {}).get("username"),
                (i.get("login") or {}).get("password"),
                i.get("folderId"),
                i.get("organizationId"),
                sorted(a["fileName"] for a in i.get("attachments") or []),
            )
            for i in bw.json("list", "items")
        }
        return items, sorted(f["name"] for f in bw.json("list", "folders"))

    items_before, folders_before = seen()
    assert any(org for *_, org, _ in items_before.values()), "geen item van de gedeelde kluis"
    assert len(folders_before) > 1, folders_before  # "No Folder" en minstens één eigen map
    phrase = bw.run("get", "fingerprint", "me").stdout.strip()

    # Zoals de webkluis: ontsleutelen met de oude sleutel, alles klaarzetten, in één keer vervangen.
    cookie = "; ".join(f"{name}={value}" for name, value in user.cookies.items())
    data = {
        "base": base,
        "cookie": cookie,
        "params": vault_params(user),
        "password": password,
        "next": {"kdf": 1, "iterations": 3, "memory": 64, "parallelism": 4},
    }
    out = subprocess.run(
        [
            "node",
            "--experimental-transform-types",
            "--import",
            (ROOT / "e2e" / "ts_resolve.mjs").as_uri(),
            str(ROOT / "e2e" / "vault_rotate.mts"),
        ],
        input=json.dumps(data),
        capture_output=True,
        text=True,
        timeout=300,
        env={**os.environ, "NODE_EXTRA_CA_CERTS": cert},
    )
    if out.returncode != 0:
        raise SystemExit(f"sleutelrotatie faalde ({out.returncode}):\n{out.stdout}\n{out.stderr}")
    result = json.loads(out.stdout)
    assert result["rotation"]["status"] == "done" and not result["unreadable"], result
    counts = result["rotation"]["counts"]
    assert counts.get("cipher", 0) >= 1 and counts.get("folder", 0) >= 1 and counts.get("attachment", 0) >= 1, counts

    assert bw.run("sync", "--force", check=False).returncode != 0, "bw werkt nog na de sleutelrotatie"
    bw.run("logout", check=False)
    bw.session = None

    step("Na de sleutelrotatie: bw meldt opnieuw aan en ontsleutelt items, mappen en bijlagen")
    bw.session = bw_login_totp(bw, email, password, secret)
    bw.run("sync", "--force")
    items_after, folders_after = seen()
    assert items_after == items_before, "items of mappen lezen anders na de sleutelrotatie"
    assert folders_after == folders_before, (folders_before, folders_after)
    out_file = Path(appdata) / "switch-terug.cfg"
    bw.run("get", "attachment", "switch-backup.cfg", "--itemid", proxmox_id, "--output", str(out_file))
    assert out_file.read_bytes() == src.read_bytes(), "bijlage na de sleutelrotatie niet ongeschonden"
    # Zelfde sleutelpaar (de gedeelde kluis blijft werken), dus dezelfde vingerafdrukzin.
    assert bw.run("get", "fingerprint", "me").stdout.strip() == phrase
    bw.run("lock")
    bw.session = bw.run("unlock", password, "--raw").stdout.strip()
    assert bw.run("get", "password", "Proxmox").stdout.strip() == items_before[proxmox_id][3]
    status = user.get("/api/v1/me/vault/key-rotation").json()
    assert status["last"]["status"] == "done", status


def main() -> None:
    fake = FakeOIDCProvider()
    fake.start()
    port = free_port()
    base = f"https://127.0.0.1:{port}"
    appdata = tempfile.mkdtemp(prefix="bw-e2e-")
    cert, key = self_signed_cert(appdata)
    env = {
        **os.environ,
        "VAULTX_DATABASE_URL": DB,
        "VAULTX_SECRET_KEY": "e2e-secret-key-e2e-secret-key-0123456789",
        "VAULTX_PUBLIC_URL": base,
        "VAULTX_OIDC_ISSUER": fake.issuer,
        "VAULTX_OIDC_AUTO_CREATE": "true",
        "VAULTX_OIDC_NEW_ACCOUNTS": "true",
        "VAULTX_OIDC_CLIENT_ID": fake.client_id,
        "VAULTX_OIDC_CLIENT_SECRET": fake.client_secret,
        "VAULTX_COOKIE_SECURE": "false",
        "VAULTX_NPM_SYNC_INTERVAL_MINUTES": "0",
        "VAULTX_LOG_LEVEL": "WARNING",
    }
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        env=env,
        check=True,
    )
    log_file = os.environ.get("E2E_SERVER_LOG_FILE")
    log_out = open(log_file, "w", encoding="utf-8") if log_file else None  # noqa: SIM115
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--port",
            str(port),
            "--log-level",
            os.environ.get("E2E_SERVER_LOG", "warning"),
            "--ssl-certfile",
            cert,
            "--ssl-keyfile",
            key,
        ],
        cwd=BACKEND,
        env=env,
        # E2E_SERVER_LOG_FILE: serverlog apart bewaren (wekelijkse job met de nieuwste CLI zoekt er 404's in).
        stdout=log_out,
        stderr=subprocess.STDOUT if log_out else None,
    )
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{base}/health", verify=cert).status_code == 200:
                    break
            except httpx.TransportError:
                time.sleep(0.2)
        else:
            raise SystemExit("backend start niet")

        step("Inloggen in VaultX via (fake) Authentik en kluis activeren met de browsercode")
        user = httpx.Client(base_url=base, verify=cert)
        login(user, fake, "jonas-e2e", EMAIL, [])
        payload = subprocess.run(
            [
                "node",
                "--experimental-strip-types",
                "--import",
                (ROOT / "e2e" / "ts_resolve.mjs").as_uri(),
                str(ROOT / "e2e" / "vault_enroll.mts"),
                EMAIL,
                PASSWORD,
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        r = user.post(
            "/api/v1/me/vault",
            content=payload,
            headers={"X-VaultX-CSRF": "1", "Content-Type": "application/json"},
        )
        assert r.status_code == 201, r.text
        email = r.json()["email"]

        bw = Bw(appdata, cert)
        version = bw.run("--version").stdout.strip()
        step(f"Bitwarden CLI {version}: server instellen en inloggen")
        bw.run("config", "server", base)
        bad = bw.run("login", email, "fout-wachtwoord-123", "--raw", check=False)
        assert bad.returncode != 0, "login met fout wachtwoord lukte"
        bw.session = bw.run("login", email, PASSWORD, "--raw").stdout.strip()
        assert bw.session, "geen sessiesleutel"
        status = bw.json("status")
        assert status["status"] == "unlocked" and status["userEmail"] == email, status
        # Backlog 86: de echte CLI meldt zijn versie (Bitwarden-Client-Version) bij het apparaat.
        versions = [d.get("client_version") for d in user.get("/api/v1/me/vault").json()["devices"]]
        assert version in versions, (version, versions)

        step("Sync, map en login-item aanmaken")
        bw.run("sync")
        folder = bw.json("create", "folder", bw.encode({"name": "Infra"}))
        template = bw.json("get", "template", "item")
        login_tpl = bw.json("get", "template", "item.login")
        uri_tpl = bw.json("get", "template", "item.login.uri")
        item = {
            **template,
            "name": "Grafana",
            "notes": "achter NPM en Authentik",
            "folderId": folder["id"],
            "login": {
                **login_tpl,
                "username": "admin",
                "password": "s3cret-grafana!",
                "totp": None,
                "uris": [{**uri_tpl, "uri": "https://grafana.example.be"}],
            },
        }
        created = bw.json("create", "item", bw.encode(item))
        assert created["name"] == "Grafana"

        note = {
            **template,
            "type": 2,
            "name": "Recovery codes",
            "notes": "1234-5678",
            "secureNote": {"type": 0},
        }
        note.pop("login", None)
        bw.json("create", "item", bw.encode(note))

        step("Server-side controle: VaultX ziet enkel versleutelde data")
        st = user.get("/api/v1/me/vault").json()
        assert st["item_count"] == 2 and st["folder_count"] == 1, st
        assert any(d["type_name"].endswith("CLI") for d in st["devices"]), st["devices"]

        step("Opnieuw syncen vanaf de server en ontsleutelen")
        bw.run("sync", "--force")
        items = bw.json("list", "items", "--search", "Grafana")
        assert len(items) == 1, items
        got = items[0]
        assert got["login"]["username"] == "admin" and got["login"]["password"] == "s3cret-grafana!", got
        assert got["login"]["uris"][0]["uri"] == "https://grafana.example.be"
        assert got["folderId"] == folder["id"]
        assert bw.run("get", "password", "Grafana").stdout.strip() == "s3cret-grafana!"

        step("Item wijzigen")
        got["login"]["password"] = "nieuw-wachtwoord-2"
        got["favorite"] = True
        edited = bw.json("edit", "item", got["id"], bw.encode(got))
        assert edited["login"]["password"] == "nieuw-wachtwoord-2" and edited["favorite"] is True
        bw.run("sync", "--force")
        assert bw.run("get", "password", "Grafana").stdout.strip() == "nieuw-wachtwoord-2"

        step("Lock en unlock met het master password")
        bw.run("lock")
        bw.session = bw.run("unlock", PASSWORD, "--raw").stdout.strip()
        assert bw.run("get", "password", "Grafana").stdout.strip() == "nieuw-wachtwoord-2"

        step("Archiveren met bw archive, terughalen met bw restore (backlog 165)")
        bw.run("archive", "item", got["id"])
        bw.run("sync", "--force")
        assert got["id"] not in [i["id"] for i in bw.json("list", "items")]
        archived = bw.json("list", "items", "--archived")
        assert [a["id"] for a in archived] == [got["id"]] and archived[0]["archivedDate"], archived
        bw.run("restore", "item", got["id"])
        bw.run("sync", "--force")
        assert bw.json("list", "items", "--archived") == []
        assert got["id"] in [i["id"] for i in bw.json("list", "items")]

        step("Prullenbak, terugzetten en definitief verwijderen")
        bw.run("delete", "item", got["id"])
        bw.run("sync", "--force")
        trash = bw.json("list", "items", "--trash")
        assert [t["id"] for t in trash] == [got["id"]], trash
        bw.run("restore", "item", got["id"])
        bw.run("sync", "--force")
        assert bw.json("list", "items", "--trash") == []
        bw.run("delete", "item", got["id"], "--permanent")
        bw.run("delete", "folder", folder["id"])
        bw.run("sync", "--force")
        assert [i["name"] for i in bw.json("list", "items")] == ["Recovery codes"]
        folders = bw.json("list", "folders")
        assert [f["id"] for f in folders if f["id"]] == [], folders  # alleen het virtuele "No Folder"

        step("Fase 9: importeren met bw import (Bitwarden-JSON met een map)")
        export = {
            "encrypted": False,
            "folders": [{"id": "6e0c7a7e-3f7e-4c55-9d7c-1f2a3b4c5d6e", "name": "Geimporteerd"}],
            "items": [
                {
                    **template,
                    "name": "Proxmox",
                    "folderId": "6e0c7a7e-3f7e-4c55-9d7c-1f2a3b4c5d6e",
                    "login": {
                        **login_tpl,
                        "username": "root",
                        "password": "pve-pw-1",
                        "uris": [],
                    },
                },
                {
                    **template,
                    "name": "Router",
                    "login": {**login_tpl, "username": "admin", "password": "r2"},
                },
            ],
        }
        export_file = Path(appdata) / "export.json"
        export_file.write_text(json.dumps(export))
        bw.run("import", "bitwardenjson", str(export_file))
        bw.run("sync", "--force")
        assert bw.run("get", "password", "Proxmox").stdout.strip() == "pve-pw-1"
        imported_folder = [f for f in bw.json("list", "folders") if f["name"] == "Geimporteerd"]
        assert len(imported_folder) == 1, imported_folder
        proxmox = bw.json("list", "items", "--search", "Proxmox")[0]
        assert proxmox["folderId"] == imported_folder[0]["id"], proxmox

        step("Noodkit: export met wachtwoord (code van de webkluis) en terug importeren met bw")
        kit_json = json.dumps(
            {
                "encrypted": False,
                "folders": [{"id": "0b6c3f4e-8a51-4d0e-9a4e-6f1f8c2d7a10", "name": "Notities (VaultX)"}],
                "items": [
                    {**template, "name": "Noodkit-test", "login": {**login_tpl, "password": "nk-1"}},
                    # Notitie zoals de noodkit ze meeneemt (#160): beveiligde notitie, deel van
                    # maximaal NOTE_CHUNK (5000) tekens, in de map "Notities (VaultX)".
                    {
                        **template,
                        "type": 2,
                        "name": "Werk/Runbook.md (deel 1/2)",
                        "folderId": "0b6c3f4e-8a51-4d0e-9a4e-6f1f8c2d7a10",
                        "notes": ("# Herstel\n" + "x" * 79 + "\n") * 55 + "y" * (5000 - 55 * 90),
                        "login": None,
                        "secureNote": {"type": 0},
                    },
                ],
            }
        )
        kit = node_json("vault_password.mts", "export", {"json": kit_json, "password": "export-ww-1"})["file"]
        assert json.loads(kit)["passwordProtected"] is True
        kit_file = Path(appdata) / "noodkit.json"
        kit_file.write_text(kit)
        bw.env["VX_KIT_PW"] = "export-ww-1"
        bw.run("import", "bitwardenjson", str(kit_file), "--passwordenv", "VX_KIT_PW")
        bw.run("sync", "--force")
        assert bw.run("get", "password", "Noodkit-test").stdout.strip() == "nk-1"
        note_item = bw.json("list", "items", "--search", "Runbook.md")[0]
        assert note_item["type"] == 2 and len(note_item["notes"]) == 5000, len(note_item["notes"])

        step("Fase 9: master password wijzigen in VaultX (naar Argon2id), daarna inloggen met bw")
        new_password = "een-nog-langer-nieuw-master-password-9"
        st = user.get("/api/v1/me/vault").json()
        params = {
            "salt": st["kdf_salt"],
            "kdf": st["kdf"],
            "iterations": st["kdf_iterations"],
            "memory": st["kdf_memory"],
            "parallelism": st["kdf_parallelism"],
        }
        old = node_json("vault_password.mts", "derive", {"params": params, "password": PASSWORD})
        csrf = {"X-VaultX-CSRF": "1"}
        r = user.post(
            "/api/v1/me/vault/unlock",
            json={"master_password_hash": old["loginHash"]},
            headers=csrf,
        )
        assert r.status_code == 200, r.text
        change = node_json(
            "vault_password.mts",
            "change",
            {
                **old,
                "encUserKey": r.json()["user_key"],
                "salt": st["kdf_salt"],
                "newPassword": new_password,
                "next": {"kdf": 1, "iterations": 3, "memory": 64, "parallelism": 4},
            },
        )
        r = user.post("/api/v1/me/vault/password", json=change, headers=csrf)
        assert r.status_code == 200, r.text
        assert bw.run("sync", "--force", check=False).returncode != 0, "oude sessie werkt nog na wijziging"
        bw.run("logout", check=False)
        bw.session = None
        old_login = bw.run("login", email, PASSWORD, "--raw", check=False)
        assert old_login.returncode != 0, "oud wachtwoord werkt nog"
        bw.session = bw.run("login", email, new_password, "--raw").stdout.strip()
        assert bw.run("get", "password", "Proxmox").stdout.strip() == "pve-pw-1"
        PASSWORD_NOW[0] = new_password

        step("Fase 9: live sync: een tweede apparaat hoort wijzigingen van bw via de notificatie-hub")
        argon = {**params, "kdf": 1, "iterations": 3, "memory": 64, "parallelism": 4}
        listener_hash = node_json("vault_password.mts", "derive", {"params": argon, "password": new_password})
        r = httpx.post(
            f"{base}/identity/connect/token",
            verify=cert,
            data={
                "grant_type": "password",
                "username": email,
                "password": listener_hash["loginHash"],
                "scope": "api offline_access",
                "client_id": "desktop",
                "deviceType": "6",
                "deviceIdentifier": "e2e-desktop-listener",
                "deviceName": "linux",
            },
        )
        assert r.status_code == 200, r.text
        listener_token = r.json()["access_token"]
        auth = {"Authorization": f"Bearer {listener_token}"}
        devices = httpx.get(f"{base}/api/devices", headers=auth, verify=cert).json()["data"]
        bw_device = next(d["identifier"] for d in devices if d["identifier"] != "e2e-desktop-listener")
        listener_id = next(d["id"] for d in devices if d["identifier"] == "e2e-desktop-listener")
        with LiveSync(f"{base}/notifications", listener_token, cert) as live:
            live.expect(lambda e: e["event"] == "connected", "verbinding")
            live_folder = bw.json("create", "folder", bw.encode({"name": "Live"}))
            msg = live.message(7)
            assert msg["Payload"]["Id"] == live_folder["id"] and msg["ContextId"] == bw_device, msg
            proxmox = bw.json("list", "items", "--search", "Proxmox")[0]
            proxmox["login"]["password"] = "pve-pw-live"
            bw.json("edit", "item", proxmox["id"], bw.encode(proxmox))
            msg = live.message(0)
            assert msg["Payload"]["Id"] == proxmox["id"], msg
            router = bw.json("list", "items", "--search", "Router")[0]
            bw.run("delete", "item", router["id"], "--permanent")
            assert live.message(2)["Payload"]["Id"] == router["id"]
            # SignalR verbreekt na 30 s zonder bericht: de pings van VaultX houden ze open
            time.sleep(35)
            created = bw.json(
                "create",
                "item",
                bw.encode({**template, "name": "Na de pauze", "login": login_tpl}),
            )
            assert live.message(1)["Payload"]["Id"] == created["id"]
            # Apparaat afmelden in VaultX: de app krijgt LogOut en de verbinding gaat dicht
            r = user.post(
                f"/api/v1/me/vault/devices/{listener_id}/revoke",
                headers={"X-VaultX-CSRF": "1"},
            )
            assert r.status_code == 200, r.text
            assert live.message(11)["Payload"]["UserId"], "LogOut zonder gebruiker"
            live.expect(lambda e: e["event"] == "closed", "sluiten na LogOut")
        assert bw.run("get", "password", "Proxmox").stdout.strip() == "pve-pw-live"

        step("Fase 9: tweestapsverificatie aanzetten, daarna inloggen met bw --method 0 --code")
        from app.services import totp

        now_hash = listener_hash
        r = user.post(
            "/api/v1/me/vault/2fa/setup",
            json={"master_password_hash": now_hash["loginHash"]},
            headers=csrf,
        )
        assert r.status_code == 200, r.text
        secret = r.json()["secret"]
        r = user.post(
            "/api/v1/me/vault/2fa/enable",
            json={"code": totp.code_at(secret)},
            headers=csrf,
        )
        assert r.status_code == 200, r.text
        bw.run("logout", check=False)
        bw.session = None
        no_code = bw.run("login", email, new_password, "--raw", check=False)
        assert no_code.returncode != 0, "login zonder code lukte"
        code = totp.code_at(secret, time.time() + 30)
        bw.session = bw.run(
            "login", email, new_password, "--method", "0", "--code", code, "--raw"
        ).stdout.strip()
        assert bw.run("get", "password", "Proxmox").stdout.strip() == "pve-pw-live"
        assert user.get("/api/v1/me/vault").json()["two_factor_enabled"] is True

        step("bw login --apikey: API-sleutel uit VaultX, daarna bw unlock met het master password")
        r = user.post(
            "/api/v1/me/vault/api-key",
            json={"master_password_hash": now_hash["loginHash"]},
            headers=csrf,
        )
        assert r.status_code == 200, r.text
        api_key = r.json()
        server_bw = Bw(tempfile.mkdtemp(prefix="bw-e2e-apikey-", dir=appdata), cert)
        server_bw.env["BW_CLIENTID"] = api_key["client_id"]
        server_bw.env["BW_CLIENTSECRET"] = api_key["client_secret"]
        server_bw.run("config", "server", base)
        server_bw.run("login", "--apikey")
        server_bw.session = server_bw.run("unlock", new_password, "--raw").stdout.strip()
        assert server_bw.run("get", "password", "Proxmox").stdout.strip() == "pve-pw-live"
        server_bw.run("logout", check=False)
        server_bw.env["BW_CLIENTSECRET"] = "x" * 30
        server_bw.session = None
        assert server_bw.run("login", "--apikey", check=False).returncode != 0, "fout geheim aanvaard"

        step("Send: tekst delen met bw send, openen met bw send receive (zonder account)")
        created = bw.json("send", "-n", "Wifi gasten", "-a", "2", "--password", "zomer", "wifi-geheim-2026")
        url = created["accessUrl"]
        assert url.startswith(f"{base}/#/send/"), url
        guest = Bw(tempfile.mkdtemp(prefix="bw-e2e-send-", dir=appdata), cert)
        guest.run("config", "server", base)
        r = guest.run("send", "receive", url, check=False)
        assert r.returncode != 0, "Send zonder wachtwoord geopend"
        r = guest.run("send", "receive", url, "--password", "fout", check=False)
        assert r.returncode != 0 and "Invalid password" in r.stdout + r.stderr, r
        assert guest.run("send", "receive", url, "--password", "zomer").stdout == "wifi-geheim-2026"
        bw.run("sync")
        [mine] = bw.json("send", "list")
        assert mine["name"] == "Wifi gasten" and mine["accessCount"] == 1 and mine["passwordSet"], mine
        bw.run("send", "remove-password", mine["id"])
        assert guest.run("send", "receive", url).stdout == "wifi-geheim-2026"
        # Maximum (2) bereikt: weg.
        assert guest.run("send", "receive", url, check=False).returncode != 0, "Send na maximum geopend"
        bw.run("send", "delete", mine["id"])
        assert bw.json("send", "list") == []

        step("Send: een bestand delen met bw send -f, ophalen met bw send receive --output")
        send_src = Path(appdata) / "wireguard-gast.conf"
        send_src.write_bytes(b"[Interface]\nPrivateKey = gast\n" + os.urandom(4096))
        created = bw.json("send", "-n", "VPN gast", "-a", "1", "-f", str(send_src))
        url = created["accessUrl"]
        out = Path(appdata) / "ontvangen.conf"
        guest.run("send", "receive", url, "--output", str(out))
        assert out.read_bytes() == send_src.read_bytes(), "bestand via Send verschilt"
        assert guest.run("send", "receive", url, "--output", str(out), check=False).returncode != 0, (
            "bestand-Send na maximum opgehaald"
        )
        with psycopg.connect(DB.replace("postgresql+psycopg://", "postgresql://")) as conn:
            stored = conn.execute("SELECT file_data FROM vault_sends WHERE type = 1").fetchone()[0]
        assert b"PrivateKey" not in bytes(stored), "bestand onversleuteld opgeslagen"
        bw.run("sync")
        [mine] = bw.json("send", "list")
        assert mine["type"] == 1 and mine["accessCount"] == 1, mine
        bw.run("send", "delete", mine["id"])

        step("Fase 9: bijlage toevoegen, downloaden en verwijderen met bw")
        attach_src = Path(appdata) / "router-backup.cfg"
        attach_src.write_bytes(b"hostname router\ninterface eth0\n" + os.urandom(2048))
        proxmox_id = bw.json("list", "items", "--search", "Proxmox")[0]["id"]
        with_att = bw.json("create", "attachment", "--file", str(attach_src), "--itemid", proxmox_id)
        att = with_att["attachments"][0]
        assert att["fileName"] == "router-backup.cfg", att
        bw.run("sync", "--force")
        out = Path(appdata) / "terug.cfg"
        bw.run(
            "get",
            "attachment",
            "router-backup.cfg",
            "--itemid",
            proxmox_id,
            "--output",
            str(out),
        )
        assert out.read_bytes() == attach_src.read_bytes(), "bijlage komt niet ongeschonden terug"
        bw.run("delete", "attachment", att["id"], "--itemid", proxmox_id)
        bw.run("sync", "--force")
        assert not bw.json("get", "item", proxmox_id).get("attachments"), "bijlage niet verwijderd"

        admin = httpx.Client(base_url=base, verify=cert)
        login(admin, fake, "admin-e2e", "admin-e2e@example.com", ["vaultx-admins"])
        shared_vault(base, cert, fake, user, admin, bw, appdata)
        key_rotation(base, cert, user, bw, appdata, email, secret)

        step("Gebruiker deactiveren in VaultX: de kluis gaat dicht op alle apparaten")
        me = user.get("/api/v1/me").json()
        r = admin.patch(
            f"/api/v1/users/{me['id']}",
            json={"is_active": False},
            headers={"X-VaultX-CSRF": "1"},
        )
        assert r.status_code == 200, r.text
        assert bw.run("sync", "--force", check=False).returncode != 0, "sync lukte na deactiveren"
        bw.run("logout", check=False)
        bw.session = None
        again = bw.run(
            "login",
            email,
            PASSWORD_NOW[0],
            "--method",
            "0",
            "--code",
            totp.code_at(secret),
            "--raw",
            check=False,
        )
        assert again.returncode != 0, "login lukte na deactiveren"
        print((again.stdout + again.stderr).strip().splitlines()[-1])

        audit = admin.get("/api/v1/audit", params={"action": "vault.", "limit": 100}).json()["items"]
        actions = sorted({(a["action"], a["outcome"]) for a in audit})
        print("auditregels:", actions)
        assert ("vault.login", "failure") in actions and (
            "vault.login",
            "denied",
        ) in actions
        step(f"OK: Bitwarden CLI {version} werkt tegen VaultX")
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
        if log_out:
            log_out.close()
        shutil.rmtree(appdata, ignore_errors=True)


if __name__ == "__main__":
    main()
