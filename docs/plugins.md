# Plugins

VaultX bestaat uit een **kern** die altijd aan staat en **plugins** die een beheerder aan- of
uitzet bij *Instellingen > Plugins* (menu *Plugins*, enkel voor instantiebeheerders).

![Instellingen > Plugins](img/plugins.png)

## Kern (altijd aan)

- Inloggen: e-mail + master password + tweede stap, ook zonder Authentik ("Inloggen zonder
  Authentik") en van buitenaf. Inloggen via Authentik (OIDC) hoort ook bij de kern en hangt af
  van *Integraties*, niet van een plugin.
- De kluis en de Bitwarden-compatibele API (extensies, apps, CLI).
- Gebruikers, organisaties, teams, audit, *Integraties*, *Plugins*.

## Plugins

<!-- plugins:begin (gegenereerd: python -m app.cli plugins-docs --write) -->
| Sleutel | Naam | Wat | Hangt af van | Achtergrondtaken | Instellingen (env) |
|---------|------|-----|--------------|------------------|--------------------|
| `npm` | Nginx Proxy Manager | NPM-koppelingen, proxy hosts uitlezen en beheren, catalogus, header-login en de netwerkwissel-assistent. |  | NPM-synchronisatie, bewaking van de apps | `VAULTX_NPM_SYNC_INTERVAL_MINUTES`, `VAULTX_APP_CHECK_INTERVAL_MINUTES`, `VAULTX_NPM_HTTP_TIMEOUT_SECONDS` |
| `authentik` | Authentik-automatisering | Apps beschermen met Authentik, automatisch inloggen (OIDC per app), teams als Authentik-groepen, toegangsaanvragen, Toegang-matrix, wie geen tweede factor heeft, Mijn apps en Authentik-gebeurtenissen. Inloggen in VaultX via Authentik staat hier los van. |  | tijdelijke toegang laten verlopen | `VAULTX_AUTHENTIK_API_URL`, `VAULTX_AUTHENTIK_API_TOKEN`, `VAULTX_AUTHENTIK_VERIFY_TLS`, `VAULTX_AUTHENTIK_HTTP_TIMEOUT_SECONDS`, `VAULTX_AUTHENTIK_PUBLIC_URL`, `VAULTX_AUTHENTIK_AUTHORIZATION_FLOW`, `VAULTX_AUTHENTIK_INVALIDATION_FLOW`, `VAULTX_AUTHENTIK_SIGNING_KEY`, Integraties: *authentik* |
| `ldap` | LDAP-outpost | De Authentik-LDAP-outpost inrichten en bewaken, LDAP-login en de MFA-stap op de outpost. | `authentik` | bewaking van de LDAP-outpost | `VAULTX_LDAP_CHECK_INTERVAL_MINUTES`, `VAULTX_LDAP_LOGIN_ENABLED`, `VAULTX_LDAP_URL`, `VAULTX_LDAP_BASE_DN`, `VAULTX_LDAP_VERIFY_TLS`, `VAULTX_LDAP_LOGIN_MAX_FAILED`, `VAULTX_LDAP_LOGIN_LOCKOUT_MINUTES`, `VAULTX_AUTHENTIK_LDAP_BIND_FLOW` |
| `sso-migratie` | SSO-migratie | Je apps één voor één naar Authentik omzetten, met break-glass accounts, dry-run en terugdraaien, en een opruimlijst voor Authentik. | `npm`, `authentik` |  |  |
| `sso-beheer` | SSO-overzicht | Menu SSO > Overzicht: alle apps met de echte stand uit Authentik (methode, provider, groepen, werkt het), het account dat VaultX Invuller invult (ook voor apps zonder SSO, zoals NPM) en de noodlogin; instellingen in Authentik aanpassen met een voorbeeld vooraf. Authentik doet de SSO zelf; aan de apps verandert niets. | `sso-migratie` |  |  |
| `sso-plugins` | SSO-plugins | Eigen SSO-scripts per app (bv. de Authentik-knop voor OPNsense) bijhouden en via SSH uitrollen; het SSH-wachtwoord typ je per uitrol in en wordt nooit bewaard. |  | dagelijkse controle van de uitgerolde SSO-plugins | `VAULTX_SSO_PLUGINS_CHECK_HOURS` |
| `ntfy` | Meldingen (ntfy) | Meldingen naar je gsm via ntfy (standaard de centrale ntfy van ClusterForge, topic vaultx): enkel eigen functionele meldingen (logins van buitenaf, nieuwe toestellen, vergrendelde accounts, noodtoegang, gelekte wachtwoorden, sync met media, SSO-plugins, apps niet meer achter Authentik, volledige exports), elk met een vaste probleem-ID en Opgelost met dezelfde ID; infra (dienst plat, back-ups, certificaten) meldt ClusterForge. Vaste prioriteitentabel 1-5. Hoogstens één keer per uur dezelfde melding, nooit geheimen of persoonsgegevens; ntfy plat vertraagt niets. |  | meldingen opnieuw proberen en het dashboard bewaken | `NTFY_URL` / `VAULTX_NTFY_URL`, `NTFY_TOKEN` / `VAULTX_NTFY_TOKEN`, `NTFY_TOPIC` / `VAULTX_NTFY_TOPIC`, `VAULTX_NTFY_MIN_PRIORITY`, `VAULTX_NTFY_EXPORTS`, `VAULTX_NTFY_INFRA`, Integraties: *ntfy* |
| `app-inventaris` | Apps in de kluis | Welke selfhosted apps (bv. doorgegeven door ClusterForge) nog geen kluisitem hebben. |  |  |  |
| `invuller` | VaultX Invuller | Ontgrendelen met Authentik op een gekoppeld apparaat, inzicht in het automatisch invullen en het menu Browserextensies (downloads voor Chrome/Edge en Firefox, versie per browser). |  |  | `VAULTX_DEVICE_UNLOCK`, `VAULTX_DEVICE_UNLOCK_REQUIRE_MFA`, `VAULTX_DEVICE_UNLOCK_MAX_AUTH_AGE_HOURS` |
| `vaultx-profiel` | VaultX-profiel | VaultX Invuller synct je bladwijzers (balk en mappen) en de instellingen van de extensie tussen je browsers, met VaultX als bron. End-to-end versleuteld met je kluissleutel; de server ziet enkel een versleutelde blob. De laatste versies blijven bewaard om terug te zetten. Per browser aan te zetten in het venster van de extensie. |  |  | `VAULTX_PROFILE_KEEP`, `VAULTX_PROFILE_MAX_KB` |
| `passkeys` | Passkeys | Passkeys (FIDO2) die de Bitwarden-apps in je kluis bewaren: tonen en verwijderen in de webkluis, mee in de noodkit, en aanmelden met een passkey uit de kluis via VaultX Invuller. De sleutel blijft end-to-end versleuteld; enkel de browser ondertekent. |  |  |  |
| `verificatiecodes` | Verificatiecodes | In de webkluis één overzicht met de lopende verificatiecode (TOTP) van elk item, met de seconden die nog resten, zoeken en kopiëren met één klik, zoals Verificatiecodes in de Bitwarden-app op gsm. Uit = de code staat nog gewoon bij elk item. |  |  |  |
| `domeinen` | Equivalente domeinen | Eigen groepen domeinen of IP-adressen die bij het invullen als één site gelden, zoals de domeinregels van Bitwarden (bv. example.com en 192.168.1.10): te beheren in Mijn kluis, mee naar de Bitwarden-apps bij hun sync en gebruikt door VaultX Invuller. Uit = geen groepen (ze blijven bewaard). |  |  |  |
| `ssh-kluis` | SSH-kluis | SSH-sleutels als kluisitems: een nieuwe sleutel maken in de webkluis (Ed25519 of RSA), publieke sleutel en vingerafdruk uit een geplakte private sleutel, de sleutel koppelen aan de logins van de servers waar hij op staat, en vaultx-ssh-agent: ssh en git gebruiken de sleutels zonder dat ze op schijf komen. Uit = SSH-items blijven gewoon zichtbaar, zoals in Bitwarden, en de agent stopt. |  |  |  |
| `push` | Pushmeldingen op gsm | De Bitwarden-apps op Android en iPhone horen een wijziging meteen, via de pushrelay van Bitwarden (VS of EU) met een gratis installatie-id en -sleutel van bitwarden.com/host. Naar Bitwarden gaan enkel willekeurige id's, het soort wijziging en het pushtoken van de app, nooit namen of inhoud. Standaard uit. Uit = er gaat niets naar Bitwarden en de apps synchroniseren zoals voorheen. |  |  | `VAULTX_PUSH_INSTALLATION_ID`, `VAULTX_PUSH_INSTALLATION_KEY`, `VAULTX_PUSH_REGION`, `VAULTX_PUSH_RELAY_URI`, `VAULTX_PUSH_IDENTITY_URI`, Integraties: *push* |
| `bitwarden-sso` | Bitwarden-apps via Authentik | Eenmalige aanmelding (SSO) in de Bitwarden-apps: de extensie, de desktop-app, de CLI en de gsm-apps melden aan via Authentik in plaats van met het master password, daarna ontgrendel je de kluis met je master password. Enkel voor een Authentik-account dat aan een VaultX-account met kluis hangt (nooit een nieuw account); de tweede stap van de kluis blijft gelden. In Authentik verandert niets. Standaard uit. Uit = enkel e-mail en master password, zoals voorheen (dat blijft ook met de plugin aan altijd werken). |  |  |  |
| `inloggen-met-apparaat` | Inloggen met apparaat | Zoals Bitwarden: op een toestel waar je al eens aanmeldde, meld je aan zonder master password. Een toestel waar je al aangemeld bent (de webkluis, de extensie, de desktop-app of je gsm) toont de aanvraag met toestel, IP-adres, tijd en vingerafdrukzin, en keurt goed of weigert. De user key gaat versleuteld voor het nieuwe toestel, VaultX ziet hem nooit. 15 minuten geldig, één keer bruikbaar, de tweede stap van de kluis blijft gelden. Standaard uit. Uit = de apps tonen de knop niet. |  |  |  |
| `gedeelde-kluizen` | Gedeelde kluizen | Kluizen delen met je organisatie zoals Bitwarden-organisaties (collecties, rechten per persoon of team). Uit = de Bitwarden-apps en de webkluis zien enkel je eigen items; niets wordt gewist. |  |  |  |
| `sends` | Send | Tekst, bestanden en kluisitems veilig delen met een link, ook eenmalig (ook vanuit de Bitwarden-apps). |  |  |  |
| `noodtoegang` | Noodtoegang | Een vertrouwde persoon krijgt na een wachttijd toegang tot je kluis. |  |  |  |
| `kluis-export` | Exporteren en importeren met bijlagen | In de webkluis je kluis exporteren als .zip met bijlagen (zoals Bitwarden) of als .json, met of zonder wachtwoord, en zo'n export (ook een Bitwarden-export) weer importeren, bijlagen inbegrepen. Alles gebeurt in je browser; de server ziet niets onversleuteld. |  |  |  |
| `sleutelrotatie` | Sleutel van je kluis vervangen | Bij Master password wijzigen ook de encryptiesleutel van je kluis vervangen, zoals Bitwarden: de browser versleutelt alles opnieuw (items, notities, Configs-kluis, Sends, noodtoegang, ...) en VaultX vervangt het in één keer, met 7 dagen een back-up om ongedaan te maken. Uit = enkel het master password wijzigen. |  |  |  |
| `wachtwoordgezondheid` | Wachtwoordgezondheid | Zwakke, hergebruikte en gelekte wachtwoorden (Have I Been Pwned met k-anonimiteit), dagelijks gecontroleerd, per app en met een melding bij een nieuw lek. |  |  | `VAULTX_HIBP_ENABLED`, Integraties: *hibp* |
| `tweestap-mogelijk` | Waar kan tweestapsverificatie aan? | In de webkluis onder Gezondheid: logins zonder TOTP-sleutel bij een site die tweestapsverificatie met een authenticator-app aanbiedt, met een link naar de handleiding van die site (zoals Inactive two-step login van Bitwarden). De lijst komt van 2FA Directory: VaultX haalt ze hoogstens eens per week op, enkel als iemand kijkt. Je browser vergelijkt ze met je kluis; VaultX ziet niet welke sites erin staan. Standaard uit: aan = VaultX vraagt de lijst zelf aan 2FA Directory. |  |  |  |
| `rotatie` | Wachtwoorden roteren | Wachtwoorden vervangen via de API van de app (Proxmox, NPM, OPNsense). |  |  |  |
| `notities` | Notities | Versleutelde notities zoals Obsidian: links, backlinks, grafiek, canvas, taken, bijlagen. |  |  | `VAULTX_VAULT_NOTE_FILE_MAX_MB`, `VAULTX_VAULT_NOTE_STORAGE_MB` |
| `configs-kluis` | Configs-kluis | Een aparte, end-to-end versleutelde kluis voor configs, scripts, txt-bestanden en templates: mappen en submappen, zoeken in alle bestanden, syntax-kleuren, versies met vergelijken, een hele map importeren en alles als zip exporteren. |  |  |  |
| `obsidian-sync` | Obsidian (VaultX Sync) | De Obsidian-plugin VaultX Sync (of het commando vaultx-notes voor een gewone map) downloaden en je notities end-to-end versleuteld synchroniseren met een Obsidian-kluis. Uit = de notitie-API aanvaardt geen tokens van VaultX Sync of vaultx-notes meer. | `notities` |  | `VAULTX_NOTES_SYNC_RATE_PER_MINUTE` |
| `dataview` | Dataview-lite | Dataview-blokken uit Obsidian (LIST, TABLE en TASK met FROM, WHERE, SORT, LIMIT) tonen in Notities; taken uit TASK vink je er meteen af, in de notitie waar ze staan. Uit = je ziet de broncode, zoals in Obsidian zonder de plugin. | `notities` |  |  |
| `bases` | Obsidian Bases | Bases uit Obsidian (```base-blokken en ingesloten .base-bestanden) tonen in Notities als tabel, alleen lezen: filters, formules, sorteren, groeperen en samenvattingen. Wat VaultX niet kent (bv. kaarten), staat er met een uitleg bij. Uit = je ziet de broncode of de bijlage. | `notities` |  |  |
| `dagnotitie` | Dagnotitie | Zoals Daily notes in Obsidian: Vandaag in Notities opent de notitie van vandaag of maakt ze met een sjabloon, in een map en met een naam (formaat) naar keuze. VaultX gebruikt hetzelfde instellingenbestand als Obsidian (.obsidian/daily-notes.json, versleuteld), zodat VaultX, VaultX Sync en Obsidian dezelfde notitie maken. Kalender toont een maand met een stip bij elke dag met een dagnotitie, zoals de plugin Calendar. Uit = geen knop Vandaag en geen kalender. | `notities` |  |  |
| `kanban` | Obsidian Kanban | Kanban-borden uit Obsidian (een notitie met kanban-plugin in de eigenschappen) tonen in Notities als bord: kaarten verslepen, afvinken, toevoegen, bewerken en archiveren. VaultX schrijft dezelfde Markdown terug als de Kanban-plugin, zodat Obsidian het bord ongewijzigd opent. Uit = je ziet de Markdown, zoals in Obsidian zonder de plugin. | `notities` |  |  |
| `excalidraw` | Obsidian Excalidraw | Tekeningen van de Excalidraw-plugin van Obsidian (X.excalidraw.md en het oudere X.excalidraw) tonen in Notities, ook ingesloten als ![[X.excalidraw]] en op een canvas. Alleen lezen: de SVG of PNG die Obsidian Excalidraw zelf meebewaart (Auto-export), anders een eenvoudige eigen weergave van vormen, pijlen en tekst, met de teksten eronder. De tekenmodule laadt pas als een notitie een tekening toont. Uit = je ziet de Markdown, zoals in Obsidian zonder de plugin. | `notities` |  |  |
| `links` | Links | Bladwijzers en archief zoals Linkwarden (collecties, tags, leesbare versie, import), en pagina's bewaren vanuit VaultX Invuller (contextmenu of popupvenster). |  |  |  |
| `links-rss` | RSS-feeds in Links | RSS- en Atom-feeds volgen zoals in Linkwarden: per collectie een of meer feeds. VaultX haalt ze elk uur op en zet nieuwe items als link met tag rss in die collectie, met de tekst uit de feed om in te zoeken (bij het volgen meteen de 5 nieuwste). Enkel publieke adressen of je eigen apps uit NPM; een beheerder mag ook een feed op het LAN volgen. Standaard uit: aan = VaultX haalt die feeds zelf op. | `links` | RSS-feeds ophalen (elk uur) |  |
| `links-archief` | Leesbare kopie in Links | Per link een leesbare kopie bewaren, zoals Linkwarden: Bewaren haalt de pagina op en houdt enkel de tekst van het artikel over (koppen, alinea's, lijsten, citaten, code, tabellen en links; geen scripts, stijlen, formulieren of afbeeldingen van buitenaf). Zo kan je ze lezen als de site weg is, en het zoekveld van Links vindt ook woorden uit die tekst. Hoogstens 2 MB per pagina. Nieuwe links automatisch bewaren kies je zelf (ook voor links uit RSS-feeds). Enkel publieke adressen of je eigen apps uit NPM; een beheerder mag ook een pagina op het LAN bewaren. Standaard uit: aan = VaultX haalt die pagina's zelf op. | `links` | nieuwe links bewaren als je dat koos (elke minuut, hoogstens 20) |  |
| `links-controle` | Kapotte links vinden | Eens per week kijkt VaultX na of elke link nog antwoordt, met dezelfde beveiligde fetch als de leesbare kopie, en toont in Links het filter Kapot: HTTP 404 of 410, een host die niet bestaat, of drie keer na elkaar onbereikbaar (na een mislukte poging de volgende dag opnieuw). Niets wordt vanzelf verwijderd; Opnieuw nakijken kan per link. Enkel publieke adressen of je eigen apps uit NPM; een link van een beheerder mag ook naar het LAN. Standaard uit: aan = VaultX bezoekt elke link zelf, en die sites zien het IP-adres van VaultX. | `links` | links nakijken (elke minuut hoogstens 20, elke link eens per week) |  |
| `links-delen` | Collecties delen in Links | Een collectie delen via een geheime link, zoals de publieke collecties van Linkwarden: wie de link heeft, ziet zonder in te loggen de titels, adressen, beschrijvingen en tags van de links erin (en als je dat kiest ook van de subcollecties). Geen leesbare kopieën, geen tekst van de pagina's en niet wie deelde. Elke link verloopt (na een dag tot een jaar), kan je intrekken en komt in de auditlog; VaultX bewaart enkel een hash, dus je ziet de link één keer. Zoekmachines indexeren de pagina niet. Standaard uit: aan = iedereen met zo'n link leest die collectie. | `links` |  |  |
| `config-backup` | Config-back-up | Nachtelijke export van de configuratie van NPM en Authentik. |  | nachtelijke config-export | `VAULTX_CONFIG_EXPORT_ENABLED`, `VAULTX_CONFIG_EXPORT_HOUR`, `VAULTX_CONFIG_EXPORT_KEEP` |
| `media-sync` | Sync met media | Af en toe een versleutelde, alleen-lezen snapshot van kluizen en notities naar media; met viewer en terugzetten als VaultX kapot is. |  | snapshot naar media | `VAULTX_MEDIA_SYNC_URL`, `VAULTX_MEDIA_SYNC_TOKEN`, `VAULTX_MEDIA_SYNC_PASSPHRASE`, `VAULTX_MEDIA_SYNC_INTERVAL_HOURS`, `VAULTX_MEDIA_SYNC_WARN_MB`, `VAULTX_MEDIA_SYNC_KEEP_LAST`, `VAULTX_MEDIA_SYNC_KEEP_WEEKLY`, `VAULTX_MEDIA_SYNC_KEEP_MONTHLY`, Integraties: *media* |
| `verloopoverzicht` | Verloopoverzicht | Alles wat verloopt op één pagina: certificaten (NPM en Authentik), het Authentik-token van VaultX, API-sleutels en kluisitems met een vervaldatum (veld vx:verloopt of een kaart). Herinneringen 30, 7 en 1 dag vooraf via ntfy, en Opgelost als het vernieuwd is (certificaten meldt ClusterForge). Van kluisitems kent de server enkel id en datum. |  | herinneringen over wat verloopt (elk uur) |  |
| `systeemstatus` | Systeemstatus | Menu Systeemstatus (enkel instantiebeheerders): de controles van doctor in de webinterface (database, migraties, instellingen, Authentik, NPM, plugins, nodes, ...) met Opnieuw controleren, welke node welke commit draait, en na een update Nieuw in deze versie (de PR's uit CHANGELOG.md met wat je bij de update moet doen, ook als melding op het dashboard tot Gezien). Zonder SSH naar een node; ClusterForge gebruikt dezelfde controles via GET /api/v1/health/details, ook als deze plugin uit staat. |  |  |  |
| `updates` | Nieuwere versie | Op Systeemstatus: staat er op GitHub een nieuwere VaultX dan wat hier draait? Met de PR's die er bij komen (uit de CHANGELOG.md van GitHub), hun migraties en wat je bij de update moet doen, en de commit om in ClusterForge te zetten. Enkel als een beheerder kijkt, een uur onthouden; GitHub plat = niets mis. Standaard uit: aan = VaultX vraagt dan GitHub, zonder iets mee te sturen. | `systeemstatus` |  | `VAULTX_UPDATES_REPO`, `VAULTX_UPDATES_BRANCH` |
| `over-updates` | Over & updates | Menu Over & updates (enkel instantiebeheerders): versie, commit en builddatum, de releases op GitHub met hun release-notes (enkel na Controleren), de documentatie en een bescheiden Buy me a coffee-link (beide instelbaar). Zonder ClusterForge ook Nu bijwerken: back-up, update, healthcheck en automatisch terug als het misgaat (deploy/debian/selfupdate.sh). Met ClusterForge: Beheerd door ClusterForge, geen knop. |  |  | `VAULTX_RELEASES_URL`, `VAULTX_DOCS_URL`, `VAULTX_COFFEE_URL`, `VAULTX_MANAGED_BY`, `VAULTX_MANAGED_URL`, `VAULTX_SELFUPDATE_REQUEST_DIR`, `VAULTX_SELFUPDATE_STATE_DIR`, Integraties: *over* |
| `dashboard-api` | Dashboard-API | Leesbare cijfers voor je eigen dashboard (GET /api/v1/stats met een API-sleutel). |  |  | `VAULTX_DASHBOARD_ORIGINS` |
<!-- plugins:end -->

Alles staat standaard aan, behalve *Pushmeldingen op gsm* (`push`): die stuurt id's naar de relay
van Bitwarden en zet je dus zelf aan (zie [bitwarden-gsm.md](bitwarden-gsm.md#pushmeldingen-plugin-push)).
Een plugin die uit staat:

- geeft `404` op zijn API-routes (met de melding dat de plugin uit staat),
- verdwijnt uit het menu,
- slaat zijn achtergrondtaak over (NPM-sync, app- en LDAP-bewaking, config-export, tijdelijke
  toegang),
- verwijdert **niets**: zet je hem terug aan, dan is alles er nog.

Een plugin waarvan een vereiste plugin uit staat, staat ook uit (de pagina zegt *wacht op …*).

## Instellen

- In VaultX: *Instellingen > Plugins*, vinkje aan of uit. Elke node neemt het over binnen
  `VAULTX_INTEGRATION_REFRESH_SECONDS` (15 s). *Terug naar standaard* volgt weer de env-variabele.
- Fallback zonder database-instelling: `VAULTX_PLUGINS_DISABLED=links,rotatie` (kommagescheiden
  sleutels). Een keuze in VaultX wint altijd.
- Elke wijziging komt in de audit (`plugin.updated`).
- `python -m app.cli doctor` toont welke plugins uit staan en welke aan staan maar op een andere
  wachten (enkel *INFO*, nooit een fout).
- De nachtelijke config-export (*Config-back-up*) bewaart de stand onder `vaultx.plugins`
  (`disabled` en per plugin `enabled`, `switched_on`, `source`).

## Voor ontwikkelaars

De lijst staat in `backend/app/plugins.py` (`PLUGINS`). Een nieuwe plugin:

1. Voeg een `Plugin(...)` toe met sleutel, naam, categorie, pagina's en achtergrondtaken.
2. Hang de routers op met `dependencies=[Depends(plugins.require("<sleutel>"))]`
   (`backend/app/api/v1/__init__.py`).
3. Laat een achtergrondlus elke ronde `await plugins.skip_round("<sleutel>", settings)` vragen.
4. Zet de menupaden in `PAGE_PLUGIN` (`frontend/src/api/hooks.ts`).
5. Zet de instellingen die enkel voor de plugin dienen in `env=(...)` (veldnamen van `Settings`).
6. Werk de tabel hierboven bij met `python -m app.cli plugins-docs --write` (een test faalt als
   ze niet meer klopt met `PLUGINS`, of als een instelling niet bestaat).
7. Lokale login en de kluis mogen nooit van een plugin afhangen.
