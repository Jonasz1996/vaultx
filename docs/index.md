# VaultX

**A self-hosted password vault for the official Bitwarden apps, with Authentik and Nginx Proxy
Manager built in.**

- Works with the Bitwarden browser extensions, desktop and mobile apps (end-to-end encrypted, the
  server never sees your master password).
- Shared vaults, Sends, emergency access, passkeys, TOTP, SSH keys, password health.
- Encrypted notes compatible with Obsidian, a configs vault and links.
- Optional: Authentik single sign-on, protecting apps behind Nginx Proxy Manager, SSO migration,
  notifications via ntfy. Every feature is a plugin you can switch off.
- English and Dutch, per user.

![A short tour with demo data](assets/screenshots/demo.gif)

![The vault](assets/screenshots/en/vault.png)
![SSO overview](assets/screenshots/en/sso-overview.png)
![About & updates](assets/screenshots/en/about.png)

```bash
curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | bash
```

```powershell
irm https://docs.jbogaert.be/vaultx/install.ps1 | iex
```

[Install in one line](install.md){ .md-button .md-button--primary }
[Configuration](configuration.md){ .md-button }

!!! note "Independent project"
    VaultX is not affiliated with Bitwarden Inc. Bitwarden is a trademark of Bitwarden Inc.
