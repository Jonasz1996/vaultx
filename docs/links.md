# Links (zoals Linkwarden)

"Links" in het menu is een bladwijzerbeheerder zoals [Linkwarden](https://linkwarden.app):
je bewaart links met een titel, beschrijving en tags in collecties, en VaultX houdt
gearchiveerde versies bij (screenshot, pdf, leesbare versie, volledige pagina).

Dit is het eerste deel. Wat er nog komt staat onderaan.

## Wat er al is

- **Collecties**, genest zo diep als je wil, met een naam, beschrijving en kleur. Een
  collectie verplaatsen kan via "Collectie bewerken" (niet in zichzelf of een eigen
  subcollectie). Een collectie verwijderen haalt haar subcollecties en hun links mee
  weg, net als in Linkwarden; VaultX vraagt eerst bevestiging met het aantal links.
- **Links** met URL, titel, beschrijving, collectie (of "Zonder collectie") en tags.
  Een ster pint een link vast; "Vastgepind" toont ze allemaal.
- **Tags**: klik een tag om te filteren. Onder "Tags > beheren" hernoem je of verwijder
  je een tag; hernoemen naar een bestaande naam voegt beide samen.
- **Zoeken** in titel, URL, beschrijving, tags, je markeringen en de tekst van gearchiveerde pagina's (een
  leesbare kopie die VaultX zelf bewaarde, de tekst uit een Linkwarden-import of uit een RSS-feed).
  Meerdere woorden moeten allemaal voorkomen, elk ergens. In titel, URL, beschrijving en tags
  volstaat een stuk van een woord; in de tekst van een pagina het begin van een woord (`dedup` vindt
  *deduplicatie*, `plicatie` niet), met PostgreSQL full-text: ook bij duizenden bewaarde pagina's
  blijft dat snel. Vindt VaultX het woord in de tekst, dan staat onder de link **het stukje tekst
  rond de treffer**, met het gezochte woord aangeduid. Een adres in de tekst blijft één woord
  (`vaultx.example` vindt *vaultx.example.com*), een koppelteken niet (`e-mail`). Eén letter zoekt in
  de tekst enkel als heel woord. VaultX zoekt in de eerste 100.000 tekens van een pagina (een lang
  artikel past daar ruim in). Sorteren op datum of naam.
- **Snelkiezer (Ctrl+O, ⌘O op Mac)**, zoals in Notities, de Configs-kluis en de webkluis: typ een
  stuk van de titel (letters in volgorde volstaan), het adres of een tag en druk Enter; de link gaat
  open in een nieuw tabblad. `#tag` zoekt enkel in tags. Zonder zoekterm staan de recent geopende
  links bovenaan (per toestel, ook wat je in de lijst aanklikte), dan de vastgepinde, dan de
  nieuwste. De browser bewaart enkel de id's van de laatste 30, nooit titels of adressen. Enkel
  gewone adressen (http, https, ftp, mailto) gaan open. Met meer dan 5000 links kiest de snelkiezer
  uit de nieuwste 5000; de zoekbalk zoekt in alles.
- **Selecteren**, zoals de bulkacties van Linkwarden: **Selecteren** bovenaan zet een vinkje voor
  elke link (Shift-klik vinkt een hele reeks aan) en een balk met **Verplaatsen** naar een collectie
  (of *Zonder collectie*), **Tag toevoegen** en **Tag weghalen** (meerdere tags met komma's),
  **Vastpinnen**, **Losmaken**, **Verwijderen** (tweede klik bevestigt) en met de plugin `links-leeslijst`
  ook **Later lezen** en **Gelezen**. *Alles selecteren* neemt
  de links die geladen zijn; *Meer laden* onderaan voegt er toe. Het is alles of niets: is één link
  intussen weg, dan verandert er niets. De balk zegt hoeveel links echt veranderden (een link die al
  in die collectie stond of die tag al had, telt niet). Elke actie is één regel in de auditlog
  (`links.bulk`), bij verwijderen met de hosts van de links, niet de volledige adressen.
- **Archieven** uit Linkwarden: screenshot (in een venster), leesbare versie (gesaneerd,
  zonder scripts of afbeeldingen van buitenaf), pdf en volledige pagina (in een nieuw
  tabblad). De volledige pagina komt met `Content-Security-Policy: sandbox` en laadt
  niets van buitenaf: scripts en formulieren erin doen niets.
- **Export** van alle collecties en links als JSON (zonder archieven, met je markeringen en je
  leeslijst). Die export kan je ook weer importeren, bv. bij een andere gebruiker.

Links zijn niet end-to-end versleuteld zoals de kluis en de notities: archiveren, zoeken
in de tekst, RSS en geheime deellinks werken alleen als de server de URL en de tekst kan
lezen. Ze horen bij je VaultX-account, niet bij je kluis, en zijn enkel voor jou zichtbaar
(behalve een collectie die je zelf deelt, zie hieronder). Aanmaken, verwijderen, collecties, tags en imports staan in de
auditlog (`links.*`).

## RSS-feeds (plugin `links-rss`)

Zoals in Linkwarden volg je RSS- en Atom-feeds per collectie. De plugin staat **standaard uit**:
aan betekent dat VaultX die feeds zelf op het internet ophaalt (*Instellingen > Plugins* >
*RSS-feeds in Links*). Daarna staat onderaan de zijbalk van Links de knop **RSS-feeds**.

- Plak het adres van de feed, of gewoon van de site: VaultX zoekt dan de feed die de pagina aanwijst
  (`<link rel="alternate" type="application/rss+xml">`). Kies de collectie en klik **Volgen**.
- Bij het volgen komen meteen de **5 nieuwste items** in de collectie, daarna elk uur wat er bij
  komt (hoogstens 50 per keer). Elk item wordt een gewone link met tag `#rss`, met de titel, een
  samenvatting als beschrijving en de tekst uit de feed om in te zoeken.
- Een link die je verwijdert, komt niet terug. Een adres dat je al als link hebt, komt er niet nog
  eens bij.
- Per feed zie je wanneer ze opgehaald is en wat het gaf. Mislukt het (bv. *de server antwoordde HTTP
  500*), dan staat de reden erbij en wacht VaultX langer voor de volgende poging: 2, 4, 8 ... uur,
  hoogstens 24. **Nu ophalen** kan om de 30 seconden.
- **Niet meer volgen** laat de links staan. Een collectie verwijderen haalt ook haar feeds weg.
- RSS 2.0 (en 0.9x), RSS 1.0 (RDF) en Atom 1.0. Hoogstens 100 feeds per gebruiker.

Veiligheid: VaultX haalt een feed op met dezelfde beveiligde fetch als de websitepictogrammen. Het
adres wordt vlak voor de verbinding opgelost en gecontroleerd, ook na elke doorverwijzing: enkel
publieke adressen of je eigen apps uit NPM en de catalogus. Een **beheerder** mag ook een feed op het
LAN volgen. Hoogstens 2 MB, 10 seconden en 3 doorverwijzingen; XML met eigen entiteiten weigert
VaultX (geen XML-bommen), en HTML uit een feed wordt platte tekst (geen scripts). Een feedadres bevat
soms een persoonlijke sleutel: de auditlog (`links.feed.*`) en de serverlog tonen enkel de host.

Met meerdere nodes haalt telkens één node een feed op (een atomaire claim in de database).

### Feeds meenemen: OPML

Onderaan het venster **RSS-feeds** staat *Uit een andere lezer (OPML)* (backlog 272).

- **Importeren**: exporteer je feeds als OPML in je huidige lezer (Miniflux, FreshRSS, Feedly,
  NetNewsWire, ...), kies het bestand en de collectie, en klik **Importeren**. Met *Mappen uit het
  bestand behouden* (standaard aan) wordt elke map een subcollectie van die collectie; een bestaande
  subcollectie met dezelfde naam wordt hergebruikt. Uit, dan komt alles in de gekozen collectie.
- VaultX haalt de feeds niet meteen op: ze staan klaar voor de volgende ronde, **binnen 5 minuten**, en
  de eerste keer komen enkel de **5 nieuwste items**, net als bij *Volgen*. Zo overspoelt een groot
  bestand je collecties niet.
- Overgeslagen, met de reden erbij: een feed die je in die collectie al volgt (ook twee keer in
  hetzelfde bestand), een adres dat geen http(s) is en wat boven de 100 feeds valt. Voor feeds die
  niet passen, maakt VaultX geen lege collecties.
- **Mijn feeds exporteren (OPML)** geeft al je feeds in één OPML-bestand (2.0), per collectie een map
  met haar pad (bv. *Nieuws / Tech*), om in een andere lezer in te lezen. Het bestand bevat de volledige
  feedadressen, ook een persoonlijke sleutel als die erin zit: hou het voor jezelf.
- Hoogstens 1 MB en 2000 regels; XML met eigen entiteiten weigert VaultX. In de auditlog staan enkel
  aantallen (`links.feed.import`, `links.feed.export`), nooit adressen.

## Leesbare kopie bewaren (plugin `links-archief`)

Zoals in Linkwarden bewaar je van een link een **leesbare kopie**: de tekst van de pagina zonder
menu's, reclame, scripts of afbeeldingen. Je leest ze in VaultX, ook als de site verdwenen of
veranderd is, en het zoekveld van Links vindt ook woorden uit die tekst. De plugin staat **standaard
uit**: aan betekent dat VaultX die pagina's zelf ophaalt (*Instellingen > Plugins* > *Leesbare kopie in
Links*).

