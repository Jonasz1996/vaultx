# Documentatie van VaultX

Nieuw? Begin met [aan-de-slag.md](aan-de-slag.md). Alle functies op een rij: [functies.md](functies.md).
Wat elke versie bracht: [../CHANGELOG.md](../CHANGELOG.md). Zelf bouwen en ontwikkelen:
[ontwikkelen.md](ontwikkelen.md).

## Documentatiesite (Engels en Nederlands)

De pagina's hieronder vormen de site https://docs.jbogaert.be/vaultx/ (`mkdocs.yml`; de
handleidingen verder op deze pagina staan niet op de site). Engels in `pagina.md`, Nederlands in
`pagina.nl.md`. De installatiescripts [install.sh](install.sh) (Linux) en
[install.ps1](install.ps1) (Windows) staan op de site naast de pagina's, voor de opdrachten
`curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | bash` en
`irm https://docs.jbogaert.be/vaultx/install.ps1 | iex`.

| Pagina | Nederlands | Waarover |
|--------|------------|----------|
| [index.md](index.md) | [index.nl.md](index.nl.md) | Startpagina |
| [install.md](install.md) | [install.nl.md](install.nl.md) | Installeren in één regel, vereisten, opties, Docker Compose met de hand |
| [configuration.md](configuration.md) | [configuration.nl.md](configuration.nl.md) | Configuratie |
| [extension.md](extension.md) | [extension.nl.md](extension.nl.md) | De browserextensie VaultX Invuller: installeren, instellen, wat ze doet (kort; uitgebreid in [invuller.md](invuller.md)) |
| [sso.md](sso.md) | [sso.nl.md](sso.nl.md) | SSO met Authentik: aanmelden bij VaultX, de API, SSO-overzicht, Mijn apps (kort; uitgebreid in [authentik.md](authentik.md) en [sso-beheer.md](sso-beheer.md)) |
| [backups.md](backups.md) | [backups.nl.md](backups.nl.md) | Back-up en terugzetten (kort; uitgebreid in [backup.md](backup.md)) |
| [updating.md](updating.md) | [updating.nl.md](updating.nl.md) | Bijwerken per soort installatie |
| [faq.md](faq.md) | [faq.nl.md](faq.nl.md) | Veelgestelde vragen |
| [privacy.md](privacy.md) | [privacy.nl.md](privacy.nl.md) | Privacy: geen telemetrie, uitgaande verbindingen |
| [security.md](security.md) | [security.nl.md](security.nl.md) | Beveiliging en kwetsbaarheden melden |

## Voor gebruikers

| Handleiding | Waarover |
|-------------|----------|
| [aan-de-slag.md](aan-de-slag.md) | Kluis activeren, een app koppelen, tweestapsverificatie, noodtoegang |
| [bitwarden.md](bitwarden.md) | De kluis: Bitwarden-apps, webkluis, gedeelde kluizen, Sends, noodtoegang, import, beperkingen |
| [bitwarden-gsm.md](bitwarden-gsm.md) | De Bitwarden-app op je gsm: inloggen, tweede stap, passkeys, synchroniseren, pushmeldingen (plugin `push`), inloggen via Authentik (plugin `bitwarden-sso`) |
| [sleutelrotatie.md](sleutelrotatie.md) | De sleutel van je kluis vervangen (plugin `sleutelrotatie`): wat er gebeurt, back-up en ongedaan maken |
| [invuller.md](invuller.md) | VaultX Invuller: de eigen browserextensie die overal invult |
| [invuller-store.md](invuller-store.md) | De Invuller in de Chrome Web Store en Edge Add-ons zetten, zodat Chrome en Edge hem zelf bijwerken |
| [ssh-kluis.md](ssh-kluis.md) | SSH-sleutels in de kluis: maken, plakken, koppelen aan de login van de server |
| [vaultx-profiel.md](vaultx-profiel.md) | VaultX-profiel: bladwijzers en instellingen van de Invuller syncen tussen browsers, policies |
| [notes.md](notes.md) | Versleutelde notities, zoals Obsidian |
| [obsidian.md](obsidian.md) | Obsidian met al zijn plugins op je VaultX-notities (plugin VaultX Sync) |
| [configs-kluis.md](configs-kluis.md) | Configs, scripts en templates in een eigen versleutelde kluis: mappen, versies, zoeken, import/export |
| [links.md](links.md) | Links bewaren en archiveren, zoals Linkwarden |
| [app.md](app.md) | VaultX als app installeren op gsm en pc, en vanaf je gsm delen naar Links (plugin `app-installeren`) |
| [toegang.md](toegang.md) | Mijn apps en de toegangsmatrix: wie kan waar in |
| [dashboard-api.md](dashboard-api.md) | Lees-API met een persoonlijke sleutel, voor je dashboard |

## Inloggen en accounts

