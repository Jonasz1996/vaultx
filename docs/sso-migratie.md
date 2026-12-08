# SSO-migratie: het homelab naar Authentik

Doel: zo weinig mogelijk lokale accounts. Authentik blijft de enige gebruikersdirectory; apps
melden aan via OpenID Connect, via LDAP (de LDAP-outpost van Authentik, zie [ldap-outpost.md](ldap-outpost.md)) of via
forward-auth in NPM. Per app blijft er één lokaal **break-glass account** over, voor als
Authentik niet werkt.

De pagina staat in het menu onder **SSO-migratie** (enkel beheerders van een organisatie).

## Per app

| Kolom | Betekenis |
| --- | --- |
| Nu | Hoe de app vandaag aanmeldt: `lokaal`, `OIDC`, `LDAP` of `forward-auth`. VaultX leidt dit af uit de catalogus, de NPM-host en wat VaultX zelf in Authentik aanmaakte. |
| Doel | De aanbevolen methode, of wat je zelf koos (inclusief `lokaal laten`). |
| Break-glass | `ontbreekt`, `niet getest`, `getest` of `kluisitem weg`. |
| Status | `lokaal`, `SSO actief` of `lokaal uitgezet`. |

Aanbevolen methodes:

| App | Methode | Opmerking |
| --- | --- | --- |
| Proxmox VE, Proxmox Backup Server | OIDC | OpenID Connect-realm; redirect URI is de basis-URL van de app |
| OPNsense | LDAP | altijd als laatste |
| TrueNAS | LDAP | rollen via groepsprivileges |
| Nginx Proxy Manager, Uptime Kuma, pentest-dashboard | forward-auth | via NPM |
| Homepage, cssthema | OIDC | |
| Home Assistant | OIDC | via de custom integratie `sso_login` ([SSO-plugin](sso-plugins.md#home-assistant-uitrol-via-clusterforge)); enkel via het domein, lokale login blijft |
| andere apps met OIDC (Grafana, Gitea, Nextcloud, Immich, BookStack, ...) | OIDC | |
| apps met LDAP maar zonder OIDC (Jellyfin, Zabbix, pfSense, DokuWiki, ...) | LDAP | via de LDAP-outpost |
| apps zonder eigen login of met proxy-header (Prometheus, Sonarr, Frigate, ...) | forward-auth | |
| apps die enkel SAML kennen | forward-auth | SAML staat als opmerking; VaultX maakt geen SAML-provider |
| Plex, Overseerr, Keycloak | lokaal laten | loggen in met een account buiten je homelab |
| andere apps | forward-auth | werkt voor elke app achter NPM |
| Authentik, VaultX | lokaal laten | VaultX heeft een eigen stap |

## Forward-auth is geen OIDC

Staat Authentik al voor de proxy host (forward-auth) van een app die zelf OIDC of LDAP kent (bv.
Homepage), dan is die app **nog niet omgezet**: forward-auth beschermt de toegang, maar de app
meldt zelf nog lokaal aan. De pagina biedt dan gewoon *Omzetten naar OIDC* en daarna *Instellingen
tonen* aan. Forward-auth blijft staan; haal het weg op de NPM-pagina als je enkel OIDC wilt.
Homepage: *Beveiliging > authentik*, callback `/api/auth/oidc/callback`.

## Proxmox-cluster

Staan de nodes van één Proxmox VE-cluster als aparte apps in de catalogus (bv. `pve1`, `pve2`,
`pve-3` onder hetzelfde domein, of IP-adressen in hetzelfde /24), dan toont de pagina ze als één
app: de eerste node draagt de rij, de andere staan eronder (*cluster · 3 nodes*). Je zet één
OIDC-realm en één `breakglass@pve` op, want realms en gebruikers gelden voor het hele cluster. De
OIDC-provider in Authentik krijgt de redirect-URI van elke node. VaultX praat niet met Proxmox
zelf: de groepering is een gok op naam en adres. Proxmox Backup Server hoort er nooit bij.

## Verouderde apps

Staat geen enkele proxy host van een app nog in NPM (bv. Plex of Tautulli die je opgeruimd hebt),
dan is ze **verouderd**: de pagina verbergt ze standaard, ze telt niet mee in de cijfers en houdt
OPNsense niet tegen. Met *Verouderde apps tonen* zie je ze terug, met de datum waarop ze uit NPM
verdween. Is ze echt weg, verwijder ze dan uit de catalogus. Komt de host terug in NPM, dan is de
app na het volgende uitlezen weer gewoon actief. Apps die je met de hand in de catalogus zette
(zonder NPM-host), worden nooit verouderd.

## Opruimen in Authentik

Onderaan de pagina staat voor instantiebeheerders de kaart **Opruimen in Authentik**: wat in
Authentik waarschijnlijk weg mag, met een link naar het object in de beheerinterface. VaultX leest
enkel; verwijderen doe je in Authentik zelf.

| Waarom | Wanneer |
|---|---|
| *staat niet meer in NPM* | een host van de applicatie (adres, external host, redirect URI of ACS-URL) stond als proxy host in NPM en is daar weg, en geen enkele host van die app staat nog in NPM (ook niet onder een wildcard). Apps die nooit achter NPM stonden, komen er niet in. |
| *geen aanmelding in 90 dagen* | Authentik heeft geen `authorize_application`-gebeurtenis voor de app in 90 dagen (of nooit, binnen wat Authentik bewaart). Enkel voor OIDC, SAML en forward-auth: een LDAP-bind geeft die gebeurtenis niet. Bewaart Authentik gebeurtenissen korter dan 90 dagen (*System > Settings > Event retention*), dan zegt de kaart dat. |
| *provider zonder applicatie* | een provider die aan geen applicatie hangt (backchannel-providers niet meegerekend). |

Nooit in de lijst: de applicatie en provider waarmee je in VaultX aanmeldt (de slug uit
`VAULTX_OIDC_ISSUER`) en wat Authentik zelf meebrengt (naam begint met *authentik*). Rechten van
het token: lezen van applicaties en providers (al nodig voor de rest), plus
`authentik_events.view_event` voor de aanmeldingen en `authentik_core.view_provider` voor de
providers zonder applicatie. Mist er een, dan staat dat als waarschuwing op de kaart en valt enkel
dat stuk weg. API: `GET /api/v1/sso-migration/opruimen`.

## SSO-inventaris

Bovenaan de pagina staat de **SSO-inventaris**: hoeveel apps naar OIDC, de LDAP-outpost,
forward-auth of "lokaal laten" gaan, en hoeveel daarvan nog te doen zijn. *Alle apps tonen* geeft
per app wat ze kent (OIDC, SAML, LDAP, proxy-header, geen login) en waarom VaultX die doelmethode
aanraadt. *CSV downloaden* geeft hetzelfde als bestand (puntkomma's, opent in Excel en LibreOffice).

VaultX kent zo'n 100 gangbare self-hosted apps (`backend/app/services/sso_capabilities.py`) en
herkent ze aan het type uit NPM, de naam of het domein. Een app die VaultX niet kent, krijgt
forward-auth. Zet in NPM bij de proxy host `# vaultx.type = <app>` (bv. `jellyfin`) in het veld
*Advanced* als VaultX hem verkeerd herkent, of kies zelf een doel. Apps met een mobiele app of
API-clients (Home Assistant, Jellyfin, Nextcloud, Sonarr, ...) krijgen een waarschuwing:
forward-auth blokkeert die clients.

Is de catalogus leeg, dan koppel je eerst NPM (het blok *Catalogus vullen vanuit Nginx Proxy
Manager*): elke proxy host wordt dan vanzelf een app in deze inventaris.

## Stappen

1. **Break-glass account.** Ontgrendel je kluis (Mijn kluis), open de app op de migratiepagina
   en klik *Wachtwoord maken en in de kluis bewaren*. De browser maakt een wachtwoord van 28
   tekens en bewaart het als item `Break-glass: <app>` in je kluis, met het eigen veld
   `vx:invullen = nee` (de VaultX Invuller vult het dus niet vanzelf in). De server krijgt enkel
   het id van het item. Maak het account met dat wachtwoord aan in de app (de pagina zegt waar),
   meld je er mee aan en klik *Ik ben met dit account binnen*.
2. **Dry-run en omzetten.** *Dry-run* toont wat VaultX in Authentik (en bij forward-auth in NPM)
   zou doen, en wat het tegenhoudt. Er verandert niets. *Omzetten* doet het daarna echt:
   - OIDC: een OAuth2/OpenID-provider en applicatie in Authentik (zoals *Automatische login*).
     *Instellingen tonen* geeft issuer, client ID en secret om in de app in te vullen.
   - forward-auth: Authentik voor de proxy host in NPM, met controle en automatisch terugzetten
     (zoals *Beschermen met Authentik*).
   - LDAP: kan pas als de LDAP-outpost van de organisatie opgezet en getest is (kaart bovenaan
     de pagina, zie [ldap-outpost.md](ldap-outpost.md)). Omzetten markeert de app dan als
     *SSO actief*; de instellingen voor de app staan onder *LDAP-instellingen tonen*.
3. **In de app zelf.** De pagina toont per app de stappen (bv. de realm in Proxmox).
4. **Lokaal uitzetten.** Zet in de app de gewone lokale accounts uit en markeer *Lokaal
   uitgezet*. Het break-glass account blijft.

## Terugdraaien

*SSO terugdraaien…* (stap 3 van de app) toont eerst wat VaultX weghaalt; *Terugdraaien* doet het:

- OIDC: de provider en applicatie in Authentik weg (aanmelden via Authentik stopt meteen).
- forward-auth: de Authentik-config van de proxy host in NPM weg, met controle en terugzetten
  zoals bij elke NPM-wijziging. Dit heeft Authentik niet nodig.
- LDAP: niets in Authentik (de outpost is gedeeld); zet de LDAP-server in de app zelf uit.

Daarna staat de app weer op *lokaal*; het break-glass account en het kluisitem blijven. Staat de
lokale login in de app uit (*Lokaal uitgezet*), dan weigert VaultX: zet hem eerst weer aan.
Opnieuw omzetten kan daarna gewoon. Ligt Authentik plat, zie
[runbook-authentik-plat.md](runbook-authentik-plat.md).

## Harde regels (ook op de server afgedwongen)

- Nooit omzetten of lokaal uitzetten zonder werkend break-glass account: het kluisitem moet
  bestaan (niet in de prullenbak) en je moet bevestigd hebben dat het werkt.
- OPNsense pas als elke andere app die omgezet moet worden, omgezet is (of op `lokaal laten`
  staat).
- Forward-auth wordt geweigerd op het domein waarlangs VaultX zelf met de NPM-API praat: zet de
  NPM-koppeling eerst op het LAN-adres (poort 81).
- SSH-sleutels vallen buiten deze migratie.

Elke stap staat in de auditlog (`sso_migration.*`).

## Authentik-token

Hetzelfde token als voor *Beschermen met Authentik* en *Automatische login*. Je zet het in
VaultX zelf: *Integraties* > *Authentik-API* ([integraties.md](integraties.md)), of als
fallback met `VAULTX_AUTHENTIK_API_TOKEN` (rechten in [npm.md](npm.md#6-authentik-kant-automatisch-aanmaken)
en [autologin.md](autologin.md)). Zonder token kun je break-glass accounts al klaarzetten.

## Dubbele login

Meldt een app zelf aan via Authentik (OIDC, SAML of LDAP, omgezet via VaultX, met een automatische
login, of door jou op *SSO actief* gezet) en staat er op haar proxy host nog forward-auth in NPM,
dan meld je twee keer aan (zoals bij Zabbix met SAML). De migratiepagina toont dan de badge
*dubbele login* en in de app de hosts waar de forward-auth nog staat. Haal die weg in NPM; de
login van de app zelf blijft via Authentik lopen.
