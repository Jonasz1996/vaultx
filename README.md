# VaultX

*English · [Nederlands](README.nl.md)*

**A self-hosted password vault for the official Bitwarden® apps, with Authentik and Nginx Proxy
Manager built in.** End-to-end encrypted, works without Authentik, every feature is a plugin, and
the web interface speaks English and Dutch.

![A short tour: log in with Authentik, the vault, notes, links and About & updates](website/assets/screenshots/demo.gif)

| | |
|---|---|
| ![The vault in the browser](website/assets/screenshots/en/vault.png) | ![Dashboard](website/assets/screenshots/en/dashboard.png) |
| ![Encrypted notes, compatible with Obsidian](website/assets/screenshots/en/notes.png) | ![Links](website/assets/screenshots/en/links.png) |
| ![About & updates](website/assets/screenshots/en/about.png) | ![Settings > Plugins](website/assets/screenshots/en/plugins.png) |

*Screenshots and the tour use made-up demo data (`e2e/demo_media.py`). Some pages are still being
translated and show Dutch.*

## Features

- **Bitwarden-compatible**: browser extensions, desktop and mobile apps, CLI. Shared vaults
  (organizations), Sends, emergency access, passkeys, TOTP, SSH keys, password health with
  k-anonymity, item history, unlocking the web vault with a passkey (PRF, plugin). Tested in CI with
  the real Bitwarden CLI 2026.11.1.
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
  ([website/privacy.md](website/privacy.md)).

## Quick start

```bash
curl -fsSL https://github.com/OWNER/vaultx/releases/latest/download/install.sh | bash
```

This needs Docker with Compose. It sets up PostgreSQL, the backend and the web interface with
random secrets and shows how to create the first account. Put VaultX behind HTTPS before using the
Bitwarden apps. Other ways (Docker Compose by hand, Debian/LXC): [website/install.md](website/install.md).

## Documentation

- Installation, configuration, backup, updating, FAQ: the documentation site (sources in
  [website/](website/index.md)).
- In-depth guides (Dutch): [docs/README.md](docs/README.md).
- Changes per pull request: [CHANGELOG.md](CHANGELOG.md).

## Security

Report vulnerabilities privately, see [SECURITY.md](SECURITY.md). The server never sees your master
password or decrypted vault items ([docs/wat-ziet-de-server.md](docs/wat-ziet-de-server.md)).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md): plugins, no hard-coded texts, translations.

## License

[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-only). You may self-host, change and
share VaultX; if you offer a modified version as a network service, you must share its source.

---

VaultX is an independent project and is not affiliated with Bitwarden Inc. Bitwarden is a
registered trademark of Bitwarden Inc.