- Bij een link zonder kopie staat de knop **Kopie bewaren**. VaultX haalt de pagina meteen op; daarna
  staat er **Leesbaar** bij de link. Had de link nog geen titel, dan krijgt hij die van de pagina.
- In de leesbare versie zie je wanneer ze bewaard is, en kan je **Opnieuw bewaren** (de pagina
  veranderde) of de **Kopie verwijderen** (de tekst om in te zoeken gaat dan ook weg). Een kopie uit
  een Linkwarden-import vervang je zo ook.
- Onderaan de zijbalk, **Leesbare kopieën**: nieuwe links automatisch bewaren? *Nee* (standaard),
  *Links die ik zelf toevoeg* (in Links of via de API) of *Ook links uit RSS-feeds*. Een import (Linkwarden, bladwijzers, Raindrop.io, Pocket) bewaart niets vanzelf. Die links bewaart VaultX op
  de achtergrond, hoogstens 20 per minuut; tot dan staat er *Wordt bewaard…* bij. Lukt het niet, dan
  nog eens na 10 minuten en na een uur; daarna staat de reden bij de link (*Opnieuw bewaren*) en kan
  je onder Leesbare kopieën alle mislukte **opnieuw proberen**.

Wat blijft: koppen, alinea's, lijsten, citaten, code, tabellen, definities, figuurbijschriften en
links (absoluut, enkel http, https en mailto). Wat wegvalt: scripts, stijlen, formulieren, knoppen,
iframes, video, afbeeldingen, navigatie, zijbalken, voetteksten, reacties en deelknoppen, en alle
attributen behalve het adres van een link. VaultX zoekt het artikel zoals de leesweergave van
Firefox (Readability, die Linkwarden ook gebruikt): elke alinea geeft punten aan het blok waarin ze
staat, een blok met veel links verliest punten, en het blok met de meeste punten is het artikel. De
kopie heeft hetzelfde formaat als die uit Linkwarden en de webinterface saneert ze bij het tonen nog
eens. Een pagina die haar inhoud enkel met JavaScript laadt, heeft geen leesbare tekst: dat zegt
VaultX dan. Een pdf of afbeelding bewaart VaultX niet (enkel HTML en tekst).

Veiligheid: dezelfde beveiligde fetch als de RSS-feeds en de websitepictogrammen. Enkel publieke
adressen of je eigen apps uit NPM en de catalogus; een **beheerder** mag ook een pagina op het LAN
bewaren. Stuurt een eigen app door naar een andere host (de aanmeldpagina van Authentik), dan bewaart
VaultX niets: er gaan geen cookies of aanmeldgegevens mee, dus je zou enkel de aanmeldpagina krijgen.
Hoogstens 2 MB per pagina (een grotere: het begin, met een melding), 10 seconden per stap, 25 in
totaal, 3 doorverwijzingen. De site ziet je VaultX-server, niet je browser. De auditlog
(`links.archive.*`) en de serverlog tonen enkel de host; wat op de achtergrond bewaard wordt, staat
niet in de auditlog. Met meerdere nodes bewaart telkens één node een link (een atomaire claim).

## Markeringen (plugin `links-markeringen`)

Zoals de *highlights* van Linkwarden markeer je in een **leesbare kopie** stukken tekst, met een kleur
en een notitie. Het werkt met elke leesbare kopie: uit een Linkwarden-import of van de plugin
`links-archief`. De plugin staat **standaard aan** (alles blijft in VaultX); uit zetten kan onder
*Instellingen > Plugins* > *Markeringen in Links*. Uit = geen markeringen tonen of maken; wat je
markeerde, blijft bewaard en staat er weer als je de plugin aanzet.

- Open de leesbare versie (**Leesbaar** bij een link) en **selecteer tekst**, met de muis, door te
  dubbelklikken op een woord of op een gsm. Onderaan verschijnt een balk: typ eventueel een
  **notitie** en kies een kleur (*Geel*, *Groen*, *Blauw* of *Roze*). *Annuleren* of Escape laat de
  selectie vallen. Een selectie mag over meer alinea's lopen; hoogstens 5000 tekens.
- Onder de kopie staat **Markeringen** met alles wat je in die kopie markeerde, in de volgorde van de
  tekst: **Tonen** springt ernaartoe, **Bewerken** verandert de kleur of de notitie, **Weghalen** haalt
  ze weg (met *Ongedaan maken*). Een markering aanklikken in de tekst opent ze om te bewerken; met de
  muis erboven zie je de notitie.
