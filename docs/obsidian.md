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
  toestel dezelfde plugins krijgt. Nooit: de werkruimte (`workspace.json`) en VaultX Sync zelf.
- Alles is end-to-end versleuteld met de user key van je kluis, in hetzelfde formaat als de
  webinterface. De server ziet geen titels, tekst of bestandsnamen.

## Installeren

1. Download de plugin uit VaultX zelf: *Notities* > ⋯ > *Obsidian (VaultX Sync)…* > `main.js` en
   `manifest.json`. De plugin wordt mee gebouwd met de webinterface (`frontend/vite.config.ts`) en
   staat op `/obsidian/vaultx-sync/`. Zelf bouwen kan ook: `cd obsidian-plugin && npm ci && npm run build`.
2. Zet `main.js` en `manifest.json` in `<je kluis>/.obsidian/plugins/vaultx-sync/`.
3. Obsidian > Instellingen > Community-plugins > *VaultX Sync* aanzetten.
4. Instellingen van VaultX Sync: server (bv. `https://vaultx.jbogaert.be`, of thuis
   `https://192.168.115.160`) en je e-mailadres.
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
- Bestanden groter dan 25 MB worden overgeslagen (melding).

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
  wacht dan en probeert opnieuw (een grote eerste sync duurt dan wat langer). *Je toestellen* toont
  een melding "te veel aanvragen" als het de laatste 24 uur gebeurde; de webinterface heeft geen limiet.
  De dialoog noemt de limiet; `doctor` meldt (als info) hoeveel toestellen er de laatste 24 uur tegenaan liepen.

## Voor ontwikkelaars

- `src/engine.ts`: de synchronisatie zonder Obsidian (unit-tests in `src/engine.test.ts`).
- `src/api.ts`: inloggen (`/identity/connect/token`, client `desktop`) en de notitie-API
  `/api/v1/me/notes`, die naast de websessie ook een VaultX-access-token aanvaardt.
- `e2e/obsidian_sync_e2e.py`: twee toestellen tegen een echte VaultX.
