# Installation

## Quick start with Docker (one line)

Needs Docker with the Compose plugin, on a Linux host.

```bash
curl -fsSL https://github.com/OWNER/vaultx/releases/latest/download/install.sh | bash
```

Replace `OWNER` with the GitHub organisation that publishes VaultX. The script creates `./vaultx`
with `compose.yaml` and a `.env` with random secrets, pulls the images from GHCR and starts
PostgreSQL, the migrations, the backend and the web interface on port 8080. It then shows the
command to create the first (admin) account.

Options (environment variables): `VAULTX_DIR`, `VAULTX_PUBLIC_URL`, `VAULTX_HTTP_PORT`.

!!! warning "HTTPS"
    The Bitwarden apps and passkeys need HTTPS. Put VaultX behind a reverse proxy (for example
    Nginx Proxy Manager) with a certificate, set `VAULTX_PUBLIC_URL=https://vault.example.com` and
    `VAULTX_COOKIE_SECURE=true` in `.env`, then `docker compose up -d`. Turn on HSTS in the proxy
    (Nginx Proxy Manager: tab SSL, *HSTS Enabled*). VaultX itself sends the other security headers
    and serves `/.well-known/security.txt`.

## Docker Compose by hand

Download `compose.yaml` from a release, create `.env`:

```dotenv
VAULTX_IMAGE=ghcr.io/OWNER/vaultx
VAULTX_VERSION=v0.8.0
VAULTX_PUBLIC_URL=https://vault.example.com
POSTGRES_PASSWORD=<openssl rand -hex 24>
VAULTX_SECRET_KEY=<openssl rand -base64 48>
```

and run `docker compose up -d`.

## Debian / LXC without Docker

See `docs/debian-ct.md` in the repository: VaultX in `/opt/vaultx` with systemd and nginx. After
the first `deploy/debian/update.sh` you can update with one click (see [Updating](updating.md)).

## Without Authentik

VaultX works without Authentik: you log in with e-mail, master password and a second factor.
Authentik single sign-on, Nginx Proxy Manager and the other integrations can be added later under
*Settings > Integrations*.