- Bij de link staat *Leesbaar · 3 markeringen*.
- **Markeringen** in de zijbalk toont alle markeringen, de nieuwste eerst. Het zoekveld zoekt dan in
  de gemarkeerde tekst, de notitie en de titel of het adres van de link (elk woord moet ergens staan,
  een stuk van een woord volstaat); filteren op kleur kan ook. De naam van de link opent de kopie op
  die markering.
- Ook de gewone **zoekbalk** van Links vindt een link via de tekst of de notitie van een markering (een
  stuk van een woord volstaat). Onder de link staat dan *Markering:* of *Notitie bij een markering:* met
  het gevonden stuk in de kleur van de markering; een klik erop opent de kopie op die plek. De
  markeringen blijven ook zonder kopie vindbaar.

VaultX bewaart het gemarkeerde stuk zelf, met wat ervoor en erna staat en waar het ongeveer stond.
Zo vindt het een markering terug als je de kopie **opnieuw bewaart** en de tekst verschoof. Staat het
stuk er niet meer, dan blijft de markering in de lijst, met *Niet meer gevonden in deze kopie*. Zonder
kopie (verwijderd) blijven de markeringen ook: onder Markeringen staat dan *geen leesbare kopie meer*
en de naam opent de site zelf. Een link verwijderen haalt zijn markeringen mee weg. Twee markeringen
die overlappen, toont de kopie na elkaar: de latere begint waar de eerste ophoudt. Hoogstens 500
markeringen per link.

Met het toetsenbord: zet *caret browsing* aan in de browser (F7) om tekst te selecteren; de balk volgt
na de kopie (Tab). Een schermlezer hoort *Gemarkeerd in het groen.* na het bewaren.

*Exporteren* neemt de markeringen mee bij hun link (`highlights`: tekst, kleur, notitie en de
context om ze terug te vinden). Importeren zet ze terug, ook bij een ander account; dezelfde
markering (zelfde tekst op dezelfde plek) komt er geen tweede keer bij. Staat de plugin uit, dan
zitten ze niet in de export en slaat importeren ze over, met een melding hoeveel. De import uit de
Linkwarden-database neemt je Linkwarden-markeringen mee (zie Importeren).

## Kapotte links vinden (plugin `links-controle`)

Sites verdwijnen of verhuizen. Met deze plugin kijkt VaultX **eens per week** na of elke link nog
antwoordt. De plugin staat **standaard uit**: aan betekent dat VaultX die sites zelf bezoekt
(*Instellingen > Plugins* > *Kapotte links vinden*).

- In de zijbalk van Links staat dan **Kapot**, met het aantal. Bovenaan die lijst staat hoeveel van
  je links al nagekeken zijn en hoeveel de laatste keer niet antwoordden.
- Bij een kapotte link staat waarom en sinds wanneer (*Kapot: HTTP 404, sinds 9 dec 2026*), met
  **Opnieuw nakijken** (meteen; hoogstens eens per 30 seconden per link). Antwoordt de site weer,
  dan verdwijnt de link uit *Kapot*.
- **Er wordt niets vanzelf verwijderd.** Verwijderen of het adres aanpassen doe je zelf; een nieuw
  adres wordt in de volgende ronde nagekeken.

Wanneer is een link kapot?

| Antwoord | Gevolg |
|----------|--------|
| HTTP 404 of 410, of de host bestaat niet (meer) | meteen kapot |
| HTTP 500 of hoger, geen antwoord binnen 10 seconden (15 in totaal), geen verbinding, een fout in het certificaat, meer dan 3 doorverwijzingen | onbereikbaar: de dag erna nog eens; **drie keer na elkaar** = kapot |
| Elk ander antwoord, ook 401, 403 of 429 (de site bestaat, maar wil geen bezoek van een robot) | in orde |
| Een adres op het LAN (bij een gewone gebruiker) of geen http/https | niet nagekeken |

Antwoordt in een ronde geen enkele van minstens drie links die de vorige keer wel antwoordden, dan
ligt het aan het netwerk van VaultX zelf: die ronde telt niet en VaultX probeert het na een uur
opnieuw, hoogstens een dag lang.

Veiligheid en privacy: dezelfde beveiligde fetch als de leesbare kopie, de RSS-feeds en de
websitepictogrammen. Enkel publieke adressen of je eigen apps uit NPM en de catalogus; een
**beheerder** laat ook links op het LAN nakijken. VaultX leest hoogstens 16 kB van het antwoord en
stuurt geen cookies of aanmeldgegevens mee. De site ziet het IP-adres van je VaultX-server (en de
User-Agent *VaultX link check*), niet je browser. Hoogstens 20 links per minuut en 2 per site per
ronde; met meerdere nodes kijkt telkens één node een link na. Opnieuw nakijken met de hand staat in
de auditlog (`links.check`) met enkel de host en de uitkomst; de wekelijkse ronde niet. De plugin
uitzetten stopt de rondes en verbergt *Kapot*; de stand blijft bewaard tot je hem weer aanzet.

## Een collectie delen (plugin `links-delen`)

Zoals de publieke collecties van Linkwarden, maar met een geheime link. De plugin staat **standaard
uit**: aan betekent dat iedereen met zo'n link die collectie kan lezen (*Instellingen > Plugins* >
*Collecties delen in Links*).

- Open een collectie en klik **Delen** (of **Gedeelde links** onderaan de zijbalk). Kies hoe lang de
  link geldt (1 dag, 7, 30 of 90 dagen of 1 jaar; nooit voor altijd), of de **subcollecties**
  meedoen (ook die er later bijkomen) en eventueel voor wie hij is: dat label ziet enkel jij.
- **Geheime link maken** toont de link, `https://vaultx.example.com/gedeeld#…`, met **Kopiëren**.
  **Je ziet hem één keer**: VaultX bewaart enkel een hash (SHA-256) van het geheime deel. Kwijt? Maak
  een nieuwe en trek de oude in. De link begint met het adres uit `VAULTX_PUBLIC_URL`, ook als je
  VaultX via het LAN opende.
- Wie de link opent, ziet zonder in te loggen de naam en beschrijving van de collectie en per link
  de titel, het adres, de beschrijving, de tags en de datum, met een zoekveld (subcollecties elk
  onder een eigen kop). Niet: leesbare kopieën, screenshots of tekst van de pagina's, het label of
  wie deelde. Enkel gewone adressen (http, https, ftp, mailto) zijn klikbaar. Bij meer dan 2000 links
  toont de pagina de 2000 nieuwste.
- Onder **Gedeelde links** staat per link tot wanneer hij geldt en hoe vaak (en wanneer laatst) hij
  geopend werd. **Intrekken** werkt meteen; een verlopen link kan je er verwijderen.
