# VaultX Invuller (browserextensie)

VaultX Invuller vult je logins uit je VaultX-kluis automatisch in, zoals een
mens: gebruikersnaam, wachtwoord en eventueel de tweestapscode (TOTP), en dan
Enter. Niet via SAML of OAuth in de apps: in de apps en in Nginx Proxy Manager
verandert niets.

Werkt in Chrome, Edge en Firefox (Manifest V3). De code staat in `extension/`.

Vanaf 0.6.0 is het popupvenster ook een volledige kluis, zoals de Bitwarden-extensie: zoeken,
alle itemtypes bekijken, aanmaken en bewerken, mappen, bijlagen, prullenbak, generator en
instellingen, in het Nederlands of het Engels (zie [De kluis in het popupvenster](#de-kluis-in-het-popupvenster-060)).

## Installeren

Een Web Store is niet nodig. Het makkelijkst: in VaultX, menu **Browserextensies**. Die pagina
ziet welke browser je gebruikt, biedt de juiste download aan, toont welke versie in deze browser
staat en welke van je browsers een update nodig hebben.

Eén bron (`extension/`), twee pakketten met elk hun eigen manifest (`extension/build.mjs`, mee
gebouwd met de webinterface naar `/extensies/`):

| Pakket | Voor | Verschil in het manifest |
|--------|------|--------------------------|
| `vaultx-invuller-<versie>-chromium.zip` | Chrome, Edge, Chromium, Brave, Opera, Vivaldi | `background.service_worker`, beheerde instellingen (`managed_schema.json`) |
| `vaultx-invuller-<versie>-firefox.xpi` | Firefox, LibreWolf, Zen (140 of nieuwer; Firefox voor Android 142 of nieuwer) | `background.scripts`, gecko-id `vaultx-invuller@vaultx.local`, `data_collection_permissions` |
| `vaultx-invuller-<versie>-store.zip` | Chrome Web Store en Edge Add-ons (beheerder, [invuller-store.md](invuller-store.md)) | zoals de Chromium-zip, met `manifest.json` bovenaan in de zip |

**Chrome, Edge en Chromium**

1. Download de zip (Browserextensies) en pak hem uit naar een vaste map.
2. Open `chrome://extensions` (Edge: `edge://extensions`) en zet **Ontwikkelaarsmodus** aan.
3. **Uitgepakte extensie laden** en kies de map `vaultx-invuller`.
4. Maak de extensie vast in de werkbalk (puzzelstukje → punaise).

Bijwerken: de nieuwe zip uitpakken over dezelfde map en op ↻ klikken; je blijft aangemeld. Sinds
0.9.17 heeft de uitgepakte extensie een vast ID (`cknibemnkmmjdcnbknddiffjahcfapea`, uit `key` in de
manifest): laad je een nieuwe versie uit een andere map, dan vervangt Chrome de oude in plaats van er
een tweede naast te zetten. Eén keer, bij de overstap naar 0.9.17, krijg je nog een nieuwe extensie:
verwijder de oude en meld opnieuw aan. De
extensie meldt zelf wanneer er een nieuwere is ([updatekanaal en melding](#bijwerken-updatekanaal-en-melding-097));
uit de Chrome Web Store of Edge Add-ons werkt ze zichzelf bij ([invuller-store.md](invuller-store.md)).

**Firefox, LibreWolf en Zen**

- Met een door Mozilla ondertekende versie in VaultX: één klik op **Installeren** op
  Browserextensies (Firefox vraagt eerst of de site extensies mag installeren).
- Even testen, elke Firefox: `about:debugging#/runtime/this-firefox` → **Tijdelijke add-on
  laden** → kies het .xpi. Weg na een herstart.
- Blijvend zonder handtekening: enkel LibreWolf, Firefox Developer Edition, Nightly en ESR, met
  `xpinstall.signatures.required = false` in `about:config`. Gewone Firefox en Zen weigeren dat.

**Ondertekenen voor Firefox** (eenmalig per versie, gratis en niet openbaar): maak een API-sleutel
op addons.mozilla.org (Tools → Manage API Keys) en zet hem als repository-secrets
`AMO_JWT_ISSUER` en `AMO_JWT_SECRET`; start dan de workflow **Invuller ondertekenen voor Firefox**
(of draai `npx web-ext sign --channel=unlisted` in de uitgepakte Firefox-map). Laad het
ondertekende .xpi op in VaultX (Browserextensies → Ondertekende Firefox-versie, beheerder). VaultX
controleert dat het VaultX Invuller is en dat Mozilla tekende, en levert het openbaar uit op
`/api/v1/browser-extensions/firefox.xpi` (ook voor een Firefox-policy `ExtensionSettings`). Geef de
workflow het adres van het updatekanaal mee, dan werkt Firefox de Invuller daarna zelf bij
([updatekanaal en melding](#bijwerken-updatekanaal-en-melding-097)).

## Instellen

Klik op het VaultX-icoon en vul in:

- **Adres van VaultX**, bv. `https://vaultx.example.com` (of het LAN-adres, ook met https). Sinds 0.9.9
  weigert de extensie een adres met `http://`, behalve `localhost` en `127.0.0.1`: over http gaan je
  login en je token onversleuteld over het netwerk. Stond er nog een http-adres, dan synchroniseert
  ze niet meer tot je afmeldt en opnieuw aanmeldt met https (ontgrendelen lukt intussen wel);
- je **e-mail** en **master password** van de kluis (dezelfde als in de
  Bitwarden-apps);
- staat tweestapsverificatie aan op je kluis, dan vraagt de extensie de code
  uit je authenticator-app (of je herstelcode). Een beveiligingssleutel kan in
  de extensie niet: gebruik dan de herstelcode of zet ook een
  authenticator-app aan.

De extensie verschijnt in VaultX bij **Mijn kluis → Apps, apparaten en beveiliging** als
"VaultX Invuller (Chrome)" en kan daar afgemeld worden.

**Afgemeld door VaultX** (0.9.4): na een nieuw master password, een nieuwe sleutel voor je kluis
([sleutelrotatie](sleutelrotatie.md)), *Overal afmelden* of als je het apparaat afmeldt, kent VaultX
de extensie niet meer. Ze meldt dan zelf netjes af: de lokale kopie van je kluis (versleuteld met de
vorige sleutel) en het token zijn weg, en het aanmeldscherm zegt waarom. Meld opnieuw aan met je
master password. Vroeger bleef ze een fout tonen tot je zelf afmeldde, en ontgrendelde ze na een
sleutelrotatie nog met de vorige sleutel.

## Wat er gebeurt

- **Synchroniseren** bij het aanmelden, bij het openen van de browser, elke 5
  minuten en meteen bij een wijziging (live, zoals de Bitwarden-apps). De
  kluis blijft versleuteld opgeslagen in de extensie.
- **Ontgrendeld** blijft de kluis tot je de browser sluit, op
  **Vergrendelen** klikt, of na de tijd in *Instellingen > Beveiliging > Vergrendelen na*
  zonder activiteit (standaard 1 uur, tot 0.9.7 was dat 12 uur; ook "als de computer vergrendelt" of
  "als de browser sluit"). Daarna vraagt de extensie je master password (of meldt ze je af, als je dat koos).
  Ontgrendelen kan ook als VaultX onbereikbaar is: de versleutelde kluis staat lokaal.
- **Ontgrendelen met Authentik**: ben je via Authentik (met MFA) bij VaultX
  aangemeld, dan gaat de kluis vanzelf open, zonder master password. Na de
  eerste keer ontgrendelen met je master password registreert de extensie
  zich daarvoor; in het popupvenster staat dan "Ontgrendelen met Authentik
  staat aan op deze browser". Is je VaultX-sessie verlopen, dan meldt de
  extensie zich stil opnieuw aan via Authentik in een tabblad op de
  achtergrond, dat meteen weer sluit; het aanmeldscherm van Authentik
  verschijnt daar nooit. Meld je je af bij Authentik, of wordt het apparaat
  ingetrokken, dan vergrendelt de extensie. Zelf op **Vergrendelen** klikken
  houdt de kluis dicht tot je **Ontgrendelen met Authentik** of je master
  password gebruikt. Zie [Authentik](authentik.md#kluis-openen-met-authentik-vaultx-invuller)
  voor de regels (MFA, 12 uur, intrekken). Sinds 0.9.12 staat de sleutelhelft van de browser
  enkel in het geheugen, nooit op schijf: na het opnieuw starten van de browser opent Authentik de
  kluis pas weer na één keer je master password of pincode (zie *Ontgrendelen met pincode*: een
  pincode van 6 cijfers kan een herstart overleven).
- **Invullen** op een pagina met een loginformulier:
  - gebruikersnaam en wachtwoord, dan Enter;
  - een login in twee stappen (eerst gebruikersnaam, dan wachtwoord): elke
    stap apart, telkens met Enter;
  - een stap met een eenmalige code: de TOTP-code uit het item, dan Enter;
  - **pas na een klik** (standaard op een nieuwe site, sinds 0.9.10): rechts in het veld staat een
    klein blauw VaultX-icoon. Een klik erop (of pijl omlaag in het veld) opent het keuzemenu met de
    passende logins; pas als je er een kiest, vult de extensie in. Tot dan staat er niets in de pagina
    dat een script op die site kan lezen (Invuller ronde 2, 14/12). Vink in het menu *Voortaan
    automatisch invullen op deze site* aan, of zet het op *Tab* (*Automatisch invullen op deze site*),
    en die site vult voortaan vanzelf in;
  - **automatisch** (een site waarvoor je dat koos, of alle nieuwe sites met *Instellingen > Invullen >
    Op nieuwe sites automatisch invullen*): één passend item vult zichzelf in. Meerdere: een klein
    keuzemenu onder het veld (ook met het toetsenbord: pijl omlaag, Enter). Het item dat je kiest
    (in het menu of het popupvenster) wordt de **standaard voor die site**:
    de volgende keer vult de extensie het zelf in en drukt op Enter, zoals bij
    single sign-on. Het popupvenster toont "standaard op deze site" en
    **Keuze voor deze site vergeten**;
  - in het popupvenster staat bij elke passende login een knop **Invullen**, en de sneltoets
    *Login invullen* werkt ook op een site die pas na een klik invult.
- Wat je zelf al typte, wordt niet overschreven (je ziet dan enkel het icoon).
- *Instellingen > Invullen > Keuze per site* toont de sites waar je zelf koos; weghalen zet een
  site terug op de instelling voor nieuwe sites. Die keuzes gaan mee met het VaultX-profiel.

### Instellingen in het popupvenster

| Instelling | Standaard | Uit |
|---|---|---|
| Op nieuwe sites automatisch invullen | **uit** (sinds 0.9.10) | pas na een klik op het VaultX-icoon in het veld (of **Invullen** in het popupvenster); per site te kiezen |
| Daarna zelf op Enter drukken | aan | wel invullen, niet versturen (behalve items met `vx:enter = ja`) |
| Meldingen in de pagina tonen (bv. *inloggen lukte niet*) | **uit** (sinds 0.4.1) | geen melding in de pagina; een mislukte login staat wel op *Mijn kluis* > *VaultX Invuller* |
| Die vragen ook in de pagina zelf tonen (*Opslaan in VaultX?*, 0.9.0) | aan | enkel het **+** op het icoon en de kaart op *Tab* |

De meldingen staan standaard uit: meldingen gaan straks via ntfy. VaultX zelf gebruikt geen
browsermeldingen of web push (ook de Bitwarden-apps krijgen `pushTechnology 0`: enkel de live
synchronisatie via `/notifications/hub`).

Een veld `vx:enter` in het item wint altijd van de tweede instelling.

### Per item

Voeg in het item (webkluis of Bitwarden-app) een eigen veld toe:

| Veld | Waarde | Effect |
|---|---|---|
| `vx:enter` | `nee` | wel invullen, niet zelf op Enter drukken |
| `vx:invullen` | `nee` | nooit automatisch; enkel via het keuzemenu of het popupvenster |

Items met **Master password opnieuw vragen** vult de extensie nooit vanzelf in. In het popupvenster
kan het wel: na je master password (dat item blijft dan 5 minuten open, tot de kluis vergrendelt).

## De kluis in het popupvenster (0.6.0)

Het popupvenster heeft onderaan vier tabbladen, zoals de Bitwarden-extensie:

| Tabblad | Wat |
|---|---|
| **Tab** | De logins voor de pagina die open staat: **Invullen**, gebruikersnaam, wachtwoord of verificatiecode kopiëren, **Alles kopiëren** (0.9.6, [na elkaar plakken](#alles-kopiëren-na-elkaar-plakken-096)), *Login toevoegen voor deze site* (naam en adres staan al klaar). Ook je kaarten en identiteiten (uit te zetten in Instellingen). |
| **Kluis** | Alle items met **zoeken** (naam, gebruikersnaam, website); in de lijst kopieer je de gebruikersnaam, het wachtwoord en (0.9.6) de verificatiecode van een login, of **Alles kopiëren**. Verder filters op type, map, gedeelde kluis en collectie, favorieten, het **archief** (0.9.1: wat je in een Bitwarden-app of de webkluis archiveerde; dat vult de Invuller nooit in) en de **prullenbak**. Een item openen toont alles: wachtwoord tonen of kopiëren, de live verificatiecode, websites openen, kaart, identiteit, SSH-sleutel, notities, eigen velden, bijlagen downloaden en de wachtwoordgeschiedenis. **+** maakt een nieuw item (login, kaart, identiteit, notitie, SSH-sleutel). |
| **Generator** | Wachtwoord (lengte, tekensoorten, minima, zonder tekens die op elkaar lijken), wachtzin (EFF-woordenlijst) of gebruikersnaam (woord, plus-adres, catch-all), met een geschiedenis die versleuteld in de browser blijft. |
| **Instellingen** | Account (synchroniseren, vergrendelen, afmelden), beveiliging, invullen, weergave, mappen, VaultX-profiel. |

Bewerken kan alles wat de webkluis kan: alle velden, websites met hoe ze herkend worden, eigen
velden, map, favoriet, *master password opnieuw vragen*, klonen, naar een gedeelde kluis
verplaatsen (met de bijlagen), naar de prullenbak, terugzetten of definitief verwijderen, en
bijlagen toevoegen of verwijderen (tot 100 MB, versleuteld in de extensie). Een gewijzigd wachtwoord
gaat naar de wachtwoordgeschiedenis van het item (hoogstens 5, zoals Bitwarden). Alles wordt
versleuteld in het Bitwarden-formaat: de Bitwarden-apps en de webkluis lezen het zoals altijd.
Het popupvenster ziet enkel namen en gebruikersnamen tot je een item opent; geheimen komen pas dan
uit de achtergrond, en enkel van dat item.

Met het icoon rechtsboven opent het venster in een eigen venster; *Tab* volgt dan het tabblad dat
je in de browser kiest.

### Talen

Nederlands of Engels: standaard de taal van de browser (Nederlands als de browser Nederlands is,
anders Engels), of zelf te kiezen in *Instellingen > Weergave > Taal*. Dat geldt voor het
popupvenster, het keuzemenu en de meldingen in de pagina. Meldingen die van de VaultX-server
komen, blijven in het Nederlands.

### Instellingen (0.6.0)

| Instelling | Standaard | |
|---|---|---|
| Vergrendelen na | 1 uur | 1, 5, 15 of 30 minuten, 1, 4 of 12 uur zonder activiteit, als de computer vergrendelt, of als de browser sluit |
| Na de time-out | Vergrendelen | of *Afmelden* (dan opnieuw aanmelden met je master password) |
| Klembord leegmaken | na 30 seconden | nooit, of na 10 s tot 5 minuten, voor wat je met de extensie kopieerde |
| Taal | Automatisch | Nederlands, English |
| Thema | Systeem | Licht, Donker |
| Website-iconen tonen | aan | iconen komen van je eigen VaultX (`/icons/<host>/icon.png`), nooit van een externe dienst |
| Kaarten en identiteiten op *Tab* | aan | |

Ook deze instellingen kunnen via een policy vastgezet worden (`managed_schema.json`).

Sinds 0.9.8 (Invuller ronde 2, 14/12) vergrendelt de extensie standaard na 1 uur zonder activiteit
(was 12 uur) en maakt ze het klembord na 30 seconden leeg (was nooit). Wie die instelling al zelf
koos, houdt zijn keuze; enkel de standaard veranderde.

### Toestemmingen

Nieuw in 0.6.0: `idle` (vergrendelen als de computer vergrendelt), `clipboardWrite` en in Chrome
`offscreen` (het klembord leegmaken vanuit de achtergrond) en `unlimitedStorage` (grote kluizen).
Firefox vraagt bij het bijwerken om die toestemmingen te bevestigen.

## Wat 0.7.0 toevoegt: Send, opslaan, contextmenu, sneltoetsen, pincode, exporteren

### Send

Tabblad **Send** (naast *Kluis*): tekst of een bestand (tot 100 MB) veilig delen via een link, zoals
in Bitwarden. Kies hoe lang de Send bestaat (1 uur tot 30 dagen; VaultX laat hoogstens 31 dagen toe),
eventueel een vervaldatum, een maximum aantal keer openen, een wachtwoord, je e-mailadres verbergen
of de Send tijdelijk uitzetten. Na het opslaan staat de link op het klembord (vinkje *Link kopiëren na opslaan*). De inhoud wordt in de
extensie versleuteld; de sleutel zit enkel in het deel van de link na `#` en komt nooit op de
server. Bewerken, wachtwoord weghalen, link opnieuw kopiëren en verwijderen kan ook. Staat de
plugin `sends` uit, dan zegt het tabblad dat.

### Login opslaan of wachtwoord bijwerken

Typ je zelf een login op een site waar de kluis er nog geen heeft, of een ander wachtwoord dan in
het item, dan krijgt het icoon van de extensie een oranje **+**. In het popupvenster staat bovenaan
**Login opslaan?** of **Wachtwoord bijwerken?** met *Opslaan/Bijwerken*, *Bewerken* (eerst
aanpassen), *Niet nu* en *Nooit voor deze site*. Vanaf 0.9.0 vraagt de pagina het ook zelf, na een
geslaagde login (zie [Opslaan in VaultX? in de pagina](#opslaan-in-vaultx-in-de-pagina-090)).
Regels:

- enkel als de kluis ontgrendeld is en je zelf op de knop klikte of Enter drukte;
- het voorstel blijft 10 minuten, enkel in het geheugen van de browser;
- passen meerdere items, dan gokt de extensie niet: geen voorstel om bij te werken;
- niet op VaultX zelf, niet voor LDAP-apps (ESSO), niet voor items die je niet mag bewerken;
- *Instellingen > Invullen*: beide vragen apart uit te zetten, en de lijst *Nooit vragen om op te
  slaan* (een site geldt ook voor zijn subdomeinen).

Zonder voorstel toont het icoon (blauw) hoeveel logins op de pagina passen (uit te zetten in
*Instellingen > Weergave*).

### Kaarten en identiteiten invullen

Op *Tab* heeft elke kaart en identiteit een knop **Invullen**: de extensie herkent de velden van
een betaal- of adresformulier (via `autocomplete`, het label, de naam of de placeholder): naam op
de kaart, nummer, vervaldatum (één veld MM/JJ of maand en jaar apart, ook keuzelijsten),
beveiligingscode, merk, en voor identiteiten aanspreking, voornaam, tweede voornaam, achternaam of
volledige naam, e-mail, telefoon, bedrijf, adres (tot 3 regels), postcode, stad, provincie, land,
gebruikersnaam, rijksregister-, paspoort- en rijbewijsnummer. Enkel in de pagina en iframes van hetzelfde domein: een betaalveld in
een iframe van een ander domein vult ze bewust nooit in. Items met *master password opnieuw
vragen* vragen eerst je master password.

### Contextmenu (rechtermuisknop)

Rechtsklik op een pagina > **VaultX**: *Automatisch invullen*, *Gebruikersnaam kopiëren* en
*Wachtwoord kopiëren* (telkens de logins voor deze pagina), *Verificatiecode kopiëren* (als een
login er een heeft), *Wachtwoord genereren (gekopieerd)* (in het veld zetten en kopiëren),
*Kaart invullen* en *Identiteit invullen*. Is de kluis vergrendeld, dan staat er enkel *Kluis
ontgrendelen…*. Uit te zetten in *Instellingen > Invullen*. Vanaf 0.9.5 ook *Pagina bewaren in
Links…* en (op een link) *Link bewaren in Links…*, zie [Bewaren in Links](#bewaren-in-links-095-plugin-links).

### Sneltoetsen

| Sneltoets | Wat |
|---|---|
| Alt+Shift+V | popupvenster openen |
| Alt+Shift+L | login invullen op deze pagina (het standaarditem of het enige dat past; anders het keuzemenu) |
| Alt+Shift+G | wachtwoord genereren, in het veld zetten en kopiëren |
| (geen) | kluis vergrendelen: zelf een toets kiezen |

Gekozen zodat ze niet botsen met de Bitwarden-extensie (Ctrl+Shift+L/Y/9). Aanpassen: in Chrome en
Edge via *Instellingen > Sneltoetsen > Sneltoetsen wijzigen* in het popupvenster (`chrome://extensions/shortcuts`,
`edge://extensions/shortcuts`), in Firefox via `about:addons` > tandwiel > *Sneltoetsen voor
extensies beheren*.

### Ontgrendelen met pincode

*Instellingen > Beveiliging > Ontgrendelen met pincode instellen*. Zoals in Bitwarden wordt de
pincode een sleutel die je versleutelde kluissleutel lokaal ontsluit; de pincode gaat nooit naar de
server. Sinds 0.9.11 met een eigen sleutelafleiding: **Argon2id** (3 iteraties, 64 MiB,
parallelisme 4) met een eigen willekeurige salt, ook als je account PBKDF2 gebruikt.

- Standaard vraagt de extensie je master password na het opnieuw starten van de browser: de
  pincode-sleutel staat dan enkel in het geheugen, en de pincode mag alles zijn behalve leeg.
- Zonder dat vinkje **overleeft de pincode een herstart**. De versleutelde kluissleutel staat dan
  op schijf, en wie je browserprofiel kopieert, kan daar pincodes op proberen zonder de teller.
  Zo'n pincode heeft daarom **minstens 6 cijfers** (enkel cijfers).
- Na **5 foute pincodes** is de pincode weg en is je master password nodig. Elke poging telt meteen,
  ook als je het venster halverwege sluit.
- Ontgrendelen met Authentik blijft werken; een nieuwe kluissleutel (bv. na het wijzigen van je
  master password) maakt de pincode ongeldig.

Een pincode van vóór 0.9.11 gaat bij de volgende ontgrendeling vanzelf over naar Argon2id. Overleefde
hij een herstart maar heeft hij geen 6 cijfers, dan werkt hij daarna enkel nog tot de herstart;
*Instellingen > Beveiliging* zegt dat en biedt *Nieuwe pincode instellen*.

### Kluis exporteren

*Instellingen > Kluis > Kluis exporteren*, met je master password:

| Formaat | Wat |
|---|---|
| **.json (versleuteld)** (standaard) | Bitwarden-formaat *beveiligd met wachtwoord*: versleuteld met een eigen bestandswachtwoord (PBKDF2-SHA256, 600.000 rondes). Bitwarden en VaultX lezen het in met dat wachtwoord |
| .json | Bitwarden-JSON, **onversleuteld** |
| .csv | Bitwarden-CSV, **onversleuteld**; enkel logins en notities (de rest telt de extensie als overgeslagen) |

Enkel je eigen items (geen gedeelde kluizen) zonder de prullenbak en zonder bijlagen, zoals de
Bitwarden-extensie. Passkeys gaan mee sinds 0.8.0 (zie hieronder).

### Toestemmingen (0.7.0)

Nieuw: `contextMenus` (het contextmenu). Firefox vraagt bij het bijwerken om die te bevestigen.

### Bewust niet

SSH-sleutels maken (118), e-mailaliassen via een externe dienst en wisselen tussen meerdere
accounts. Passkeys kwamen in 0.8.0, passkeys aanmaken en ontgrendelen met je vingerafdruk in 0.9.16.

## Aanmelden met een passkey uit de kluis (0.8.0, plugin `passkeys`)

De Bitwarden-apps bewaren passkeys (FIDO2) bij een login in je kluis (`login.fido2Credentials`,
elk veld versleuteld met de sleutel van het item). Vraagt een site om een passkey
(`navigator.credentials.get`) en heeft je kluis er een voor die site, dan opent de Invuller een
klein venster **Aanmelden met een passkey**: welke site vraagt het, voor welk domein, en met welk
account. Na **Aanmelden** ondertekent de extensie de aanmelding met de sleutel uit de kluis, zoals
een beveiligingssleutel dat doet. De site ziet een gewone passkey-aanmelding.

- **Andere sleutel of dit apparaat** geeft de vraag terug aan de browser (YubiKey, telefoon,
  Windows Hello). **Annuleren** of het venster sluiten = de site krijgt "niet toegestaan", zoals
  wanneer je de vraag van de browser wegklikt.
- Heeft de kluis geen passkey voor de site, is ze vergrendeld (en lukt ontgrendelen met Authentik
  niet), staat de instelling uit of de plugin `passkeys` in VaultX: dan antwoordt de browser zelf,
  zonder venster. Ook de keuze van passkeys in het invulveld van de browser ("conditional") blijft
  van de browser.
- Een item met **master password opnieuw vragen** vraagt in het venster eerst je master password.
- Passkeys die je uit een andere passwordmanager importeerde, hebben soms een teller: die stijgt bij
  elk gebruik en wordt in het item bewaard. Passkeys van Bitwarden hebben er geen (0).
- Enkel het hoofdframe van een tabblad, op https (of `http://localhost`). Het domein van de passkey
  moet de host zijn of een domein erboven (`login.github.com` mag een passkey voor `github.com`
  gebruiken, niet omgekeerd), net zoals de browser dat eist. De origin komt van de browser, niet van
  de pagina.
- De private sleutel verlaat de achtergrond van de extensie niet: het venster ziet enkel namen, de
  pagina enkel de handtekening. VaultX ziet niets nieuws; op **Mijn kluis > VaultX Invuller** telt
  een aanmelding met een passkey apart (id van het item en host, geen sleutel).

Nieuwe passkeys aanmaken kan sinds 0.9.16 (zie [hieronder](#passkeys-aanmaken)); ook de
Bitwarden-extensie en -apps bewaren ze in dezelfde kluis. In de webkluis zie je ze bij het item (**Passkeys**) en kan je er een
verwijderen; bij delen met een gedeelde kluis en in de noodkit gaan ze mee.

**Samen met de Bitwarden-extensie** in dezelfde browser: beide zien dezelfde passkeys (het is
dezelfde kluis) en beide vangen de vraag van de site op. Zet het dan in één van beide uit: in de
Invuller *Instellingen > Invullen > Aanmelden met een passkey uit de kluis*, in Bitwarden
*Instellingen > Meldingen > Vragen om passkeys op te slaan en te gebruiken*.

Technisch: `passkey/page.js` draait in de pagina zelf (MAIN world, vóór de scripts van de site) en
vervangt enkel `navigator.credentials.get`; `passkey/bridge.js` geeft de vraag door aan de
achtergrond (`bg/passkey.js`), die alles nakijkt en met `lib/passkey.js` ondertekent (ECDSA P-256,
WebCrypto). De instelling heet `passkeys` (ook als beheerdersbeleid).

### Toestemmingen (0.8.0)

Geen nieuwe. De twee scripts voor passkeys draaien op dezelfde sites als het invullen.

## Opslaan in VaultX? in de pagina (0.9.0)

Zoals de Bitwarden-extensie: log je in met iets dat nog niet in de kluis staat, dan vraagt de
pagina na de login rechtsboven **Opslaan in VaultX?** met de gebruikersnaam en de site, en de
knoppen **Opslaan**, **Niet nu** en **Nooit voor deze site**. Gebruikte je een ander wachtwoord dan
in het item: **Wachtwoord bijwerken in VaultX?** met **Bijwerken** en **Niet nu**. Chrome, Edge en
Firefox. Het voorstel zelf is hetzelfde als het oranje **+** op het icoon (hierboven): antwoord je in
het popupvenster, dan verdwijnt de vraag uit de pagina, en omgekeerd.

- **Opslaan** maakt een login met de site als naam (`newsite.example.com`), de gebruikersnaam, het
  wachtwoord en het adres; **Bijwerken** zet het nieuwe wachtwoord in het item (het oude gaat naar
  de wachtwoordgeschiedenis). Daarna *Opgeslagen in VaultX* of *Bijgewerkt in VaultX*.
- **Niet nu** (of ×, of Escape) laat het voorstel vallen, ook op het icoon. **Nooit voor deze site**
  zet de site op de lijst *Nooit vragen om op te slaan* (*Instellingen > Invullen*).
- Een item met *master password opnieuw vragen* werk je bij via het icoon: de pagina zegt dat.
- **Enkel na een geslaagde login.** Komt het loginformulier van dezelfde site terug (fout
  wachtwoord), dan vraagt de pagina niets; log je daarna juist in, dan wel. Eerst een tweestapscode?
  Dan pas op de pagina daarna. In een app zonder nieuwe pagina (React en co.) komt de vraag zodra
  het loginformulier verdwenen is, zonder nieuw formulier of codeveld.
- Tot 2 minuten na de login, op elke pagina die dan laadt (tot je antwoordt). Daarna enkel nog het
  **+** op het icoon (10 minuten).
- **Nooit het wachtwoord** in de pagina. Op een andere site dan die van de login (bv. terug in de
  app na Authentik) enkel de host, zonder gebruikersnaam of itemnaam.
- In een gesloten shadow root, enkel in het hoofdframe; neemt de focus niet over. Enkel een echte
  klik telt: een script van de pagina kan niet op *Opslaan* drukken. Sinds 0.9.2 ook niet als de
  pagina de vraag verbergt of bedekt (zie [Veiligheidsregels](#veiligheidsregels)).
- Uit te zetten in *Instellingen > Invullen* > *Die vragen ook in de pagina zelf tonen* (instelling
  `askInPage`, ook als beheerdersbeleid). Staat de vraag om op te slaan of bij te werken zelf uit,
  dan komt ze ook niet in de pagina. Los van *Meldingen in de pagina tonen* (standaard uit).
- Zet de wachtwoordmanager van de browser zelf uit, anders vragen ze allebei:
  - **Edge**: *Instellingen en meer* (⋯) > *Wachtwoorden* > **Vragen om wachtwoorden en passkeys op
    te slaan** uit (Engels: *Ask to save passwords and passkeys*).
  - **Chrome**: `chrome://password-manager/settings` (*Google Wachtwoordmanager* > *Instellingen*) >
    aanbieden om wachtwoorden op te slaan uit.
  - **Firefox**: `about:preferences#privacy` (*Privacy en beveiliging*) > het vinkje om wachtwoorden
    op te slaan uit.

Hoe het werkt: de content script meldt een verstuurde login aan de achtergrond (zoals sinds 0.7.0).
Na het laden van de volgende pagina vraagt het hoofdframe of er iets te vragen is, en zegt erbij of
er een loginformulier of codeveld staat; de achtergrond beslist (`VXSave.promptState` in
`lib/save.js`) en geeft enkel host, gebruikersnaam en itemnaam. In een app zonder nieuwe pagina
kijkt de content script tot 15 seconden (met een codeveld tot 3 minuten) of het loginformulier
verdwijnt. Opslaan doet de achtergrond, met dezelfde code als de kaart in het popupvenster.

### Toestemmingen (0.9.0)

Geen nieuwe.

## Bewaren in Links (0.9.5, plugin `links`)

Zoals de browserextensie van Linkwarden: een pagina of link bewaren in [Links](links.md), met
collectie, tags en een beschrijving. Enkel als de plugin `links` aan staat in VaultX (de Invuller
kent de plugins na elke synchronisatie).

- **Contextmenu** (rechtsklik) > **VaultX** > *Pagina bewaren in Links…*: de pagina met haar titel;
  had je tekst geselecteerd, dan wordt die de beschrijving. Op een link: *Link bewaren in Links…*
  (het adres van de link; Firefox geeft ook de tekst van de link als titel). Er opent een venster;
  is de kluis vergrendeld, dan eerst ontgrendelen.
- **Popupvenster** > *Tab* > **Bewaren in Links** (naast *Login toevoegen voor deze site*).
- Het formulier: adres, titel, **collectie** (met het pad, bv. *Homelab › Proxmox*; de vorige keuze
  staat klaar), **tags** (gescheiden door komma's; de meest gebruikte tags staan eronder om aan te
  klikken) en beschrijving. **Bewaren in Links** maakt de link; daarna *Openen in VaultX*.
- **Staat al in Links**: het venster zegt het meteen (ook als enkel een `/` op het einde of het
  `#`-deel verschilt) en vult het formulier met die link. **Bijwerken** past die link aan (collectie,
  tags, titel, beschrijving, en het adres van de pagina); *Als nieuwe link bewaren* maakt toch een
  tweede.
- Met het token van de Invuller (`/api/vaultx/links`), niet met de sessie van de browser: het werkt
  dus ook met enkel de lokale login, zonder Authentik, en opent geen tabblad om aan te melden.
- **Privacy**: de Invuller stuurt het adres van een pagina pas naar VaultX als je zelf *Bewaren in
  Links* kiest (niet bij het openen van het popupvenster of een ander tabblad), en dan in een POST,
  zodat het niet in de logs van de webserver of NPM staat. Wat het contextmenu onthoudt (adres,
  titel, selectie) staat enkel in het geheugen van de browser, hoogstens 10 minuten. De auditlog
  zegt *Link toevoegen* met `via: invuller`.
- Plugin `links` uit: geen knop en geen menu, en het venster zegt *Links staat uit in VaultX*.

### Toestemmingen (0.9.5)

Geen nieuwe (`contextMenus` en `tabs` waren er al).

## Alles kopiëren: na elkaar plakken (0.9.6)

Voor een site of app waar de Invuller niet invult (een formulier dat hij niet herkent, een veld in
een iframe van een ander domein, een venster van een app): **Alles kopiëren** (knop met lijntjes in
de lijst van *Kluis* en *Tab*, en onder de login als je een item opent) zet de gebruikersnaam, het
wachtwoord en de verificatiecode na elkaar klaar. Je plakt gewoon drie keer:

1. de **gebruikersnaam** staat meteen op het klembord;
2. plak in het eerste veld: de Invuller zet het **wachtwoord** klaar (rechtsonder in de pagina:
   *wachtwoord klaar om te plakken (2/3)*);
3. plak in het tweede veld: de **verificatiecode**, pas nu gemaakt (en opnieuw als ze verloopt
   terwijl ze klaarstaat);
4. plak in het derde veld: het klembord is weer leeg (*alles geplakt, klembord leeggemaakt*).

- Enkel wat het item heeft, in die volgorde, en minstens twee ervan. Ook los: de knop
  **Verificatiecode kopiëren** staat nu ook in de lijst van *Kluis* (in *Tab* stond ze er al).
- Na **een minuut** zonder plakken stopt de rij en maakt de Invuller het klembord leeg. De gewone tijd
  van *Instellingen > Klembord leegmaken* geldt hier niet.
- Een plak telt enkel in een veld van een webpagina en als ze precies zo lang is als wat klaarstond:
  plak je intussen iets anders, dan schuift de rij niet door. Kopieer of knip je iets anders in een
  pagina, of gebruik je een andere kopieerknop van de Invuller, dan stopt de rij en blijft wat je
  kopieerde staan. Vergrendelen of afmelden stopt de rij en maakt het klembord leeg.
- **Wat een extensie niet kan**: een plak buiten een webpagina zien (in een andere app, de
  adresbalk, een pagina van de browser zelf zoals `chrome://` of `about:`). Daar schuift de rij niet
  door; plak daar met de knoppen per veld.
- De Invuller leest nooit wat je plakt, enkel hoeveel tekens. De rij staat enkel in het geheugen van
  de browser (`storage.session`, zoals de sleutel van de kluis), nooit op schijf, en de melding in de
  pagina noemt enkel wat er klaarstaat (*wachtwoord*), nooit iets van het item.
- Een item uit een gedeelde kluis waarvan je het wachtwoord niet mag zien: *Alles kopiëren* kan
  niet (het venster zegt het).

### Toestemmingen (0.9.6)

Geen nieuwe (`clipboardWrite` en `offscreen` waren er al).

## Bijwerken: updatekanaal en melding (0.9.7)

**De extensie meldt een nieuwere versie.** Na elke sync en elke 6 uur (ook als je niet aangemeld
bent) vraagt de Invuller VaultX welke versie het aanbiedt (`/extensies/versie.json`). Is die
nieuwer, dan:

- staat er een oranje **↑** op het pictogram, tenzij er al iets anders staat (zoals het aantal
  logins voor de site);
- staat bovenaan in het venster *Nieuwe versie X beschikbaar (je hebt Y)*, met een link naar
  **Browserextensies** in VaultX.

**Firefox werkt zichzelf bij.** Staat er in de ondertekende XPI een updatekanaal, dan vraagt Firefox
elke dag `https://<je-vaultx>/api/v1/browser-extensions/updates.json` en installeert hij zelf de
nieuwste ondertekende versie die in VaultX opgeladen is:

1. **Browserextensies** (beheerder) toont het adres van het updatekanaal.
2. Start de workflow **Invuller ondertekenen voor Firefox** met dat adres als `update_url`, of zet
   het één keer als repository-variabele `INVULLER_UPDATE_URL`. `extension/build.mjs --update-url`
   zet het in `browser_specific_settings.gecko.update_url` van de Firefox-manifest (enkel https;
   het adres staat niet in de repo).
3. Laad het ondertekende .xpi op in VaultX. De kaart toont *Werkt zichzelf bij: ja*.
4. Installeer die versie één keer met de knop op Browserextensies. Daarna werkt Firefox ze zelf bij
   (meteen nakijken: `about:addons` → tandwiel → *Controleren op updates*).

Een versie die zonder updatekanaal ondertekend is, werkt zichzelf niet bij (de kaart zegt het):
installeer de volgende dan één keer met de hand. `updates.json` is openbaar, zoals de XPI zelf, en
bevat enkel de versie, de link naar de XPI en zijn sha256. Elke versie kan Mozilla maar één keer
ondertekenen: verhoog `version` in `extension/manifest.json` voor de volgende.

**Chrome en Edge: via de winkel.** Een uitgepakte extensie werkt zichzelf nooit bij, en een eigen
updatekanaal (`update.xml`) gebruiken Chrome en Edge enkel via een beheerbeleid op toestellen in een
domein of onder MDM. Daarom is de Invuller store-klaar: [invuller-store.md](invuller-store.md). Tot
hij in een winkel staat: de melding hierboven, dan de nieuwe zip uitpakken over dezelfde map en ↻.

### Toestemmingen (0.9.7)

Geen nieuwe (`alarms` was er al).

### Toestemmingen (0.9.13)

`bookmarks` is een **optionele** toestemming geworden: de extensie vraagt ze pas als je het
VaultX-profiel aanzet (of op *Bladwijzers ook syncen* klikt). Zonder die toestemming synct het
profiel enkel de instellingen van de extensie. Wie het profiel al gebruikte, houdt de toestemming
in Chrome en Edge; Firefox kan ze na de update één keer opnieuw vragen. Firefox voor Android:
vanaf versie 142 (`gecko_android.strict_min_version`), de eerste die de ingebouwde toestemming
voor gegevensverzameling kent (desktop: 140).

Afmelden wist ook "Dit apparaat 30 dagen onthouden" van de tweestapsverificatie: na opnieuw
aanmelden typ je de code weer.

### Toestemmingen (0.9.14)

Geen nieuwe. Het keuzemenu, het VaultX-icoon en de vraag *Opslaan in VaultX?* staan in de top
layer van de browser (zie [Veiligheidsregels](#veiligheidsregels)).

## Wat 0.9.16 toevoegt

### Generator volgt de regels van de site

Een wachtwoord maken in een veld (sneltoets of contextmenu) houdt rekening met `maxlength`,
`minlength`, `pattern` en `passwordrules` (zoals Safari: `required: upper; required: digit;
allowed: lower, upper, digit; max-consecutive: 2`). Past een wachtwoordzin niet, dan wordt het een
wachtwoord dat wel past. Een wachtwoordveld krijgt nooit een gebruikersnaam, ook als je die laatst
in de generator koos.

### Melding over een zwak, hergebruikt of gelekt wachtwoord

Na het invullen toont de Invuller rechtsonder in de pagina een melding als het wachtwoord zwak is,
ook bij een andere login hoort, of (plugin `wachtwoordgezondheid`) in een bekend datalek staat. Met
**Wachtwoord wijzigen** opent de wijzigpagina van de site (`/.well-known/change-password`, die de
meeste grote sites doorsturen naar de juiste pagina) in een tabblad ernaast. Eén keer per item per
dag; na het aanmelden komt ze op de volgende pagina nog eens terug. In het popupvenster staat
dezelfde waarschuwing bij het item. Uit te zetten: *Instellingen > Invullen* (`healthWarnings`).
Welke items gelekt zijn, haalt de extensie bij elke sync op (`GET /api/vaultx/password-health/leaks`,
enkel ids); de rest rekent ze zelf uit.

### Waarschuwing bij een kluiswachtwoord op een andere site (phishing)

Typ je zelf een wachtwoord dat in je kluis bij een **andere** site hoort, dan waarschuwt de Invuller
meteen (*Let op: ander adres*), voor je verstuurt. **Wachtwoord wijzigen** opent de site van het
item; **Dit is de juiste site** onthoudt de combinatie op deze browser. Het wachtwoord gaat nergens
heen: de achtergrond vergelijkt het met de ontgrendelde kluis. Niet op het adres van VaultX zelf.
Uit te zetten: *Instellingen > Invullen* (`phishWarnings`).

### Passkeys aanmaken

Vraagt een site een nieuwe passkey (`navigator.credentials.create`), dan opent het venster
**Passkey bewaren**: bij een bestaande login (dezelfde gebruikersnaam eerst) of als nieuwe login. De
sleutel (ES256) wordt in de achtergrond gemaakt en meteen in het item bewaard, zoals de
Bitwarden-apps dat doen; de site krijgt een gewone registratie (attestation `none`). Heeft de kluis
al een passkey die de site uitsluit (`excludeCredentials`), dan krijgt de site `InvalidStateError`.
**Andere sleutel of dit apparaat** geeft de vraag terug aan de browser.

### Ontgrendelen met je vingerafdruk, Windows Hello of Touch ID

*Instellingen > Beveiliging > Ontgrendelen met vingerafdruk instellen* maakt een passkey op dit
toestel met de uitbreiding PRF. Met de geheime uitvoer daarvan pakt de extensie je user key in en
bewaart ze lokaal; VaultX ziet niets. Op het vergrendelde venster staat daarna **Vingerafdruk of
Windows Hello**. Werkt ook na het opnieuw starten van de browser. Verander je je master password
niet, maar wel de sleutel van je kluis (sleutelrotatie), dan staat het uit tot je het opnieuw
instelt. Vraagt Chrome 122+ of Firefox 150+ (PRF in een extensie); met een IP-adres als
VaultX-adres enkel Chromium.

### Toestemmingen (0.9.16)

Geen nieuwe.

## LDAP-apps: één login voor allemaal (ESSO)

Apps die via de LDAP-outpost van Authentik aanmelden (OPNsense, TrueNAS, Jellyfin, … zie
[sso-migratie.md](sso-migratie.md)) tonen hun eigen loginformulier, maar het account is je
Authentik-account. In plaats van per app een kluisitem bij te houden, werkt de Invuller zoals een
enterprise-SSO-agent:

1. Op **SSO-migratie** staat de kaart *Automatisch inloggen op LDAP-apps* zodra een app via LDAP
   aanmeldt. Vul je Authentik-gebruikersnaam en -wachtwoord in en kies de tweede factor. VaultX
   bewaart het als kluisitem **Authentik (LDAP-apps)** met de velden `vx:ldap = ja` en
   `vx:ldap-mfa = code|push|nee` (je kan zo'n item ook zelf maken).
2. Bij elke synchronisatie vraagt de extensie aan VaultX op welke hosts LDAP-apps staan
   (`GET /api/vaultx/ldap-hosts`: enkel hostnamen, enkel apps die echt via LDAP aanmelden en in een
   organisatie waar je lid van bent).
3. Op zo'n host, en enkel als geen ander item met een passende URI bestaat, vult de extensie dat
   item in. Met `vx:ldap-mfa = code` en een TOTP-sleutel in het item wordt het wachtwoord
   `wachtwoord;123456`, zoals de outpost met MFA verwacht. Met `push` vult ze enkel het wachtwoord
   in en keur je de melding van Authentik goed op je telefoon.

De gewone veiligheidsregels gelden: exact dezelfde host (en poort als die in de lijst staat), geen
vreemde iframes, `vx:invullen = nee` en "opnieuw vragen" worden gerespecteerd.

## Account per app uit SSO-beheer (0.4.0)

Op **SSO-beheer** kies je per app welk kluisitem de Invuller invult (zie [sso-beheer.md](sso-beheer.md)).
De extensie haalt die lijst (enkel hosts en item-ids) op bij elke synchronisatie. Op de hosts van die
app wint het gekozen item van een eerdere keuze in de extensie, en het wordt ook ingevuld als geen
enkel item op adres past. Zonder de plugin `sso-beheer` is de lijst leeg.

## VaultX-profiel: bladwijzers en instellingen (0.5.0)

Vanaf 0.5.0 synct de extensie ook je bladwijzers (balk, mappen, Firefox-menu) en haar eigen
instellingen tussen je browsers, versleuteld met je kluissleutel. Per browser aan te zetten in
het popupvenster (**VaultX-profiel**), met vorige versies om terug te zetten. Sinds 0.9.13 vraagt
de extensie de toestemming voor je bladwijzers pas bij het aanzetten; zonder synct ze enkel de
instellingen. Zie
[vaultx-profiel.md](vaultx-profiel.md), ook voor beheerde instellingen via policies
(`managed_schema.json`).

De extensie meldt bij het aanmelden haar naam en versie (`Bitwarden-Client-Name:
vaultx-invuller`, `Bitwarden-Client-Version`); Mijn kluis toont ze per apparaat. Biedt VaultX
een nieuwere versie aan (`/extensies/versie.json`), dan zegt het popupvenster dat
([updatekanaal en melding](#bijwerken-updatekanaal-en-melding-097)). Bij elke
download op *Browserextensies* staat de **SHA-256** (ook van de ondertekende Firefox-versie), om na
te kijken met `sha256sum` (macOS `shasum -a 256`, Windows `Get-FileHash`).

## Overzicht op Mijn kluis

Bij **Mijn kluis → Apps, apparaten en beveiliging** staat de kaart
**VaultX Invuller**:

- welke items de extensie de laatste 30 dagen invulde, per host, en hoe vaak;
- logins die mislukten na invullen ("wachtwoord klopt niet meer?");
- login-items die de extensie niet kan invullen omdat ze geen adres hebben, en
  items met enkel een `http://`-adres (het wachtwoord gaat dan onversleuteld
  over het netwerk).

De extensie meldt enkel het id van het item en de host van de pagina (bv.
`grafana.example.com`), nooit een naam, gebruikersnaam, wachtwoord of
volledige URL. Namen en de items zonder adres ziet de kaart pas als de
webkluis open is: die ontsleutelt alles in je browser. Ouder dan 30 dagen
ruimt VaultX op. Ligt VaultX plat, dan stuurt de extensie het later.

In de [lees-API voor je dashboard](dashboard-api.md) staan onder `invuller`
het aantal browsers dat met Authentik ontgrendelt en de invullingen van de
laatste 24 uur.

## Veiligheidsregels

- Enkel op **exact dezelfde host en poort** als een adres (URI) van het item.
  `grafana.example.com` vult niet in op `evil.example.com`, `example.com` of
  `grafana.example.com.evil.test`. Een adres zonder `https://` of `http://`
  geldt als https.
- Een https-item nooit op een http-pagina.
- **Equivalente domeinen** (0.9.3, plugin `domeinen`): staan twee hosts in een groep op *Mijn kluis*
  (bv. `example.com, 192.168.1.10`), dan vult een item van `https://vault.example.com` ook in op
  `https://192.168.1.10`, en omgekeerd. Enkel voor het standaardtype (*Domein*), en de poort en de
  regel hierboven blijven gelden: `https://192.168.1.10:8006` hoort er niet bij (zet zo'n adres als
  tweede URI in het item). Een IP-adres in een groep geldt enkel exact, een naam ook voor wat eronder
  valt. Twee hosts onder hetzelfde domein van een groep blijven verschillende sites:
  `vault.example.com` vult dus nooit in op `evil.example.com`. Zie
  [bitwarden.md](bitwarden.md#equivalente-domeinen).
- Nooit in een iframe van een ander domein, en nooit op een pagina die zelf in
  een vreemd iframe zit. Dat controleert de achtergrond van de extensie met
  de adressen die de browser zelf geeft, niet met wat de pagina zegt.
- Hoogstens één automatische verzending per site en stap per 30 seconden.
  Komt hetzelfde formulier terug (fout wachtwoord), dan probeert de extensie
  het niet opnieuw en toont ze "wachtwoord klopt niet meer?".
- De pagina krijgt enkel de gegevens van het ene item dat ingevuld wordt. Het
  keuzemenu, de melding en de vraag *Opslaan in VaultX?* staan in een gesloten
  shadow root; die vraag toont nooit het wachtwoord.
- Een muisklik op het keuzemenu, het VaultX-icoon in het veld of *Opslaan in VaultX?* telt
  enkel als de pagina ze niet verbergt of bedekt (0.9.2, tegen clickjacking): niet
  doorzichtig, verborgen, gefilterd of bijgesneden (ook `<html>` niet), niet
  bedekt en niet in de eerste halve seconde. Anders gebeurt er niets, en zegt het
  menu dat je met ↓ en Enter kiest; het toetsenbord werkt altijd. Kaarten en
  identiteiten vult de Invuller enkel in vanuit het popupvenster. Zie
  [bitwarden-meldingen-2026.md](bitwarden-meldingen-2026.md).
- Sinds 0.9.14 staan het menu, het icoon en de vraag in de *top layer* van de
  browser (popover): geen element van de pagina kan er nog over liggen, hoe hoog
  zijn `z-index` ook is, en de stijl van de pagina kan ze niet meer doorzichtig,
  kleiner of verschoven maken. Wat de pagina zelf in de top layer zet, ligt er wel
  boven. Chromium en Edge zien dat zelf (IntersectionObserver v2). Firefox kent
  dat niet: daar telt elke open popover, modale `<dialog>`, elk element op
  volledig scherm van de pagina (ook in een gesloten shadow root) en een lopende
  view transition als bedekking. Staat het inlogformulier zelf in zo'n modale
  dialog, dan kies je in Firefox met ↓ en Enter.

## Als iets plat ligt

| Wat ligt plat | Wat er gebeurt |
|---|---|
| VaultX | De extensie werkt met de laatst gesynchroniseerde kluis. Ontgrendelen met je master password. |
| Authentik | Ontgrendelen met Authentik lukt niet; je master password werkt zoals altijd. Een open kluis blijft open. |
| Een certificaat, een node, NPM | De apps werken zoals altijd; je kan altijd zelf inloggen. De extensie zit niet in het pad van een aanvraag. |
| De extensie zelf (uitgezet) | Niets verandert aan de apps; je logt in zoals vroeger. |

## Testen

```bash
node --test extension/test/*.test.js        # URL-regels, TOTP, crypto, kluis, generator, vertalingen
cd backend && VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
  python ../e2e/invuller_e2e.py ../invuller-shots   # de extensie in Chromium
# ontgrendelen met Authentik, tegen een echte Authentik (zie e2e/README.md)
python ../e2e/device_unlock_e2e.py --authentik http://localhost:9000 --authentik-token <token> ../du-shots
```

Argon2id komt van [hash-wasm](https://github.com/Daninet/hash-wasm) (MIT),
`extension/lib/vendor/`.
