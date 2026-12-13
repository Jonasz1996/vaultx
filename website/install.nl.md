# Installatie

## Snelle start met Docker (één regel)

Nodig: Docker met de Compose-plugin, op een Linux-host.

```bash
curl -fsSL https://github.com/OWNER/vaultx/releases/latest/download/install.sh | bash
```

Vervang `OWNER` door de GitHub-organisatie die VaultX publiceert. Het script maakt `./vaultx` met
`compose.yaml` en een `.env` met willekeurige geheimen, haalt de images van GHCR en start
PostgreSQL, de migraties, de backend en de webinterface op poort 8080. Daarna toont het de opdracht
om het eerste account (beheerder) aan te maken.

Opties (omgevingsvariabelen): `VAULTX_DIR`, `VAULTX_PUBLIC_URL`, `VAULTX_HTTP_PORT`.

!!! warning "HTTPS"
    De Bitwarden-apps en passkeys hebben HTTPS nodig. Zet VaultX achter een reverse proxy (bv.
    Nginx Proxy Manager) met een certificaat, zet `VAULTX_PUBLIC_URL=https://vault.example.com` en
    `VAULTX_COOKIE_SECURE=true` in `.env` en doe `docker compose up -d`. Zet HSTS aan in de proxy
    (Nginx Proxy Manager: tab SSL, *HSTS Enabled*). De andere security-headers en
    `/.well-known/security.txt` levert VaultX zelf.

## Docker Compose met de hand

Download `compose.yaml` van een release en maak `.env`:

```dotenv
VAULTX_IMAGE=ghcr.io/OWNER/vaultx
VAULTX_VERSION=v0.8.0
VAULTX_PUBLIC_URL=https://vault.example.com
POSTGRES_PASSWORD=<openssl rand -hex 24>
VAULTX_SECRET_KEY=<openssl rand -base64 48>
```

en doe `docker compose up -d`.

## Debian / LXC zonder Docker

Zie `docs/debian-ct.md` in de repo: VaultX in `/opt/vaultx` met systemd en nginx. Na de eerste
`deploy/debian/update.sh` kun je met één klik bijwerken (zie [Bijwerken](updating.md)).

## Zonder Authentik

VaultX werkt zonder Authentik: je logt in met e-mail, master password en een tweede factor.
Single sign-on via Authentik, Nginx Proxy Manager en de andere integraties stel je later in bij
*Instellingen > Integraties*.