- Een collectie verwijderen haalt haar deellinks mee weg. Een gedeactiveerd account deelt niets
  meer. De plugin uitzetten maakt elke deellink onbruikbaar; zet je hem weer aan, dan werken de
  links die nog niet verlopen zijn opnieuw.

Privacy en veiligheid: het geheime deel staat na de `#`, dus de browser stuurt het nooit mee als hij
de pagina laadt: niet in de access log van NPM of nginx en niet in een Referer. De pagina vraagt de
inhoud op met één `POST /api/v1/gedeeld`, met het token in de body. Zoekmachines nemen de pagina niet
op (`X-Robots-Tag: noindex` op het antwoord en `<meta name="robots" content="noindex">` in de
webinterface). Aanmaken en intrekken staan in de auditlog (`links.share.create`,
`links.share.revoke`) met de naam van de collectie, nooit de link. Hoogstens 100 deellinks per
gebruiker (ook verlopen).

## Collecties delen met mensen (plugin `links-samenwerken`)

Zoals de gedeelde collecties van Linkwarden: deel een collectie met **gebruikers en teams van je
organisaties**, zonder geheime link. Open een collectie en klik **Delen met mensen**. Zoek een gebruiker
of een team, kies de rol en klik **Delen**:

- **Bekijken**: ze zien de collectie en haar subcollecties (ook die er later bijkomen) in Links onder
  **Gedeeld met mij**, met de links, hun tags, de beschrijving en de bewaarde kopieën (leesbare kopie,
  screenshot, pdf, bestanden), met een zoekveld.
- **Bewerken**: ook links toevoegen, wijzigen, verplaatsen naar een andere collectie van jou die ze mogen
  bewerken, en verwijderen. Wat ze toevoegen, blijft van jou (de eigenaar), net als nieuwe tags.

Wat van jou alleen is, zien ze niet: wat je vastpinde, je leeslijst, je markeringen en de tekst van de
pagina's om in te zoeken. De collectie zelf beheer je enkel zelf (naam, subcollecties, verwijderen, met
wie ze gedeeld is). Krijgt iemand dezelfde collectie via een team en rechtstreeks, dan telt de ruimste
rol. Een team volgt Authentik: wie uit het team gaat, ziet de collectie vanaf de volgende aanmelding niet
meer. Een subcollectie die je buiten de gedeelde collectie zet, is niet meer gedeeld.

Wie je rechtstreeks toevoegde, kan de collectie zelf **verlaten** (een team kan enkel de eigenaar
weghalen). Een collectie verwijderen haalt alle leden mee weg; een gedeactiveerd account deelt niets
meer. Delen, een rol wijzigen, niet meer delen
en verlaten staan in de auditlog (`links.collection.member_add`, `member_role`, `member_remove`,
`member_leave`), met de naam van de collectie en wie; links toevoegen of verwijderen in een gedeelde
collectie zoals gewoonlijk (`links.link.create`, `links.link.delete`) met `via` = `gedeeld`.

De plugin staat **standaard aan**: er gaat niets naar buiten en wie een collectie ziet, is aangemeld en
zit in een van je organisaties. Uit zetten kan onder *Instellingen > Plugins* > *Collecties delen met
mensen in Links*; dan ziet niemand nog wat gedeeld werd, maar de leden blijven bewaard en zijn er terug
als je de plugin weer aanzet.

## Kaarten (plugin `links-kaarten`)

Bovenaan Links kies je **Lijst** of **Kaarten**, zoals in Linkwarden; je browser onthoudt de keuze. Een
kaart toont bovenaan een afbeelding, daaronder dezelfde titel, host, collectie, tags, kopieën en knoppen
als in de lijst (ook *Selecteren* werkt). De plugin staat **standaard aan**; uit = enkel de lijst.

Welke afbeelding:

1. de **voorbeeldafbeelding** (`preview`) uit een Linkwarden-import;
2. of de afbeelding die de pagina zelf voor een voorbeeld opgeeft (`og:image` of `twitter:image`), die
   VaultX bij een **nieuwe leesbare kopie** mee bewaart (plugin `links-archief`). Met dezelfde beveiligde
   fetch als de kopie en de websitepictogrammen, hoogstens 512 KB en enkel PNG, JPEG of WebP, op de
   inhoud gecontroleerd (geen SVG). Lukt dat niet, dan lukt de kopie toch, zonder afbeelding; een vorige
   afbeelding blijft dan staan. *Opnieuw bewaren* vervangt ze. Staat `links-kaarten` uit, dan haalt VaultX
   geen afbeelding op;
3. anders de bovenkant van de **screenshot** uit Linkwarden;
4. anders het pictogram van de site.

De afbeeldingen laden pas als de kaart in beeld komt. In de auditlog staat bij `links.archive.save` enkel
of er een afbeelding bij kwam, niet haar adres.

## Bestanden bewaren (plugin `links-bestanden`)

Een pdf of afbeelding die je wil bijhouden, zoals een factuur, handleiding of foto van een
typeplaatje, bewaar je als **link zonder adres**, zoals de opgeladen bestanden in Linkwarden. De plugin
staat **standaard aan** (alles blijft in VaultX); uit zetten kan onder *Instellingen > Plugins* >
*Bestanden bewaren in Links*.

- **Link toevoegen** > **Bestand**: kies het bestand, met een titel (leeg = de bestandsnaam zonder
  extensie), beschrijving, collectie, tags en vastpinnen zoals bij een gewone link. Of **sleep** een
  bestand op Links: dan opent dat venster met het bestand al gekozen.
- Een **pdf** of een afbeelding in **PNG, JPEG, WebP of GIF**, tot **100 MB**. VaultX kijkt naar de
  inhoud (de eerste bytes), niet naar de naam of naar wat de browser zegt; iets anders weigert het.
- In de lijst staat het met 📄 of 🖼️ en de soort en grootte (*PDF · 1.6 MB*) in plaats van een host.
  De **titel opent het bestand** in een nieuw tabblad (de pdf-viewer of de afbeelding van je browser);
  **Downloaden** geeft het met de titel als bestandsnaam. Als kaart (plugin `links-kaarten`) is een
  afbeelding haar eigen voorbeeld; een pdf krijgt een pictogram.
- **Bewerken** werkt zoals bij een gewone link; het adres is optioneel. Vul je er toch een in, dan
  wordt het een gewone link en blijft het bestand erbij.
- **Zoeken** vindt een bestand op titel, beschrijving en tags (niet op de tekst in de pdf). Ctrl+O
  opent het bestand.

Hoe het opladen gaat: de browser stuurt het bestand in stukjes van **768 KB** (een stuk dat door de
verbinding mislukt, probeert hij nog twee keer), en daarna zet één verzoek de stukken in PostgreSQL
samen. Zo volstaat de standaardlimiet van nginx (`client_max_body_size 1m`): er is **geen extra
nginx-regel** nodig, ook niet in het nginx-template van ClusterForge. Een afgebroken upload
(*Afbreken*, het venster sluiten, een fout) haalt zijn stukken weg; wat toch blijft liggen, ruimt VaultX
na een halve dag op. Eén gebruiker kan tegelijk hoogstens 200 MB aan stukken hebben liggen.

