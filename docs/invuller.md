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
| `vaultx-invuller-<versie>-firefox.xpi` | Firefox, LibreWolf, Zen (140 of nieuwer) | `background.scripts`, gecko-id `vaultx-invuller@vaultx.local`, `data_collection_permissions` |

**Chrome, Edge en Chromium**

1. Download de zip (Browserextensies) en pak hem uit naar een vaste map.
2. Open `chrome://extensions` (Edge: `edge://extensions`) en zet **Ontwikkelaarsmodus** aan.
3. **Uitgepakte extensie laden** en kies de map `vaultx-invuller`.
4. Maak de extensie vast in de werkbalk (puzzelstukje → punaise).

Bijwerken: de nieuwe zip uitpakken over dezelfde map en op ↻ klikken; je blijft aangemeld.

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
`/api/v1/browser-extensions/firefox.xpi` (ook voor een Firefox-policy `ExtensionSettings`).

## Instellen

Klik op het VaultX-icoon en vul in:

- **Adres van VaultX**, bv. `https://vaultx.jbogaert.be` (of het LAN-adres);
- je **e-mail** en **master password** van de kluis (dezelfde als in de
  Bitwarden-apps);
- staat tweestapsverificatie aan op je kluis, dan vraagt de extensie de code
  uit je authenticator-app (of je herstelcode). Een beveiligingssleutel kan in
  de extensie niet: gebruik dan de herstelcode of zet ook een
  authenticator-app aan.

De extensie verschijnt in VaultX bij **Mijn kluis → Apps, apparaten en beveiliging** als
"VaultX Invuller (Chrome)" en kan daar afgemeld worden.

## Wat er gebeurt

- **Synchroniseren** bij het aanmelden, bij het openen van de browser, elke 5
  minuten en meteen bij een wijziging (live, zoals de Bitwarden-apps). De
  kluis blijft versleuteld opgeslagen in de extensie.
- **Ontgrendeld** blijft de kluis tot je de browser sluit, op
  **Vergrendelen** klikt, of na de tijd in *Instellingen > Beveiliging > Vergrendelen na*
  zonder activiteit (standaard 12 uur; ook "als de computer vergrendelt" of "als de browser
  sluit"). Daarna vraagt de extensie je master password (of meldt ze je af, als je dat koos).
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
  voor de regels (MFA, 12 uur, intrekken).
- **Invullen** op een pagina met een loginformulier:
  - gebruikersnaam en wachtwoord, dan Enter;
  - een login in twee stappen (eerst gebruikersnaam, dan wachtwoord): elke
    stap apart, telkens met Enter;
  - een stap met een eenmalige code: de TOTP-code uit het item, dan Enter;
  - één passend item: automatisch. Meerdere: een klein keuzemenu onder het
    veld (ook met het toetsenbord: pijl omlaag, Enter). Het item dat je kiest
    (in het menu of het popupvenster) wordt de **standaard voor die site**:
    de volgende keer vult de extensie het zelf in en drukt op Enter, zoals bij
    single sign-on. Het popupvenster toont "standaard op deze site" en
    **Keuze voor deze site vergeten**;
  - in het popupvenster staat bij elke passende login een knop **Invullen**.
- Wat je zelf al typte, wordt niet overschreven.

### Instellingen in het popupvenster

| Instelling | Standaard | Uit |
|---|---|---|
| Automatisch invullen als het adres past | aan | nooit vanzelf; enkel via het keuzemenu of **Invullen** in het popupvenster |
| Daarna zelf op Enter drukken | aan | wel invullen, niet versturen (behalve items met `vx:enter = ja`) |
| Meldingen in de pagina tonen (bv. *inloggen lukte niet*) | **uit** (sinds 0.4.1) | geen melding in de pagina; een mislukte login staat wel op *Mijn kluis* > *VaultX Invuller* |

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
| **Tab** | De logins voor de pagina die open staat: **Invullen**, gebruikersnaam, wachtwoord of verificatiecode kopiëren, *Login toevoegen voor deze site* (naam en adres staan al klaar). Ook je kaarten en identiteiten (uit te zetten in Instellingen). |
| **Kluis** | Alle items met **zoeken** (naam, gebruikersnaam, website), filters op type, map, gedeelde kluis en collectie, favorieten en de **prullenbak**. Een item openen toont alles: wachtwoord tonen of kopiëren, de live verificatiecode, websites openen, kaart, identiteit, SSH-sleutel, notities, eigen velden, bijlagen downloaden en de wachtwoordgeschiedenis. **+** maakt een nieuw item (login, kaart, identiteit, notitie, SSH-sleutel). |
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
| Vergrendelen na | 12 uur | 1, 5, 15 of 30 minuten, 1, 4 of 12 uur zonder activiteit, als de computer vergrendelt, of als de browser sluit |
| Na de time-out | Vergrendelen | of *Afmelden* (dan opnieuw aanmelden met je master password) |
| Klembord leegmaken | Nooit | na 10 s tot 5 minuten, voor wat je met de extensie kopieerde |
| Taal | Automatisch | Nederlands, English |
| Thema | Systeem | Licht, Donker |
| Website-iconen tonen | aan | iconen komen van je eigen VaultX (`/icons/<host>/icon.png`), nooit van een externe dienst |
| Kaarten en identiteiten op *Tab* | aan | |

Ook deze instellingen kunnen via een policy vastgezet worden (`managed_schema.json`).

### Toestemmingen

Nieuw in 0.6.0: `idle` (vergrendelen als de computer vergrendelt), `clipboardWrite` en in Chrome
`offscreen` (het klembord leegmaken vanuit de achtergrond) en `unlimitedStorage` (grote kluizen).
Firefox vraagt bij het bijwerken om die toestemmingen te bevestigen.

Bewust niet: passkeys bewaren en gebruiken (BACKLOG 116), SSH-sleutels maken (118),
e-mailaliassen via een externe dienst, meerdere accounts en biometrie.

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
het popupvenster (**VaultX-profiel**), met vorige versies om terug te zetten. Zie
[vaultx-profiel.md](vaultx-profiel.md), ook voor beheerde instellingen via policies
(`managed_schema.json`).

De extensie meldt bij het aanmelden haar naam en versie (`Bitwarden-Client-Name:
vaultx-invuller`, `Bitwarden-Client-Version`); Mijn kluis toont ze per apparaat. Biedt VaultX
een nieuwere versie aan (`/extensies/versie.json`), dan zegt het popupvenster dat.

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
- Nooit in een iframe van een ander domein, en nooit op een pagina die zelf in
  een vreemd iframe zit. Dat controleert de achtergrond van de extensie met
  de adressen die de browser zelf geeft, niet met wat de pagina zegt.
- Hoogstens één automatische verzending per site en stap per 30 seconden.
  Komt hetzelfde formulier terug (fout wachtwoord), dan probeert de extensie
  het niet opnieuw en toont ze "wachtwoord klopt niet meer?".
- De pagina krijgt enkel de gegevens van het ene item dat ingevuld wordt. Het
  keuzemenu en de melding staan in een gesloten shadow root.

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
