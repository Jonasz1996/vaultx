# Installation

## Install in one line

**Linux** (Debian, Ubuntu, Fedora, ... on amd64 or arm64):

```bash
curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | bash
```

**Windows** (PowerShell, with Docker Desktop):

```powershell
irm https://docs.jbogaert.be/vaultx/install.ps1 | iex
```

Run the same command again to **update**: it fetches the newest `compose.yaml` and images and keeps
your settings.

What the installer does:

1. It checks the CPU, the memory and the free disk space against the [requirements](#requirements).
2. Linux: when Docker is missing, it asks to install it with the official script from
   [get.docker.com](https://get.docker.com) (`NONINTERACTIVE=1` installs it without asking).
   Windows: when Docker Desktop is missing, it offers `winget install -e --id Docker.DockerDesktop`;
   start Docker Desktop and run the command again. It also tells you when Docker is not running.
3. It checks that Docker Compose v2 (or newer) is there.
4. It downloads [`compose.yaml`](https://github.com/jbogaert-labs/vaultx/blob/main/compose.yaml)
   from the repository to `/opt/vaultx` (Windows: `%USERPROFILE%\vaultx`).
5. It creates `.env` next to it with random secrets (Linux: mode 600). An existing `.env` is
   **never overwritten**.
6. It runs `docker compose pull` and `docker compose up -d`: PostgreSQL, the database migrations,
   the backend and the web interface on port 8080. It then shows the address and this
   documentation (Windows also opens the browser).

Then create the first (admin) account; it asks for the password:

```bash
cd /opt/vaultx && sudo docker compose exec backend python -m app.cli create-user --username admin --email you@example.com --admin
```

!!! tip "Read it first"
    You can read the scripts before you run them:
    [install.sh](https://github.com/jbogaert-labs/vaultx/blob/main/docs/install.sh) and
    [install.ps1](https://github.com/jbogaert-labs/vaultx/blob/main/docs/install.ps1).

## Requirements

| | Minimum | Recommended |
|---|---|---|
| CPU | 1 core, 64-bit: amd64 (x86-64) or arm64 | 2 cores |
| Memory (RAM) | 1 GB; Windows with Docker Desktop: 4 GB | 2 GB; Windows: 8 GB |
| Free disk space | 2 GB | 10 GB (attachments and backups) |
| Software, Linux | Docker Engine with Docker Compose v2 (the installer can install Docker) | the current Docker Engine |
| Software, Windows | Windows 10 or 11 (64-bit) with Docker Desktop (the installer offers it via winget) | Docker Desktop with the WSL 2 backend |

The installer stops below the minimum and warns below the recommended values. To install anyway,
set `VAULTX_SKIP_CHECKS=1`, for example
`curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | VAULTX_SKIP_CHECKS=1 bash`.

## Options

Environment variables, all optional. The port and the address only count for a new installation;
after that, change them in `.env`.

| Variable | Default | What |
|---|---|---|
| `VAULTX_DIR` | `/opt/vaultx` (Windows: `%USERPROFILE%\vaultx`) | Install directory |
| `VAULTX_HTTP_PORT` | `8080` | Port of the web interface |
| `VAULTX_PUBLIC_URL` | `http://<this host>:<port>` (Windows: `http://localhost:<port>`) | Address people use to open VaultX |
| `NONINTERACTIVE` | | `1`: install Docker without asking (Linux) |
| `VAULTX_SKIP_CHECKS` | | `1`: continue below the minimum requirements |
| `VAULTX_VERSION` | `latest` | Image version in a new `.env`, e.g. `v0.9.0` to stay on one release |

Example: `curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | VAULTX_HTTP_PORT=8081 bash`.
In PowerShell: `$env:VAULTX_HTTP_PORT = "8081"; irm https://docs.jbogaert.be/vaultx/install.ps1 | iex`.

!!! warning "HTTPS"
    The Bitwarden apps and passkeys need HTTPS. Put VaultX behind a reverse proxy (for example
    Nginx Proxy Manager) with a certificate, set `VAULTX_PUBLIC_URL=https://vault.example.com` and
    `VAULTX_COOKIE_SECURE=true` in `.env`, then run `docker compose up -d` in the install
    directory. Turn on HSTS in the proxy (Nginx Proxy Manager: tab SSL, *HSTS Enabled*). VaultX
    itself sends the other security headers and serves `/.well-known/security.txt`.

## Docker Compose by hand

Download [`compose.yaml`](https://github.com/jbogaert-labs/vaultx/blob/main/compose.yaml) into a
directory and create `.env` next to it:

```dotenv
VAULTX_VERSION=latest
VAULTX_PUBLIC_URL=https://vault.example.com
POSTGRES_PASSWORD=<openssl rand -hex 24>
VAULTX_SECRET_KEY=<openssl rand -hex 32>
VAULTX_COOKIE_SECURE=true
```

and run `docker compose up -d`.

## Debian / LXC without Docker

See [docs/debian-ct.md](https://github.com/jbogaert-labs/vaultx/blob/main/docs/debian-ct.md) in
the repository: VaultX in `/opt/vaultx` with systemd and nginx. After the first
`deploy/debian/update.sh` you can update with one click (see [Updating](updating.md)).

## Without Authentik

VaultX works without Authentik: you log in with e-mail, master password and a second factor.
Authentik single sign-on, Nginx Proxy Manager and the other integrations can be added later under
*Settings > Integrations*.
