# Notities (zoals Obsidian)

"Notities" in het menu is een Markdown-kennisbank in je persoonlijke kluis, met
de functies die je van Obsidian kent. Alles is end-to-end versleuteld met de
sleutel van je kluis.

## Versleuteling

- Je kluis moet geactiveerd zijn (Mijn kluis). Notities openen vraagt je master
  password; de browser leidt er je master key uit af, bewijst het wachtwoord aan
  VaultX met dezelfde afgeleide hash als een Bitwarden-app
  (`POST /api/v1/me/vault/unlock`) en krijgt dan de versleutelde user key terug,
  die hij zelf uitpakt. Mislukte pogingen tellen mee met die van de apps: na 10
  fouten is de kluis 15 minuten vergrendeld (`VAULTX_VAULT_MAX_FAILED_LOGINS`,
  `VAULTX_VAULT_LOCKOUT_MINUTES`). Elke poging staat in de auditlog
  (`vault.unlock`).
- De user key blijft enkel in het geheugen van het tabblad, als niet-exporteerbare
  WebCrypto-sleutel. Herladen, "Vergrendelen" of 15 minuten niets doen gooit hem
  weg.
- Per notitie versleutelt de browser titel, map, tekst en bladwijzer samen
  (EncString type 2: AES-256-CBC met HMAC-SHA256, hetzelfde formaat als de
  Bitwarden-items). De server bewaart enkel die blob, een revisienummer en
  tijdstempels. Links, tags, zoeken en de grafiek rekent de browser uit.
- De browser kiest het id van een nieuwe notitie zelf en versleutelt het mee. Geeft
  de server bij een id de inhoud van een andere notitie terug, dan weigert de
  browser die ("konden niet ontsleuteld worden"). Notities van voor deze controle
  krijgen het id bij de eerstvolgende wijziging. Een oudere versie van dezelfde
  notitie terugzetten kan een kwaadwillige server nog wel.
- Bijlagen versleutelt de browser met dezelfde sleutel, in het formaat dat
  Bitwarden voor bijlagen gebruikt (één byte type 2, IV, MAC, ciphertext); de
  bestandsnaam is een aparte EncString. De server kent enkel de grootte.
- Bitwarden-apps zien de notities niet; het zijn geen kluisitems.
- Kluis verwijderen (Mijn kluis) verwijdert ook alle notities en bijlagen.

## Wat je kan

