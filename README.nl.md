<p align="center">
  <img src="docs/assets/logo.svg" alt="Vault-X" width="96">
</p>

<h1 align="center">Vault-X</h1>

<p align="center">
  <b>Een self-hosted wachtwoordkluis, notities en SSO-overzicht voor je homelab, met automatisch invullen in elke browser.</b><br>
  <a href="README.md">English</a> · Nederlands
</p>

<p align="center">
  <a href="https://github.com/jbogaert-labs/vaultx/releases"><img src="https://img.shields.io/github/v/release/jbogaert-labs/vaultx?include_prereleases" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/jbogaert-labs/vaultx" alt="Licentie"></a>
  <!-- Aan na de beveiligingstestronde:
  <a href="https://scorecard.dev/viewer/?uri=github.com/jbogaert-labs/vaultx"><img src="https://api.scorecard.dev/projects/github.com/jbogaert-labs/vaultx/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://github.com/jbogaert-labs/vaultx/actions/workflows/codeql.yml"><img src="https://github.com/jbogaert-labs/vaultx/actions/workflows/codeql.yml/badge.svg" alt="CodeQL"></a>
  <a href="https://www.bestpractices.dev/projects/PROJECT_ID"><img src="https://www.bestpractices.dev/projects/PROJECT_ID/badge" alt="OpenSSF Best Practices"></a>
  -->
</p>

<p align="center">
  <a href="https://docs.jbogaert.be/vaultx/nl/"><b>📖 Documentatie</b></a> ·
  <a href="https://github.com/orgs/jbogaert-labs/discussions">💬 Vragen &amp; ideeën</a> ·
  <a href="https://github.com/sponsors/Jonasz1996">💖 Sponsor</a> ·
  <a href="https://buymeacoffee.com/jbogaertlabs">☕ Buy me a coffee</a>
</p>

<p align="center">
  <img src="docs/assets/screenshots/nl/dashboard.png" alt="Dashboard van Vault-X" width="900">
</p>

<details>
<summary>Meer schermafbeeldingen</summary>

| | |
|---|---|
| ![Mijn apps](docs/assets/screenshots/nl/my-apps.png) | ![Kluis](docs/assets/screenshots/nl/vault.png) |
| ![SSO-overzicht](docs/assets/screenshots/nl/sso-overview.png) | ![Browserextensies](docs/assets/screenshots/nl/browser-extensions.png) |

</details>

> [!WARNING]
> **Jong project.** Vault-X draait elke dag in mijn eigen homelab, maar het is jonge software zonder externe beveiligingsaudit.
> Bewaar een export van je kluis, en reken op ingrijpende wijzigingen vóór v1.0. Plugins met het label *Experimenteel* kunnen nog veranderen of verdwijnen.

## Belangrijkste functies

- **Wachtwoordkluis** met organisaties, teams en gedeelde kluizen, TOTP-codes en een volledige auditlog.
- **Automatisch invullen in de browser** met de extensie van Vault-X voor Chromium-browsers en Firefox.
- **Bitwarden-compatibele API**: gebruik de officiële Bitwarden-apps en -browserextensies, getest met de officiële `bw`-CLI. *(Vault-X is niet verbonden aan Bitwarden.)*
- **Notities en configs-kluis**: versleutelde notities met vergrendeling, plus een CLI en een Obsidian-plugin om ze te synchroniseren.
- **SSO-overzicht**: één pagina met al je apps, welk account je waar gebruikt, en automatisch invullen voor apps zonder SSO. Werkt met Authentik (OIDC, SAML, LDAP, forward auth met Nginx Proxy Manager), maar hangt er nooit van af.
- **Lokaal aanmelden werkt altijd**: e-mail, master password en een tweede stap blijven werken als je SSO-provider of reverse proxy plat ligt. SSO is een extraatje, nooit een vervanging.
- **Links en catalogus**: bladwijzers en een catalogus van de apps in je homelab.
- **Plugins**, een Engelse en Nederlandse interface, en ingebouwd **Over & updates** (bijwerken met één klik op Debian/LXC; met Docker voer je de installatieopdracht opnieuw uit).

## Snel starten

**Linux** (Debian, Ubuntu, Proxmox LXC, … met of zonder Docker):
```bash
curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | bash
```

**Windows** (PowerShell, Docker Desktop):
```powershell
irm https://docs.jbogaert.be/vaultx/install.ps1 | iex
```