Het bestand is een archief van de link: een pdf als `pdf`, een afbeelding als `screenshot`. Het staat
dus in PostgreSQL en in de nachtelijke back-up, maar niet in **Exporteren** (net als de andere
archieven): daar staat de link met een leeg adres, en een import slaat hem over met een melding. Een
gedeelde collectie (plugin `links-delen`) toont geen bestanden, Dubbels en *Kapotte links* slaan ze
over. In de auditlog staat bij `links.link.create` enkel `bestand` (`pdf` of `afbeelding`) en de
grootte, nooit de naam: die kan veel zeggen.

## Dubbele links opruimen (plugin `links-dubbels`)

Na een paar imports (Linkwarden, de bladwijzers van twee browsers) staat dezelfde pagina vaak meer dan
eens in Links. **Dubbels** in de zijbalk toont de links die op hetzelfde adres uitkomen, per groep met
de collectie, de datum, de tags, de kopieën en de markeringen van elke link. De plugin staat **standaard
aan** (alles blijft in VaultX); uit zetten kan onder *Instellingen > Plugins* > *Dubbele links opruimen*.

Hetzelfde adres betekent: na het opschonen gelijk. VaultX laat weg:

- volgcodes: alles wat met `utm_` begint, en `fbclid`, `gclid`, `msclkid`, `mc_cid`, `mc_eid`,
  `igshid`, `yclid`, `_hsenc`, `mkt_tok`, de campagnes van Matomo (`pk_campaign`, `mtm_source`, ...)
  en nog enkele (zie `TRACKING` in `backend/app/services/link_duplicates.py`);
- `www.` voor de host, de standaardpoort (80 of 443) en een `/` op het einde van het pad;
- het `#`-deel, behalve `#/…` en `#!…`: dat zijn de pagina's van een web-app.

