# Obsidian met VaultX (VaultX Sync)

Wil je **alle Obsidian-plugins** (Dataview, Tasks, Excalidraw, Kanban, Templater, Calendar, …)
op je VaultX-notities gebruiken, dan gebruik je Obsidian zelf als editor en VaultX als
versleutelde opslag. De Obsidian-plugin **VaultX Sync** (map `obsidian-plugin/`) synchroniseert
een Obsidian-kluis met de notities in VaultX, op desktop en mobiel.

- `.md` en `.canvas` worden VaultX-notities (titel = bestandsnaam, map = pad, inhoud = de hele
  tekst met frontmatter). Je ziet ze ook in VaultX > *Notities*, met links, backlinks, grafiek
  en geschiedenis.
- Alle andere bestanden (afbeeldingen, pdf's, `.excalidraw`, …) worden bijlagen met hun pad
  als naam.
- Optioneel ook `.obsidian` (thema's, community-plugins en hun instellingen), zodat een nieuw
  toestel dezelfde plugins krijgt. Nooit: de werkruimte (`workspace.json`) en VaultX Sync zelf. Zo
  krijgt ook de webinterface de instellingen van *Daily notes* (`.obsidian/daily-notes.json`): **Vandaag**
  in VaultX maakt dan dezelfde dagnotitie als Obsidian, zie [notes.md](notes.md#dagnotitie).
- Alles is end-to-end versleuteld met de user key van je kluis, in hetzelfde formaat als de
  webinterface. De server ziet geen titels, tekst of bestandsnamen.

## Installeren

1. Download de plugin uit VaultX zelf: *Notities* > ⋯ > *Obsidian (VaultX Sync)…* > `main.js` en
   `manifest.json`. De plugin wordt mee gebouwd met de webinterface (`frontend/vite.config.ts`) en
   staat op `/obsidian/vaultx-sync/`. Zelf bouwen kan ook: `cd obsidian-plugin && npm ci && npm run build`.
2. Zet `main.js` en `manifest.json` in `<je kluis>/.obsidian/plugins/vaultx-sync/`.
3. Obsidian > Instellingen > Community-plugins > *VaultX Sync* aanzetten.
4. Instellingen van VaultX Sync: server (bv. `https://vaultx.example.com`, of thuis
   `https://192.168.1.160`) en je e-mailadres.
5. Ontgrendelen met je master password (en de code van je authenticator-app als je kluis
   tweestapsverificatie heeft; het toestel wordt daarna 30 dagen onthouden).

Je kluis moet geactiveerd zijn (VaultX > *Mijn kluis*). Het toestel verschijnt bij je
apparaten als "Obsidian (<naam van de kluis>)" en kan je daar afmelden.

### Versie per toestel

Vanaf VaultX Sync 0.2.0 stuurt de plugin zijn versie mee (header `X-VaultX-Sync-Version`).
*Notities* > ⋯ > *Obsidian (VaultX Sync)…* > *Je toestellen* toont per toestel de versie, wanneer
het laatst synchroniseerde en of er een nieuwere versie klaarstaat (dan: de twee bestanden opnieuw
downloaden en vervangen). Afgemelde toestellen staan er niet bij. API:
`GET /api/v1/me/notes/sync-devices` (enkel met de plugin *Obsidian (VaultX Sync)* aan).

## Zonder plugin: een gewone map (vaultx-notes)

Wil je geen plugin in Obsidian, of je notities ook in een andere editor, dan houdt het commando
**vaultx-notes** een gewone map met Markdown-bestanden gelijk met VaultX. De echte Obsidian-app
opent die map rechtstreeks als kluis (*Map openen als kluis*): `[[wikilinks]]`, tags,
frontmatter, `.canvas` en bijlagen staan er zoals in VaultX. Zelfde engine, versleuteling en
regels als de plugin; het hoort bij de plugin *Obsidian (VaultX Sync)* van VaultX.

1. Download `vaultx-notes.mjs`: *Notities* > ⋯ > *Obsidian (VaultX Sync)…* (staat op
   `/obsidian/vaultx-sync/vaultx-notes.mjs`), of bouw het: `cd obsidian-plugin && npm ci && npm run build`.
   Nodig: Node.js 20 of nieuwer.
2. `node vaultx-notes.mjs sync ~/Notities --server https://vaultx.example.com --email <jij>`.
   De map wordt gemaakt als ze nog niet bestaat. Het vraagt je master password (en de code van
   je authenticator-app; daarna onthoudt VaultX het toestel 30 dagen).
3. Daarna volstaat `node vaultx-notes.mjs sync ~/Notities`: server, e-mailadres en de syncstand
   onthoudt het per map.

**Nakijken en bijwerken.** Bij elke download (`main.js`, `manifest.json`, `vaultx-notes.mjs`) toont
het venster de **SHA-256**; vergelijk met `sha256sum vaultx-notes.mjs` (macOS `shasum -a 256`,
Windows `Get-FileHash`). De build zet die waarden in `/obsidian/vaultx-sync/versie.json`. Heeft je
VaultX een nieuwere vaultx-notes, dan zegt het commando dat na het synchroniseren (met `--watch`
elke dag), met de download en de sha256. `node vaultx-notes.mjs --version --server <url>` toont de
versie en of die server een nieuwere heeft; zonder antwoord binnen 5 s gaat alles gewoon door.

| Optie | Wat |
|-------|-----|
| `--watch` | blijft lopen: 10 seconden na een wijziging en elke `--interval` minuten (standaard 5); stoppen met Ctrl+C |
| `--config` / `--no-config` | ook `.obsidian` (thema's, plugins en hun instellingen) synchroniseren; standaard niet |
| `--passwordenv <naam>`, `--passwordfile <pad>` | master password uit een omgevingsvariabele of bestand, voor een timer of cron (de tweede stap moet dan al onthouden zijn) |
| `--max-mb <n>` | grootste bijlage (standaard 25) |
| `logout <map>` | vergeet wat dit toestel over de map weet; meld het toestel ook af in *Je toestellen* |

- Zonder Obsidian merkt vaultx-notes een **hernoeming** aan de inhoud: een notitie die verdween
  terwijl er een met precies dezelfde inhoud bijkwam, is dezelfde VaultX-notitie (de geschiedenis
  blijft). Hernoemd én gewijzigd tussen twee syncs: dan weg en nieuw (de oude staat in de
  prullenbak van VaultX).
- **Verwijderen** vanuit VaultX gaat naar `.trash/` in de map (zoals Obsidian), nooit hard weg.
  Verborgen mappen (`.git`, `.trash`) en symbolische links slaat het over; niets komt buiten de map.
- Op schijf, in `~/.config/vaultx-notes/` (Windows: `%APPDATA%\vaultx-notes`, of
  `VAULTX_NOTES_CONFIG`), enkel voor jou leesbaar: server, e-mailadres, apparaat-id, het
  "onthoud dit toestel"-token en de syncstand (paden en hashes). Nooit het master password, de
  user key of een access- of refresh-token. Eén sync tegelijk per map.
- In VaultX verschijnt het toestel als "vaultx-notes (<computernaam>)" bij *Je toestellen*, met
  versie `<versie>-cli`.
- Een self-signed certificaat (thuis op het IP-adres): geef de CA mee met
  `NODE_EXTRA_CA_CERTS=/pad/naar/ca.pem`; vaultx-notes zet de controle nooit uit.

### Exporteren als Obsidian-kluis (zip)

*Notities* > ⋯ > *Exporteren als Obsidian-kluis (zip)*: alle notities als `.md`/`.canvas` in hun
mappen, de bijlagen en `.obsidian/app.json` met basisinstellingen ([[wikilinks]], kortste pad,
links bijwerken bij hernoemen, een enkele Enter is een nieuwe regel zoals in VaultX). Uitpakken en
in Obsidian *Map openen als kluis*. De zip is **niet versleuteld**.

## Hoe synchroniseert het

- Elke 5 minuten (instelbaar) en 10 seconden na een wijziging; of met het commando
  *VaultX Sync: Nu synchroniseren* / het pictogram in de zijbalk.
- **Conflict** (dezelfde notitie op twee plaatsen gewijzigd): de versie uit VaultX komt op het
  pad, jouw lokale versie wordt `<naam> (conflict JJJJ-MM-DD).md` en gaat ook naar VaultX. Er
  gaat nooit stil iets verloren.
- **Verwijderen** in Obsidian zet de notitie in VaultX in de prullenbak (terug te zetten).
  Verwijderen in VaultX gooit het bestand in Obsidian in de prullenbak. Is het ondertussen aan de
  andere kant gewijzigd, dan blijft het bestaan.
- **Hernoemen** in Obsidian hernoemt dezelfde VaultX-notitie (de geschiedenis blijft); hernoemen in
  VaultX hernoemt het bestand.
- **Na een [sleutelrotatie](sleutelrotatie.md)** (0.2.3) is VaultX Sync afgemeld: Obsidian meldt
  "je bent afgemeld (…). Ontgrendel opnieuw"; ontgrendelen meldt opnieuw aan met de nieuwe sleutel.
  Elke notitie heeft dan een nieuwe revisie, maar dezelfde inhoud: VaultX Sync schrijft daarvoor geen
  bestanden opnieuw en maakt geen conflictkopie. Wat je intussen in Obsidian wijzigde, gaat gewoon naar
  VaultX. Hetzelfde geldt als je in VaultX enkel *vastpinnen* wijzigt.
- **Enkel wat veranderde** (0.2.4): de eerste sync na het ontgrendelen haalt alle notities op, daarna
  vraagt VaultX Sync enkel wat sinds de vorige sync veranderde (en wat definitief weg is), en
  ontsleutelt het geen notities of bestandsnamen die het al kent. De lijst met bijlagen komt enkel
  opnieuw als er iets veranderde (ETag). Wat VaultX Sync zo onthoudt, staat enkel in het geheugen:
  weg bij vergrendelen of herstarten, nooit in `data.json`. Met een VaultX van vóór deze versie (zonder
  `/changes`) haalt de plugin zoals vroeger telkens alles op. De API staat in [notes.md](notes.md#api).
- Bestanden groter dan 25 MB worden overgeslagen (melding).
- `.base`-bestanden (Obsidian Bases) gaan mee als bijlage. VaultX toont ze als tabel waar een notitie
  ze insluit (`![[Boeken.base]]`), met de plugin *Obsidian Bases*: zie [notes.md](notes.md#obsidian-bases).
- Borden van de Kanban-plugin zijn gewone notities. VaultX toont ze als bord en schrijft dezelfde
  Markdown terug, met de plugin *Obsidian Kanban*: zie [notes.md](notes.md#obsidian-kanban).
- Tekeningen van Excalidraw (`.excalidraw.md`) zijn gewone notities, de oudere `.excalidraw` en de
  exports (`.svg`, `.png`) bijlagen. VaultX toont ze als tekening, alleen lezen, met de plugin
  *Obsidian Excalidraw*: zie [notes.md](notes.md#obsidian-excalidraw).

## Veiligheid

- Het master password verlaat je toestel niet; enkel de afgeleide hash gaat naar VaultX, zoals
  bij de Bitwarden-apps. Inloggen volgt dezelfde regels (tweede stap, blokkering na mislukte
  pogingen, van buitenaf altijd een tweede stap).
- De user key staat enkel in het geheugen zolang Obsidian open is: na een herstart ontgrendel je
  opnieuw. Op schijf (`data.json` van de plugin) staan enkel een refresh-token, het
  "onthoud dit toestel"-token en de syncstand (paden en hashes, geen inhoud).
- De Obsidian-kluis zelf staat **onversleuteld** op je toestel, zoals altijd bij Obsidian.
  Gebruik schijfversleuteling op je laptop en telefoon.
- Met *Afmelden* in de instellingen van de plugin, of door het apparaat in VaultX af te melden,
  stopt de toegang meteen.
- **Limiet per toestel**: hoogstens 600 aanvragen per minuut per toestel
  (`VAULTX_NOTES_SYNC_RATE_PER_MINUTE`, 0 = geen limiet), zodat een verkeerd ingestelde plugin de
  server niet overspoelt. Daarboven antwoordt VaultX `429` met `Retry-After`; VaultX Sync 0.2.1
  (en `vaultx-notes`) wacht dan zo lang als gevraagd, hoogstens een minuut per keer en vijf keer per
  aanvraag, en gaat verder (een grote eerste sync duurt dan wat langer). Vanaf 0.2.2 zie je dat het
  wacht: in Obsidian één melding per sync ("te veel aanvragen van dit toestel, VaultX Sync wacht
  12 s") en *VaultX: wacht 12 s (limiet)* in de statusbalk; `vaultx-notes` schrijft per wachttijd een
  regel (`… 12 s wachten (poging 1 van 5)…`). *Je toestellen* toont
  een melding "te veel aanvragen" als het de laatste 24 uur gebeurde; de webinterface heeft geen limiet.
  De dialoog noemt de limiet; `doctor` meldt (als info) hoeveel toestellen er de laatste 24 uur tegenaan liepen.

## Voor ontwikkelaars

- `src/engine.ts`: de synchronisatie zonder Obsidian (unit-tests in `src/engine.test.ts`).
- `e2e/obsidian_sync_e2e.py` (repo-root) draait `e2e/sync.ts` (twee toestellen), `vaultx-notes` en
  `e2e/limiet.ts` tegen een echte VaultX. Dat laatste start een tweede VaultX met een limiet van 10
  per minuut: het toestel gebruikt die eerst op, daarna moet een volledige sync in een lege map toch
  afgerond raken (429, wachten op `Retry-After`, verder) en toont *Je toestellen* de melding. Die stap
  duurt ongeveer een minuut.
- `src/api.ts`: inloggen (`/identity/connect/token`, client `desktop`) en de notitie-API
  `/api/v1/me/notes`, die naast de websessie ook een VaultX-access-token aanvaardt.
- `src/cli.ts`, `src/nodefs.ts`, `src/vaultx-notes.ts`: het commando vaultx-notes (een map op
  schijf als `LocalFs`, wat het per map onthoudt, de lock). Gebouwd door `esbuild.config.mjs` naar
  `vaultx-notes.mjs` en door `frontend/vite.config.ts` naar `/obsidian/vaultx-sync/vaultx-notes.mjs`.
- `e2e/obsidian_sync_e2e.py`: twee toestellen tegen een echte VaultX, daarna twee mappen met
  vaultx-notes (hernoemen, verwijderen, conflict, `--watch`, wat er op schijf staat).