Het script controleert je systeem, biedt aan om Docker te installeren, maakt een `.env` met willekeurige geheimen en start Vault-X.
Dezelfde opdracht opnieuw uitvoeren werkt bij; je `.env` wordt nooit overschreven.
Maak daarna het eerste beheerdersaccount aan met de opdracht die het toont, en open het adres dat het geeft.

## Vereisten

| | Minimum (zonder optionele onderdelen) | Aanbevolen (met alles) |
|---|---|---|
| Wat je ermee kan | De kluis voor de Bitwarden-apps en de extensie van Vault-X, de webkluis, lokaal aanmelden met een tweede stap; alle plugins uit | Alle plugins aan, met echte gegevens: Links (leesbare kopieën, bestanden, RSS), notities met bijlagen, Send met bestanden, automatisering van Authentik en NPM, de nachtelijke controle van de back-up |
| CPU | 1 kern, 64-bit: amd64 (x86-64) of arm64 | 2 kernen |
| RAM | 1 GB; Windows met Docker Desktop: 4 GB | 2 GB; Windows: 8 GB |
| Schijf | 2 GB vrij | 10 GB, en meer naarmate bijlagen, bestanden in Links en back-ups groeien |
| Software | Linux: Docker Engine met Docker Compose v2 (het script kan Docker installeren). Windows 10 of 11 (64-bit): Docker Desktop | de huidige Docker Engine; Windows: Docker Desktop met WSL 2 |
| Netwerk | HTTPS via een reverse proxy (nodig voor de browserextensie, de Bitwarden-apps en passkeys) | |

Dit zijn schattingen; na de eerste publieke release komen er gemeten waarden. Bouwen uit de broncode (als de images niet te downloaden zijn) vraagt tijdelijk ongeveer 2 GB vrij geheugen en 6 GB vrije schijfruimte. Details: [Installatie](https://docs.jbogaert.be/vaultx/nl/install/#vereisten).

## Andere manieren om te installeren

- **Docker Compose met de hand**: download [`compose.yaml`](compose.yaml), zet er een `.env` met je geheimen naast, `docker compose up -d`. Zie [Installatie](https://docs.jbogaert.be/vaultx/nl/install/#docker-compose-met-de-hand).
- **Debian / LXC zonder Docker**: Vault-X met systemd en nginx, bijwerken met één klik in Over & updates. Zie [Installatie](https://docs.jbogaert.be/vaultx/nl/install/#debian-lxc-zonder-docker).
- **Hoge beschikbaarheid met ClusterForge**: installeer Vault-X als app op een ClusterForge-cluster met 3 nodes (PostgreSQL met automatische failover, gedeeld VIP, nachtelijke back-ups). Zie [ClusterForge](https://github.com/jbogaert-labs/clusterforge).

## Documentatie

[Installatie](https://docs.jbogaert.be/vaultx/nl/install/) ·
[Configuratie](https://docs.jbogaert.be/vaultx/nl/configuration/) ·
[Browserextensie](https://docs.jbogaert.be/vaultx/nl/extension/) ·
[SSO met Authentik](https://docs.jbogaert.be/vaultx/nl/sso/) ·
[Bijwerken](https://docs.jbogaert.be/vaultx/nl/updating/) ·
[Beveiliging](https://docs.jbogaert.be/vaultx/nl/security/)

## Beveiliging

Een kwetsbaarheid gevonden? Open **geen** publiek issue. Meld ze privé zoals beschreven in [SECURITY.md](SECURITY.md).

## Steun het project

Vault-X is gratis. Heb je er iets aan, dan kan je [💖 me sponsoren op GitHub](https://github.com/sponsors/Jonasz1996) of [☕ een koffie trakteren](https://buymeacoffee.com/jbogaertlabs). Zo blijven de updates komen.

## Over dit project

Gebouwd door een sysadmin als homelab-hobby, ontwikkeld met de hulp van AI (Claude) en dagelijks getest op een Proxmox-cluster met meerdere nodes.
De code is grotendeels "gevibecoded" met Claude: ik ontwerp, test en draai het, de AI schrijft het meeste van de code. Bekijk het zoals elk jong project voor je er belangrijke gegevens aan toevertrouwt.

## Licentie

[GNU AGPL-3.0](LICENSE), ook voor de browserextensie, de Obsidian-plugin en de CLI's. Je mag het gebruiken, aanpassen en delen; bied je een aangepaste versie aan als dienst, dan moet je je wijzigingen ook delen.