http en https tellen als hetzelfde adres, de parameters in een andere volgorde ook. Hoofdletters in de
host tellen niet, in het pad wel (`/Docs` en `/docs` kunnen twee pagina's zijn); een andere
parameter (`?id=1` en `?id=2`) of een andere host (`shop.example.com`) is een andere pagina.

Per groep kies je welke link **blijft**; VaultX stelt er een voor: een vastgepinde, anders een in
een collectie, anders de oudste. **Samenvoegen** (twee klikken: *Zeker?*) houdt van die link het
adres, de collectie en de datum, en zet erbij wat de andere hebben:

- hun **tags**;
- hun **markeringen** (dezelfde tekst op dezelfde plaats maar één keer);
- hun **leesbare kopieën en archieven**, voor elke soort die de link nog niet heeft (van de nieuwste
  dubbel eerst), met de tekst van de pagina voor het zoeken;
- een titel of beschrijving als die van de link leeg is, en vastgepind als een van hen dat was;
- de leesstand (plugin `links-leeslijst`): wat je het laatst deed met een van hen.

Daarna gaan de andere weg. Alles of niets. **Alles samenvoegen** doet dat voor de eerste 200 groepen
met het voorstel; zijn er meer, dan zegt VaultX hoeveel er nog over zijn. In de auditlog:
`links.merge` met de aantallen en enkel de host, nooit het adres.

## Leeslijst (plugin `links-leeslijst`)

Zoals Pocket en Wallabag: zet een link op **Later lezen** met de bladwijzer naast de link (of vink
*Later lezen* aan bij *Link toevoegen*). **Leeslijst** in de zijbalk toont wat je zo bewaarde en nog niet
las, wat je het laatst erop zette eerst, met het aantal ernaast; *Oudste eerst* draait dat om. Het vinkje
naast de link zet hem op **Gelezen**: dan gaat hij van de leeslijst en staat hij onder *Gelezen* (de
knop bovenaan de leeslijst), het laatst gelezen eerst.

- Een link is ook **vanzelf gelezen** als je zijn leesbare kopie tot het einde leest: komt het einde van
  de tekst in beeld nadat je scrolde, dan zegt het venster *Gelezen: je las tot het einde.* Past de hele
  kopie meteen op het scherm, dan niet (openen is nog geen lezen): daarvoor is er *Markeren als gelezen*
  onder de kopie. Opende je de kopie vanuit een markering, dan ook niet.
- **Ongelezen** (het vinkje nog eens) zet een link terug op de leeslijst als hij erop stond. Een gelezen
  link opnieuw op *Later lezen* zetten maakt hem weer ongelezen, bovenaan de leeslijst.
- Ook een link die nooit op de leeslijst stond, kan je op *Gelezen* zetten.
- **Selecteren** heeft dan ook *Later lezen* en *Gelezen*: zo zet je in één keer een hele reeks op de
  leeslijst, of lees je ze in één keer "weg".
- **Exporteren** neemt de leesstand mee (`read_later_at` en `read_at`) en importeren zet hem terug; een
  link die hier al een leesstand heeft, houdt die. **Dubbels** samenvoegen houdt wat je het laatst deed
  met een van hen.

De plugin staat **standaard aan** (alles blijft in VaultX); uit zetten kan onder *Instellingen >
Plugins* > *Leeslijst in Links*. Dan zie je geen leeslijst en geen knoppen meer, maar wat erop stond,
blijft bewaard. Op of van de leeslijst zetten en lezen komen niet in de auditlog (lezen is geen beheer);
een bulkactie wel, zoals de andere (`links.bulk`).

## Bladwijzerbalk in Links (plugin `links-bladwijzerbalk`, experimenteel)

Met VaultX Invuller (vanaf 0.9.15) is de **bladwijzerbalk van je browser een collectie in Links**, in beide
richtingen. Een map op de balk is een subcollectie, een bladwijzer een link, in dezelfde volgorde.

- **Aanzetten**, per browser: klik op het VaultX-icoon > **Instellingen** > *Bladwijzerbalk in Links* >
  **Bladwijzerbalk syncen met een collectie in Links**. De extensie vraagt dan de toestemming voor je
  bladwijzers. De eerste keer maakt VaultX de collectie **Bladwijzerbalk** (*Bookmarks bar* in het Engels; hernoemen mag) en voegt samen wat
  al in Links en op de balk stond: niets gaat verloren, dubbels komen er één keer in.
- **Van de balk naar Links**: wat je op de balk toevoegt, hernoemt, verplaatst of verwijdert, staat binnen een
  minuut in Links (een halve minuut na de wijziging, en anders bij elke synchronisatie om de 5 minuten).
- **Van Links naar de balk**: een link toevoegen, hernoemen, verplaatsen of verwijderen in de collectie (of een
  submap) staat bij de volgende ronde op de balk van **elke** browser waar het aan staat. Een link die je in Links
  toevoegt, komt achteraan in zijn map.
- In Links staat *· Bladwijzerbalk* achter de collectie, en in die collectie sorteert de lijst standaard op
  **Volgorde van de balk** (ook de submappen in de zijbalk).
- Tags, beschrijving, leesbare kopieën, markeringen en de leesstand zitten niet op de balk en blijven bij de
  link, ook als je de bladwijzer hernoemt of naar een andere map sleept (VaultX herkent hem aan zijn adres).
- **Enkel in de browser** blijft wat Links niet kan bewaren: bookmarklets (`javascript:`), scheidingslijnen en
  slimme mappen (`place:`) van Firefox, interne pagina's (`chrome://`, `about:`) en mappen zonder naam. Ze
  blijven op hun plaats staan; het popupvenster zegt hoeveel. Een bestand in Links (link zonder adres) staat
  niet op de balk.
- **Grote verwijderingen** wachten op jou, zoals bij het VaultX-profiel: zou een browser minstens 20 bladwijzers
  en meer dan de helft uit Links halen (bv. een nieuw, leeg profiel), dan vraagt het popupvenster eerst
  **Toch doorvoeren** of **Terughalen uit Links**.
- **De collectie verwijderen** in Links haalt niets van de balk: bij de volgende ronde maakt de browser een nieuwe
  collectie met wat op zijn balk staat.
- Schrijven twee browsers (of jij in de webinterface) tegelijk, dan weigert VaultX de tweede (409) en voegt die
  opnieuw samen: er gaat geen wijziging verloren.

Met het **VaultX-profiel** erbij: dat synct dan de rest (andere bladwijzers, het Firefox-menu, de instellingen)
en laat de balk aan Links over. Het verschil: het profiel is end-to-end versleuteld, Links niet. Zoals de rest
van Links kan de server de adressen en titels van je balk lezen; daardoor werken zoeken, tags en leesbare
kopieën erop. In de auditlog staat per ronde met wijzigingen één regel `links.bar.sync` met aantallen en hosts,
nooit adressen.

API, met het kluistoken van de extensie: `GET /api/vaultx/links/bar` geeft `collection_id`, `revision` en de
boom (`{ "t": titel, "c": [...] }` voor een map, `{ "t": titel, "u": adres }` voor een bladwijzer);
`PUT /api/vaultx/links/bar` met `{ "base_revision", "tree" }` zet de collectie gelijk met die boom (409 als de
revisie niet meer de huidige is). Hoogstens 20.000 onderdelen en 30 mappen diep.

## Importeren

Opnieuw importeren is veilig. Een collectie met dezelfde naam op dezelfde plaats wordt
hergebruikt; een link met dezelfde URL in dezelfde collectie wordt aangevuld (tags,
vastgepind, beschrijving, ontbrekende archieven) in plaats van verdubbeld. Je kan dus
eerst de JSON-export importeren en later nog eens de database met de bestanden.

### Linkwarden draait nog: de export

In Linkwarden: Instellingen > Data > Export Data. In VaultX: Links > Importeren >
Linkwarden-export. Collecties met hun nesting, links, tags, vastgepinde links en de
originele datums komen mee. Gearchiveerde bestanden en markeringen zitten niet in die
export; daarvoor is de database-import hieronder. Opgeladen bestanden (een pdf of
afbeelding als link, zonder URL) zitten er ook niet in: de import slaat ze over en meldt
ze; de database-import neemt ze mee. Een VaultX-export importeer je op dezelfde plek, met
de markeringen erbij.

### Bladwijzers van je browser

Edge: Favorieten > ... > Favorieten exporteren (Chrome en Firefox hebben dezelfde
HTML-export). Links > Importeren > Browserbladwijzers. Alles komt onder de collectie
"Geïmporteerde bladwijzers", met je mappen als subcollecties. Tags (Firefox) en
beschrijvingen komen mee.

### Raindrop.io

In Raindrop.io: Instellingen > Backups > Export > CSV. In VaultX: Links > Importeren >
Raindrop.io (.csv). Alles komt onder de collectie "Raindrop.io", met je collecties als
subcollecties (een `/` in de map wordt een submap, zoals Raindrop.io zelf importeert). Wat in
*Unsorted* zit, komt in "Raindrop.io" zelf; wat in de prullenbak zit, slaat VaultX over, met een
melding hoeveel. Tags, de notitie (of anders het uittreksel) als beschrijving en de datum komen
mee, en een favoriet wordt vastgepind. Markeringen hebben in die export geen plaats in de tekst:
VaultX zet ze onder *Markeringen uit Raindrop.io* in de beschrijving. De afbeelding (`cover`)
haalt VaultX niet op: bewaar je een leesbare kopie, dan komt de voorbeeldafbeelding van de pagina
mee (zie *Kaarten* hierboven).

### Pocket

Pocket mailde een zip met `part_000000.csv` (en meer delen bij een lange lijst). Pak hem uit en
kies in Links > Importeren > Pocket (.csv) alle CSV-bestanden tegelijk: VaultX importeert ze na
elkaar en telt alles op. Alles komt in de collectie "Pocket", met de tags en de datum waarop je
het bewaarde. Met de plugin *Leeslijst in Links* aan komt wat ongelezen was op de leeslijst en
wat gearchiveerd was bij *Gelezen*. Pocket bewaarde niet wanneer je iets las: VaultX neemt het
tijdstip van bewaren. Staat de leeslijst uit, dan komen de links mee zonder leesstand en zegt de
import hoeveel; zet de plugin aan en importeer opnieuw, dan komt de leesstand er alsnog bij.

Koos je de verkeerde van de twee? Dan leest VaultX het bestand toch juist (Pocket heeft een kolom
`time_added`) en zegt het dat bij de meldingen. Hoogstens 100.000 links per bestand.

### Rechtstreeks uit de Linkwarden-database

Als Linkwarden niet meer draait maar de PostgreSQL-database er nog is. VaultX leest
enkel (read-only verbinding) en neemt collecties met nesting, links, tags, vastgepinde
links, datums en de opgeslagen paginatekst mee. Met `--files` ook de archieven en de
**opgeladen bestanden** (pdf's en afbeeldingen zonder URL): die worden een bestand in Links als de
plugin *Bestanden bewaren in Links* aan staat (anders meldt de import hoeveel er overgeslagen zijn).
Opnieuw importeren maakt ze niet dubbel: een bestand met dezelfde titel en datum in dezelfde
collectie staat er al.

Ook je **markeringen** (highlights) komen mee, met hun notitie: enkel die van de gekozen
Linkwarden-gebruiker, en alleen als de plugin *Markeringen in Links* aan staat (anders meldt
de import hoeveel er overgeslagen zijn). De kleur wordt de dichtste van VaultX: geel, groen,
blauw, en rood wordt roze. Een Linkwarden zonder markeringen geeft er gewoon geen.

Op de VaultX-server, als root:

```sh
set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend
export PGPASSWORD='wachtwoord-van-de-linkwarden-db'
DSN=postgresql://linkwarden@192.168.1.193:5433/linkwarden

# Welke Linkwarden-gebruikers zijn er?
/opt/vaultx/venv/bin/python -m app.cli import-linkwarden --dsn $DSN --list-users
# Enkel lezen en tellen
/opt/vaultx/venv/bin/python -m app.cli import-linkwarden --dsn $DSN --from jonas --dry-run
# Importeren naar je VaultX-account (gebruikersnaam of e-mail)
/opt/vaultx/venv/bin/python -m app.cli import-linkwarden --dsn $DSN --from jonas --to jonas \
  --files /pad/naar/linkwarden/data
```

- `--from` is de Linkwarden-gebruiker (id, gebruikersnaam of e-mail); weglaten mag als er
  maar één gebruiker met collecties is.
- `--files` is de map die Linkwarden als `STORAGE_FOLDER` gebruikt (standaard `data`, in
  Docker meestal het volume op `/data/data`). Kopieer die map eerst naar de VaultX-server
  (bv. `rsync -a oude-host:/pad/linkwarden/data/ /root/linkwarden-data/`). VaultX zoekt
  de bestanden op het pad dat in de database staat (`archives/<collectie>/<link>.pdf`,
  ...) en meldt hoeveel er ontbreken. Linkwarden met S3-opslag: download de bucket eerst
  naar een map.
- Heb je enkel een dump: zet die eerst terug in een tijdelijke database naast die van
  VaultX, met de VaultX-databasegebruiker als eigenaar, en wijs `--dsn` daarnaar:

  ```sh
  sudo -u postgres createdb -O vaultx linkwarden_oud
  sudo -u postgres pg_restore --no-owner --role=vaultx -d linkwarden_oud linkwarden.dump
  # (een .sql-dump: sudo -u postgres psql -d linkwarden_oud -f linkwarden.sql)
  /opt/vaultx/venv/bin/python -m app.cli import-linkwarden \
    --dsn "${VAULTX_DATABASE_URL%/*}/linkwarden_oud" --from jonas --to jonas --files ...
  sudo -u postgres dropdb linkwarden_oud   # achteraf
  ```
- Ook een JSON-export of bladwijzerbestand kan via de commandolijn:
  `--file export.json` of `--file bladwijzers.html` in plaats van `--dsn`.

Archieven staan in PostgreSQL (tabel `link_archives`), dus ook in de nachtelijke back-up.
Een archief mag hoogstens 100 MB zijn. De import via de webinterface mag tot 50 MB groot
zijn (nginx); staat NPM ervoor met een kleinere `client_max_body_size`, gebruik dan de
commandolijn.

## Wat nog komt

Zie `vaultx/fase-10/linkwarden-vergelijking.md` in het project:

2. VaultX archiveert verder zelf: de leesbare kopie is er (plugin `links-archief`);
   screenshot, pdf en volledige pagina vragen een headless Chromium. Zoeken in de tekst met het
   stukje tekst rond de treffer is er ook, en kaarten met de afbeelding van de pagina (plugin
   `links-kaarten`), en bestanden bewaren als link (plugin `links-bestanden`).
3. Delen met andere VaultX-gebruikers en teams is er (plugin `links-samenwerken`), en een publieke
   alleen-lezen pagina via een geheime link (plugin `links-delen`).
4. Markeringen in de leesbare versie zijn er (plugin `links-markeringen`), ook in *Exporteren*,
   importeren en de import uit de Linkwarden-database.

## Bewaren vanuit de browser

**VaultX Invuller** (de browserextensie van VaultX, vanaf 0.9.5) vervangt de browserextensie van
Linkwarden: rechtsklik > *VaultX* > *Pagina bewaren in Links…* (of *Link bewaren in Links…* op een
link), of in het popupvenster *Tab* > *Bewaren in Links*. Met collectie, tags en de geselecteerde
tekst als beschrijving; staat het adres er al, dan zegt de Invuller dat en werk je die link bij. Zie
[invuller.md](invuller.md#bewaren-in-links-095-plugin-links).

### Met de Linkwarden-extensie (plugin `links-linkwarden`)

Gebruik je liever de officiële browserextensie van Linkwarden (Chrome, Edge, Firefox, Safari), dan
bewaart die ook in VaultX. De plugin staat **standaard uit** (aan = een nieuwe manier om met een
sleutel in Links te schrijven); zet hem aan bij *Instellingen > Plugins*. Dan staat in de zijbalk van
Links **Linkwarden-extensie**:

1. Installeer de extensie ([Chrome Web Store](https://chromewebstore.google.com/detail/linkwarden/pnidmkljnhbjfffciajlcpeldoljnidn),
   [Firefox](https://addons.mozilla.org/firefox/addon/linkwarden/)).
2. Kies in de instellingen van de extensie de methode **API Key** en vul als adres je VaultX in,
   gevolgd door `/api/linkwarden` (bv. `https://vaultx.example.com/api/linkwarden`; het venster
   toont het juiste adres om te kopiëren).
3. Maak in het venster een **sleutel** (`vxl_…`, 30 dagen tot een jaar geldig) en plak hem in het
   veld *API Key*. Je ziet hem één keer; VaultX bewaart enkel een hash.

Wat werkt: een pagina bewaren met naam, beschrijving, collectie en tags (bestaande tags kiezen of
nieuwe typen), het rechtermuismenu (*Add link to Linkwarden*, *Save all tabs to Linkwarden*), het
teken op de knop als een pagina al in Links staat, en *Upload image from browser* (een screenshot van
de pagina, PNG, tot 10 MB; komt bij de link als screenshot). De standaardcollectie *Unorganized*
bewaart zonder collectie; een andere naam bewaart in je collectie met die naam op het hoogste niveau,
en die maakt VaultX als ze nog niet bestaat (zoals Linkwarden).

Wat niet werkt: aanmelden met gebruikersnaam en wachtwoord (de extensie zegt dan *Invalid
credentials*); de sleutel is de enige manier, en hij werkt enkel voor deze routes, nooit voor je
kluis, notities of `/api/v1`. Afmelden in de extensie laat de sleutel geldig: intrekken doe je in
VaultX, in hetzelfde venster.

De **gsm-app van Linkwarden** is experimenteel en staat zo ook in het venster *Linkwarden-extensie*:
ze gebruikt veel meer van de Linkwarden-API (aanmelden met een wachtwoord, het overzicht, lezen,
archieven) en werkt nog niet met VaultX. Bewaren vanaf je gsm gaat via VaultX als app (hieronder).

Linkwarden telt met getallen, VaultX met UUID's: het getal van een collectie, tag of link in de
extensie zijn de eerste 6 bytes van de UUID. In de auditlog staat een link die zo binnenkwam als
*Link toevoegen: …, via de Linkwarden-extensie*, en een screenshot als *Screenshot bij een link
opladen*. Op de nodes laat nginx voor dat opladen 12 MB door (`deploy/debian/nginx-vaultx.conf`,
route `/api/linkwarden/api/v1/archives/<n>`); zonder die regel geeft een screenshot boven 1 MB een
fout, maar de link zelf is dan wel bewaard.

## Bewaren vanaf je gsm

Installeer VaultX als app (plugin `app-installeren`, zie [app.md](app.md)); op Android staat VaultX
dan bij **Delen**. Een pagina delen opent *Link toevoegen* met adres en titel al ingevuld (het eerste
`http(s)://`-adres uit wat de app deelde). Bewaren doe je zelf met *Toevoegen*; zonder adres in wat
je deelde, zegt het venster dat. De browser opent daarvoor `/links/delen?title=…&text=…&url=…`.

## API

Alles onder `/api/v1/links` (sessie of Authentik-token, zoals de rest van de API):
`GET/POST /collections`, `PATCH/DELETE /collections/{id}`, `GET /tags`,
`PATCH/DELETE /tags/{id}`, `GET /` (zoeken: `q`, `collection_id`, `unsorted`, `tag`,
`pinned`, `reading`, `sort`, `limit`, `offset`; bij `q` geeft elke link die in de tekst gevonden werd `snippet`:
stukken `{text, hit}`, gewone tekst), `POST /`, `GET/PATCH/DELETE /{id}`,
`GET /{id}/archives/{screenshot|pdf|readable|page|preview}` (`download=true`: als bestand), `POST
/import`, `GET /export`, `GET /quick` (al je links compact voor de snelkiezer: titel, adres, tags,
collectie, vastgepind, en `file` = `pdf` of `screenshot` voor een bestand), `POST /bulk` (`ids` tot 1000, `action` = `move`, `tag`, `untag`, `pin`,
`unpin`, `delete`, of met de plugin `links-leeslijst` `later` en `read`, met `collection_id` of `tags`;
geeft `changed`), met de plugin `links-leeslijst`: `GET /reading` (`later` = op de leeslijst, `read` =
gelezen), `PUT /{id}/reading` (`later` en/of `read`, `true` of `false`; geeft de link) en `reading` =
`later` of `read` bij `GET /` (Nieuwste eerst = het laatst erop gezet of gelezen); een link heeft dan
`read_later_at` en `read_at`, en `POST /` neemt `read_later`. Met de plugin `links-dubbels`:
`GET /duplicates` (groepen met `key`, `keep` = het voorstel en `links`; hoogstens 200, met
`total_groups`, `total_links` en `truncated`), `POST /duplicates/merge` (`keep` en `remove`, tot 100
links; anders dan hetzelfde adres = 422) en `POST /duplicates/merge-all` (geeft `remaining`), met de
plugin `links-bestanden`: `PUT /bestanden/{upload_id}/{n}` (stuk `n` vanaf 0, hoogstens 768 KB, als
`application/octet-stream`; `upload_id` = een UUID die je zelf kiest; opnieuw sturen vervangt het
stuk), `POST /bestanden/{upload_id}` (`parts`, `size`, `file_name`, `name`, `description`,
`collection_id`, `tags`, `pinned`; geeft de nieuwe link met een leeg adres, 413 te groot, 422 niet
volledig of geen pdf of afbeelding) en `DELETE /bestanden/{upload_id}` (afbreken), met de plugin `links-rss`: `GET/POST /feeds`, `GET/POST /feeds/opml` (OPML exporteren en importeren), `PATCH/DELETE /feeds/{id}`
en `POST /feeds/{id}/refresh`, en met de plugin `links-archief`: `POST /archief/{id}` (leesbare kopie
bewaren of vernieuwen), `DELETE /archief/{id}`, `GET/PUT /archief/instellingen` (`auto`: `uit`,
`zelf` of `alles`) en `POST /archief/opnieuw`. Een link heeft dan ook `archive_status` (`wachtrij` of
`mislukt`) en `archive_error`. Met de plugin `links-controle`: `GET /controle` (`kapot`,
`onbereikbaar`, `overgeslagen`, `nagekeken`, `links`), `POST /controle/{id}` (meteen nakijken; 429
binnen 30 seconden) en `broken=true` bij `GET /`; een kapotte link heeft `check_status` (`kapot`),
`check_reason` en `check_since`. Met de plugin `links-delen`: `GET /shares` (optioneel
`collection_id`), `POST /shares` (`collection_id`, `label`, `days` = 1, 7, 30, 90 of 365,
`include_subcollections`; geeft `share` en enkel dan `url`) en `DELETE /shares/{id}`; zonder login
`POST /api/v1/gedeeld` met `{"token": …}` (404 = onbekend of ingetrokken, 410 = verlopen). Met de
plugin `links-samenwerken`: `GET /sharing` (per eigen collectie het aantal leden, en `shared_with_me`),
`GET/POST /collections/{id}/members` (`user_id` of `team_id`, `role` = `view` of `edit`; 409 = al lid),
`GET /collections/{id}/members/candidates` (`q`), `PATCH /collections/{id}/members/{member_id}` (`role`)
en `DELETE /collections/{id}/members/{member_id}` (de eigenaar, of jezelf); voor wat met jou gedeeld is
`GET /shared` (de collecties met `role`, `owner` en `member_id`), `GET/POST /shared/{collection_id}/links`
(`q`, `limit`, `offset`; geeft ook je `role`), `PATCH/DELETE /shared/links/{id}` en
`GET /shared/links/{id}/archives/{kind}`. Met de plugin `links-markeringen`: `GET /markeringen` (zoeken: `q`, `color` = `geel`, `groen`, `blauw` of
`roze`, `limit`, `offset`; elke markering met `link_name`, `link_url` en `link_has_copy`),
`GET/POST /markeringen/link/{id}` (`text`, `prefix`, `suffix`, `start`, `color`, `note`),
`PATCH /markeringen/{id}` (`color`, `note`) en `DELETE /markeringen/{id}`; een link heeft dan
`highlight_count`, en bij een zoekterm (`GET /links?q=`) die in een markering staat `highlight_match`
(`id`, `color`, `in_note` en `parts` zoals bij `snippet`). Zie `/api/docs`.

Met de plugin `links-linkwarden`: `GET/POST /linkwarden/keys` (`name`, `expires_in_days`; geeft `key`
en enkel dan `token`) en `DELETE /linkwarden/keys/{id}`; met zo'n sleutel (`Authorization: Bearer
vxl_…`) onder `/api/linkwarden/api/v1`: `GET /collections`, `GET /tags`, `GET /search`
(`searchQueryString`, ook `url:<adres>`), `POST /links`, `PUT/DELETE /links/{n}`, `POST
/archives/{n}?format=0|1|2` (multipart `file`), `GET /users/me`, `GET /config`, in de vorm van
Linkwarden (`{"response": …}`, ook bij een fout).

Voor VaultX Invuller (met het kluis-token van de extensie, niet de sessie): `POST
/api/vaultx/links/lookup` (`url`; geeft de links met dat adres, hoogstens 5, met `exact`, plus je
collecties en de meest gebruikte tags), `POST /api/vaultx/links` en `PATCH /api/vaultx/links/{id}`.
