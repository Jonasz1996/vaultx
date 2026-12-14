# VaultX

**Een self-hosted wachtwoordkluis voor de officiële Bitwarden-apps, met Authentik en Nginx Proxy
Manager ingebouwd.**

- Werkt met de Bitwarden-browserextensies, desktop- en gsm-apps (end-to-end versleuteld, de server
  ziet je master password nooit).
- Gedeelde kluizen, Sends, noodtoegang, passkeys, TOTP, SSH-sleutels, wachtwoordgezondheid.
- Versleutelde notities die met Obsidian werken, een configs-kluis en links.
- Optioneel: single sign-on via Authentik, apps beschermen achter Nginx Proxy Manager, SSO-migratie,
  meldingen via ntfy. Elke functie is een plugin die je kunt uitzetten.
- Engels en Nederlands, per gebruiker.

![Een korte rondleiding met demodata](assets/screenshots/demo.gif)

![De kluis](assets/screenshots/nl/vault.png)
![Notities](assets/screenshots/nl/notes.png)
![Over & updates](assets/screenshots/nl/about.png)

```bash
curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | bash
```

```powershell
irm https://docs.jbogaert.be/vaultx/install.ps1 | iex
```

[Installeren in één regel](install.md){ .md-button .md-button--primary }
[Configuratie](configuration.md){ .md-button }

!!! note "Onafhankelijk project"
    VaultX is niet verbonden aan Bitwarden Inc. Bitwarden is een merk van Bitwarden Inc.
