# Configs-kluis (plugin `configs-kluis`)

Een aparte, end-to-end versleutelde kluis voor **hele bestanden**: nginx-configs, `docker-compose.yml`,
`.env`-bestanden, systemd-units, scripts, txt-bestanden en templates. Geen notities (dat is
[Notities](notes.md)) en geen wachtwoorden (dat zijn kluisitems), maar bestanden in mappen en
submappen, precies zoals ze op een server staan, met versies, zoeken en syntax-kleuren.

Zoals de kluis en de notities wordt alles in je browser versleuteld met je kluissleutel. De server
bewaart enkel versleutelde tekst: geen inhoud, geen bestandsnamen en geen mapnamen.

## Openen

Menu **Configs-kluis**. De eerste keer ontgrendel je met je master password, net als bij Notities
(dezelfde sleutel: wie Notities al open heeft, ziet de configs meteen). Na 15 minuten zonder
activiteit vergrendelt de kluis vanzelf (per browser te kiezen op *Mijn kluis* > *Apps, apparaten en
beveiliging* > *Vergrendelen na inactiviteit*); **Vergrendelen** onderaan links doet het meteen.

## Mappen en bestanden

- **+ Bestand** maakt een bestand in de map die open staat. Je typt het pad met `/` voor mappen,
  bv. `nginx/sites/vaultx.conf`; een map die nog niet bestaat, komt er vanzelf.
- **+ Map** maakt een (lege) map. Mappen zonder bestanden blijven staan tot je ze weggooit.
- Klik een map aan voor haar inhoud (naam, taal, grootte, laatst gewijzigd). Nog eens klikken klapt
  ze dicht of open. Bij een map: **Hernoemen of verplaatsen…** (alles erin verhuist mee),
  **Map exporteren (zip)** en **Map naar de prullenbak**.
- Bij een bestand, menu **⋯**: **Hernoemen of verplaatsen…** (een nieuw pad, dus ook naar een andere
  map), **Kopie maken…** en **Naar de prullenbak**. Een bestand naar een map in de boom slepen
  verplaatst het ook.

### Templates

Bestanden in een map `templates` (of `template`), en bestanden met `template`, `.tpl`, `.tmpl`,
`.j2` of `.jinja` in de naam, zijn templates: bij **+ Bestand** kies je bij **Beginnen met** een
template in plaats van een leeg bestand. Vanuit een open template kan het ook: **⋯ > Nieuw bestand
uit dit template…** opent hetzelfde venster met dat template al gekozen en de invulvelden meteen in
beeld. Het voorgestelde pad laat de map `templates` en `.tpl`/`.tmpl` of het woord `template` in
de naam weg (`templates/nginx/site.conf.tpl` wordt `nginx/site.conf`). Voor elk ander bestand doet
**Kopie maken…** hetzelfde.

**Invulvelden.** Zet `{{naam}}` of `{{naam|standaard}}` in een template (spaties mogen:
`{{ domein }}`, `{{ poort | 443 }}`). Kies je dat template bij **+ Bestand**, dan vraagt het venster
een waarde per veld (de standaardwaarde staat al ingevuld) en vult de browser ze in, overal waar het
veld staat. Een leeg veld laat `{{naam}}` gewoon staan. Een naam bestaat uit letters, cijfers, `_` en
`-`; `{{ item.name }}`, `{{ .Values.x }}`, `${{ github.token }}` en `{{#each}}` (Jinja, Helm, GitHub
Actions, Handlebars) zijn dus geen invulveld. In een Jinja-bestand (`.j2`, `.jinja`) staat
*invullen* standaard uit, want daar is `{{ x | lower }}` een filter; in een ander bestand met zo'n
filter vink je het zelf uit.

## Bewerken

**Bewerken** opent de editor: een gewoon tekstvak met de kleuren eronder, zodat selecteren,
ongedaan maken (Ctrl+Z), plakken en zoeken in de pagina (Ctrl+F) werken zoals altijd.

- **Bewaren** of **Ctrl+S** bewaart. Er is bewust geen automatisch bewaren: een config bewaar je
  als ze af is, en elke bewaring wordt een versie.
- **Tab** springt in zoals het bestand al doet (tabs, of evenveel spaties als de kleinste
  inspringing), **Shift+Tab** springt terug, ook voor meerdere geselecteerde regels. **Enter** neemt
  de inspringing van de regel erboven over.
- **Esc en dan Tab** verlaat het tekstvak (toetsenbord: geen val).
- **Taal** kiest de kleuren. *Automatisch* kijkt naar de naam (`.conf` in een nginx-map of met
  `server {`-blokken is nginx, anders INI), naar bekende namen (`Dockerfile`, `.env`) en naar de
  eerste regel (`#!/bin/bash`, `#!/usr/bin/env python3`). Talen: shell, PowerShell, Python,
  JavaScript, TypeScript, JSON, YAML, INI/TOML/.env/systemd, nginx, Dockerfile, XML/HTML, SQL,
  Markdown, CSS, PHP, Go, Rust, C, C++, C#, Java en diff/patch.
