# Wijzigingen

Per pull request: wat er nieuw is, welke databasemigratie meekomt en wat je bij een update moet
doen. Nieuwste bovenaan. Elke PR met een nieuwe migratie voegt hier een regel toe (een test in CI
controleert dat de nieuwste migratie hier vermeld staat).

## Updaten (ClusterForge)

1. ClusterForge > cluster *vaultx* > **Wijzigen** > *Versie van VaultX* = de merge-commit (niet
   `main`: ClusterForge bouwt enkel opnieuw als de waarde verandert) > toepassen.
2. ClusterForge bouwt elke node opnieuw, zet de nginx-config en draait de migraties onder een lock.
3. Controleer op één node (als root):
   `set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend && /opt/vaultx/venv/bin/python -m app.cli doctor`
   (vanaf #67), of `curl -fsS http://192.168.115.157/health/ready` (vanaf #79).

Een migratie downgraden kan (`alembic downgrade <vorige>`), maar maak eerst een dump:
de nachtelijke `pg_dump` in `/var/backups/vaultx` op 157 is dan van vóór de update.

## Nieuw sinds `77b2065`

| PR | Wat | Migratie | Bij de update |
|----|-----|----------|---------------|
| #228 | Bugfix log-ruis: elke `GET /notifications/hub?access_token=…` gaf een *Logging error* met een TypeError-traceback, omdat de filter die het token maskeert de argumenten van de toegangsregel wiste (de AccessFormatter van uvicorn verwacht er vijf). Het token wordt nu in de argumenten zelf gemaskeerd; de regel blijft gewoon in de log, zonder traceback | geen | geen |
| #227 | SSO-plugins: **Home Assistant** (custom integratie `sso_login` 0.1.0, knop *Inloggen met Authentik*) staat in het register. ClusterForge rolt de integratie uit via `/config`, dus geen bundel of SSH in VaultX: VaultX toont de Authentik-instellingen (confidential, authorization_code, subject = gehashte gebruikers-id, strikte redirect `/auth/sso_login/callback`, groep `homeassistant-admins`), weigert een IP-adres (de knop werkt enkel via het domein), en controleert dagelijks de lokale HA-login (`/auth/providers`) en of de integratie geladen is, met ntfy en een dashboardwaarschuwing. *Gevonden in Authentik* herkent Home Assistant aan de redirect URI. De SSO-migratiepagina raadt voor Home Assistant nu OIDC via deze integratie aan in plaats van forward-auth ([docs/sso-plugins.md](docs/sso-plugins.md#home-assistant-uitrol-via-clusterforge)) | geen | SSO > SSO-plugins > *Gevonden in Authentik* > Home Assistant *Registreren* (via het domein) |
| #226 | Passkeys (ronde 12, punt 116, plugin `passkeys`): de webkluis toont de passkeys die de Bitwarden-apps bij een login bewaren (account, domein, datum) en kan er een verwijderen; bij delen met een gedeelde kluis en in de noodkit gaan ze nu mee (opnieuw versleuteld met de sleutel van het item; voordien gingen ze na delen niet meer open). **VaultX Invuller 0.8.0** meldt aan met een passkey uit de kluis: de site vraagt, een venster toont wie en waar, na *Aanmelden* ondertekent de extensie (ECDSA P-256) zoals een beveiligingssleutel; *Andere sleutel* geeft de vraag terug aan de browser, zonder passkey voor de site doet de browser het zelf. Master password voor items die het vragen, teller voor geïmporteerde passkeys, instelling *Aanmelden met een passkey uit de kluis*. Exporteren uit de extensie neemt passkeys mee. Mijn kluis telt aanmeldingen met een passkey apart ([docs/invuller.md](docs/invuller.md#aanmelden-met-een-passkey-uit-de-kluis-080-plugin-passkeys)) | geen | Invuller bijwerken naar 0.8.0 (Browserextensies); naast de Bitwarden-extensie: passkeys in één van beide uitzetten |
| #225 | Notities als Obsidian-kluis op schijf (ronde 12, punt 115): het commando **vaultx-notes** (`node vaultx-notes.mjs sync <map>`, Node 20+) houdt een gewone map met Markdown-bestanden end-to-end versleuteld gelijk met VaultX, zonder Obsidian-plugin; de echte Obsidian-app opent die map rechtstreeks. Ontsleutelt op het toestel, herkent hernoemen aan de inhoud, verwijdert naar `.trash/`, `--watch` om te blijven lopen, op schijf nooit het master password of tokens buiten het onthoud-token. Downloaden via *Notities* > ⋯ > *Obsidian (VaultX Sync)…*. De zip-export heet nu *Exporteren als Obsidian-kluis (zip)* en krijgt `.obsidian/app.json` met basisinstellingen ([docs/obsidian.md](docs/obsidian.md)) | geen | niets (de webinterface bouwt het commando mee) |
| #224 | Wachtwoordgezondheid (ronde 12, punt 117): de webkluis controleert gelekte wachtwoorden vanzelf hoogstens één keer per dag na het ontgrendelen; VaultX onthoudt enkel welke items gelekt zijn (geen wachtwoord, hash of aantal) en meldt een nieuw gelekt wachtwoord via ntfy (*Gelekt wachtwoord in je kluis*, *Opgelost*; enkel voor de kluis van een instantiebeheerder). Per app: *Apps controleren…* zet apps met een zwak, hergebruikt of gelekt wachtwoord bovenaan, SSO > Overzicht toont het bij het autofill-account en de noodlogin. Een item met een gewijzigd wachtwoord telt meteen niet meer als gelekt | 0053 | niets |
| #223 | Delen met een eenmalige link (ronde 12, punt 119): *Eenmalig* bij een Send (één keer openen, daarna wist VaultX de inhoud van de server), een kluisitem delen via *Delen via link…* (velden kiezen, elk met een kopieerknop op de publieke pagina), eerst een klik bij een beperkte link, en een overzicht van open links met *Intrekken*. Melding *Eenmalige link geopend* via ntfy | 0052 | niets |
| #222 | Noodtoegang (ronde 12, punt 120): herinneringen tijdens de wachttijd via het verloopoverzicht en ntfy, 1 dag voor de toegang opengaat en als ze open is (dringend bij *overnemen*), *Opgelost* als de aanvraag afgehandeld is; enkel voor de kluis van een instantiebeheerder. Ook op de pagina *Verloopoverzicht* | geen | niets |
| #221 | Plugin **Verloopoverzicht** (ronde 12, punt 121): menu *Verloopoverzicht* met alles wat verloopt, gesorteerd op datum: certificaten van NPM-hosts, certificaten in Authentik (herinneringen enkel als een provider of brand ze gebruikt), het Authentik-token van VaultX (via `/core/users/me/` en `view_key` van de eigen tokens), API-sleutels en kluisitems met een vervaldatum (eigen veld `vx:verloopt` of de vervalmaand van een kaart; de webkluis geeft enkel item-id en datum door). Herinneringen via ntfy 30, 7 en 1 dag vooraf en als het verlopen is (Let's Encrypt pas vanaf 14 dagen; verlopen certificaat van een site = dringend), één keer per stap over alle nodes, *Opgelost* bij vernieuwen of als het weg is. Het dashboard meldt certificaten dan niet meer apart via ntfy ([docs/verloopoverzicht.md](docs/verloopoverzicht.md)) | 0051 | niets (ntfy moet ingesteld zijn voor de herinneringen) |
| #220 | `doctor --only ntfy` leest ook de stand uit *Instellingen > Plugins*: staat *Meldingen (ntfy)* uit, dan meldt de controle niets meer (net als een volledige `doctor`). | geen | niets |
| #219 | Plugin **Meldingen (ntfy)** volgens de ntfy-handleiding: standaard de centrale ntfy van ClusterForge (`NTFY_URL`, `NTFY_TOKEN`, `NTFY_TOPIC`, topic `vaultx`; leeg token = uit), blok *Meldingen (ntfy)* op Integraties met server, token, topic, minimale prioriteit en *Testmelding sturen*. Meldt logins zonder Authentik van buitenaf, geblokkeerde aanmeldpogingen, vergrendelde accounts, nieuwe toestellen bij een kluis, noodtoegang, `verify-backup`, sync met media, SSO-plugins en elke dashboardwaarschuwing (met *Opgelost*). Hoogstens één keer per uur dezelfde melding over alle nodes heen, max. 5 s en nooit een fout, wachtrij om later opnieuw te proberen, Click-link naar de juiste pagina, geen geheimen of persoonsgegevens (de login-melding bevat geen e-mailadres, IP of browser meer). `doctor` controle `ntfy`, `python -m app.cli ntfy-test` ([docs/ntfy.md](docs/ntfy.md)) | 0050 | ClusterForge: `NTFY_URL`, `NTFY_TOKEN`, `NTFY_TOPIC` in de env; staat in Integraties nog een oude ntfy-URL, klik *Wissen*; daarna `python -m app.cli ntfy-test` |
| #218 | Bitwarden-clients die via de Bitwarden-SDK opslaan (Bitwarden CLI 2026.11.1, waarschijnlijk ook de volgende apps en extensies) sturen de revisie van een item afgekapt op hele seconden; VaultX weigerde daardoor elke wijziging als *verouderde kopie*. Nu geldt voor zo'n kopie de controle op de seconde, en krijgt een gewijzigd item altijd een revisie in een latere seconde, zodat twee opslagen van dezelfde kopie nog steeds niet allebei winnen ([docs/bitwarden.md](docs/bitwarden.md)) | | |
| #214 | VaultX Invuller 0.7.0: de rest van de Bitwarden-extensie. Tabblad **Send** (tekst of bestand delen via een link, met vervaldatum, maximum aantal keer openen en wachtwoord), **login opslaan of wachtwoord bijwerken** na een login die je zelf typte (oranje + op het icoon, vraag in het popupvenster, *nooit voor deze site*), aantal passende logins op het icoon, **kaarten en identiteiten invullen** in betaal- en adresformulieren (enkel hetzelfde domein, nooit vreemde iframes), **contextmenu** (invullen, kopiëren, wachtwoord genereren), **sneltoetsen** Alt+Shift+V/L/G (botsen niet met Bitwarden), **ontgrendelen met pincode** (5 pogingen) en **kluis exporteren** (versleutelde of gewone Bitwarden-JSON, CSV) ([docs/invuller.md](docs/invuller.md#wat-070-toevoegt-send-opslaan-contextmenu-sneltoetsen-pincode-exporteren)) | | Invuller 0.7.0 installeren via Browserextensies (Firefox vraagt de nieuwe toestemming *contextmenu* te bevestigen) |
| #212 | VaultX Invuller 0.6.0: het popupvenster is een volledige kluis zoals de Bitwarden-extensie, in het **Nederlands of Engels** (taal van de browser of zelf gekozen). Tabbladen *Tab* (logins voor deze pagina, login toevoegen voor de site, kaarten en identiteiten), *Kluis* (zoeken, filters op type, map, gedeelde kluis, collectie, favorieten, prullenbak), *Generator* (wachtwoord, wachtzin, gebruikersnaam, geschiedenis) en *Instellingen*. Items bekijken, aanmaken, bewerken, klonen, delen, verwijderen en terugzetten voor alle types (login, kaart, identiteit, notitie, SSH-sleutel), mappen, bijlagen, wachtwoordgeschiedenis, *master password opnieuw vragen*, items van gedeelde kluizen ook automatisch invullen, Steam-codes. Vergrendelen na een instelbare tijd zonder activiteit, klembord leegmaken, thema ([docs/invuller.md](docs/invuller.md#de-kluis-in-het-popupvenster-060)) | | Invuller 0.6.0 installeren via Browserextensies (Firefox vraagt de nieuwe toestemmingen te bevestigen) |
| #211 | Menu **Browserextensies** (plugin `invuller`): herkent je browser en biedt de juiste download van VaultX Invuller aan (Chromium-zip of Firefox-XPI, uit één bron met elk een eigen manifest via `extension/build.mjs`, mee gebouwd naar `/extensies/`), toont de versie in deze browser en welke van je browsers een update nodig hebben. Een beheerder kan een door Mozilla ondertekende XPI opladen; dan installeert elke Firefox, LibreWolf of Zen hem met één klik. Workflow *Invuller ondertekenen voor Firefox* | 0049 | Webinterface opnieuw bouwen (gebeurt bij de update); extensie installeren via Browserextensies |
| #210 | VaultX-profiel (plugin `vaultx-profiel`): VaultX Invuller 0.5.0 synct je bladwijzers (balk, mappen, Firefox-menu) en haar eigen instellingen tussen Chrome, Edge en Firefox, met VaultX als bron. Drieweg samengevoegd, gecomprimeerd en versleuteld met je kluissleutel (VaultX ziet enkel een blob), 20 versies om terug te zetten, grote verwijderingen eerst bevestigen; beheerde instellingen via policies (`managed_schema.json`). De Invuller meldt naam en versie per apparaat ([docs/vaultx-profiel.md](docs/vaultx-profiel.md)) | 0048 | Invuller 0.5.0 opnieuw laden en per browser *VaultX-profiel* aanzetten in het popupvenster |
| #209 | SSO > Overzicht: ook apps die Authentik voor het serviceaccount van VaultX verbergt (enkel voor een groep, zoals Home Assistant) staan erin, via `superuser_full_list` en anders via de providers; elke lijst apart gelezen, met een melding per ontbrekend leesrecht en het aantal gelezen applicaties en providers | | Lees de melding bovenaan SSO > Overzicht als er apps ontbreken |
| #208 | VaultX Invuller 0.4.1: meldingen in de pagina (*inloggen lukte niet*) zijn een instelling in het popupvenster en staan **standaard uit** (meldingen gaan straks via ntfy). VaultX zelf gebruikt geen browsermeldingen of web push | | Invuller 0.4.1 opnieuw laden |
| #207 | Menu **SSO** met tabs *Overzicht*, *Migratie*, *SSO-plugins* (oude adressen sturen door). Het overzicht leest de echte stand uit Authentik (alle applicaties en providers, ook met de hand gemaakt: methode, redirect URIs, groepen), koppelt ze aan de catalogus en toont ook apps die enkel in Authentik staan; *Werkt* controleert discovery/metadata, outpost, groep en bereikbaarheid; adres, redirect URIs, external host en groepen aanpassen in Authentik met een voorbeeld vooraf. SSO-plugins die al op een toestel staan worden herkend aan hun redirect URI en kunnen geregistreerd worden zonder te installeren ([docs/sso-beheer.md](docs/sso-beheer.md)). Ook BACKLOG punt 122 (Configs-kluis) | | Authentik-token moet applicaties, providers, groepen en policy bindings mogen lezen (en wijzigen voor *Toepassen*) |
| #205 | SSO-beheer (plugin `sso-beheer`, menu *SSO-beheer*): één overzicht van alle apps met SSO-methode, Authentik-app (slug + link), autofill-account en noodlogin; per app een kluisitem kiezen dat VaultX Invuller 0.4.0 invult, ook voor apps zonder SSO zoals NPM (enkel het item-id op de server). Aan Authentik, NPM en de apps verandert niets ([docs/sso-beheer.md](docs/sso-beheer.md)) | 0047 | Invuller 0.4.0 opnieuw laden voor het autofill-account |
| #204 | VaultX Sync: de Obsidian-dialoog noemt de limiet per minuut; `doctor` (plugins) meldt toestellen die de laatste 24 uur begrensd werden | | |
| #203 | `/health/ready` noemt de `commit` die de node draait (git-checkout of `VAULTX_COMMIT`), zodat ClusterForge na een update per node kan nagaan of de juiste commit draait | | |
| #202 | doctor: laatste `media-verify` ouder dan 2 dagen = *let op* (timer stilgevallen) | | |
| #201 | BACKLOG ronde 11 (items 105-114) | | |
| #200 | Sync met media: VaultX ruimt oude snapshots op media op na elke push (laatste 14, per week 12, per maand 12; `VAULTX_MEDIA_SYNC_KEEP_*`) met `DELETE /snapshots/{id}`; nooit de nieuwste; media zonder DELETE = overslaan | | Media moet `DELETE` bouwen (brief bijgewerkt) |
| #199 | CI: preflight en media-verify tegen een echte checkout van de vorige commit (git worktree): oude code preflight naar nieuw, snapshot van oude code openen na de update (`e2e/release_cli_e2e.py`) | | |
| #198 | Media-viewer: notities met dezelfde Markdown als *Notities* (callouts, taken, voetnoten, links, tasks/dataview), alleen lezen, knop *Broncode*; renderer gebouwd met `npm run viewer-md`, CI-check | | |
| #197 | SSO-plugins: `deploy/sso-plugin-install.sh` haalt de bundel van een toestel, controleert de SHA-256 en installeert zonder SSH vanuit VaultX (voor ClusterForge); getest zoals ClusterForge het zou doen | | |
| #196 | *Mijn kluis* > apparaten: melding **ouder dan getest** bij een Bitwarden-app die ouder is dan de geteste versie (`BITWARDEN_TESTED`, gelijk aan de vaste CLI in CI, test houdt ze gelijk) | | |
| #195 | Docs: plugintabel in `docs/plugins.md` met achtergrondtaken en env-variabelen per plugin, gegenereerd uit `app/plugins.py` (`python -m app.cli plugins-docs --write`) en getest | | |
| #194 | VaultX Sync: limiet per toestel op de notitie-API met kluistokens (`VAULTX_NOTES_SYNC_RATE_PER_MINUTE`, standaard 600): 429 + `Retry-After`, melding in *Je toestellen*; VaultX Sync 0.2.1 wacht en probeert opnieuw | | Nieuwe plugin downloaden (0.2.1) |
| #193 | ClusterForge: `POST /api/v1/health/preflight` met een tar(.gz) van de nieuwe commit (API-sleutel van een beheerder): zelfde antwoord als `preflight --json`, migraties gelezen zonder ze uit te voeren, veilig uitgepakt | | |
| #192 | Notities: Dataview `TASK`-query's (`TASK FROM #tag WHERE !completed SORT due`), taken per notitie, alleen lezen; taakvelden in WHERE/SORT | | |
| #191 | `doctor --only <controle>` (bv. `media-sync`, `npm,authentik`) en `GET /api/v1/health/details?only=`: enkel die controles, exitcode/503 telt enkel die; namen = `x-vaultx-checks` in het contract | | |
| #189 | Sync met media: grootte van de laatste snapshot in de Integraties-kaart en de metrics (`vaultx_media_sync_last_size_bytes`); waarschuwing op het dashboard en in `doctor` boven `VAULTX_MEDIA_SYNC_WARN_MB` (200); test met 5000 items | | |
| #188 | Toegankelijkheid: lege tabelkoppen (kolom met knoppen) hebben nu een verborgen kop *Acties*; de rooktest met `E2E_AXE_REPORT=1` vindt geen enkele axe-melding meer | | |
| #187 | Toegankelijkheid: axe ook in de e2e van gedeelde kluizen (beheren, collectie, activiteit) en de webkluis (apparaten, tweestapsverificatie); geen nieuwe fouten | | |
| #186 | E2E voor SSO-plugins in Chromium: toestel toevoegen, host key bevestigen, uitrollen met een private key, controleren (kapot en weer goed), logboek, van het toestel halen (`e2e/sso_plugins_e2e.py`) | | |
| #185 | SSO-plugins: dagelijkse controle van alle uitgerolde doelen (gewone login + SSO-knop, zonder SSH); bij een statuswijziging audit, ntfy-melding en dashboardwaarschuwing. `VAULTX_SSO_PLUGINS_CHECK_HOURS` (standaard 24, 0 = uit) ([docs/sso-plugins.md](docs/sso-plugins.md#dagelijkse-controle)) | | |
| #184 | Obsidian-dialoog: VaultX Sync-toestellen afmelden met één knop. Bugfix na #183: de lijst *Je toestellen* toonde ook Bitwarden-apps met een versie; VaultX onthoudt nu welke client de versie meldde (`vault_devices.client_name`) | 0046 | Niets |
| #183 | *Mijn kluis* > *Apps, apparaten en beveiliging*: kolom *Versie* per apparaat; de Bitwarden-apps melden die bij aanmelden en verversen (`Bitwarden-Client-Version`), VaultX Sync via zijn eigen header | | |
| #182 | ClusterForge: `python -m app.cli preflight <map-met-nieuwe-commit> [--json]` toont vóór een update de nieuwe migraties, gewijzigde Python-afhankelijkheden (pip install nodig) en een waarschuwing bij terug naar oudere code; contract `docs/contract/preflight.schema.json` ([docs/clusterforge.md](docs/clusterforge.md#preflight-wat-brengt-de-nieuwe-commit-mee)) | | |
| #181 | Runbook *VaultX volledig herstellen vanuit media* ([docs/runbook-herstel-media.md](docs/runbook-herstel-media.md)), gelinkt vanuit *Integraties* > *Snapshots op media* | | |
| #180 | Sync met media: `python -m app.cli media-verify` haalt de snapshot, opent hem met de wachtzin en legt schema en aantallen naast de live database; uitkomst in `doctor`, dashboard en metrics; dagelijkse timer `vaultx-media-verify` ([docs/media-sync.md](docs/media-sync.md#werkt-de-snapshot-echt-media-verify)) | | Optioneel op één node: `vaultx-media-verify.timer` inschakelen |
| #179 | Sync met media: vóór *Terugzetten* toont VaultX de kop van de gekozen snapshot (datum, instantie, VaultX-versie, schema, aantallen) en blokkeert hij bij een ander databaseschema (`GET /api/v1/media-sync/snapshots/<id>/header`) | | |
| #177 | Links-e2e: de CSP-melding bij de leesbare versie komt van Chromium zelf (parsen van `on*`-attributen in een inert document, ook zonder DOMPurify); gericht genegeerd, met een controle dat er niets uitvoert | | |
| #176 | Toegankelijkheid: axe ook op het uitrolvenster van SSO-plugins (wachtwoord en private key), de notitieweergave met Dataview-tabel en de Obsidian-dialoog. Opgelost: takenvakjes in notities hebben een naam, de taalnaam bij codeblokken heeft genoeg contrast, terugverwijzingen in voetnoten zijn onderlijnd | | |
| #175 | Sync met media: na *Terugzetten* blijft de bevestiging (aantal kluizen, items, notities) staan; voordien verdween ze meteen omdat de VaultX niet meer leeg was. Nieuwe e2e `e2e/media_restore_e2e.py`: snapshot van VaultX A naar een nep-media, lege VaultX B, terugzetten in de webinterface, kluis open met hetzelfde master password | | |
| #174 | VaultX Sync meldt zijn versie (header `X-VaultX-Sync-Version`); *Notities* > ⋯ > *Obsidian* toont per toestel welke versie het heeft en of er een nieuwere is (`GET /api/v1/me/notes/sync-devices`). VaultX Sync 0.2.0 ([docs/obsidian.md](docs/obsidian.md)) | 0045 | Niets; VaultX Sync opnieuw downloaden voor de versiemelding |
| #173 | SSO-plugins: bij een uitrol een private key (OpenSSH of PEM, met passphrase) in plaats van een wachtwoord; net als het wachtwoord enkel voor die ene uitrol, nooit bewaard ([docs/sso-plugins.md](docs/sso-plugins.md)) | | Nieuwe pip-afhankelijkheid `asyncssh[bcrypt]` (komt mee met de update) |
| #172 | SSO-migratie herkent wger (forward-auth met de Authentication Proxy-header van wger) en RustDesk (open-source server: lokaal laten; Server Pro: OIDC) | | |
| #170 | Frontend-updates (dependabot #150: dompurify 3.5.1, @vitejs/plugin-react 6.3.1); leesbare versie bij Links vangt een lege DOMPurify-uitvoer op | | |
| #169 | SSO-migratie: *dubbele login* herkennen: de app meldt zelf aan via Authentik en er staat nog forward-auth op haar NPM-host (bv. Zabbix met SAML); badge in de lijst en uitleg in de app ([docs/sso-migratie.md](docs/sso-migratie.md#dubbele-login)) | | |
| #168 | Dataview-lite: inline velden `sleutel:: waarde` en `[sleutel:: waarde]` tellen mee in TABLE, WHERE en SORT ([docs/notes.md](docs/notes.md#dataview-lite)) | | |
| #167 | Instellingen > Plugins: per plugin die aan staat een link *Openen* (naar zijn pagina) en *Instellen bij Integraties* (media, HIBP, Authentik) | | |
| #166 | Integraties > Sync met media: badge *op tijd* / *achter* / *mislukt* met de leeftijd van de laatste gelukte snapshot en de laatste fout voluit | | |
| #165 | Contract `doctor --json`: alle controles (ook `plugins` en `media-sync`) met hun mogelijke niveaus in `x-vaultx-checks` van `docs/contract/doctor-report.schema.json`; een test houdt de lijst bij | | |
| #164 | SSO-plugins: bundel als tar.gz voor ClusterForge of een uitrol met de hand (`GET /api/v1/sso-plugins/<key>/bundle`, per toestel met `config.json`), met API-sleutel van een beheerder en SHA-256 in een header ([docs/sso-plugins.md](docs/sso-plugins.md)) | | |
| #163 | Documentatie: README en `docs/README.md` met plugins, Obsidian, sync met media en SSO-plugins, plus een schermafbeelding van *Instellingen > Plugins* | | |
| #162 | Dataview-lite: ```` ```dataview ````-blokken uit Obsidian (LIST en TABLE met FROM, WHERE, SORT, LIMIT) alleen-lezen in Notities; eigen plugin *Dataview-lite* ([docs/notes.md](docs/notes.md#dataview-lite)) | | |
| #161 | Notities lezen zoals Obsidian: inline voetnoten `^[…]`, een enkel regeleinde is een regeleinde (Obsidian-standaard), takenstatussen `[/]` (bezig) en `[-]` (geannuleerd), en `![[notitie]]` toont geen eigenschappen meer ([docs/notes.md](docs/notes.md)) | | |
| #160 | Noodkit met notities: optioneel gaan je notities mee in de versleutelde export, als beveiligde notities in de map *Notities (VaultX)* (lange in delen), leesbaar in Bitwarden, Vaultwarden en VaultX ([docs/bitwarden.md](docs/bitwarden.md)) | | |
| #159 | CI: notes-e2e in drie parallelle groepen (kluis, notities, beheer); een e2e-script dat crasht met een segfault (139) wordt één keer opnieuw gedraaid (`e2e/run.sh`) | | |
| #158 | Plugins in `doctor` (uitgeschakeld of wachtend op een andere plugin, als *INFO*) en in de config-export (`vaultx.plugins`) ([docs/plugins.md](docs/plugins.md)) | | |
| #157 | Sync met media: terugzetten in de webinterface (*Integraties* > *Snapshots op media* > *Terugzetten in deze VaultX…*), enkel zichtbaar in een VaultX zonder kluizen, met snapshotkeuze en `TERUGZETTEN` als bevestiging | | |
| #156 | Sync met media bewaken: ntfy-melding bij een mislukte geplande snapshot, waarschuwing op het dashboard (mislukt of achter), `doctor` *LET OP* `media-sync`, metrics `vaultx_media_sync_ok` en `vaultx_media_sync_last_success_timestamp_seconds` ([docs/media-sync.md](docs/media-sync.md)) | | |
| #155 | Plugins: ook de routes buiten `/api/v1` volgen de plugins: LDAP-login (`/auth/ldap`, en de knop op de loginpagina) hoort bij *LDAP-outpost*, invulmeldingen bij *VaultX Invuller*; met LDAP uit krijgt de Invuller een lege ESSO-lijst. Nieuwe plugin *Gedeelde kluizen* (Bitwarden-organisaties): uit = apps en webkluis tonen enkel je eigen items, niets gewist | | |
| #153 | SSO-plugins: eigen SSO-scripts per app bijhouden (register met versies) en via SSH uitrollen; eerste plugin = de knop *Inloggen met Authentik* voor OPNsense. SSH-wachtwoord per uitrol, nooit bewaard; host key bevestigen; gewone login gecontroleerd en anders meteen teruggedraaid ([docs/sso-plugins.md](docs/sso-plugins.md)) | 0044 | Niets: menu *SSO-plugins* |
| #152 | Notities: blokverwijzingen zoals in Obsidian (` ^id` achter een alinea, lijstitem of tabel; `[[Titel#^id]]` en `![[Titel#^id]]`), het ID is onzichtbaar in de weergave ([docs/notes.md](docs/notes.md)) | | |
| #154 | Bugfix "Failed to fetch" bij ontgrendelen van de kluis en in de Bitwarden-extensie: oorzaak was Authentik forward-auth in NPM voor VaultX zelf. VaultX weigert voortaan zijn eigen host met Authentik te beschermen, `doctor` meldt het, en de webkluis toont een duidelijke uitleg in plaats van "Failed to fetch" ([docs/authentik.md](docs/authentik.md#nooit-forward-auth-voor-vaultx-zelf)) | | Forward-auth weghalen bij de VaultX-host in NPM |
| #151 | Obsidian: VaultX Sync downloaden uit VaultX zelf (*Notities* > ⋯ > *Obsidian (VaultX Sync)…*); de plugin wordt mee gebouwd met de webinterface naar `/obsidian/vaultx-sync/`; eigen plugin *Obsidian (VaultX Sync)* bij Instellingen > Plugins (uit = geen tokens van VaultX Sync op de notitie-API) ([docs/obsidian.md](docs/obsidian.md)) | | |
| #149 | Sync met media: af en toe een versleutelde, alleen-lezen snapshot van kluizen en notities naar media (Integraties > Sync met media), met viewer in de browser en terugzetten in een lege VaultX (`media-restore`); plugin *Sync met media* ([docs/media-sync.md](docs/media-sync.md)) | | Pas nodig als media de ontvangstkant heeft: URL, token en wachtzin bij Integraties |
| #147 | Plugins: VaultX opgedeeld in een kern (kluis, lokale login, Bitwarden-API, gebruikers, audit, integraties) en 14 plugins (NPM, Authentik, LDAP, SSO-migratie, notities, links, Send, noodtoegang, ...) die een beheerder aan- of uitzet bij *Instellingen > Plugins*; uit = 404 op de routes, weg uit het menu, achtergrondtaak slaat over, niets gewist ([docs/plugins.md](docs/plugins.md)) | 0043 | Niets: alles staat standaard aan |
| #148 | Obsidian: plugin **VaultX Sync** (`obsidian-plugin/`) synchroniseert een Obsidian-kluis end-to-end versleuteld met je VaultX-notities, zodat alle Obsidian-plugins werken; bijlagen, canvas en optioneel `.obsidian`; conflicten als kopie; de notitie-API aanvaardt ook een VaultX-access-token ([docs/obsidian.md](docs/obsidian.md)) | | Plugin installeren: zie docs |
| #137 | Websitepictogrammen: eigen apps achter Authentik krijgen hun pictogram via het interne NPM-adres (of de catalogus-URL met poort); geen pictogram geeft een neutraal bolletje in plaats van een 404 ([docs/bitwarden.md](docs/bitwarden.md#websitepictogrammen)) | | |
| #136 | Authentik maakt nooit meer zelf een account: *Nieuwe accounts via Authentik* staat standaard uit (Integraties of `VAULTX_OIDC_NEW_ACCOUNTS`), het keuzescherm biedt dan enkel koppelen; een LDAP-login van een onbekend account geeft een duidelijke fout; een leeg account wordt bij het koppelen gedeactiveerd in plaats van verwijderd ([docs/authentik.md](docs/authentik.md)) | | Wie bewust nieuwe accounts via Authentik wil: aanzetten bij *Integraties* |
| #135 | SSO-migratie: forward-auth telt niet meer als *omgezet* voor een app die zelf OIDC of LDAP kan (bv. Homepage): *Omzetten naar OIDC* en *Instellingen tonen* blijven beschikbaar; Homepage-callback is `/api/auth/oidc/callback` ([docs/sso-migratie.md](docs/sso-migratie.md)) | | |
| #134 | SSO-migratie: nodes van één Proxmox-cluster (pve1, pve2, … of hetzelfde /24) als één app, met één realm, één breakglass@pve en de redirect-URI van elke node ([docs/sso-migratie.md](docs/sso-migratie.md)) | | |
| #133 | SSO-migratie: apps die niet meer in NPM staan (bv. Plex, Tautulli) heten *verouderd*, zijn standaard verborgen en tellen niet mee ([docs/sso-migratie.md](docs/sso-migratie.md)) | | |
| #132 | SSO-migratie: TrueNAS ook herkend als de app "NAS" heet of op nas.… staat (en FreeNAS), met LDAP als doel; een onbekende app zegt hoe je het type zet ([docs/sso-migratie.md](docs/sso-migratie.md)) | | |
| #131 | Standalone: op een IP-adres of LAN-naam stuurt de loginpagina nooit meer door (niet naar de domeinnaam, niet naar Authentik, ook niet stil); `?lokaal=1` blijft gelden voor het hele tabblad, ook na een verlopen sessie; het doorsturen van plain http op een IP naar https (#69) is geschrapt ([docs/lan-login.md](docs/lan-login.md)) | | `VAULTX_HTTP_REDIRECT` doet niets meer |
| #130 | NPM bij *Integraties* (koppelingen, *Verbinding testen*, NPM koppelen) met de raad een apart NPM-account zonder 2FA te gebruiken; knop *Nu opnieuw uitlezen* met tijdstip, resultaat of fout van de laatste keer, en een hint bij 0 hosts; elke testknop geeft na 10 s op met een duidelijke fout in plaats van eindeloos te laden ([docs/integraties.md](docs/integraties.md)) | | |
| #129 | Lokaal inloggen ook van buitenaf: Authentik blijft de standaardknop, *Inloggen zonder Authentik* opent het formulier; van buitenaf altijd een tweede stap, een limiet op mislukte logins per IP en een ntfy-melding bij elke geslaagde login; LDAP en een tijdelijk wachtwoord blijven thuis ([docs/lan-login.md](docs/lan-login.md)) | | ntfy-topic invullen bij *Integraties*. `VAULTX_PASSWORD_LOGIN_LAN_ONLY` staat nu standaard uit; zet het op `true` voor het oude gedrag (enkel Authentik van buitenaf) |
| #128 | Authentik is een toevoeging: een onbekend Authentik-account (bv. akadmin) krijgt een keuzescherm in plaats van een nieuw, leeg account; *Authentik-accounts* op je accountpagina om er een te koppelen of los te koppelen (een leeg account verdwijnt dan); CLI `delete-empty-user` ([docs/authentik.md](docs/authentik.md#meerdere-authentik-accounts-één-vaultx-account)) | 0042 | Nieuw standaardgedrag: geen automatische accounts meer (`VAULTX_OIDC_AUTO_CREATE=true` voor het oude). Het lege akadmin-account: koppelen via *Authentik-accounts* |
| #127 | Integraties in VaultX zelf: Authentik-API (URL + token), ntfy en HIBP instellen via het menu *Integraties*, versleuteld in de database, met *Verbinding testen*; de env-variabelen blijven fallback ([docs/integraties.md](docs/integraties.md)) | 0041 | Geen; daarna het Authentik-token in VaultX zetten in plaats van in ClusterForge |
| #126 | Invuller 0.3.0: het item dat je op een site kiest, vult de volgende keer zelf in (met Enter); schakelaars "automatisch invullen" en "zelf op Enter drukken" in het popupvenster ([docs/invuller.md](docs/invuller.md#instellingen-in-het-popupvenster)) | | Extensie herladen (`chrome://extensions` > VaultX Invuller > vernieuwen) |
| #125 | Apps uit ClusterForge in je kluis: ClusterForge geeft zijn apps door (`PUT /api/v1/inventory/clusterforge`), de webkluis toont welke ontbreken, maakt er een item voor of markeert ze als "geen login" ([docs/clusterforge.md](docs/clusterforge.md#apps-uit-clusterforge-in-je-kluis)) | 0040 | Taak in ClusterForge die de lijst doorstuurt (optioneel) |

## Op main sinds 1/12 (merge-commit `77b2065`)

Gemerged in deze volgorde; migraties 0019 → 0039.

| PR | Wat | Migratie | Bij de update |
|----|-----|----------|---------------|
| #124 | Docs nagelopen: index [docs/README.md](docs/README.md), README zonder fase-lijst, verouderde "nog niet" weg, en een test die elke relatieve link en kop in de docs controleert | | |
| #123 | *Aan de slag*: checklist bovenaan Mijn kluis (app koppelen, tweestapsverificatie, noodtoegang) en [docs/aan-de-slag.md](docs/aan-de-slag.md) | | |
| #122 | Bulkacties in de webkluis: meerdere items samen naar een map, de prullenbak of een gedeelde kluis, en samen terugzetten of definitief verwijderen ([docs/bitwarden.md](docs/bitwarden.md#webkluis-in-vaultx)) | | |
| #121 | Beveiligingsmeldingen bovenaan *Mijn kluis*: nieuw apparaat, mislukte aanmeldingen en noodtoegang, tot je op *Gezien* klikt ([docs/bitwarden.md](docs/bitwarden.md#beveiligingsmeldingen)) | 0039 | |
| #120 | Contract voor ClusterForge: JSON-schema's van `doctor --json`, `verify-backup --json`, `/api/v1/health/details` en `/health/ready` in `docs/contract/`, met een test ([docs/bewaking.md](docs/bewaking.md#contract-json-schemas)) | | |
| #119 | CSP-overtredingen: de browser meldt geblokkeerde scripts en stijlen aan VaultX, beperkt in de audit als `security.csp_violation` ([docs/audit.md](docs/audit.md#csp-overtredingen)) | | nginx-template in ClusterForge: `report-uri` in de CSP en `Reporting-Endpoints` |
| #118 | Index op elke foreign key (o.a. mappen in de kluis en lidmaatschappen van gedeelde kluizen bij de sync), met een test die nieuwe FK's zonder index weigert | 0038 | |
| #117 | Toegankelijkheid: axe-core in de e2e-tests (alle pagina's, loginpagina, webkluis, Sends, noodtoegang); labels, contrast, links en landmarks opgelost | | |
| #116 | Notities laden sneller: wiskunde en code-kleuren pas na de notitie zelf (pagina 526 → 167 kB); CI bewaakt de grootte van de eerste download (`npm run budget`) | | |
| #115 | Prullenbak van de kluis automatisch legen (`VAULTX_VAULT_TRASH_DAYS`, standaard uit) en `purge-trash`, met een bewaarde versie per item ([docs/bitwarden.md](docs/bitwarden.md#prullenbak-automatisch-legen)) | | Optioneel `VAULTX_VAULT_TRASH_DAYS=30` |
| #114 | Noodtoegang **overnemen**: na goedkeuring zet de vertrouwde persoon een nieuw master password, als de eigenaar dat toestond ([docs/bitwarden.md](docs/bitwarden.md#noodtoegang)) | 0037 | |
| #113 | Bestanden via Send: in de webkluis, de apps en de CLI, met dezelfde grenzen als bijlagen ([docs/bitwarden.md](docs/bitwarden.md#send-tekst-of-bestand-delen-via-een-link)) | 0036 | nginx-template in ClusterForge: uploadgrootte ook voor `/api/sends/<id>/file/` |
| #112 | Handleiding VaultX met ClusterForge (updaten, terugdraaien, back-up controleren en terugzetten) en een nachtelijke controle van de back-up ([docs/clusterforge.md](docs/clusterforge.md)) | | |
| #111 | Elke maandag de nieuwste Bitwarden-CLI tegen VaultX testen, met de ontbrekende endpoints in de samenvatting ([docs/bitwarden.md](docs/bitwarden.md#compatibiliteit-bijhouden)) | | |
| #110 | Webkluis: sneltoetsen (`/`, `n`, `j`/`k`, `e`, `u`/`p`, `Esc`) en gebruikersnaam of wachtwoord kopiëren vanuit de lijst ([docs/bitwarden.md](docs/bitwarden.md#sneltoetsen-en-kopiëren-vanuit-de-lijst)) | | |
| #109 | Auditlog exporteren als CSV en een bewaartermijn (`VAULTX_AUDIT_RETENTION_DAYS`, min. 90 dagen) met checkpoint per keten ([docs/audit.md](docs/audit.md)) | 0035 | |
| #108 | `verify-backup`: dump terugzetten in een aparte database en controleren, ook migraties op echte data ([docs/backup.md](docs/backup.md#controleren-of-een-back-up-terug-te-zetten-is)) | | |
| #107 | Kluisoverzicht voor beheerders: per gebruiker kluis, sleutelafleiding, tweestapsverificatie, apparaten en aantallen ([docs/bitwarden.md](docs/bitwarden.md#kluisoverzicht-voor-beheerders)) | | |
| #106 | Sends in de webkluis: tekst-Send maken, link kopiëren en verwijderen zonder Bitwarden-app | | |
| #105 | Rolling update: een node met oudere code dan het schema weigert wijzigingen met 503 en `Retry-After` ([docs/bewaking.md](docs/bewaking.md#schrijven-tijdens-een-rollende-update)) | | |
| #104 | Token-endpoint: hoogstens 30 mislukte pogingen per IP-adres per kwartier | | |
| #103 | Gzip op sync en itemlijsten voor de Bitwarden-apps; backlog ronde 3 | | |
| #102 | **Noodtoegang**: een vertrouwd persoon kan na een wachttijd je kluis bekijken (enkel lezen) ([docs/bitwarden.md](docs/bitwarden.md#noodtoegang)) | 0034 | |
| #101 | Deze wijzigingenlijst | | |
| #100 | **Send**: tekst delen via een link, met wachtwoord, vervaldatum en maximum; publieke pagina `/send` ([docs/bitwarden.md](docs/bitwarden.md#send-tekst-of-bestand-delen-via-een-link)) | 0033 | Staat Authentik forward auth vóór VaultX: `/send`, `/identity/connect/token` en `/api/sends/access` doorlaten |
| #99 | `bw login --apikey`: persoonlijke API-sleutel voor de Bitwarden-CLI | 0032 | |
| #98 | `/api/v1/metrics` in Prometheus-formaat (API-sleutel van een beheerder) ([docs/bewaking.md](docs/bewaking.md#metrics-voor-prometheus-apiv1metrics)) | | |
| #97 | Sync bij grote gedeelde kluizen: leden laden enkel hun eigen items | | |
| #96 | Rooktest van alle pagina's in Chromium (enkel CI) | | |
| #95 | Gedeelde kluizen: activiteit leesbaar voor beheerders | | |
| #94 | Bijlagen bij items van een gedeelde kluis, ook bij delen | 0031 | |
| #93 | Gedeelde kluizen: wachtende leden in één klik bevestigen | | |
| #92 | Wachtzin-generator (EFF-woordenlijst) en `BACKLOG.md` | | |
| #91 | Gedeelde kluizen deel 3: beheren en gebruiken in de webkluis | | |
| #90 | Gedeelde kluizen deel 2: items vanuit de Bitwarden-apps | 0030 | |
| #89 | Gedeelde kluizen deel 1: organisaties, sleutel per lid, collecties per team | 0029 | |
| #88 | Overal afmelden; logout-tokens maar één keer bruikbaar | 0028 | |
| #87 | Runbook "LDAP-login lukt niet meer" ([docs/runbook-ldap-login.md](docs/runbook-ldap-login.md)) | | |
| #86 | `doctor --json` en `/api/v1/health/details` voor ClusterForge | | |
| #85 | Webapp laadt pagina's pas als je ze opent | | Eén keer herladen in een tabblad dat open stond |
| #84 | `X-Forwarded-Proto` enkel van een vertrouwde proxy | | nginx-config (ClusterForge zet ze) |
| #83 | Frontendtests en lint in CI | | |
| #82 | Kluis activeren enkel met een geverifieerd e-mailadres | | |
| #81 | Automatische login: "iedereen" en vreemde redirect-URI's enkel voor instantiebeheerders | | |
| #80 | Uitsluitingstellers atomair | | |
| #79 | `/health/ready` meldt of het schema bij is | | |
| #78 | Wachtwoorden roteren via de API van NPM, Proxmox en OPNsense | | |
| #77 | Noodkit: versleutelde export voor USB en een blad om af te drukken | | |
| #76 | Wachtwoordgezondheid: zwak, dubbel, gelekt (HIBP) | | |
| #75 | MFA verplicht op de LDAP-outpost | 0027 | |
| #74 | VaultX Invuller 0.2.0: Authentik-login invullen op LDAP-apps (ESSO) | | Extensie bijwerken |
| #73 | Taken zoals Obsidian Tasks in de notities ([docs/notes.md](docs/notes.md)) | | |
| #72 | SSO-inventaris voor alle apps | | |
| #71 | Lege catalogus in één stap vullen vanuit NPM | | |
| #70 | API-sleutels: vervaldatum verplicht, ongebruikte sleutels gemarkeerd | | Oude sleutels zonder vervaldatum nakijken |
| #69 | Plain http op het IP doorsturen naar de https-domeinnaam | | `?lokaal=1` blijft noodtoegang |
| #68 | Loginpagina op het IP: knop naar Authentik, authenticator-app als tweede stap | 0026 | |
| #67 | `python -m app.cli doctor` | | |
| #66 | Toegang aanvragen en tijdelijke toegang | 0025 | |
| #65 | Mijn apps: startpagina per gebruiker | | |
| #64 | Inloggen via een header op hosts achter Authentik ([docs/header-login.md](docs/header-login.md)) | | |
| #63 | Authentik-gebeurtenissen op het dashboard | | |
| #62 | Let's Encrypt bij App publiceren, waarschuwing voor certificaten die verlopen | 0024 | |
| #61 | Teams en organisaties naar Authentik-groepen ([docs/teams-authentik.md](docs/teams-authentik.md)) | | |
| #60 | Netwerkwissel-assistent voor NPM ([docs/netwerkwissel.md](docs/netwerkwissel.md)) | | |
| #59 | Bewaking van de apps achter NPM: bereikbaarheid en drift | 0023 | |
| #58 | Toegangsoverzicht "wie kan waar in" | | |
| #57 | Nachtelijke config-back-up van NPM en Authentik ([docs/config-export.md](docs/config-export.md)) | 0022 | |
| #56 | Bewaking van de LDAP-outpost | 0021 | |
| #55 | SSO per app terugdraaien, runbook "Authentik plat" | | |
| #54 | Van buitenaf enkel Authentik, wachtwoord alleen op het LAN ([docs/lan-login.md](docs/lan-login.md)) | | IP van NPM in `set_real_ip_from` |
| #53 | Inloggen in VaultX via LDAP, met groepensync | | OIDC-provider op *hashed ID* als subject |
| #52 | LDAP-outpost van Authentik opzetten vanuit VaultX ([docs/ldap-outpost.md](docs/ldap-outpost.md)) | 0020 | |
| #51 | SSO-migratiepagina met break-glass account in de kluis ([docs/sso-migratie.md](docs/sso-migratie.md)) | 0019 | |

Test per PR: zie de mergelijst in de projectbestanden (`vaultx/sso-migratie/mergelijst.md`).

## Op main

| PR | Datum | Wat | Migratie |
|----|-------|-----|----------|
| #50 | 29/11 | Dependabot-bundel: nieuwe versies van acties en pakketten | |
| #48 | 29/11 | Invuller M4: inzicht, statistieken, `docs/invuller.md` | 0018 |
| #45 | 24/11 | Invuller M3: kluis openen via Authentik op een vertrouwd apparaat | 0017 |
| #46 | 24/11 | Accountherstel met tijdelijk wachtwoord via de CLI | 0016_herstel |
| #47 | 24/11 | Vorige versies van items, strikte controle op verouderde wijzigingen | 0016_itemversies |
| #44 | 22/11 | NPM volledig beheren vanuit VaultX ([docs/npm-beheer.md](docs/npm-beheer.md)) | 0015 |
| #42 | 22/11 | Invuller M2: extensie "VaultX Invuller" | |
| #41 | 17/11 | Invuller M1: automatisch doorsturen naar Authentik | |
| #39 | 16/11 | Lees-API voor het dashboard ([docs/dashboard-api.md](docs/dashboard-api.md)) | |
| #24-#33 | oktober | Fase 8-10: wachtwoordlogin, Bitwarden-pariteit, webkluis, Linkwarden, https, YubiKey | |
| #1-#9 | 17/10 | Fase 1-7: NPM, Bitwarden-compatibiliteit, Authentik, automatische login, notities | |