| Handleiding | Waarover |
|-------------|----------|
| [authentik.md](authentik.md) | Authentik koppelen (OIDC) en de kluis openen met Authentik |
| [integraties.md](integraties.md) | Authentik-API, ntfy en HIBP instellen in VaultX zelf (zonder env-bestand) |
| [over-updates.md](over-updates.md) | Beheer > Over & updates: versie, releases, ClusterForge-stappen, zelfupdate met live uitvoer, back-up, healthcheck en rollback, VaultX steunen |
| [crashrapporten.md](crashrapporten.md) | Crashrapporten (plugin `crashrapporten`): fouten van server en webinterface verzamelen, exporteren en melden op GitHub |
| [i18n.md](i18n.md) | Talen: vertaalbestanden, taal per gebruiker, standaardtaal per installatie, een taal toevoegen |
| [releasing.md](releasing.md) | Een release publiceren: versie, release-notes, GHCR-images, installatiescripts, documentatiesite |
| [ntfy.md](ntfy.md) | Meldingen naar je gsm via ntfy: wat VaultX meldt en wat ClusterForge, probleem-ID, prioriteitentabel, Opgelost |
| [verloopoverzicht.md](verloopoverzicht.md) | Alles wat verloopt (certificaten, tokens, API-sleutels, kluisitems) en herinneringen via ntfy |
| [accounts.md](accounts.md) | Gewone accounts met een VaultX-wachtwoord, accountherstel |
| [passkeys.md](passkeys.md) | Passkeys en beveiligingssleutels: de vier soorten naast elkaar (tweede stap van het login en van de kluis, de kluis ontgrendelen, passkeys voor andere sites) |
| [lan-login.md](lan-login.md) | Van buitenaf enkel Authentik, wachtwoord- en LDAP-login op het LAN |
| [header-login.md](header-login.md) | Inloggen via een header achter Authentik |
| [runbook-ldap-login.md](runbook-ldap-login.md) | Runbook: LDAP-login lukt niet meer |
| [runbook-authentik-plat.md](runbook-authentik-plat.md) | Runbook: Authentik ligt plat |
| [runbook-herstel-media.md](runbook-herstel-media.md) | Runbook: VaultX volledig herstellen vanuit media |
| [runbook-server-overgenomen.md](runbook-server-overgenomen.md) | Runbook: is de server overgenomen? |

## Homelab: NPM en Authentik

| Handleiding | Waarover |
|-------------|----------|
| [npm.md](npm.md) | NPM koppelen, catalogus, Authentik-bescherming zetten |
| [npm-beheer.md](npm-beheer.md) | NPM volledig beheren: hosts, certificaten, access lists, streams |
| [publish.md](publish.md) | Een app publiceren in één stap |
| [autologin.md](autologin.md) | Automatische login via een OIDC-provider in Authentik |
| [sso-migratie.md](sso-migratie.md) | Het homelab app per app naar Authentik, met break-glass account |
| [sso-beheer.md](sso-beheer.md) | Menu SSO: overzicht met de echte stand uit Authentik, aanpassen, autofill-account en noodlogin |
| [sso-plugins.md](sso-plugins.md) | Eigen SSO-scripts per app (OPNsense-knop) bijhouden en via SSH uitrollen |
| [ldap-outpost.md](ldap-outpost.md) | LDAP-outpost van Authentik voor apps zonder OIDC |
| [teams-authentik.md](teams-authentik.md) | Teams als groepen in Authentik |
| [netwerkwissel.md](netwerkwissel.md) | NPM-forwards in één keer naar een nieuw subnet |
| [bewaking.md](bewaking.md) | Bereikbaarheid, certificaten, `doctor`, health en metrics |

## Installeren en beheren

| Handleiding | Waarover |
|-------------|----------|
| [plugins.md](plugins.md) | Onderdelen van VaultX aan- of uitzetten (Instellingen > Plugins), met schermafbeelding |
| [media-sync.md](media-sync.md) | Versleutelde snapshot van kluizen en notities op media: viewer, bewaking, terugzetten |
| [clusterforge.md](clusterforge.md) | VaultX op het cluster via ClusterForge: updaten, nginx, problemen |
| [debian-ct.md](debian-ct.md) | Eén Debian-container zonder Docker |
| [backup.md](backup.md) | Back-up, terugzetten en `verify-backup` |
| [config-export.md](config-export.md) | Nachtelijke export van de NPM- en Authentik-config |
| [audit.md](audit.md) | Auditlog: zoeken, exporteren, bewaartermijn, CSP-overtredingen |
| [wat-ziet-de-server.md](wat-ziet-de-server.md) | Wat end-to-end versleuteld is, wat VaultX wel leest, en wat in ntfy-meldingen, logs, back-ups en bij andere diensten terechtkomt |
| [afhankelijkheden.md](afhankelijkheden.md) | De wekelijkse audit van Python- en npm-pakketten op bekende kwetsbaarheden |
| [vaultwarden-meldingen-2026.md](vaultwarden-meldingen-2026.md) | De beveiligingsmeldingen van Vaultwarden in 2026, per melding nagekeken tegen VaultX |
| [bitwarden-meldingen-2026.md](bitwarden-meldingen-2026.md) | De beveiligingsmeldingen van Bitwarden zelf (server, clients, CLI) in 2025 en 2026, plus clickjacking en een kwaadaardige server |
| [contract/](contract/) | JSON-schema's van `doctor --json`, `verify-backup --json` en de health-endpoints |
