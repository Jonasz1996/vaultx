# VaultX

Een self-hosted wachtwoordkluis voor de officiële Bitwarden®-apps, met single sign-on via Authentik en Nginx Proxy Manager ingebouwd.

**[Documentatie](https://docs.jbogaert.be/vaultx/nl/)** · [💬 Vragen & ideeën](https://github.com/orgs/jbogaert-labs/discussions) · [☕ Buy me a coffee](BMC_LINK)

## Installeren

Linux:

```bash
curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | bash
```

Windows (PowerShell, met Docker Desktop):

```powershell
irm https://docs.jbogaert.be/vaultx/install.ps1 | iex
```

Het script controleert de vereisten hieronder, biedt aan om Docker te installeren als het ontbreekt
en start VaultX in `/opt/vaultx` (Windows: `%USERPROFILE%\vaultx`) met willekeurige geheimen in
`.env`. Dezelfde opdracht opnieuw uitvoeren werkt bij; je `.env` wordt nooit overschreven. Opties,
HTTPS en andere manieren (Docker Compose met de hand, Debian/LXC zonder Docker):
[Installatie](https://docs.jbogaert.be/vaultx/nl/install/).

## Vereisten

| | Zonder optionele onderdelen (minimum) | Met alles (aanbevolen) |
|---|---|---|
| Wat je ermee kan | De kluis voor de Bitwarden-apps en VaultX Invuller, de webkluis, lokaal aanmelden met een tweede stap; alle plugins uit | Alle plugins aan, met echte gegevens: Links (leesbare kopieën, bestanden, RSS), notities met bijlagen, Send met bestanden, automatisering van Authentik en NPM, de nachtelijke controle van de back-up |
| CPU | 1 kern, 64-bit: amd64 (x86-64) of arm64 | 2 kernen |
| Geheugen (RAM) | 1 GB; Windows met Docker Desktop: 4 GB | 2 GB; Windows: 8 GB |
| Vrije schijfruimte | 2 GB | 10 GB, en meer naarmate bijlagen, bestanden in Links en back-ups groeien |
| Software, Linux | Docker Engine met Docker Compose v2 (het script kan Docker installeren) | de huidige Docker Engine |
| Software, Windows | Windows 10 of 11 (64-bit) met Docker Desktop (het script biedt het aan via winget) | Docker Desktop met de WSL 2-backend |

VaultX heeft geen optionele containers: plugins draaien in de backend, dus "met alles" vraagt
vooral meer schijfruimte, en wat meer geheugen en CPU voor de taken op de achtergrond.

- **Eerste installatie uit de broncode** (als de images niet te downloaden zijn): VaultX bouwen
  vraagt tijdelijk ongeveer 2 GB vrij geheugen en 6 GB vrije schijfruimte.
- **Cluster** (ClusterForge, 3 nodes): per node ongeveer hetzelfde als op één machine, plus 150 tot
  250 MB voor PostgreSQL met Patroni.

Dit zijn schattingen; na de eerste publieke release komen er gemeten waarden.

De Bitwarden-apps en passkeys hebben HTTPS nodig: zet VaultX achter een reverse proxy met een
certificaat.

## Schermafbeeldingen

*[English](README.md) · Nederlands*

![Een korte rondleiding: aanmelden met Authentik, de kluis, notities, links en Over & updates](docs/assets/screenshots/demo.gif)

| | |
|---|---|
| ![De kluis in de browser](docs/assets/screenshots/nl/vault.png) | ![Dashboard](docs/assets/screenshots/nl/dashboard.png) |
| ![Versleutelde notities, compatibel met Obsidian](docs/assets/screenshots/nl/notes.png) | ![Links](docs/assets/screenshots/nl/links.png) |
| ![Over & updates](docs/assets/screenshots/nl/about.png) | ![Instellingen > Plugins](docs/assets/screenshots/nl/plugins.png) |

*Schermafbeeldingen en rondleiding met verzonnen demodata (`e2e/demo_media.py`).*

VaultX is een self-hosted wachtwoord- en secretsplatform met Authentik als identiteitsbron en
Nginx Proxy Manager-integratie: een kluis voor de officiële Bitwarden®-apps (met gedeelde kluizen,
Sends en noodtoegang), versleutelde notities, configs en links, en het beheer van NPM en Authentik
voor je homelab vanuit één plek.

Alle handleidingen: [docs/README.md](docs/README.md). Nieuw? Begin met
[docs/aan-de-slag.md](docs/aan-de-slag.md).

**Plugins**

- Een kleine kern (kluis, lokale login, Bitwarden-API, gebruikers, organisaties, audit, integraties) die altijd aan staat, en elke andere functie als plugin die je aan- of uitzet bij *Instellingen > Plugins*: NPM, Authentik, LDAP, SSO-migratie, SSO-plugins, gedeelde kluizen, Send, noodtoegang, notities, Obsidian, Dataview-lite, Obsidian Bases, links, sync met media, ...
- Een plugin die uit staat, verdwijnt uit het menu, geeft 404 op zijn routes en slaat zijn achtergrondtaak over; er wordt niets gewist. `doctor` en de config-export tonen welke plugins uit staan. Zie [docs/plugins.md](docs/plugins.md)

![Instellingen > Plugins](docs/img/plugins.png)

**Configs-kluis en SSH-kluis**

- *Configs-kluis* (plugin `configs-kluis`): configs, scripts en templates in mappen, end-to-end versleuteld met de sleutel van je kluis. Editor met kleuren, versies (de laatste 50, twee willekeurige versies vergelijken), zoeken in namen en inhoud, templates met invulvelden `{{naam}}`, import en export als zip met een verschil per bestand, snelkiezer Ctrl+O. De server ziet geen paden en geen inhoud ([docs/configs-kluis.md](docs/configs-kluis.md))
- *SSH-kluis* (plugin `ssh-kluis`): SSH-sleutels maken (Ed25519 of RSA 4096) of plakken in de webkluis en koppelen aan de login van een server. De agent `vaultx-ssh-agent.mjs` houdt de sleutels enkel in het geheugen ([docs/ssh-kluis.md](docs/ssh-kluis.md))

**Meldingen, verloop en gezondheid**

- Meldingen naar je gsm via ntfy (plugin `ntfy`): wat VaultX zelf ziet, zoals een lokale login van buitenaf, een volledige export of een eenmalige link die geopend werd. Elke melding heeft een vaste probleem-ID en sluit af met *Opgelost*; de infrastructuur meldt ClusterForge. Nooit geheimen of inhoud in een melding ([docs/ntfy.md](docs/ntfy.md))
- *Verloopoverzicht*: alles wat verloopt (certificaten, tokens, API-sleutels, kluisitems) op één pagina, met herinneringen ([docs/verloopoverzicht.md](docs/verloopoverzicht.md))
- *Wachtwoordgezondheid*: zwakke, dubbele en gelekte wachtwoorden. De controle op lekken gebeurt met k-anonimiteit, dus VaultX en Have I Been Pwned zien nooit een wachtwoord; VaultX weigert ook nooit een wachtwoord ([docs/bitwarden.md](docs/bitwarden.md#wachtwoordgezondheid))
- Eenmalige links: een Send of een kluisitem delen via een link die één keer werkt, daarna wist VaultX de inhoud ([docs/bitwarden.md](docs/bitwarden.md#eenmalige-link-en-een-kluisitem-delen))

**Beheer en beveiliging**

- *Systeemstatus* (plugin `systeemstatus`, enkel instantiebeheerders): de controles van `doctor` in de webinterface (database, migraties, Authentik, NPM, ...) en elke node van het cluster met zijn commit. Een node die achterloopt valt op, zonder SSH ([docs/bewaking.md](docs/bewaking.md#in-de-webinterface-systeemstatus))
- Auditlog in gewoon Nederlands: elke actie een korte zin met de details samengevat; een test eist een zin voor elke actie die de backend kan schrijven. VaultX rekent de keten elke dag zelf na en meldt een gewijzigde regel ([docs/audit.md](docs/audit.md))
- De beveiligingsmeldingen van Vaultwarden in 2026, per melding nagekeken tegen VaultX: geen enkele treft VaultX rechtstreeks ([docs/vaultwarden-meldingen-2026.md](docs/vaultwarden-meldingen-2026.md))
- Runbook voor als de server overgenomen is: waaraan je het merkt, wat je clients dan nog beschermt en wat je in welke volgorde doet, van afsluiten tot terugzetten uit een dump ([docs/runbook-server-overgenomen.md](docs/runbook-server-overgenomen.md))
- Updates via ClusterForge met een preflight vooraf (welke migraties, wat je moet doen en wat goed is om te weten) ([docs/clusterforge.md](docs/clusterforge.md))

**Obsidian en sync met media**

- Obsidian-plugin *VaultX Sync*: je Obsidian-kluis end-to-end versleuteld gesynchroniseerd met je VaultX-notities, zodat al je Obsidian-plugins werken; downloaden via *Notities* > ⋯ ([docs/obsidian.md](docs/obsidian.md))
- In VaultX zelf: blokverwijzingen `^id`, inline voetnoten, takenstatussen, ```` ```dataview ````-blokken (Dataview-lite) Bases (```` ```base ```` en `![[X.base]]`, als tabel) en Kanban-borden (verslepen en afvinken, dezelfde Markdown als de Kanban-plugin) en Excalidraw-tekeningen (alleen lezen, de export uit Obsidian of een eenvoudige eigen weergave) zoals in Obsidian ([docs/notes.md](docs/notes.md))
- Sync met media: af en toe een versleutelde, alleen-lezen snapshot van kluizen en notities naar je media-server, met een viewer in de browser, bewaking (dashboard, ntfy, `doctor`, metrics) en terugzetten in een lege VaultX vanuit de webinterface ([docs/media-sync.md](docs/media-sync.md))
- Noodkit: een versleutelde Bitwarden-export, optioneel met je notities, plus een blad om af te drukken ([docs/bitwarden.md](docs/bitwarden.md#noodkit))
- Exporteren als `.zip` met bijlagen (zoals Bitwarden) of als `.json`, met of zonder wachtwoord, en zo'n export (ook van Bitwarden) weer importeren in de webkluis, bijlagen inbegrepen (plugin `kluis-export`, [docs/bitwarden.md](docs/bitwarden.md#exporteren-en-importeren-met-bijlagen))

**SSO-plugins**

- Eigen SSO-scripts per app (de eerste: een knop *Inloggen met Authentik* op OPNsense) bijhouden met versie en status, en uitrollen via SSH met een wachtwoord dat je per uitrol intypt en dat nergens bewaard wordt; de gewone login van de app blijft altijd werken ([docs/sso-plugins.md](docs/sso-plugins.md))

**SSO-migratie (homelab naar Authentik)**

- "SSO-migratie" in het menu: per app uit de catalogus hoe ze nu aanmeldt (lokaal, OIDC, LDAP, forward-auth), de aanbevolen methode en de status (lokaal, SSO actief, lokaal uitgezet)
- Per app één break-glass account: de browser maakt het wachtwoord en bewaart het versleuteld in je kluis; de server ziet het nooit
- Omzetten met dry-run vooraf: OIDC-provider en applicatie in Authentik, of forward-auth via NPM; nooit zonder getest break-glass account, OPNsense altijd als laatste
- LDAP-outpost van Authentik vanuit VaultX: provider, applicatie, bind-account met enkel zoekrecht en outpost in één keer, met compose-fragment, instellingen voor OPNsense/TrueNAS en een testknop voor een LDAP-bind
- Inloggen in VaultX met je Authentik-account via LDAP (FR-606), naast OIDC, met dezelfde groepensync
- Van buitenaf (vaultx.example.com via NPM) enkel Authentik; wachtwoord- en LDAP-login alleen op het thuisnetwerk, `?lokaal=1` op het LAN blijft werken ([docs/lan-login.md](docs/lan-login.md))
- Opruimlijst voor Authentik: applicaties waarvan de host uit NPM weg is, applicaties zonder aanmelding in 90 dagen en providers zonder applicatie, met een link naar Authentik (alleen lezen)
- Zie [docs/sso-migratie.md](docs/sso-migratie.md) en [docs/ldap-outpost.md](docs/ldap-outpost.md)
- Netwerkwissel: forward-adressen in NPM in één keer naar een nieuw subnet, met voorbeeld en terugzetten ([docs/netwerkwissel.md](docs/netwerkwissel.md))
- Mijn apps: startpagina per gebruiker met enkel de apps waar Authentik je binnenlaat ([docs/toegang.md](docs/toegang.md))
- Inloggen via een header (`Remote-User`, `X-WEBAUTH-USER`, ...) op hosts achter Authentik, met weigering van dezelfde header van buitenaf ([docs/header-login.md](docs/header-login.md))
- Bewaking: bereikbaarheid per proxy host en Authentik-bescherming die buiten VaultX verdween, op het dashboard ([docs/bewaking.md](docs/bewaking.md)); certificaten die binnen 14 dagen verlopen; mislukte logins en geweigerde toegang uit Authentik
- Teams naar Authentik: groepen `vaultx:<org>/<team>` aanmaken en vullen vanuit VaultX ([docs/teams-authentik.md](docs/teams-authentik.md))
- *Toegang*: matrix "wie kan waar in" uit de Authentik-bindings en NPM , en wie in Authentik geen tweede factor heeft (beheerders eerst) ([docs/toegang.md](docs/toegang.md))
- SSO per app terugdraaien (dry-run, dan Authentik- of NPM-kant weg), en een runbook voor als Authentik plat ligt ([docs/runbook-authentik-plat.md](docs/runbook-authentik-plat.md))

**NPM volledig beheren**

- Scherm "NPM beheren" per koppeling: proxy hosts, redirects, 404-hosts, streams, access lists en certificaten (Let's Encrypt aanvragen of eigen certificaat opladen) aanmaken, bewerken, aan/uit zetten en verwijderen
- Elke wijziging eerst als voorbeeld met controles; daarna controleert VaultX nginx en de host zelf en zet terug bij een fout. Journaal met "opnieuw aanmaken"
- Tabblad *Beveiliging*: per proxy host zien welke beveiligingsinstellingen van NPM uit staan (TLS afdwingen, HTTP/2, HSTS, Block Common Exploits) en ze in één keer aanzetten, met voorbeeld, controle en terugzetten; HSTS enkel bewust
- Je Advanced-config (CSS-thema, security headers, Authentik) blijft heel: VaultX-blokken zijn onaantastbaar, beschermde regels weghalen vraagt een bevestiging
- Getest tegen een echte NPM 2.16.0 (ook in CI). Zie [docs/npm-beheer.md](docs/npm-beheer.md)

**VaultX Invuller (browserextensie, `extension/`)**

- Eigen extensie voor Chrome, Edge en Firefox: vult gebruikersnaam, wachtwoord en de TOTP-code in en drukt op Enter, ook bij logins in twee stappen en apps zonder formulier. Meerdere passende logins: een keuzemenu. Per item uit te zetten met `vx:enter = nee` of `vx:invullen = nee`
- De hele kluis in het popupvenster, zoals de Bitwarden-extensie (Nederlands en Engels), aanmelden met een passkey uit de kluis (plugin `passkeys`) en na een login *Opslaan in VaultX?* in de pagina zelf. Downloaden via het menu *Browserextensies*
- Strikt: enkel op exact dezelfde host en poort (of een host die je zelf als equivalent domein opgaf), geen https-item op http, nooit in een vreemd iframe, één poging per 30 seconden en een melding bij een fout wachtwoord. Niets in NPM of de apps
- Getest in Chromium met de echte extensie tegen de backend (ook in CI). Zie [docs/invuller.md](docs/invuller.md)

**Lees-API voor dashboards**

- `GET /api/v1/stats` met een persoonlijke API-sleutel: aantal kluisitems per soort, ingelogde toestellen, sessies, gebruikers, apps uit NPM, links en logins van de laatste 24 uur. Enkel tellingen, nooit inhoud; de sleutel kan niets wijzigen en werkt nergens anders
- Sleutels aanmaken en intrekken op je eigen account, met "laatst gebruikt"; CORS voor je dashboard via `VAULTX_DASHBOARD_ORIGINS`. Zie [docs/dashboard-api.md](docs/dashboard-api.md)

**Links (zoals Linkwarden)**

- "Links" in het menu: bladwijzers met titel, beschrijving en tags, in geneste collecties met een kleur, vastpinnen, zoeken (ook in de tekst van bewaarde pagina's, full-text met het stukje tekst rond de treffer) en filteren op collectie of tag, snelkiezer Ctrl+O, tags hernoemen en samenvoegen, export als JSON
- Importeren uit de Linkwarden-export (JSON) en uit de bladwijzers van Edge, Chrome of Firefox (HTML), of rechtstreeks uit een Linkwarden-database met `python -m app.cli import-linkwarden`, inclusief de screenshots, pdf's, leesbare versies en volledige pagina's die Linkwarden al had gemaakt. Opnieuw importeren vult aan zonder dubbels
- RSS- en Atom-feeds volgen per collectie (plugin `links-rss`, standaard uit): nieuwe items worden links met tag `#rss`, met de tekst uit de feed om in te zoeken
- Leesbare kopie bewaren (plugin `links-archief`, standaard uit): VaultX haalt de pagina op en houdt enkel de tekst van het artikel over (zonder scripts, reclame of afbeeldingen van buitenaf), om te lezen als de site weg is en om in te zoeken; met de hand of automatisch voor nieuwe links
- Getest in Chromium (ook in CI). Zie [docs/links.md](docs/links.md)

**Webkluis**

- Je items bekijken en bewerken op Mijn kluis, zoals de webkluis van Vaultwarden: zoeken, snelkiezer (Ctrl+O, recent geopende items eerst), mappen, favorieten, logins, notities, kaarten en identiteiten, wachtwoordgenerator, live TOTP-codes (kopiëren met `t` of ⏱️ in de lijst), eigen velden, bijlagen en prullenbak
- Alles wordt in de browser ont- en versleuteld, in hetzelfde formaat als de Bitwarden-apps; tweestapsverificatie en de apparatenlijst gelden ook hier. Zie [docs/bitwarden.md](docs/bitwarden.md#webkluis-in-vaultx)
- Equivalente domeinen zoals Bitwarden (plugin `domeinen`): groepen domeinen of IP-adressen die bij het invullen als één site gelden, ook in de Bitwarden-apps en de Invuller ([docs/bitwarden.md](docs/bitwarden.md#equivalente-domeinen))

**Kluis: import, bijlagen, tweestapsverificatie en live sync**

- Importeren vanuit de Bitwarden-apps en `bw import` (bv. je Vaultwarden-export), met mappen
- Bijlagen bij items (tot 100 MB per bestand), versleuteld door de app
- Websitepictogrammen, opgehaald door VaultX zelf; privé-adressen enkel voor je eigen apps uit NPM en de catalogus
- Tweestapsverificatie voor de apps met een authenticator-app, herstelcode en "onthoud mij"
- Master password wijzigen op Mijn kluis, ook overstappen naar Argon2id; alle apparaten worden afgemeld
- Live synchronisatie: een wijziging in de ene app staat meteen in de andere (desktop, browserextensie, webkluis); afmelden of deactiveren sluit de app meteen af. Zet in NPM "Websockets Support" aan op de VaultX-host
- De Bitwarden-app op je gsm: inloggen, tweede stap, passkeys, synchroniseren, pushmeldingen via de relay van Bitwarden (plugin, standaard uit) ([docs/bitwarden-gsm.md](docs/bitwarden-gsm.md))
- Aanmelden in de Bitwarden-apps via Authentik (*Eenmalige aanmelding*, plugin `bitwarden-sso`, standaard uit): enkel met een gekoppeld account, de tweede stap van je kluis blijft gelden en je ontgrendelt met je master password ([docs/bitwarden.md](docs/bitwarden.md#inloggen-via-authentik-plugin-bitwarden-sso))
- Inloggen met apparaat zoals Bitwarden (plugin `inloggen-met-apparaat`, standaard uit): op een toestel dat al eens aanmeldde zonder master password, na goedkeuring op een ander toestel met de vingerafdrukzin; 15 minuten, eenmalig, de tweede stap blijft gelden ([docs/bitwarden.md](docs/bitwarden.md#inloggen-met-apparaat-plugin-inloggen-met-apparaat))
- Kluis ontgrendelen met een passkey zoals *Log in with passkey* van Bitwarden (plugin `kluis-passkey`, standaard uit): een passkey met PRF opent de webkluis, Notities en de Configs-kluis zonder master password; VaultX ziet de sleutel nooit ([docs/bitwarden.md](docs/bitwarden.md#ontgrendelen-met-een-passkey-plugin-kluis-passkey))
- Alles getest met de echte Bitwarden CLI 2026.11.1 in CI. Zie [docs/bitwarden.md](docs/bitwarden.md)

**Gewone accounts naast Authentik**

- Inloggen met gebruikersnaam (of e-mail) en een VaultX-wachtwoord, naast "Inloggen met Authentik"
- Een beheerder maakt gewone accounts aan (geen open registratie), kan ze beheerder maken, en kan ook een Authentik-account een wachtwoord geven: hetzelfde account en dezelfde kluis, met beide logins
- Argon2id, tijdelijke vergrendeling na 5 foute wachtwoorden, alles in de auditlog; noodtoegang vanaf de commandolijn als Authentik plat ligt
- Getest in Chromium (ook in CI). Zie [docs/accounts.md](docs/accounts.md)

**Notities (zoals Obsidian)**

- "Notities" in het menu: Markdown-notities met [[wikilinks]], backlinks, niet-gelinkte vermeldingen, #tags (ook genest), eigenschappen (frontmatter), callouts, taken, voetnoten, wiskunde, Mermaid-diagrammen, code-kleuren, ingesloten notities, canvassen (JSON Canvas zoals Obsidian), een grafiek, dagnotities, sjablonen, bladwijzers, snelkiezer (Ctrl+O) en zoeken
- End-to-end versleuteld met de sleutel van je kluis: de browser ontgrendelt met je master password, de server ziet enkel versleutelde tekst; automatisch vergrendelen na 15 minuten
- Voor deze kluis: [[app:Naam]] linkt naar een app uit de catalogus, ||geheim|| blijft wazig tot je klikt, versiegeschiedenis, prullenbak, import van een Obsidian-kluis en export als zip
- Bijlagen: plak of sleep een afbeelding of bestand in een notitie (`![[foto.png]]`); inhoud en naam worden in de browser versleuteld (max. 25 MB per bestand, 1 GB per gebruiker)
- Getest in Chromium (ook in CI), inclusief controle dat PostgreSQL geen klare tekst bevat. Zie [docs/notes.md](docs/notes.md)

**Automatische login via Authentik (OIDC)**

- Per app in de catalogus "Automatische login inrichten": VaultX maakt in Authentik een OIDC-provider, applicatie en groepsbindingen voor de app
- VaultX koppelt enkel met Authentik en NPM, niet met de app zelf: het toont issuer, client ID en secret om in de app in te vullen (elke app die OpenID Connect kent)
- Voorbeeld vooraf, terugdraaien bij een fout, weghalen ruimt Authentik op; client secret versleuteld, opvragen staat in de auditlog
- Getest tegen echte Authentik 2026.8.3 in de browser, met een test-app als OIDC-client: al aangemeld bij Authentik = meteen in de app (ook in CI). Zie [docs/autologin.md](docs/autologin.md)

**Authentik-kant automatisch aanmaken**

- "Beschermen met Authentik" in één stap: VaultX maakt ook de proxy provider (forward auth), de applicatie en de outpost-toewijzing in Authentik aan
- Toegang per host: leden van de organisatie, van één team, of alle Authentik-gebruikers, via de bestaande `vaultx:`-groepconventie
- Bestaande providers voor het domein worden hergebruikt; faalt iets, dan draait VaultX zowel NPM als Authentik terug; weghalen ruimt op wat VaultX aanmaakte
- Werkt met een Authentik-serviceaccount met beperkte rechten, geen superuser-token
- Getest tegen echte Authentik 2026.8.3 en NPM 2.16.0, met aanmelden in de browser (ook in CI). Zie [docs/npm.md](docs/npm.md#6-authentik-kant-automatisch-aanmaken)

**Authentik-bescherming in NPM**

- Per proxy host met één knop Authentik forward auth zetten of weghalen, volgens het officiële Authentik-patroon voor NPM
- Eerst een voorbeeld: wat VaultX wijzigt, de config ervoor en erna, en wat het tegenhoudt (bv. "Satisfy Any", een eigen `location /`)
- Na het schrijven controleert VaultX de host zelf; weigert nginx de config of verwijst de host niet naar Authentik, dan zet VaultX de vorige config terug
- Journaal van elke wijziging, en auditlog; schrijven staat standaard uit per koppeling
- Getest tegen een echte NPM 2.16.0 (ook in CI). Zie [docs/npm.md](docs/npm.md#5-authentik-bescherming-zetten)

**Kluis voor de Bitwarden-apps**

- Persoonlijke kluis per VaultX-gebruiker, te gebruiken met de officiële Bitwarden-apps, -extensies en -CLI
- Activeren in VaultX zelf (na Authentik-login); de browser leidt de sleutels af, de server ziet nooit het master password
- Login, sync, items (alle types) en mappen; prullenbak; apparaten afmelden
- Wie in VaultX gedeactiveerd wordt, verliest meteen de toegang tot zijn kluis op alle apparaten
- De encryptiesleutel van je kluis vervangen (sleutelrotatie), met 7 dagen om ongedaan te maken. Zie
  [docs/sleutelrotatie.md](docs/sleutelrotatie.md)
- Getest met Bitwarden CLI 2026.11.1 (ook in CI). Zie [docs/bitwarden.md](docs/bitwarden.md)
- VaultX is niet verbonden met Bitwarden, Inc.

**NPM-connector en applicatiecatalogus**

- NPM-connector: leest alle proxy hosts uit Nginx Proxy Manager, periodiek en op verzoek
- Herkent Authentik forward auth, access lists, bekende applicaties en `vaultx.*`-labels in *Advanced*
- Applicatiecatalogus met status per applicatie (beschermd via Authentik, beperkt, open, offline, ...)
  en waarschuwingen zoals "Satisfy Any omzeilt Authentik"
- Zie [docs/npm.md](docs/npm.md)

**Fundering**

- Login/logout via Authentik (OIDC, PKCE, back-channel logout)
- Gebruikers worden automatisch aangemaakt; beheerders en lidmaatschappen volgen de Authentik-groepen
- Multi-tenancy: organisaties, teams, lidmaatschappen met rollen
- Append-only auditlog met een SHA-256-hashketen per organisatie
- Admin UI: dashboard, gebruikers, organisaties, teams, audit
- OpenAPI-documentatie op `/api/docs`
- Docker Compose, en een handleiding voor een Debian-container zonder Docker

## Wijzigingen

Wat elke PR toevoegt, welke migratie meekomt en wat je bij een update doet: [CHANGELOG.md](CHANGELOG.md).
Open werk: [BACKLOG.md](BACKLOG.md).

## Zelf bouwen met Docker Compose

Installeren met de images van een release: zie [Installeren](#installeren). Zelf bouwen uit de broncode:

```bash
cp docker/.env.example docker/.env      # vul database-wachtwoord, secret key en Authentik in
docker compose -f docker/docker-compose.yml up -d --build
curl http://localhost:8080/health
```

Zet Nginx Proxy Manager voor poort 8080. De Authentik-kant staat in
[docs/authentik.md](docs/authentik.md), de NPM-koppeling in [docs/npm.md](docs/npm.md). Zonder Docker: [docs/debian-ct.md](docs/debian-ct.md). Back-up en terugzetten: [docs/backup.md](docs/backup.md). Als ClusterForge-cluster (updaten, terugdraaien, back-up): [docs/clusterforge.md](docs/clusterforge.md), config van NPM en Authentik: [docs/config-export.md](docs/config-export.md).

## Structuur

```
backend/
  app/
    api/            routers: health, auth (OIDC), v1 (me, vault, users, organizations, audit, catalog, npm),
                    bitwarden (/identity en /api voor Bitwarden-clients)
    core/           config, database, fouten, request-context
    models/         SQLAlchemy 2-modellen
    repositories/   data-toegang, geen businessregels
    schemas/        Pydantic-modellen voor de API
    services/       businesslogica, autorisatie, transacties, audit
    main.py
  alembic/          migraties
  tests/            pytest tegen PostgreSQL + een nep-OIDC-provider over HTTP
frontend/           React 19 + Vite + TanStack Query
docker/             Dockerfiles, Compose, nginx, lokale Authentik met blueprint
deploy/debian/      systemd-unit, nginx-site, update- en back-upscript voor een Debian-container
e2e/                browsertest tegen echte Authentik, connectortest tegen echte NPM,
                    Bitwarden CLI tegen de kluis
docs/               Authentik, NPM, automatische login, app publiceren, Bitwarden-clients,
                    notities, Debian-installatie, back-up
```

De ontwerpdocumenten (`00-kernbeslissingen.md` en verder) staan in de root.

## Ontwikkelen

Backend (Python 3.13, zoals CI en de Docker-image, en een PostgreSQL-database):

```bash
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx
alembic upgrade head
uvicorn app.main:app --reload            # met de VAULTX_OIDC_* en VAULTX_SECRET_KEY variabelen gezet

# tests: aparte database, wordt bij elke test leeggemaakt
VAULTX_TEST_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_test pytest
ruff check . && ruff format --check .
```

Een `DeprecationWarning` uit de eigen code (`app`, `tests`) laat een test falen (`pytest.ini`), net als
twee routes met dezelfde operationId in de OpenAPI: zo zie je bij de eerste test dat een bibliotheek iets
afschaft, niet pas als het weg is.

Frontend:

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173, proxyt /api en /auth naar :8000
npm run build
npm run budget     # na de build: grens op de eerste download en per pagina (gzip); Mermaid, KaTeX,
                   # Cytoscape, elk en highlight.js mogen enkel via import() laden
```

Lokale Authentik met testgebruikers (`alice` is beheerder, `bob` gewoon lid):
zie [e2e/README.md](e2e/README.md).

## Belangrijkste ontwerpkeuzes in phase-0

- **Sessies zitten server-side.** De cookie bevat een willekeurig token; de
  database bewaart enkel de SHA-256 ervan. Zo kan een sessie ingetrokken
  worden (door de gebruiker, een beheerder, deactivatie of Authentik).
- **CSRF**: cookies zijn `HttpOnly`, `SameSite=Lax`, en elke wijzigende
  request met cookie-authenticatie moet de header `X-VaultX-CSRF: 1` dragen.
- **Tokens**: enkel asymmetrisch ondertekende ID- en access tokens, met
  controle op issuer, audience, nonce en vervaldatum. JWKS wordt ververst bij
  een onbekende sleutel.
- **Audit**: elke wijziging schrijft in dezelfde transactie een auditregel.
  Een databasetrigger verbiedt `UPDATE`, `DELETE` en `TRUNCATE` op de
  audittabel; `/api/v1/audit/verify` herberekent de hashketen. Ondertekende
  checkpoints buiten de database (KB-26 in het dossier) volgen later.
- **Tenancy**: een teamlidmaatschap kan via een samengestelde foreign key
  enkel naar een team van dezelfde organisatie wijzen; een organisatie houdt
  altijd minstens één eigenaar.

## Licentie

[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-only). Je mag VaultX zelf hosten,
aanpassen en delen; bied je een aangepaste versie aan als netwerkdienst, dan deel je ook de broncode.

## Over dit project

Gebouwd door een sysadmin als homelab-hobby, ontwikkeld met de hulp van AI (Claude) en dagelijks getest op een Proxmox-cluster met meerdere nodes.