- Kleuren in de editor tot 40.000 tekens, in de weergave tot 200.000 tekens; grotere bestanden
  tonen gewone tekst.

Ga je weg met niet-bewaarde wijzigingen, dan vraagt VaultX eerst of ze weg mogen. Vergrendelt de
kluis intussen (of herlaad je de pagina), dan blijven ze **versleuteld in dit tabblad** bewaard: na
het ontgrendelen staat bovenaan *Niet-bewaarde wijzigingen aan …* met **Verder bewerken** en
**Weggooien**. Sluit je het tabblad, dan zijn ze weg.

## Zoeken

Het zoekveld (of **Ctrl+K**) zoekt in de namen en de inhoud van alle bestanden, zonder onderscheid
tussen hoofd- en kleine letters. Per bestand zie je tot vijf regels met hun regelnummer; een klik
opent het bestand op die regel en markeert ze. Een klik op een regelnummer markeert die regel.

**Snelkiezer (Ctrl+O**, of ⋯ > *Bestand openen…*): typ een stuk van de naam of het pad en druk
Enter. Zonder zoekterm staan de recent geopende bestanden bovenaan (op dit toestel, nieuwste eerst,
het open bestand niet: Ctrl+O en Enter springt terug naar het vorige), daarna de rest, laatst
gewijzigd eerst. De browser bewaart daarvoor enkel de id's van de laatste 30 (localStorage
`vaultx.configs.recent`), nooit paden of inhoud. Pijltjes kiezen; een schermlezer leest de keuze voor.

## Versies

Elke bewaring houdt de vorige versie bij, de laatste **50** per bestand; ook hernoemen en verplaatsen
maken een versie. **Versies** toont ze, nieuwste eerst:

- **Wijzigingen in deze versie**: wat die bewaring veranderde ten opzichte van de versie ervoor
  (rood weg, groen erbij, met regelnummers en drie regels context).
- **Verschil met nu**: wat er sindsdien veranderde.
- **Vergelijk met…** (vanaf drie versies): kies in de keuzelijst een tweede versie, de huidige of
  een andere bewaarde. Het verschil loopt altijd van de oudste naar de nieuwste van de twee. De
  keuze blijft staan als je links een andere versie aanklikt, zodat je meerdere versies na elkaar
  met dezelfde kunt vergelijken.
- **Volledige tekst**: de versie zelf, met kleuren.
- **Deze versie terugzetten** maakt van die inhoud een nieuwe versie; de huidige blijft in de lijst
  staan, er gaat dus niets verloren.

## Twee bestanden vergelijken

**⋯ > Vergelijk met ander bestand…** (vanaf twee bestanden) opent de snelkiezer zonder het huidige
bestand; kies het andere en druk Enter. Je ziet het verschil tussen beide, bv. de nginx-config van
twee hosts: rood staat enkel in het eerste, groen enkel in het tweede. **Omwisselen** draait de
richting om, **<naam> openen** opent het andere bestand. Lange regels lopen door op de volgende
regel. De vergelijking gebeurt in je browser, de server ziet ze niet.

## Op twee toestellen tegelijk

Elke bewaring vertelt de server op welke versie ze gebaseerd is. Heeft een ander tabblad of toestel
het bestand intussen bewaard, dan bewaart VaultX niets en zie je *Dit bestand werd intussen elders
bewaard*, met:

- **Verschil bekijken**: de versie op de server (rood) tegenover jouw wijzigingen (groen);
- **Toch mijn versie bewaren**: jouw versie wordt de nieuwste, de andere blijft bij de versies;
- **Mijn wijzigingen weggooien**: de versie van de server in de editor.

Kom je na minstens 30 seconden terug naar het tabblad, dan haalt de pagina op wat er intussen
veranderde.

## Importeren en exporteren

Menu **⋯** naast *+ Map*:

- **Bestanden importeren…**, **Map importeren…** (met alle submappen) of **Zip importeren…**. Alles
  komt in de map die open staat. Verborgen bestanden zoals `.env` en `.htaccess` komen mee.
- Je ziet eerst wat er gebeurt: nieuwe bestanden, bestaande bestanden met een andere inhoud (die
  worden **bijgewerkt**, met de vorige versie in de geschiedenis) en wat niet meekomt. Zo importeer
  je dezelfde map gewoon opnieuw nadat er op de server iets veranderde. Onder **Verschil per bestand
  bekijken** klap je elk bij te werken bestand open: de gewijzigde regels (rood weg, groen nieuw),
  nog voor je op *Importeren* klikt.
