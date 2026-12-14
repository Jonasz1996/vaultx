# VaultX

A self-hosted password vault for the official Bitwarden® apps, with Authentik single sign-on and Nginx Proxy Manager built in.

**[Documentation](https://docs.jbogaert.be/vaultx/)** · [💬 Questions & ideas](https://github.com/orgs/jbogaert-labs/discussions) · [☕ Buy me a coffee](https://buymeacoffee.com/jbogaertlabs)

## Install

Linux:

```bash
curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | bash
```

Windows (PowerShell, with Docker Desktop):

```powershell
irm https://docs.jbogaert.be/vaultx/install.ps1 | iex
```

The installer checks the requirements below, offers to install Docker when it is missing, and
starts VaultX in `/opt/vaultx` (Windows: `%USERPROFILE%\vaultx`) with random secrets in `.env`.
Run the same command again to update; your `.env` is never overwritten. Options, HTTPS and other
ways to install (Docker Compose by hand, Debian/LXC without Docker):
[Installation](https://docs.jbogaert.be/vaultx/install/).

## Requirements

| | Without optional parts (minimum) | With everything (recommended) |
|---|---|---|
| What you can do | The vault for the Bitwarden apps and VaultX Invuller, the web vault, local login with a second factor; every plugin off | Every plugin on, with real data: Links (readable copies, files, RSS), notes with attachments, Send with files, Authentik and NPM automation, the nightly backup check |
| CPU | 1 core, 64-bit: amd64 (x86-64) or arm64 | 2 cores |
| Memory (RAM) | 1 GB; Windows with Docker Desktop: 4 GB | 2 GB; Windows: 8 GB |
| Free disk space | 2 GB | 10 GB, and more as attachments, Links files and backups grow |
| Software, Linux | Docker Engine with Docker Compose v2 (the installer can install Docker) | the current Docker Engine |
| Software, Windows | Windows 10 or 11 (64-bit) with Docker Desktop (the installer offers it via winget) | Docker Desktop with the WSL 2 backend |

VaultX has no optional containers: plugins run in the backend, so "with everything" mainly needs
more disk space, and a bit more memory and CPU for the background jobs.

- **First installation from the source code** (when the images cannot be downloaded): building
  VaultX temporarily needs about 2 GB of free memory and 6 GB of free disk space.
- **Cluster** (ClusterForge, 3 nodes): per node about the same as one machine, plus 150 to 250 MB
  for PostgreSQL with Patroni.

These values are estimates; measured values follow after the first public release.

The Bitwarden apps and passkeys need HTTPS: put VaultX behind a reverse proxy with a certificate.

## Screenshots

![A short tour: log in with Authentik, the vault, notes, links and About & updates](docs/assets/screenshots/demo.gif)

| | |
|---|---|
| ![The vault in the browser](docs/assets/screenshots/en/vault.png) | ![Dashboard](docs/assets/screenshots/en/dashboard.png) |
| ![Encrypted notes, compatible with Obsidian](docs/assets/screenshots/en/notes.png) | ![Links](docs/assets/screenshots/en/links.png) |
| ![About & updates](docs/assets/screenshots/en/about.png) | ![Settings > Plugins](docs/assets/screenshots/en/plugins.png) |

*Screenshots and the tour use made-up demo data (`e2e/demo_media.py`). Some pages are still being
translated and show Dutch.*

## Features

- **Bitwarden-compatible**: browser extensions, desktop and mobile apps, CLI. End-to-end
  encrypted: the server never sees your master password. Shared vaults (organizations), Sends,
  emergency access, passkeys, TOTP, SSH keys, password health with k-anonymity, item history,
  unlocking the web vault with a passkey (PRF, plugin). Tested in CI with the real
  Bitwarden CLI 2026.11.1.
- **Local login always works** (e-mail, master password, second factor), also when Authentik or
  the proxy is down. Authentik single sign-on is an addition, never a requirement.
- **Authentik and Nginx Proxy Manager**: protect apps with Authentik, automatic login (OIDC per
  app), SSO migration with break-glass accounts, manage NPM hosts with preview and rollback.
- **Knowledge**: end-to-end encrypted notes that sync with Obsidian (plugin *VaultX Sync*), a
  configs vault and links.
- **Operations**: system status, tamper-evident audit log, ntfy notifications, expiry overview,
  backups that are restored and verified every night.
- **About & updates**: see newer releases and their notes; one-click self-update with backup,
  health check and automatic rollback (Debian/LXC), Docker or ClusterForge instructions otherwise.
- **Plugins**: everything beyond the core can be switched off ([docs/plugins.md](docs/plugins.md)).
- **Languages**: English and Dutch per user; adding a language is adding one file
  ([docs/i18n.md](docs/i18n.md)).
- **Privacy**: no telemetry; outbound connections only to services you use
  ([docs/privacy.md](docs/privacy.md)).

## Documentation

- Installation, configuration, backup, updating, FAQ:
  [docs.jbogaert.be/vaultx](https://docs.jbogaert.be/vaultx/) (sources in [docs/](docs/index.md)).
- In-depth guides (Dutch): [docs/README.md](docs/README.md).
- Releases and the changes per pull request: [CHANGELOG.md](CHANGELOG.md).
- This README in Dutch: [README.nl.md](README.nl.md).

## Security

Report vulnerabilities privately, see [SECURITY.md](SECURITY.md). The server never sees your master
password or decrypted vault items ([docs/wat-ziet-de-server.md](docs/wat-ziet-de-server.md)).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md): plugins, no hard-coded texts, translations.

## License

[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-only). You may self-host, change and
share VaultX; if you offer a modified version as a network service, you must share its source.

VaultX is an independent project and is not affiliated with Bitwarden Inc. Bitwarden is a
registered trademark of Bitwarden Inc.

## About this project

Built by a sysadmin as a homelab hobby, developed with the help of AI (Claude) and tested daily on a multi-node Proxmox cluster.
