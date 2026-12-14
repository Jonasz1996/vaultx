"""SSH-kluis in Chromium (plugin ssh-kluis, backlog 118).

1. Een Bitwarden-client (Python) zet een login "Proxmox root" klaar met een ssh://-adres.
2. In de webkluis: *+ Nieuw* > *SSH-sleutel* > *Sleutel maken* (Ed25519 in de browser), koppelen aan
   de login en opslaan. De Python-client leest de sleutel met de OpenSSH-lezer van `cryptography`
   (en met `ssh-keygen` als dat er is): publieke sleutel en vingerafdruk kloppen.
3. Bij het item staat *Hoort bij* met de login; bij de login staan de SSH-sleutels.
4. Een geplakte PEM-sleutel (PKCS#8, P-384) krijgt zijn publieke sleutel en vingerafdruk; een
   sleutel met wachtzin geeft een duidelijke fout.
5. Plugin uit: geen *Sleutel maken* meer, de koppeling staat gewoon bij de eigen velden.
6. vaultx-ssh-agent (deel 2): downloaden via *Mijn kluis* > *Apps, apparaten en beveiliging* >
   *SSH-agent*, starten met het master password, en dan met een eigen agent-client (handtekeningen
   nagekeken met `cryptography`) en, als ze er zijn, met de echte `ssh-add`, `ssh-keygen -Y sign`
   en `ssh -G`: alle sleutels (Ed25519, RSA, P-256, P-384) werken, een sleutel met wachtzin wordt
   zonder terminal overgeslagen, de ssh_config klopt. Een verwijderd item verdwijnt na `kill -HUP`,
   plugin uit stopt de agent, `--lock-after` vergrendelt, een fout master password laat niets achter.
   In een terminal (pty) vraagt de agent de wachtzin (verborgen, opnieuw na een foute) en zet hij een
   PuTTY-sleutel (.ppk) om (client-apps 14/12, punt 4); `logout` wist alles.
   Met VAULTX_E2E_SSHD=<pad naar sshd> ook een echte SSH-login via de ssh_config (lokaal).

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/ssh_kluis_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import base64
import getpass
import hashlib
import hmac
import json
import os
import queue
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from a11y import check as a11y_check  # noqa: E402
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http  # noqa: E402

from tests.bw_crypto import (
    decrypt,
    encrypt,
    master_key,
    master_password_hash,
    unwrap_user_key,
)  # noqa: E402

EMAIL = "jonas@example.com"
PASSWORD = "ssh-kluis-master-password"
CSRF = {"X-VaultX-CSRF": "1"}


def openssh_public(private_text: str) -> str:
    """Publieke sleutel (type + base64) volgens de OpenSSH-lezer van cryptography."""
    key = serialization.load_ssh_private_key(private_text.encode(), password=None)
    line = key.public_key().public_bytes(
        serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
    )
    return " ".join(line.decode().split()[:2])


def fingerprint(public_line: str) -> str:
    blob = base64.b64decode(public_line.split()[1])
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip(
        "="
    )


def ssh_keygen_public(private_text: str) -> str | None:
    """Dezelfde controle met de echte ssh-keygen, als die op dit toestel staat (CI: ja)."""
    if not shutil.which("ssh-keygen"):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sleutel"
        path.write_text(private_text)
        path.chmod(0o600)
        out = subprocess.run(
            ["ssh-keygen", "-y", "-f", str(path)],
            capture_output=True,
            text=True,
            check=True,
        )
        return " ".join(out.stdout.split()[:2])


class PyClient:
    """Minimale Bitwarden-client: inloggen, sync, items aanmaken en ontsleutelen."""

    def __init__(self, api: str) -> None:
        self.api = api
        mkey = master_key(PASSWORD, EMAIL)
        r = httpx.post(
            f"{api}/identity/connect/token",
            data={
                "grant_type": "password",
                "username": EMAIL,
                "password": master_password_hash(mkey, PASSWORD),
                "client_id": "cli",
                "deviceType": "25",
                "deviceIdentifier": "e2e-ssh-python",
                "deviceName": "e2e",
            },
        )
        assert r.status_code == 200, r.text
        self.headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        self.user_key = unwrap_user_key(mkey, r.json()["Key"])

    def e(self, text: str) -> str:
        return encrypt(text.encode(), self.user_key[:32], self.user_key[32:])

    def dec(self, value: str | None) -> str | None:
        return (
            decrypt(value, self.user_key[:32], self.user_key[32:]).decode()
            if value
            else None
        )

    def create_login(self, name: str, username: str, uris: list[str]) -> str:
        login = {
            "username": self.e(username),
            "password": self.e("geheim"),
            "uris": [{"uri": self.e(u), "match": None} for u in uris],
        }
        r = httpx.post(
            f"{self.api}/api/ciphers",
            headers=self.headers,
            json={"type": 1, "name": self.e(name), "login": login},
        )
        assert r.status_code == 200, r.text
        return r.json()["id"]

    def create_ssh(self, name: str, private: str, public: str, links: list[str]) -> str:
        line = f"{' '.join(public.split()[:2])} {name}"
        fields = [
            {"type": 0, "name": self.e("vx:login"), "value": self.e(i)} for i in links
        ]
        r = httpx.post(
            f"{self.api}/api/ciphers",
            headers=self.headers,
            json={
                "type": 5,
                "name": self.e(name),
                "sshKey": {
                    "privateKey": self.e(private),
                    "publicKey": self.e(line),
                    "keyFingerprint": self.e(fingerprint(line)),
                },
                "fields": fields,
            },
        )
        assert r.status_code == 200, r.text
        return r.json()["id"]

    def by_name(self, name: str) -> dict:
        r = httpx.get(f"{self.api}/api/sync", headers=self.headers)
        assert r.status_code == 200, r.text
        for c in r.json()["ciphers"]:
            if self.dec(c["name"]) == name:
                assert not c.get("key"), "de webkluis zet geen eigen itemsleutel"
                return c
        raise AssertionError(f"item {name} niet gevonden")


# --------------------------------------------------------------------------- vaultx-ssh-agent


def openssh_text(key) -> tuple[str, str]:
    """(private sleutel in OpenSSH-formaat, publieke regel) van een sleutel uit cryptography."""
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.OpenSSH,
        serialization.NoEncryption(),
    ).decode()
    public = (
        key.public_key()
        .public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
        )
        .decode()
    )
    return private, public


def ppk_text(key: ed25519.Ed25519PrivateKey, comment: str) -> str:
    """Een PuTTY-sleutel (.ppk versie 3, zonder wachtzin) zoals PuTTYgen hem bewaart."""

    def string(b: bytes) -> bytes:
        return struct.pack(">I", len(b)) + b

    raw = serialization.Encoding.Raw
    seed = key.private_bytes(
        raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    point = key.public_key().public_bytes(raw, serialization.PublicFormat.Raw)
    public = string(b"ssh-ed25519") + string(point)
    # PuTTY bewaart het geheim als little-endian getal: nullen achteraan vallen weg.
    private = string(seed.rstrip(b"\0"))
    fields = (b"ssh-ed25519", b"none", comment.encode(), public, private)
    mac = hmac.new(b"", b"".join(string(f) for f in fields), hashlib.sha256).hexdigest()

    def lines(b: bytes) -> list[str]:
        return textwrap.wrap(base64.b64encode(b).decode(), 64)

    pub, priv = lines(public), lines(private)
    return "\r\n".join(
        [
            "PuTTY-User-Key-File-3: ssh-ed25519",
            "Encryption: none",
            f"Comment: {comment}",
            f"Public-Lines: {len(pub)}",
            *pub,
            f"Private-Lines: {len(priv)}",
            *priv,
            f"Private-MAC: {mac}",
            "",
        ]
    )


class AgentClient:
    """Een eigen client voor het SSH-agentprotocol, los van OpenSSH."""

    def __init__(self, path: Path) -> None:
        self.path = str(path)

    def request(self, msg: bytes) -> bytes:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(10)
            s.connect(self.path)
            s.sendall(struct.pack(">I", len(msg)) + msg)
            head = b""
            while len(head) < 4:
                head += s.recv(4 - len(head))
            (n,) = struct.unpack(">I", head)
            body = b""
            while len(body) < n:
                chunk = s.recv(n - len(body))
                assert chunk, "agent sloot de verbinding"
                body += chunk
            return body

    @staticmethod
    def _string(buf: bytes, at: int) -> tuple[bytes, int]:
        (n,) = struct.unpack(">I", buf[at : at + 4])
        return buf[at + 4 : at + 4 + n], at + 4 + n

    def identities(self) -> list[tuple[bytes, str]]:
        body = self.request(bytes([11]))
        assert body[0] == 12, body[:1]
        (count,) = struct.unpack(">I", body[1:5])
        at, out = 5, []
        for _ in range(count):
            blob, at = self._string(body, at)
            comment, at = self._string(body, at)
            out.append((blob, comment.decode()))
        return out

    def sign(self, blob: bytes, data: bytes, flags: int = 0) -> tuple[str, bytes]:
        msg = (
            bytes([13])
            + struct.pack(">I", len(blob))
            + blob
            + struct.pack(">I", len(data))
            + data
            + struct.pack(">I", flags)
        )
        body = self.request(msg)
        assert body[0] == 14, f"agent weigerde ({body[:1]!r})"
        sig, _ = self._string(body, 1)
        alg, at = self._string(sig, 0)
        raw, _ = self._string(sig, at)
        return alg.decode(), raw


def check_agent_signature(blob: bytes, data: bytes, alg: str, raw: bytes) -> None:
    """Een handtekening van de agent nakijken met cryptography."""
    kind = AgentClient._string(blob, 0)[0].decode()
    pub = serialization.load_ssh_public_key(
        f"{kind} {base64.b64encode(blob).decode()}".encode()
    )
    if isinstance(pub, ed25519.Ed25519PublicKey):
        assert alg == "ssh-ed25519"
        pub.verify(raw, data)
    elif isinstance(pub, rsa.RSAPublicKey):
        assert alg == "rsa-sha2-512", alg
        pub.verify(raw, data, padding.PKCS1v15(), hashes.SHA512())
    else:
        assert isinstance(pub, ec.EllipticCurvePublicKey)
        assert alg == kind, (alg, kind)
        r, at = AgentClient._string(raw, 0)
        s_, _ = AgentClient._string(raw, at)
        hash_ = {256: hashes.SHA256(), 384: hashes.SHA384(), 521: hashes.SHA512()}[
            pub.curve.key_size
        ]
        pub.verify(
            encode_dss_signature(int.from_bytes(r, "big"), int.from_bytes(s_, "big")),
            data,
            ec.ECDSA(hash_),
        )


class AgentProcess:
    """vaultx-ssh-agent als apart proces; de uitvoer wordt regel per regel bijgehouden."""

    def __init__(self, cmd: list[str], env: dict[str, str]) -> None:
        self.lines: list[str] = []
        self.q: queue.Queue[str] = queue.Queue()
        self.proc = subprocess.Popen(
            cmd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.proc.stdout
        for line in self.proc.stdout:
            print(f"    agent | {line.rstrip()}")
            self.lines.append(line.rstrip())
            self.q.put(line.rstrip())

    def wait_for(self, pattern: str, timeout: float = 60) -> str:
        end = time.time() + timeout
        while time.time() < end:
            try:
                line = self.q.get(timeout=0.2)
            except queue.Empty:
                if self.proc.poll() is not None and self.q.empty():
                    break
                continue
            if re.search(pattern, line):
                return line
        raise AssertionError(f"{pattern!r} niet gezien:\n" + "\n".join(self.lines))

    @property
    def output(self) -> str:
        return "\n".join(self.lines)

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=20)


class TerminalAgent:
    """vaultx-ssh-agent in een pseudo-terminal: enkel dan vraagt hij de wachtzin van een sleutel."""

    def __init__(self, cmd: list[str], env: dict[str, str]) -> None:
        import pty

        self.master, slave = pty.openpty()
        self.proc = subprocess.Popen(
            cmd, env=env, stdin=slave, stdout=slave, stderr=slave, close_fds=True
        )
        os.close(slave)
        self.text = ""
        self.lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        while True:
            try:
                chunk = os.read(self.master, 4096)
            except OSError:
                return
            if not chunk:
                return
            with self.lock:
                self.text += chunk.decode(errors="replace")

    def wait_for(self, pattern: str, timeout: float = 60) -> None:
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                if re.search(pattern, self.text):
                    return
            if self.proc.poll() is not None:
                time.sleep(0.5)
                with self.lock:
                    if re.search(pattern, self.text):
                        return
                break
            time.sleep(0.1)
        raise AssertionError(f"{pattern!r} niet gezien:\n{self.text}")

    def type(self, text: str) -> None:
        os.write(self.master, text.encode() + b"\r")

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=20)
        for line in self.text.splitlines():
            print(f"    terminal | {line.rstrip()}")
        os.close(self.master)


def run_tool(cmd: list[str], env: dict[str, str], data: bytes | None = None) -> str:
    r = subprocess.run(
        cmd, env=env, input=data, capture_output=True, timeout=120, check=False
    )
    assert r.returncode == 0, (cmd, r.returncode, r.stdout, r.stderr)
    return r.stdout.decode()


def start_sshd(sshd: str, work: Path, authorized: str, port: int) -> subprocess.Popen:
    """Een sshd op 127.0.0.1 met enkel de sleutel uit de kluis in authorized_keys."""
    host_key = work / "sshd_host_ed25519"
    host_private, _ = openssh_text(ed25519.Ed25519PrivateKey.generate())
    host_key.write_text(host_private)
    host_key.chmod(0o600)
    (work / "authorized_keys").write_text(authorized + "\n")
    cfg = work / "sshd_config"
    cfg.write_text(
        "\n".join(
            [
                f"Port {port}",
                "ListenAddress 127.0.0.1",
                f"HostKey {host_key}",
                f"AuthorizedKeysFile {work / 'authorized_keys'}",
                "PidFile none",
                "StrictModes no",
                "PasswordAuthentication no",
                "KbdInteractiveAuthentication no",
                "PermitRootLogin prohibit-password",
                "LogLevel VERBOSE",
                "",
            ]
        )
    )
    proc = subprocess.Popen(
        [sshd, "-D", "-e", "-f", str(cfg)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    end = time.time() + 60
    while time.time() < end:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return proc
        time.sleep(0.3)
    proc.terminate()
    raise AssertionError("sshd start niet")


def agent_steps(page, ctx, client: PyClient, ui: str, shots: Path | None) -> None:
    step(
        "vaultx-ssh-agent: kaart in Mijn kluis > Apps, apparaten en beveiliging, en downloaden"
    )
    page.goto(f"{ui}/vault/settings")
    card = page.locator("section.card").filter(
        has=page.get_by_role("heading", name="SSH-agent", exact=True)
    )
    expect(card).to_contain_text(
        f"node vaultx-ssh-agent.mjs start --server {ui} --email {EMAIL}",
        timeout=30_000,
    )
    a11y_check(page, "Mijn kluis > Apps, apparaten en beveiliging, met de SSH-agent")
    if shots:
        card.screenshot(path=str(shots / "03-ssh-agent.png"))
    href = card.get_by_role("link", name="vaultx-ssh-agent.mjs").get_attribute("href")
    r = ctx.request.get(f"{ui}{href}")
    assert r.status == 200, r.status
    # Kort pad onder /tmp: een Unix-socket mag hoogstens ~100 tekens lang zijn.
    work = Path(tempfile.mkdtemp(prefix="vx-ssh-", dir="/tmp"))
    agent_file = work / "vaultx-ssh-agent.mjs"
    agent_file.write_bytes(r.body())
    assert agent_file.read_text().startswith("#!/usr/bin/env node")
    # Client-apps 14/12, punt 3: versie en sha256 bij de download, gelijk aan versie.json.
    agent_sha = hashlib.sha256(r.body()).hexdigest()
    release = ctx.request.get(f"{ui}/ssh/versie.json").json()
    assert release["files"]["vaultx-ssh-agent.mjs"]["sha256"] == agent_sha, release
    expect(card).to_contain_text(agent_sha)
    expect(card).to_contain_text(f"versie {release['version']}")

    step("Nog drie SSH-items via een Bitwarden-client: RSA, P-256 en een met wachtzin")
    sshd = os.environ.get("VAULTX_E2E_SSHD")
    user = getpass.getuser()
    sshd_port = free_port()
    deploy = client.create_login(
        "Deploy git", "jonas", ["ssh://deploy@git.example:2222"]
    )
    local = client.create_login("Lokale sshd", user, [f"ssh://127.0.0.1:{sshd_port}"])
    rsa_private, rsa_public = openssh_text(
        rsa.generate_private_key(public_exponent=65537, key_size=2048)
    )
    client.create_ssh("Deploy sleutel", rsa_private, rsa_public, [deploy])
    p256_private, p256_public = openssh_text(ec.generate_private_key(ec.SECP256R1()))
    client.create_ssh("sshd sleutel", p256_private, p256_public, [local])
    locked_key = ed25519.Ed25519PrivateKey.generate()
    client.create_ssh(
        "Met wachtzin",
        locked_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.OpenSSH,
            serialization.BestAvailableEncryption(b"een-wachtzin"),
        ).decode(),
        openssh_text(locked_key)[1],
        [],
    )
    expected = {
        name: base64.b64decode(
            (client.dec(client.by_name(name)["sshKey"]["publicKey"]) or "").split()[1]
        )
        for name in ("Deploy sleutel", "NAS sleutel", "Proxmox sleutel", "sshd sleutel")
    }

    step("Fout master password: stopt, geen socket en niets onthouden")
    cfg, sock = work / "cfg", work / "agent.sock"
    env = {
        **os.environ,
        "VAULTX_SSH_CONFIG": str(cfg),
        "VX_PW": PASSWORD,
        "FOUT": "fout-wachtwoord",
    }
    node = ["node", str(agent_file)]
    first = ["--server", ui, "--email", EMAIL, "--socket", str(sock)]
    r2 = subprocess.run(
        [*node, "start", *first, "--passwordenv", "FOUT"],
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        stdin=subprocess.DEVNULL,
        check=False,
    )
    assert r2.returncode == 1, (r2.returncode, r2.stdout, r2.stderr)
    assert not sock.exists() and not (cfg / "agent.json").exists()

    step(
        "Agent starten: vier sleutels in het geheugen, de sleutel met wachtzin overgeslagen"
    )
    agent = AgentProcess([*node, "start", *first, "--passwordenv", "VX_PW"], env)
    try:
        agent.wait_for(r"Stoppen: Ctrl\+C")
        out = agent.output
        assert "4 sleutels uit je kluis" in out, out
        assert re.search(r"Overgeslagen: Met wachtzin \(.*wachtzin", out), out
        assert f"export SSH_AUTH_SOCK={sock}" in out, out
        assert f"SSH-config: {cfg / 'ssh_config'} (3 hosts)" in out, out
        assert "deploy@git.example:2222" in out and "root@192.168.1.5" in out, out
        assert "PRIVATE KEY" not in out
        assert (sock.stat().st_mode & 0o777) == 0o600

        step("Eigen agent-client: elke sleutel, elke handtekening nagekeken")
        ac = AgentClient(sock)
        ids = ac.identities()
        assert [c for _, c in ids] == sorted(expected, key=str.lower), ids
        for blob, name in ids:
            assert blob == expected[name], name
            data = os.urandom(64)
            alg, raw = ac.sign(blob, data, flags=4)
            check_agent_signature(blob, data, alg, raw)
        agent.wait_for(r'Ondertekend met "sshd sleutel"')

        step("Op schijf: enkel publieke sleutels en een ssh_config")
        pubs = sorted(p.name for p in (cfg / "keys").iterdir())
        assert len(pubs) == 4, pubs
        everything = "".join(
            p.read_text() for p in cfg.rglob("*") if p.is_file() and p.suffix != ".json"
        )
        assert "PRIVATE KEY" not in everything
        config = (cfg / "ssh_config").read_text()
        assert "Host proxmox-root 192.168.1.5" in config, config
        assert "Host deploy-git git.example" in config, config
        assert "    Port 2222" in config and "    User deploy" in config, config
        assert f'IdentityAgent "{sock}"' in config, config
        remembered = json.loads((cfg / "agent.json").read_text())
        assert set(remembered) <= {"server", "email", "deviceId", "rememberToken"}
        assert remembered["server"] == ui and remembered["email"] == EMAIL

        ssh_env = {**os.environ, "SSH_AUTH_SOCK": str(sock)}
        if shutil.which("ssh-add") and shutil.which("ssh-keygen"):
            step("Echte OpenSSH: ssh-add -l en ssh-keygen -Y sign met elke sleutel")
            listed = run_tool(["ssh-add", "-l"], ssh_env)
            for name, blob in expected.items():
                fp = "SHA256:" + base64.b64encode(
                    hashlib.sha256(blob).digest()
                ).decode().rstrip("=")
                assert f"{fp} {name}" in listed, listed
            for i, (name, blob) in enumerate(expected.items()):
                kind = AgentClient._string(blob, 0)[0].decode()
                pub = work / f"pub{i}.pub"
                pub.write_text(f"{kind} {base64.b64encode(blob).decode()} {name}\n")
                message = f"vaultx {name}".encode()
                sig = run_tool(
                    ["ssh-keygen", "-Y", "sign", "-n", "file", "-f", str(pub)],
                    ssh_env,
                    message,
                )
                assert "BEGIN SSH SIGNATURE" in sig, sig
                (work / f"sig{i}").write_text(sig)
                run_tool(
                    [
                        "ssh-keygen",
                        "-Y",
                        "check-novalidate",
                        "-n",
                        "file",
                        "-s",
                        str(work / f"sig{i}"),
                    ],
                    ssh_env,
                    message,
                )
            agent.wait_for(r"handtekening \(namespace file\)")
        else:
            print("    (ssh-add/ssh-keygen niet gevonden: echte OpenSSH overgeslagen)")

        if shutil.which("ssh"):
            step("Echte OpenSSH: ssh -G leest de ssh_config van de agent")
            resolved = run_tool(
                ["ssh", "-G", "-F", str(cfg / "ssh_config"), "deploy-git"], os.environ
            ).splitlines()
            assert "hostname git.example" in resolved, resolved
            assert "user deploy" in resolved and "port 2222" in resolved, resolved
            assert "identitiesonly yes" in resolved, resolved
            assert f"identityagent {sock}" in resolved, resolved
            assert any(
                line.startswith("identityfile ") and line.endswith(".pub")
                for line in resolved
            ), resolved

        if sshd:
            step("Echte SSH-login via de ssh_config, zonder SSH_AUTH_SOCK")
            # De login "Lokale sshd" wijst naar deze poort; sshd kent enkel de sleutel uit de kluis.
            proc = start_sshd(sshd, work, p256_public, sshd_port)
            try:
                plain = {k: v for k, v in os.environ.items() if k != "SSH_AUTH_SOCK"}
                said = run_tool(
                    [
                        "ssh",
                        "-F",
                        str(cfg / "ssh_config"),
                        "-o",
                        "StrictHostKeyChecking=no",
                        "-o",
                        "UserKnownHostsFile=/dev/null",
                        "-o",
                        "BatchMode=yes",
                        "lokale-sshd",
                        "echo",
                        "vaultx-ok",
                    ],
                    plain,
                )
                assert said.strip() == "vaultx-ok", said
                agent.wait_for(rf'"sshd sleutel": SSH-login als {re.escape(user)}')
            finally:
                proc.terminate()
                proc.wait(timeout=30)

        step("Item naar de prullenbak + kill -HUP: de sleutel verdwijnt meteen")
        nas = client.by_name("NAS sleutel")["id"]
        r3 = httpx.put(f"{client.api}/api/ciphers/{nas}/delete", headers=client.headers)
        assert r3.status_code in (200, 204), r3.text
        agent.proc.send_signal(signal.SIGHUP)
        agent.wait_for(r"Bijgewerkt uit VaultX: 3 sleutels \(weg: NAS sleutel\)")
        assert "NAS sleutel" not in [c for _, c in ac.identities()]
        assert len(list((cfg / "keys").iterdir())) == 3

        step("Het toestel staat in Mijn kluis > Apparaten, zonder 'ouder dan getest'")
        devices = ctx.request.get(f"{ui}/api/v1/me/vault").json()["devices"]
        mine = [d for d in devices if d.get("client_name") == "vaultx-ssh-agent"]
        assert mine and mine[0]["client_version"] == "0.2.0", devices
        assert not mine[0]["outdated"], mine

        step("Plugin uit: de agent stopt en wist de sleutels")
        r4 = ctx.request.put(
            f"{ui}/api/v1/plugins",
            data={"changes": {"ssh-kluis": False}},
            headers=CSRF,
        )
        assert r4.status == 200, r4.text()
        agent.proc.send_signal(signal.SIGHUP)
        assert agent.proc.wait(timeout=60) == 0, agent.output
        assert "staat uit in VaultX" in agent.output, agent.output
        assert not sock.exists()
        r5 = ctx.request.put(
            f"{ui}/api/v1/plugins",
            data={"changes": {"ssh-kluis": None}},
            headers=CSRF,
        )
        assert r5.status == 200, r5.text()
    finally:
        agent.stop()

    step("Opnieuw starten zonder --server/--email, vergrendelt na --lock-after")
    again = AgentProcess(
        [
            *node,
            "start",
            "--socket",
            str(sock),
            "--passwordenv",
            "VX_PW",
            "--lock-after",
            "0.001",
        ],
        env,
    )
    try:
        again.wait_for(r"Vergrendelt na 4 seconden")
        assert again.proc.wait(timeout=60) == 0, again.output
        assert "Vergrendeld na 4 seconden" in again.output, again.output
        assert not sock.exists()
    finally:
        again.stop()

    step(
        "In een terminal: de agent vraagt de wachtzin (opnieuw na een foute) en zet een .ppk om"
    )
    putty_key = ed25519.Ed25519PrivateKey.generate()
    putty_id = client.create_ssh(
        "PuTTY sleutel", ppk_text(putty_key, "laptop"), openssh_text(putty_key)[1], []
    )
    wanted = {
        "Met wachtzin": locked_key.public_key(),
        "PuTTY sleutel": putty_key.public_key(),
    }
    term = TerminalAgent(
        [*node, "start", "--socket", str(sock), "--passwordenv", "VX_PW"], env
    )
    try:
        term.wait_for(r"Enter = overslaan[\s\S]*Wachtzin voor \"Met wachtzin\": ")
        term.type("verkeerd")
        term.wait_for(r"poging 2 van 3\)\.[\s\S]*Wachtzin voor \"Met wachtzin\": ")
        term.type("een-wachtzin")
        term.wait_for(r"Stoppen: Ctrl\+C")
        with term.lock:
            out = term.text
        assert "5 sleutels uit je kluis" in out, out
        assert "Overgeslagen" not in out, out
        # Verborgen invoer: de terminal toont de wachtzin niet, ook de foute niet.
        assert "een-wachtzin" not in out and "verkeerd" not in out, out
        ac = AgentClient(sock)
        ids = {c: b for b, c in ac.identities()}
        for name, public in wanted.items():
            blob = base64.b64decode(
                public.public_bytes(
                    serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
                ).split()[1]
            )
            assert ids.get(name) == blob, (name, ids)
            data = os.urandom(64)
            alg, raw = ac.sign(blob, data)
            check_agent_signature(blob, data, alg, raw)
        term.proc.send_signal(signal.SIGTERM)
        assert term.proc.wait(timeout=60) == 0
        term.wait_for(r"Gestopt: sleutels gewist")
        assert not sock.exists()
    finally:
        term.stop()
    r7 = httpx.put(
        f"{client.api}/api/ciphers/{putty_id}/delete", headers=client.headers
    )
    assert r7.status_code in (200, 204), r7.text

    step("--version met de onthouden server: nieuwste versie, en een nieuwere melden")
    same = subprocess.run(
        [*node, "--version"], env=env, capture_output=True, text=True, timeout=60, check=True
    )
    assert same.stdout.splitlines() == [
        release["version"],
        f"Dit is de nieuwste versie op {ui}.",
    ], same.stdout
    # Zoals na een update van VaultX met een nieuwere agent: versie.json zegt 9.9.9.
    versie = FRONTEND / "dist" / "ssh" / "versie.json"
    original = versie.read_text()
    try:
        versie.write_text(json.dumps({**release, "version": "9.9.9"}))
        newer = subprocess.run(
            [*node, "--version"], env=env, capture_output=True, text=True, timeout=60, check=True
        )
    finally:
        versie.write_text(original)
    assert newer.stdout.splitlines()[1] == (
        f"Nieuwe versie 9.9.9 van vaultx-ssh-agent (je hebt {release['version']}): download "
        f"{ui}/ssh/vaultx-ssh-agent.mjs (sha256 {agent_sha}) en start opnieuw."
    ), newer.stdout

    step("logout: configmap leeg")
    r6 = subprocess.run(
        [*node, "logout"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert r6.returncode == 0 and "Vergeten" in r6.stdout, (r6.stdout, r6.stderr)
    assert not (cfg / "agent.json").exists()
    assert not (cfg / "ssh_config").exists() and not (cfg / "keys").exists()
    shutil.rmtree(work, ignore_errors=True)


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    if not (FRONTEND / "dist" / "index.html").exists():
        raise SystemExit("Bouw eerst de webinterface: cd frontend && npm run build")

    from tests.fake_oidc import FakeOIDCProvider

    fake = FakeOIDCProvider()
    fake.start()
    api_port, ui_port = free_port(), free_port()
    ui = f"http://127.0.0.1:{ui_port}"
    api = f"http://127.0.0.1:{api_port}"
    env = {
        **os.environ,
        "VAULTX_DATABASE_URL": DB,
        "VAULTX_SECRET_KEY": "e2e-secret-key-e2e-secret-key-0123456789",
        "VAULTX_PUBLIC_URL": ui,
        "VAULTX_OIDC_ISSUER": fake.issuer,
        "VAULTX_OIDC_AUTO_CREATE": "true",
        "VAULTX_OIDC_NEW_ACCOUNTS": "true",
        "VAULTX_OIDC_CLIENT_ID": fake.client_id,
        "VAULTX_OIDC_CLIENT_SECRET": fake.client_secret,
        "VAULTX_OIDC_ADMIN_GROUPS": "vaultx-admins",
        "VAULTX_COOKIE_SECURE": "false",
        "VAULTX_NPM_SYNC_INTERVAL_MINUTES": "0",
        "VAULTX_VAULT_ICONS": "false",
        "VAULTX_LOG_LEVEL": "WARNING",
    }
    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "base"],
        cwd=BACKEND,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        env=env,
        check=True,
    )
    backend = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--port",
            str(api_port),
            "--log-level",
            "warning",
        ],
        cwd=BACKEND,
        env=env,
    )
    vite = subprocess.Popen(
        [
            str(FRONTEND / "node_modules" / ".bin" / "vite"),
            "preview",
            "--host",
            "127.0.0.1",
            "--port",
            str(ui_port),
            "--strictPort",
        ],
        cwd=FRONTEND,
        env={**os.environ, "VAULTX_BACKEND_URL": api},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_http(f"{api}/health", "backend")
        wait_http(ui, "webinterface")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            errors: list[str] = []
            ctx = browser.new_context(
                viewport={"width": 1400, "height": 900}, locale="nl-BE"
            )
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "console",
                lambda m: (
                    errors.append(m.text)
                    if "Content Security Policy" in m.text
                    else None
                ),
            )
            page.on("dialog", lambda d: d.accept())

            step("Inloggen via (nep-)Authentik, kluis activeren en ontgrendelen")
            fake.next_claims = {
                "sub": "jonas",
                "email": EMAIL,
                "email_verified": True,
                "preferred_username": "jonas",
                "name": "Jonas",
                "groups": ["vaultx-admins"],
            }
            page.goto(f"{ui}/auth/login?next=/vault")
            expect(page.get_by_role("heading", name="Mijn kluis")).to_be_visible()
            page.get_by_label("Master password", exact=True).fill(PASSWORD)
            page.get_by_label("Herhaal master password").fill(PASSWORD)
            page.get_by_label("Ik begrijp").check()
            page.get_by_role("button", name="Kluis activeren").click()
            expect(
                page.get_by_role("heading", name="Kluis ontgrendelen")
            ).to_be_visible(timeout=30_000)
            client = PyClient(api)
            login_id = client.create_login(
                "Proxmox root",
                "root",
                ["https://proxmox.example:8006", "ssh://192.168.1.5"],
            )
            page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            expect(
                page.locator(".wv-items button", has_text="Proxmox root")
            ).to_be_visible(timeout=30_000)
            detail = page.locator(".wv-detail")

            step("Nieuwe SSH-sleutel maken in de browser en koppelen aan de login")
            page.get_by_role("button", name="+ Nieuw").click()
            page.get_by_role("menuitem", name="SSH-sleutel").click()
            page.get_by_label("Naam", exact=True).fill("Proxmox sleutel")
            expect(detail.get_by_label("Soort sleutel")).to_have_value("ed25519")
            detail.get_by_role("button", name="Sleutel maken").click()
            public = detail.get_by_label("Publieke sleutel")
            expect(public).to_have_value(
                re.compile(r"^ssh-ed25519 AAAA\S+ Proxmox sleutel$"), timeout=30_000
            )
            expect(detail.get_by_label("Vingerafdruk")).to_have_value(
                re.compile(r"^SHA256:")
            )
            expect(detail.get_by_role("button", name="Sleutel maken")).to_have_count(0)
            detail.get_by_label("Login koppelen").select_option(
                label="Proxmox root (root)"
            )
            expect(detail).to_contain_text("root@192.168.1.5")
            a11y_check(page, "SSH-sleutel bewerken")
            if shots:
                page.screenshot(
                    path=str(shots / "01-sleutel-maken.png"), full_page=True
                )
            shown_public = public.input_value()
            detail.get_by_role("button", name="Opslaan").click()
            expect(detail.get_by_role("heading", name="Proxmox sleutel")).to_be_visible(
                timeout=30_000
            )

            step(
                "De sleutel staat versleuteld bij de server en is een geldige OpenSSH-sleutel"
            )
            c = client.by_name("Proxmox sleutel")
            assert c["type"] == 5
            private = client.dec(c["sshKey"]["privateKey"]) or ""
            assert private.startswith("-----BEGIN OPENSSH PRIVATE KEY-----"), private[
                :40
            ]
            stored_public = client.dec(c["sshKey"]["publicKey"]) or ""
            assert stored_public == shown_public, (stored_public, shown_public)
            assert openssh_public(private) == " ".join(stored_public.split()[:2])
            assert client.dec(c["sshKey"]["keyFingerprint"]) == fingerprint(
                stored_public
            )
            real = ssh_keygen_public(private)
            if real is not None:
                assert real == " ".join(stored_public.split()[:2]), (
                    real,
                    stored_public,
                )
            links = [
                client.dec(f["value"])
                for f in c.get("fields") or []
                if client.dec(f["name"]) == "vx:login"
            ]
            assert links == [login_id], links

            step("Hoort bij: de login, en bij de login de SSH-sleutel")
            expect(detail.locator(".wv-group", has_text="Hoort bij")).to_contain_text(
                "Proxmox root"
            )
            expect(detail).not_to_contain_text("Eigen velden")
            a11y_check(page, "SSH-sleutel bekijken")
            if shots:
                page.screenshot(path=str(shots / "02-hoort-bij.png"), full_page=True)
            detail.get_by_role("button", name="Proxmox root").click()
            expect(detail.get_by_role("heading", name="Proxmox root")).to_be_visible()
            keys = detail.locator(".wv-group", has_text="SSH-sleutels")
            expect(keys).to_contain_text("Proxmox sleutel")
            expect(keys).to_contain_text(fingerprint(stored_public))
            keys.get_by_role("button", name="Proxmox sleutel").click()
            expect(
                detail.get_by_role("heading", name="Proxmox sleutel")
            ).to_be_visible()

            step(
                "Een bestaande PEM-sleutel plakken: publieke sleutel en vingerafdruk volgen"
            )
            p384 = ec.generate_private_key(ec.SECP384R1())
            pem = p384.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ).decode()
            want = (
                p384.public_key()
                .public_bytes(
                    serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
                )
                .decode()
            )
            page.get_by_role("button", name="+ Nieuw").click()
            page.get_by_role("menuitem", name="SSH-sleutel").click()
            page.get_by_label("Naam", exact=True).fill("NAS sleutel")
            detail.get_by_label("Private sleutel").fill(pem)
            expect(public).to_have_value(f"{want} NAS sleutel", timeout=30_000)
            expect(detail.get_by_label("Vingerafdruk")).to_have_value(fingerprint(want))
            expect(public).to_have_attribute("readonly", "")

            step("Een sleutel met wachtzin: duidelijke fout")
            locked = (
                ed25519.Ed25519PrivateKey.generate()
                .private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.OpenSSH,
                    serialization.BestAvailableEncryption(b"een-wachtzin"),
                )
                .decode()
            )
            detail.get_by_label("Private sleutel").fill(locked)
            expect(detail.get_by_role("alert")).to_contain_text(
                "wachtzin", timeout=30_000
            )
            detail.get_by_label("Private sleutel").fill(pem)
            expect(detail.get_by_role("alert")).to_have_count(0, timeout=30_000)
            detail.get_by_role("button", name="Opslaan").click()
            expect(detail.get_by_role("heading", name="NAS sleutel")).to_be_visible(
                timeout=30_000
            )
            assert (
                client.dec(client.by_name("NAS sleutel")["sshKey"]["publicKey"])
                == f"{want} NAS sleutel"
            )

            step("Plugin uit: SSH-items blijven, zonder sleutel maken of koppelen")
            r = ctx.request.put(
                f"{ui}/api/v1/plugins",
                data={"changes": {"ssh-kluis": False}},
                headers=CSRF,
            )
            assert r.status == 200, r.text()
            page.reload()
            page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            page.locator(".wv-items button", has_text="Proxmox sleutel").click()
            expect(detail.get_by_role("heading", name="Proxmox sleutel")).to_be_visible(
                timeout=30_000
            )
            expect(detail).to_contain_text("Eigen velden")
            expect(detail).to_contain_text("vx:login")
            expect(detail.locator(".wv-group", has_text="Hoort bij")).to_have_count(0)
            page.get_by_role("button", name="+ Nieuw").click()
            expect(page.get_by_role("menuitem", name="SSH-sleutel")).to_have_count(0)
            page.keyboard.press("Escape")
            r = ctx.request.put(
                f"{ui}/api/v1/plugins",
                data={"changes": {"ssh-kluis": None}},
                headers=CSRF,
            )
            assert r.status == 200, r.text()

            agent_steps(page, ctx, client, ui, shots)

            assert not errors, "\n".join(errors)
            browser.close()
        step(
            "OK: SSH-sleutels maken, lezen, koppelen en gebruiken met vaultx-ssh-agent"
        )
    finally:
        backend.terminate()
        vite.terminate()
        fake.stop()


if __name__ == "__main__":
    main()