- Niet geïmporteerd: binaire bestanden (afbeeldingen, archieven ...), bestanden groter dan 512 KiB
  en dubbels. Stil overgeslagen: `.git`, `node_modules`, `__MACOSX`, `.DS_Store` en `Thumbs.db`.
- **Alles exporteren (zip)**, of bij een map **Map exporteren (zip)**: dezelfde mappen, scripts die
  met `#!` beginnen zijn uitvoerbaar (755), de rest 644, lege mappen komen mee.
- Bij een bestand: **Downloaden** (het bestand zelf) en **Kopiëren** (naar het klembord).

Een map van een server in de kluis zetten, en terug:

```bash
ssh root@proxy 'cd /etc && zip -qr - nginx' > nginx.zip      # daarna: Zip importeren…
unzip -o nginx-2026-12-08.zip -d /tmp/terug && ls -l /tmp/terug   # na Map exporteren (zip)
```

## Grenzen

| Wat | Grens | Waarom |
|---|---|---|
| Eén bestand | 512 KiB tekst | Versleuteld blijft één aanvraag onder de 1 MiB die nginx standaard toelaat: geen nginx- of ClusterForge-aanpassing nodig |
| Versies per bestand | 50 | De oudste valt weg |
| Import per aanvraag | 200 bestanden en ~900 kB | De pagina splitst grote imports vanzelf in pakjes |
| Zip | 200 MiB uitgepakt | In de browser |

Alleen je eigen bestanden: delen met anderen (zoals een gedeelde kluis) kan nog niet, en de
Bitwarden-apps zien de configs niet (het is geen Bitwarden-itemsoort).

## Wat de server ziet

Per bestand één EncString (type 2: AES-256-CBC met HMAC-SHA256, met de user key van je kluis) met
het pad, de taal en de inhoud samen, plus het id van het bestand. Dat id zit ook in de versleutelde
inhoud: de server kan twee bestanden dus niet ongemerkt omwisselen. Verder enkel een revisienummer
en tijdstippen.

- Paden komen niet in de adresbalk (enkel het id van een bestand), dus ook niet in de logs van
  nginx of in de geschiedenis van je browser.
- De auditlog krijgt `vault.config.create`, `.import` (met het aantal, per pakje van hoogstens
  200), `.trash`, `.restore` en `.delete`, zonder pad of inhoud. Bewaren zelf staat niet in de
  auditlog.
- **Exporteren en importeren** staan ook in de auditlog, met enkel aantallen: `vault.config.export`
  (`count` bestanden, `scope` *alles* of *map*) en na een import `vault.config.import.done`
  (`created`, `updated`, `unchanged`, `skipped`). Zo zie je wanneer iemand de hele Configs-kluis
  exporteerde. Een export gebeurt helemaal in de browser; de browser meldt ze achteraf, zoals
  Bitwarden een kluis-export meldt. Lukt dat melden niet, dan gaat de export gewoon door. Zie ook
  [Auditlog](audit.md#exports-en-imports-van-je-gegevens) (noodkit en notities doen hetzelfde).
- **Sync met media** neemt de configs mee in de versleutelde snapshot (de viewer op media toont
  ze onder *Configs*, om te kopiëren of te downloaden), `verify-backup` telt ze.
- **Kluis leegmaken** (*Mijn kluis* > *Apps, apparaten en beveiliging*) wist ook alle configs.

## API

Voor de webinterface (sessie of Authentik-token); de inhoud is altijd een EncString.

| Methode en pad | Wat |
|---|---|
| `GET /api/v1/me/configs` | Alle bestanden en mappen, ook in de prullenbak |
| `GET /api/v1/me/configs/usage` | Aantal, totale grootte en de grenzen |
| `POST /api/v1/me/configs` | Aanmaken: `{id, content}` (het id kiest de client) |
| `POST /api/v1/me/configs/import` | Tot 200 tegelijk: `{files: [{id, content}]}` |
| `POST /api/v1/me/configs/report` | Export of import melden voor de auditlog: `{event: "export", files, whole}` of `{event: "import", files, updated, unchanged, skipped}` (enkel aantallen) |
| `PUT /api/v1/me/configs/{id}` | Bewaren: `{content, base_revision}`; 409 met `current` als iemand anders intussen bewaarde |
| `POST /api/v1/me/configs/{id}/trash` en `/restore` | Prullenbak in en uit |
| `DELETE /api/v1/me/configs/{id}` | Definitief, met alle versies |
| `GET /api/v1/me/configs/{id}/versions` | Vorige versies, nieuwste eerst |

## Plugin uit

*Instellingen* > *Plugins* > **Configs-kluis** uit: het menu verdwijnt en de API antwoordt 404. De
versleutelde bestanden blijven in de database (en in back-ups); zet je de plugin weer aan, dan is
alles terug.