| Functie | Hoe |
| --- | --- |
| Links | `[[Titel]]`, `[[Map/Titel]]`, `[[Titel#Kop]]`, `[[Titel\|eigen tekst]]`. Een link naar een notitie die nog niet bestaat, maakt haar aan bij een klik. `[[` in de editor geeft suggesties. |
| Ingesloten notitie | `![[Titel]]` of `![[Titel#Kop]]` (twee niveaus diep) |
| Blokverwijzing | Zet ` ^id` achter een alinea of lijstitem (of `^id` op een eigen regel na een tabel of citaat), zoals in Obsidian. `[[Titel#^id]]` springt ernaartoe, `![[Titel#^id]]` sluit enkel dat blok in. Het ID zelf zie je niet in de weergave. |
| Bijlagen | Plak (Ctrl+V) of sleep een afbeelding of bestand in de editor, of gebruik "Bijlage" in de werkbalk. Dat zet `![[naam.png]]` in de tekst. Afbeeldingen worden getoond, andere bestanden worden een 📎-link die ontsleutelt en downloadt. `![[foto.png\|300]]` zet de breedte, `![](foto.png)` werkt ook. Het tabblad "Bijlagen" links toont alles met gebruik en opslag; *Opruimen…* toont wat geen notitie gebruikt ([Bijlagen opruimen](#bijlagen-opruimen)). |
| Canvas | Menu ⋯ → "Nieuw canvas": een oneindig bord met tekstkaarten (Markdown), notities, bijlagen, weblinks en groepen. Dubbelklik maakt een kaart, sleep vanaf een bolletje op de rand om te verbinden (dubbelklik op een pijl voor een label), kleuren, Ctrl+Z, Ctrl+scroll zoomt. Formaat is JSON Canvas van Obsidian: `.canvas`-bestanden importeren en exporteren gaat gewoon. Notities op een canvas krijgen het canvas als backlink. |
| Catalogus-app | `[[app:Grafana]]` linkt naar de app in de VaultX-catalogus |
| Backlinks | Rechts: wie naar deze notitie linkt, met de regel errond, en niet-gelinkte vermeldingen met "Link maken" |
| Hernoemen | Een titel wijzigen past `[[links]]` in andere notities automatisch aan |
| Tags | `#tag`, geneste tags `#infra/proxmox`, of `tags: [a, b]` in de eigenschappen. Klik op een tag om te zoeken. |
| Eigenschappen | YAML-frontmatter tussen `---`-regels, met een veld per eigenschap (zie [Eigenschappen](#eigenschappen)); `aliases` telt mee voor links |
| Opmaak | GitHub-Markdown (tabellen, ~~doorhalen~~, taken), `==markeren==`, `%%commentaar%%`, callouts `> [!note]`, `> [!warning]-` (dichtgeklapt), voetnoten `[^1]`, wiskunde `$E=mc^2$` en `$$…$$` (KaTeX, als MathML), Mermaid-diagrammen in een ` ```mermaid `-blok, code-kleuren met een kopieerknop. Inline voetnoten `tekst^[uitleg]`. Een enkel regeleinde blijft een regeleinde, zoals in Obsidian. |
| Taken | `- [ ] taak`; afvinken kan in de leesweergave. Datums, prioriteit en herhaling zoals de Obsidian-plugin Tasks, zie [Taken](#taken). Statussen `[/]` (bezig) en `[-]` (geannuleerd) worden getoond; afvinken kan enkel bij `[ ]` en `[x]`. |
| Geheim | `\|\|pincode\|\|` blijft wazig tot je erop klikt (handig bij schermdelen) |
| Zoeken | Links boven: woorden, `"exacte zin"`, `#tag`, `map:Runbooks`, `-uitsluiten` |
| Snelkiezer | Ctrl+O of Ctrl+K: notitie openen of aanmaken. Zonder zoekterm staan de recent geopende notities bovenaan (per toestel, nieuwste eerst, de open notitie niet: Ctrl+O en Enter springt terug naar de vorige), daarna de rest. De browser bewaart daarvoor enkel de id's van de laatste 30, nooit titels of inhoud. Pijltjes kiezen, Enter opent; een schermlezer leest de gekozen notitie voor (combobox met lijst). |
| Commandopalet | Ctrl+P (of ⋯ > *Commandopalet*), zoals het kernplugin *Command palette* van Obsidian: alle acties in één lijst, op naam te zoeken (alle woorden tellen, in elke volgorde). Nieuwe notitie, canvas of bord, Vandaag, weergave wisselen, bladwijzer, geschiedenis, publiceren, zoeken en vervangen, een sjabloon invoegen, link kopiëren, importeren, exporteren, vergrendelen, ... Enkel wat nu kan staat erin. Recent gebruikte commando's staan bovenaan; de browser bewaart daarvoor enkel hun id's (zoals `note:new`), nooit titels. |
| Zoeken en vervangen | In de editor Ctrl+F (zoeken) of Ctrl+H (vervangen), zoals in Obsidian. Alle treffers krijgen een markering, de huidige een andere kleur; Enter en Shift+Enter (of F3) springen verder en terug, Escape sluit en zet de cursor op de treffer. **Aa** telt hoofdletters, **W** enkel hele woorden, **.\*** maakt er een reguliere uitdrukking van (JavaScript, met `$1` en `$<naam>` in de vervanging). *Vervangen* doet de huidige treffer, *Alles vervangen* (of Ctrl+Enter) alles in één keer. *Ongedaan maken* in het paneel zet de laatste vervanging terug zolang je niets anders wijzigde (Ctrl+Z in de editor kent ze niet). |
| Selectie naar nieuwe notitie | Selecteer tekst in de editor en kies in het commandopalet *Selectie naar nieuwe notitie*, zoals *Note composer* in Obsidian: VaultX stelt de eerste kop (of regel) als titel voor, maakt de notitie in dezelfde map en zet `[[Titel]]` in de plaats van de selectie. |
| Willekeurige notitie | ⋯ > *Willekeurige notitie openen* of in het commandopalet, zoals het kernplugin *Random note*: nooit de notitie die open staat. |
| Grafiek | Alle notities en links, optioneel tags en niet-bestaande notities, of enkel rond de huidige notitie. Rechts ook een lokale grafiek. |
| Dagnotitie | "Vandaag" opent of maakt de notitie van vandaag, zoals *Daily notes* in Obsidian: map, formaat en sjabloon naar keuze. "Kalender" toont een maand met een stip bij elke dag met een dagnotitie, zoals de plugin *Calendar* (plugin `dagnotitie`, zie [Dagnotitie](#dagnotitie)) |
| Sjablonen | Notities in de map `Sjablonen`; invoegen via de werkbalk. `{{title}}`, `{{date}}`, `{{time}}` worden ingevuld. |
| Bladwijzers | ☆ bij de titel |
| Mappen | Pad bovenaan de notitie, of sleep een notitie naar een map in de boom |
| Versies | "Geschiedenis": VaultX bewaart een versie als je een notitie na minstens 10 minuten opnieuw wijzigt (max. 50 per notitie), ook versleuteld. Per versie: *Wijzigingen in deze versie* (ten opzichte van de vorige), *Verschil met nu*, *Vergelijk met…* (twee willekeurige versies, altijd van oud naar nieuw, ook een andere titel) en *Volledige tekst*; daarna *Deze versie terugzetten*. Het verschil rekent je browser uit, de server ziet enkel versleutelde tekst |
| Prullenbak | Verwijderen zet in de prullenbak (menu ⋯), terugzetten of definitief verwijderen |
| Import | Menu ⋯: losse `.md`-bestanden of een hele Obsidian-kluis (map). Andere bestanden (afbeeldingen, pdf's) worden bijlagen met hun pad als naam; `.obsidian` en verborgen mappen worden overgeslagen. |
| Export | Menu ⋯: zip met één `.md`-bestand per notitie in de mappenstructuur, plus de bijlagen. **Niet versleuteld.** De auditlog krijgt `vault.note.export` met enkel de aantallen. |
| Sneltoetsen | Ctrl+P commandopalet, Ctrl+O snelkiezer, Ctrl+F zoeken en Ctrl+H vervangen in de notitie, Ctrl+S bewaren, Ctrl+E lezen/bewerken, Ctrl+B/I vet/cursief, Tab/Shift+Tab inspringen, Enter zet lijsten voort |

De editor bewaart automatisch (na een seconde stilte). Wijzig je dezelfde notitie
in twee tabbladen, dan krijg je de keuze welke versie blijft.

Externe afbeeldingen worden niet geladen: de Content-Security-Policy van VaultX
staat dat niet toe, zodat een notitie niets naar buiten lekt. Eigen bijlagen wel.
Mermaid wordt pas geladen als een notitie een diagram bevat en tekent het als
afbeelding (een SVG in een `<img>` kan geen scripts uitvoeren of iets laden).

Bijlagen mogen standaard 25 MB per bestand zijn en samen 1 GB per gebruiker
(`VAULTX_VAULT_NOTE_FILE_MAX_MB`, `VAULTX_VAULT_NOTE_STORAGE_MB`). Ze staan
versleuteld in PostgreSQL. De meegeleverde nginx-configuratie laat voor
`/api/v1/me/notes` uploads tot 30 MB toe (de rest van de API blijft op 1 MB);
verhoog je de limiet, pas dan ook `client_max_body_size` daar aan. Werk je een
bestaande installatie bij, gebruik dan `deploy/debian/update.sh` (zie
[debian-ct.md](debian-ct.md#updaten)): dat kopieert ook de nieuwe nginx-configuratie,
anders krijgen grote notities en bijlagen een 413.

## Taken

Zoals de Obsidian-plugin **Tasks**: taken blijven gewone Markdown-regels in je notities
(dus ook in een export of in Obsidian zelf leesbaar), met de tekens van Tasks:

```markdown
- [ ] Back-up testen ⏫ 🔁 every month 🛫 2026-12-01 ⏳ 2026-12-03 📅 2026-12-05 #homelab
- [x] Certificaat vernieuwen ✅ 2026-11-30
```

| Teken | Betekenis |
| --- | --- |
| `📅` | deadline |
| `⏳` | gepland |
| `🛫` | start (tot dan staat de taak onder "Later") |
| `✅` | gedaan op (zet VaultX bij het afvinken) |
| `🔺 ⏫ 🔼 🔽 ⏬` | prioriteit hoogste, hoog, gemiddeld, laag, laagste |
| `🔁` | herhalen: `every day`, `every 2 weeks`, `every month`, `every year`, `every weekday`, met `when done` om vanaf de afvinkdatum te rekenen. Nederlands mag ook: `elke week`, `elke 3 dagen`, `elke maand na afronden`. |

- **Overzicht:** de knop *Taken* links toont alle open taken uit alle notities: te laat, vandaag,
  komende 7 dagen, later, zonder datum en wat je de laatste week afvinkte. Filteren op tekst,
  `#tag` of notitie. *Toevoegen* zet een taak onderaan de notitie `Taken` (die wordt gemaakt als
  ze niet bestaat).
- **Afvinken** (in het overzicht, in de leesweergave of in een zoekblok) schrijft in de notitie
  zelf: `[x]` en `✅` met de datum. Een herhalende taak krijgt erboven een nieuwe regel met de
  volgende datums, net als in Tasks.
- **Zoekblok:** een ` ```tasks `-blok in een notitie toont taken uit alle notities. Elke regel
  is een filter (allemaal moeten ze kloppen):

  ```tasks
  not done
  due before next week
  tag includes #homelab
  sort by priority
  group by folder
  limit 20
  ```

  Filters: `not done`, `done`, `due|scheduled|starts|happens|done|created [before|after|on|on or before|on or after] <datum>`
  (datum: `today`, `tomorrow`, `yesterday`, `next week`, `in 3 days`, `2026-12-05`, ook in het
  Nederlands), `has/no due date`, `is recurring`, `priority is [above|below|not] high`,
  `tag|path|folder|filename|description includes|does not include <tekst>`. Verder
  `sort by due|scheduled|start|done|priority|path|description|status|happens [reverse]`,
  `group by due|scheduled|start|happens|priority|path|folder|filename|tags` en `limit N`.
  `hide …`/`show …` worden genegeerd; een onbekende regel staat in rood boven het resultaat. Geen
  `AND`/`OR`-combinaties.

Alles gebeurt in de browser: de server ziet ook de taken enkel versleuteld.

## Dataview-lite

Met de plugin *Dataview-lite* (*Instellingen > Plugins*, standaard aan) toont VaultX de
blokken ```` ```dataview ```` uit Obsidian, alleen-lezen:

```
TABLE status AS "Stand", prioriteit
FROM "Infra" and -#archief
WHERE status != "klaar" and contains(file.tags, "#server")
SORT prioriteit DESC
LIMIT 20
```

- `LIST [veld]` of `TABLE [WITHOUT ID] veld [AS "naam"], …`
- `FROM`: `#tag` (ook geneste tags), `"map"`, `[[notitie]]` (notities die ernaar linken),
  gecombineerd met `and`/`or`, met `-` of `!` ervoor om uit te sluiten
- `WHERE`: `=`, `!=`, `<`, `>`, `<=`, `>=`, `contains(veld, "x")`, een veld op zich (ingevuld),
  `!` ervoor, `and`/`or`, haakjes; waarden `"tekst"`, getallen, `true`/`false`, `date(2026-12-06)`
- `SORT veld [ASC|DESC], …` en `LIMIT n`
- velden: de eigenschappen (frontmatter) en `file.name`, `file.folder`, `file.path`,
  `file.ctime`, `file.mtime`, `file.cday`, `file.mday`, `file.tags`, en inline velden zoals in
  Dataview: `sleutel:: waarde` op een eigen regel (ook in een lijst of vet) of `[sleutel:: waarde]`
  in een zin; komt een veld meer keer voor, dan is het een lijst
- de open notitie telt zoals je ze nu ziet: velden, inline velden en tags uit het concept, ook als
  je nog niet bewaarde (zoals Obsidian). Links uit het concept tellen pas na bewaren
  (`FROM [[notitie]]`)

`TASK` toont de taken van de gekozen notities, gegroepeerd per notitie. Een vinkje in het resultaat
vinkt de taak af in de notitie waar ze staat, net als in een ```` ```tasks ````-blok (met ✅ en de
datum; een herhalende taak krijgt een nieuwe regel). VaultX onthoudt per vinkje de regel én de tekst
van die regel: staat de taak intussen elders (regels erbij of eraf, ook nog niet bewaard in de open
notitie), dan vinkt het die regel af; is de taak zelf gewijzigd, dan vinkt het niets af en zegt het dat.
In een ingesloten notitie (`![[…]]`) of een canvaskaart werkt dat ook. In `WHERE` en `SORT` gelden de taakvelden
`completed`, `checked`, `status` (`" "`, `x`, `/`, `-`), `text`, `due`, `scheduled`, `start`,
`completion`, `created`, `priority` en `tags`; andere velden komen van de notitie. Bijvoorbeeld
`TASK FROM #werk WHERE !completed SORT due`. DataviewJS wordt niet ondersteund.
Staat de plugin uit, dan zie je de broncode van het blok, zoals in Obsidian zonder Dataview.

## Obsidian Bases

Met de plugin *Obsidian Bases* (*Instellingen > Plugins*, standaard aan) toont VaultX
[Bases](https://help.obsidian.md/bases) uit Obsidian als tabel, alleen lezen:

- een ```` ```base ````-blok in een notitie (zelfde YAML als een `.base`-bestand)
- een ingesloten `.base`-bestand: `![[Boeken.base]]`, of één weergave met `![[Boeken.base#Gelezen]]`.
  Een `.base` uit Obsidian komt via VaultX Sync of de import als **bijlage** binnen (geen notitie);
  de browser ontsleutelt hem pas als een notitie hem insluit. De Bases-engine zelf laadt ook pas dan.

```yaml
filters:
  and:
    - file.hasTag("boek")
    - 'status != "gelezen"'
formulas:
  prijs: 'if(price, price.toFixed(2) + " euro")'
properties:
  formula.prijs:
    displayName: Prijs
views:
  - type: table
    name: Te lezen
    order: [file.name, auteur, formula.prijs]
    sort:
      - property: rating
        direction: DESC
    groupBy:
      property: genre
    summaries:
      formula.prijs: Sum
    limit: 50
```

Wat werkt:

- `filters` voor de hele base en per weergave, met `and`, `or` en `not` (ook genest) en
  uitdrukkingen met `==` `!=` `>` `<` `>=` `<=` `&&` `||` `!` `+` `-` `*` `/` `%` en haakjes
- eigenschappen als `status` of `note.status`, `file.name`, `file.basename`, `file.path`,
  `file.folder`, `file.ext`, `file.size`, `file.ctime`, `file.mtime`, `file.tags`, `file.links`,
  `file.embeds`, `file.backlinks`, `file.properties`, `formula.naam` en `this` (de notitie waarin de
  base staat). Tekst als `"[[Notitie]]"` is een link en `2026-12-08` een datum, zoals in Obsidian
- functies `if`, `date`, `now`, `today`, `number`, `list`, `link`, `file`, `max`, `min`, `duration`,
  en methoden zoals `file.hasTag()` (ook geneste tags), `file.inFolder()`, `file.hasLink()`,
  `file.hasProperty()`, `.contains()`, `.startsWith()`, `.lower()`, `.replace()`, `.split()`,
  `.join()`, `.filter()`, `.map()`, `.reduce()`, `.sort()`, `.unique()`, `.toFixed()`, `.round()`,
  `.format("D MMMM YYYY")` en `.relative()` voor datums; datum min datum geeft milliseconden en
  datum plus `"1 week"` (of `"3d"`, `"1M"`, `"1y"`) een nieuwe datum
- per weergave `order` (kolommen), `sort` (meerdere kolommen, lege waarden achteraan), `groupBy`,
  `groupOrder`, `limit` en de vaste samenvattingen (`Sum`, `Average`, `Min`, `Max`, `Range`,
  `Median`, `Stddev`, `Earliest`, `Latest`, `Checked`, `Unchecked`, `Empty`, `Filled`, `Unique`)
- `displayName` uit `properties` als kolomnaam; de naamkolom linkt naar de notitie
- de open notitie telt zoals je ze nu ziet (eigenschappen en tags uit het concept), net als bij
  Dataview-lite

Wat VaultX anders doet: een weergave als kaarten, lijst of kaart toont het als tabel; eigen
samenvattingen (`summaries` bovenaan), `html()`, `image()`, `icon()`, reguliere uitdrukkingen en
onbekende functies tellen niet mee. Dat staat telkens onder de tabel, met de reden; de rest van de base
werkt gewoon. Rijen zijn je notities en canvassen, geen bijlagen. Een base bewerk je in Obsidian (of
als tekst in het blok); VaultX schrijft niets terug. Staat de plugin uit, dan zie je de broncode van
het blok en een link naar de bijlage, zoals in Obsidian zonder Bases.

## Obsidian Kanban

Met de plugin *Obsidian Kanban* (*Instellingen > Plugins*, standaard aan) toont VaultX een bord van
de [Kanban-plugin](https://github.com/mgmeyers/obsidian-kanban) van Obsidian als bord. Zo'n notitie
heeft `kanban-plugin: board` (of `basic`) in haar eigenschappen; de kolommen zijn koppen en de kaarten
de lijst onder elke kop. Een nieuw bord maak je met ⋯ > *Nieuw Kanban-bord*.

```markdown
---

kanban-plugin: board

---

## Te doen

- [ ] Back-up testen
- [ ] Certificaat vernieuwen @{2026-12-24}
	met een tweede regel op dezelfde kaart


## Klaar

**Complete**
- [x] NPM opgeruimd
```

Wat werkt:

- Bovenaan kies je *Bord*, *Bewerken*, *Naast elkaar* of *Lezen*. Een bord opent als bord; kies je
  een andere weergave, dan blijft die voor die notitie tot je weer *Bord* kiest.
- Kaarten verslepen, tussen kolommen en binnen een kolom (muis of pen). Met het toetsenbord kiezen de
  pijltjes een kaart, verplaatsen Alt+pijltjes ze, bewerkt Enter de tekst en vinkt spatie af. Via ⋯
  op een kaart: bewerken, omhoog of omlaag, naar een andere kolom, archiveren, tonen in de Markdown en
  verwijderen. Op een gsm of tablet verplaats je kaarten via ⋯ (slepen met de vinger scrolt).
- Een kolom met `**Complete**` onder de kop vinkt de kaarten af die er binnenkomen; een kaart die zo'n
  kolom verlaat, is weer open. Zo doet de plugin het ook. Het vinkje op een kaart staat er altijd, ook
  als *Show checkboxes* in Obsidian uit staat.
- `Bezig (3)` is een kolom van hoogstens drie kaarten: het maximum staat naast het aantal en kleurt
  rood als er meer kaarten in staan.
- Nieuwe kaarten komen onderaan, of bovenaan als het bord dat zo instelt
  (`new-card-insertion-method`). Shift+Enter geeft een kaart meerdere regels.
- Archiveren zet de kaart onder `***` en `## Archive`, zoals de plugin (de sectie komt er als ze er
  nog niet is), met de datum erbij als `archive-with-date` aan staat. Onderaan het bord klap je het
  archief open.
- Op een kaart werken links, tags, bijlagen, geheimen en taken zoals in een notitie; `@{2026-12-24}`
  en `@@{09:30}` tonen als 📅 en 🕓. Kaarten zijn gewone taken, dus ze staan ook in *Taken*.
- **Kolommen** beheer je in de kop van een kolom (⋯) en met *+ Kolom toevoegen* rechts, zoals in de
  plugin: toevoegen (met een naam en optioneel een maximum), hernoemen en het maximum wijzigen (ook met
  een dubbelklik op de naam), naar links of rechts, *Kaarten hier afvinken* (`**Complete**` aan of uit;
  kaarten die er al staan, blijven zoals ze zijn) en verwijderen (met de kaarten erin; heeft de kolom
  kaarten, dan vraagt VaultX het eerst, en de *Geschiedenis* van de notitie houdt ze bij). Een kolom
  heet niet `Archive`: dat is de naam van het archief. Of een kolom in Obsidian ingeklapt is
  (`list-collapse` in de instellingen), gaat mee met de kolom.
- `lane-width` en `hide-card-count` uit de instellingen van het bord tellen mee.

VaultX verandert enkel de regels van de kaart die je verplaatst of wijzigt (afvinken is één teken), of
van de kolom die je toevoegt, hernoemt, verplaatst of verwijdert. De rest van het bestand blijft byte
voor byte gelijk; `%% kanban:settings` enkel als `list-collapse` mee moet, en dan schrijft VaultX de
JSON op één regel zoals de plugin. Obsidian opent het bord zoals het was, en via VaultX Sync gaat de
wijziging gewoon mee.

Nog niet in VaultX (dat doe je in Obsidian of in de Markdown): kolommen verslepen met de muis (wel
naar links of rechts via ⋯), de tabel- en lijstweergave van de plugin (VaultX toont altijd het bord), zoeken op het
bord, een datum kiezen en de instellingen van het bord wijzigen. Staat de plugin uit, dan zie je de
Markdown, zoals in Obsidian zonder Kanban.

## Obsidian Excalidraw

Met de plugin *Obsidian Excalidraw* (*Instellingen > Plugins*, standaard aan) toont VaultX de
tekeningen van de [Excalidraw-plugin](https://github.com/zsviczian/obsidian-excalidraw-plugin) van
Obsidian, **alleen lezen**. Tekenen en wijzigen doe je in Obsidian; via VaultX Sync komt de tekening mee.

- **Een tekening openen.** `Schets.excalidraw.md` heet in VaultX *Schets.excalidraw* en toont de
  tekening, met de tekst die je zelf boven de tekening schreef eronder. De data van de plugin
  (*Excalidraw Data*, *Text Elements*, de gecomprimeerde scène) staat niet in de weergave en niet in
  *Inhoud*; *Bewerken* toont het bestand zoals het is.
- **Ingesloten.** `![[Schets.excalidraw]]` in een notitie (met `|300` voor de breedte) en een tekening
  op een canvas tonen de tekening, met een link naar de notitie. Het oudere formaat, een bestand
  `Schets.excalidraw` met enkel JSON, gaat via VaultX Sync mee als bijlage en werkt ook.
- **De echte tekening.** Zet je in Obsidian Excalidraw bij *Embedding Excalidraw into your Notes and
  Exporting* > *Auto-export Settings* de optie **Auto-export SVG** (of *PNG*) aan, dan bewaart de plugin
  naast elke tekening een afbeelding: `Schets.excalidraw.svg` (of `.png`, `.light.svg`, `.dark.svg`)
  naast `Schets.excalidraw.md`, en `Schets.svg` naast een oudere `Schets.excalidraw`. Die afbeelding
  komt via VaultX Sync mee en VaultX toont ze, met het handgetekende lettertype en alles erop en eraan.
  Per tekening kan het ook, met `excalidraw-autoexport: svg` in de eigenschappen.
- **Zonder export** tekent VaultX zelf een eenvoudige versie: rechthoeken, ellipsen, ruiten, lijnen,
  pijlen met hun punten, vrije lijnen, tekst, kaders, arceringen, draaiing en doorzichtigheid, en
  afbeeldingen uit *Embedded Files* (bijlagen in je notities). Strak in plaats van handgetekend, met
  het lettertype van je toestel. Wat ze niet toont (ingesloten webpagina's, afbeeldingen die niet in
  je notities staan, onbekende elementen), staat onder de tekening. Onder *Tekst in de tekening*
  staan alle teksten, ook voor een schermlezer.

De tekening wordt in je browser getekend en als afbeelding getoond: wat er ook in staat, er loopt geen
code en er laadt niets van buiten. De tekenmodule laadt pas als een notitie een tekening toont. Staat
de plugin uit, dan zie je de Markdown, zoals in Obsidian zonder Excalidraw.

## Dagnotitie

Plugin `dagnotitie` (staat aan). **Vandaag** opent de notitie van vandaag of maakt ze, zoals de
kernplugin *Daily notes* van Obsidian. Instellen via menu ⋯ > **Dagnotitie instellen…**:

| Instelling | Betekenis |
|---|---|
| Map | Waar nieuwe dagnotities komen; leeg = de hoofdmap |
| Formaat | De naam, in het formaat van Obsidian (moment.js): `YYYY-MM-DD` (standaard), `DD-MM-YYYY`, `YYYY/MM/YYYY-MM-DD` (een `/` maakt submappen), `dddd D MMMM YYYY`, `GGGG-[W]WW` (weeknummer), tekst tussen `[ ]` blijft staan |
| Taal | Dag- en maandnamen in het Engels (zoals Obsidian standaard) of het Nederlands (Obsidian in het Nederlands) |
| Sjabloon | Een notitie, bv. `Sjablonen/Dagnotitie`. Ingevuld zoals Obsidian: `{{date}}` en `{{title}}` (de naam), `{{time}}`, `{{date:dddd D MMMM}}`, `{{date+1d:YYYY-MM-DD}}` (ook `-1w`, `+1M`, ...), `{{yesterday}}` en `{{tomorrow}}` |
| Openen bij het starten | De dagnotitie opent als je Notities opent (zonder andere notitie in de adresbalk) |

VaultX bewaart deze instellingen in **hetzelfde bestand als Obsidian**, `.obsidian/daily-notes.json`,
versleuteld zoals elke bijlage (de server ziet enkel een blob). Zet je in VaultX Sync *Instellingen en
plugins meesynchroniseren* aan (of `vaultx-notes --config`), dan gebruiken Obsidian en VaultX dezelfde
map, naam en sjabloon, en maken ze dus dezelfde notitie. Een Obsidian-kluis importeren (menu ⋯) neemt het bestand mee als VaultX er nog geen
heeft; exporteren zet het in de zip.

Zonder dat bestand doet VaultX wat het altijd deed: `Dagboek/JJJJ-MM-DD`, met sjabloon
`Sjablonen/Dagnotitie` als dat bestaat. Staat het sjabloon uit de instellingen er niet, dan maakt VaultX
een lege dagnotitie en zegt het dat. Staat de plugin uit, dan is er geen knop Vandaag en geen kalender.

### Kalender

**Kalender** (naast Vandaag) toont boven de zoekbalk een maand, zoals de community-plugin *Calendar* van
Obsidian: een stip bij elke dag met een dagnotitie, vandaag in kleur en de dag die open staat
gemarkeerd. Welke notitie bij een dag hoort, rekent VaultX uit met dezelfde map en hetzelfde formaat als
Vandaag, dus ook dagnotities die Obsidian of VaultX Sync maakte krijgen een stip.

- Een dag met een dagnotitie opent ze meteen.
- Een dag zonder vraagt eerst *Maken?* (zoals Calendar standaard doet) en maakt ze dan met het sjabloon
  van Vandaag: `{{date}}`, `{{title}}`, `{{yesterday}}` en `{{tomorrow}}` horen bij die dag, `{{time}}`
  is het uur van nu.
- Met het toetsenbord zoals een datumkiezer: pijltjes per dag en per week, Home en End naar het begin en
  einde van de week, Page Up en Page Down een maand terug of verder, Enter opent, Escape annuleert de vraag.
  Een schermlezer leest bij elke dag de datum voluit en of er een dagnotitie is.
- De week begint op maandag. Of de kalender open staat, onthoudt je browser (zoals de weergave).

## Eigenschappen

Plugin `eigenschappen` (staat aan), zoals *Properties* in Obsidian. Boven de weergave (*Naast elkaar* en
*Lezen*) staat een veld per eigenschap uit de frontmatter, volgens zijn type:

| Type | Veld | In de frontmatter |
|---|---|---|
| Tekst | tekstveld (tekstvak bij tekst over meer regels) | `bron: https://example.com` |
| Lijst, tags, aliassen | een label per waarde; Enter of een komma voegt toe, × haalt weg (een `#` voor een tag valt weg) | `tags:` met `  - homelab` per regel |
| Getal | getalveld | `prijs: 79.5` |
| Vinkje | vinkje | `klaar: true` |
| Datum, datum en tijd | datumkiezer | `datum: 2026-12-13`, `gepland: 2026-12-14T09:30` |

Het type komt uit **`.obsidian/types.json`**, het bestand waarin Obsidian de types van je kluis bewaart
(`tags`, `aliases` en `cssclasses` kent Obsidian zelf). Staat een eigenschap er niet in, dan leidt VaultX
het type af uit de waarde, zoals Obsidian. Past een waarde niet bij haar type (bv. tekst bij een getal) of
is ze genest (een eigenschap met eigenschappen eronder), dan toont het veld dat en pas je ze aan in de
tekst.

**Eigenschap toevoegen** vraagt een naam (met de namen uit je andere notities als suggestie) en een type;
een naam met een type in `types.json` krijgt dat type. Een nieuw getal, een nieuwe datum of datum en tijd
zonder waarde zet VaultX in `types.json`, want anders zou Obsidian het als tekst lezen (wat er al in staat,
blijft staan). **×** haalt een eigenschap weg; is het de laatste, dan gaat de hele frontmatter weg.

Elke wijziging herschrijft **enkel de regels van die eigenschap**: de andere eigenschappen, commentaar
(`#`), de volgorde, Windows-regeleinden en alles onder de frontmatter blijven zoals ze waren. Waarden
krijgen aanhalingstekens als YAML ze anders als iets anders zou lezen (`"42"`, `"true"`, `"a: b"`). Is de
frontmatter geen geldige YAML, dan zegt VaultX waar het misloopt en bewerk je ze in de tekst. Bewerken in
de tekst zelf blijft altijd kunnen; de velden volgen. Zet je in VaultX Sync *Instellingen en plugins
meesynchroniseren* aan, dan delen Obsidian en VaultX `types.json`; importeren en exporteren nemen het mee.
Staat de plugin uit, dan toont VaultX de eigenschappen enkel.

## Bijlagen opruimen

*Bijlagen* (links) > **Opruimen…** toont de bijlagen die geen enkele notitie noemt, om ze aan te vinken
en in één keer te verwijderen. Zoals de plugins *Clear Unused Images* en *Find orphaned files* in
Obsidian, maar voorzichtiger: liever een bijlage te veel laten staan dan er een te veel voorstellen.

- **Gebruikt** telt elke vermelding van de bestandsnaam in een notitie: `![[foto.png]]`,
  `[[schema.pdf|...]]`, `[tekst](map/foto%20zee.jpg)`, `<img src="foto.png">`, een
  `obsidian://open?...file=...`-link, de frontmatter (`banner: foto.png`, `cover: "[[foto.png]]"`), een inline
  veld (`foto:: foto.png`), een Canvas (kaart met een bestand, achtergrond van een groep) en de
  *Embedded Files* van een tekening. Ook notities in de prullenbak tellen mee: een notitie terugzetten
  breekt dan niets. Hetzelfde bestand in twee mappen telt samen (Obsidian kiest zelf welke een link
  bedoelt).
- De **export van een tekening** (Auto-export van Obsidian Excalidraw: `X.excalidraw.svg`, `.png`,
  `.dark.svg`, … en `X.svg` naast een oudere tekening `X.excalidraw`) blijft staan zolang de tekening er is.
- Enkel **afbeeldingen, geluid, video, pdf's, documenten** (Word, Excel, PowerPoint, OpenDocument, RTF)
  **en archieven** kunnen weg. Andere bestanden (`.base`, `.css`, `.json`, scripts, tekst) en alles in een
  verborgen map (`.obsidian/`, `.trash/`) komen er nooit bij: die gebruikt Obsidian of een plugin soms
  zonder link.
- Afbeeldingen, geluid en video staan **aangevinkt** (meestal geplakt in een notitie); een pdf,
  document of archief bewaar je soms los in je kluis, die vink je zelf aan.
- **Verwijderen…** vraagt het één keer voor alles (met het aantal en de grootte) en verwijdert dan een
  voor een, zoals *Verwijderen* bij een bijlage: definitief, met een regel in de auditlog per bijlage.
  Met VaultX Sync gaan ze in Obsidian naar de prullenbak.
- Kon een notitie **niet ontsleuteld** worden, dan kan *Opruimen…* niet: dan is niet zeker wat
  ongebruikt is.
- Wat het **niet** ziet: een verwijzing vanuit een andere bijlage (een `.base`, een HTML-bestand) of uit
  een oudere versie van een notitie. Kijk de lijst dus na voor je verwijdert.
- Alles gebeurt in de browser: de server ziet geen namen, enkel welke bijlagen weg moeten.

## Publiceren

Plugin `notities-publiceren`, **standaard uit** (aan = wie een link heeft, leest die notitie zonder
in te loggen). Zoals Obsidian Publish, maar met een geheime link: **Publiceren** boven een notitie maakt er
een alleen-lezen pagina van, `<publieke URL>/gepubliceerd#<token>`.

- **Wat er op de pagina komt**: wat je in *Lezen* ziet, gemaakt door je browser: de tekst met opmaak,
  afbeeldingen (grote foto's verkleind), Mermaid-diagrammen, wiskunde, tabellen van Dataview en Bases.
  Een notitie die je met `![[…]]` insluit, komt mee; het venster zegt het vooraf, met een voorbeeld.
- **Wat er niet op komt**: links naar andere notities en tags worden gewone tekst, bijlagen die geen
  afbeelding zijn (enkel hun naam blijft staan), `||geheime||` stukken (*[verborgen]*), eigenschappen,
  `%%commentaar%%` en ids. Afbeeldingen van een andere site toont de pagina nooit. Hoogstens 781 kB per
  pagina: wat niet past, laat de browser weg (de grootste afbeelding eerst).
- **Wat de server ziet**: enkel die leesbare versie (titel en HTML). De notitie zelf, haar versies en
  bijlagen blijven end-to-end versleuteld. De publieke pagina zuivert de HTML opnieuw (DOMPurify) en
  laadt niets van elders.
- **De link** zie je één keer: VaultX bewaart enkel een hash. Kwijt? *Nieuwe link* (de oude werkt dan
  niet meer). Elke link verloopt (een dag tot een jaar); **Bijwerken** zet de huidige versie op de
  pagina, met dezelfde link en een nieuwe vervaldatum. **Niet meer publiceren** haalt de pagina weg.
- **Overzicht**: ⋯ > *Gepubliceerde notities* toont alles wat je publiceerde, met hoe vaak het geopend
  werd. Een notitie in de prullenbak is niet zichtbaar (terugzetten maakt ze weer zichtbaar); definitief
  verwijderen haalt de pagina mee weg, net als de plugin uitzetten (de publicaties blijven dan bewaard).
- Zoekmachines nemen de pagina niet op (`noindex`, ook in de API). De auditlog krijgt nooit de titel,
  de tekst of de link: enkel welke notitie, hoe lang en hoe groot.

## Obsidian

Wil je je notities in Obsidian zelf bewerken, met al je community-plugins, gebruik dan de
Obsidian-plugin VaultX Sync: zie [obsidian.md](obsidian.md).

## Nog niet

- Notities delen met een team of organisatie (vraagt organisatiesleutels, zie
  "Gedeelde kluizen")
- Notities in de Bitwarden-apps (offline op je telefoon kan via Obsidian en VaultX Sync)

## API

Alles onder `/api/v1/me/notes`, met de VaultX-sessie (cookie + CSRF-header):

| Methode | Pad | |
| --- | --- | --- |
| GET | `/api/v1/me/notes` | alle notities (versleuteld), ook in de prullenbak; met `ETag` (stuur die mee in `If-None-Match`: 304 als er niets veranderde) |
| GET | `/api/v1/me/notes/changes?since=<cursor>` | enkel wat veranderde sinds de vorige vraag, plus de ids van wat definitief weg is (`{cursor, full, notes, deleted}`); zonder `since` of na meer dan 90 dagen de hele lijst met `full: true`. Een notitie kan twee keer meekomen: vergelijk de revisie |
| POST | `/api/v1/me/notes` | `{content}` |
| POST | `/api/v1/me/notes/import` | `{notes: [{content}]}`, max. 200 per keer |
| PUT | `/api/v1/me/notes/{id}` | `{content, base_revision}`; 409 met `current` als iemand anders intussen bewaarde |
| POST | `/api/v1/me/notes/{id}/trash` en `/restore` | prullenbak |
| DELETE | `/api/v1/me/notes/{id}` | definitief |
| GET | `/api/v1/me/notes/{id}/versions` | eerdere versies (versleuteld) |
| GET | `/api/v1/me/notes/files` | bijlagen (versleutelde namen, groottes, opslag en limieten); met `ETag` en 304 zoals de lijst |
| POST | `/api/v1/me/notes/files` | body: de versleutelde bytes (`application/octet-stream`), header `X-VaultX-File-Name`: versleutelde naam |
| GET | `/api/v1/me/notes/files/{id}` | versleutelde bytes |
| DELETE | `/api/v1/me/notes/files/{id}` | bijlage verwijderen |
| GET | `/api/v1/me/notes/publications` | gepubliceerde notities (plugin `notities-publiceren`) |
| POST | `/api/v1/me/notes/publications` | `{note_id, title, html, days}`: publiceren; de link staat enkel in dit antwoord |
| PUT | `/api/v1/me/notes/publications/{id}` | `{title, html, days}`: bijwerken, zelfde link |
| POST | `/api/v1/me/notes/publications/{id}/link` | nieuwe link (de oude werkt niet meer) |
| DELETE | `/api/v1/me/notes/publications/{id}` | niet meer publiceren |
| POST | `/api/v1/gepubliceerd` | `{token}`, zonder login: `{title, html, updated_at, expires_at}` |

`content` is een EncString type 2 (`2.<iv>|<ciphertext>|<mac>`) van
`{"v":1,"title","folder","body","pinned"}`, max. 2 MB. Opladen en verwijderen
van bijlagen staat in de auditlog (`vault.note.file.upload`, `vault.note.file.delete`).

## Testen

`e2e/notes_e2e.py` doorloopt alles in Chromium en controleert daarna in
PostgreSQL dat geen enkele notitie of versie klare tekst bevat. Zie
[e2e/README.md](../e2e/README.md).
