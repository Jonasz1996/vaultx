# VaultX Invuller in de Chrome Web Store en Edge Add-ons

Chrome en Edge werken een extensie enkel zelf bij als ze uit een winkel komt. Een uitgepakte
extensie (Ontwikkelaarsmodus) blijft op haar versie staan; een eigen updatekanaal (`update.xml`)
gebruiken ze enkel via een beheerbeleid, en op Windows en macOS alleen op toestellen in een domein
of onder MDM. Daarom is de Invuller voor Chromium **store-klaar**: laad hem één keer op in de
Chrome Web Store en in Edge Add-ons, daarna werkt elke browser die hem daar installeerde zichzelf
bij. Firefox heeft een eigen updatekanaal in VaultX ([invuller.md](invuller.md#bijwerken-updatekanaal-en-melding-097)).

Tot de extensie in een winkel staat, meldt ze zelf dat er een nieuwere versie is: een **↑** op
haar pictogram en een balk bovenaan in haar venster.

## Het pakket

Menu **Browserextensies** (beheerder), kaart *Chrome Web Store en Edge Add-ons*:
`vaultx-invuller-<versie>-store.zip`, met zijn SHA-256. Het zijn dezelfde bestanden als de
Chromium-zip, maar met `manifest.json` bovenaan in de zip (zoals de winkels het willen). Zelf
maken: `node extension/build.mjs uit/` maakt het mee.

Elke nieuwe versie (`version` in `extension/manifest.json`) laad je opnieuw op; de winkel keurt
ze na en zet ze dan klaar voor elke browser.

## Chrome Web Store

1. Maak een ontwikkelaarsaccount in het
   [Chrome Web Store Developer Dashboard](https://chrome.google.com/webstore/devconsole) (eenmalige
   registratiekost; gebruik een e-mailadres dat je enkel hiervoor gebruikt, het is achteraf niet
   te wijzigen).
2. **New item** en laad de store-zip op.
3. **Store listing**: de teksten hieronder, het pictogram van 128 × 128 (zit in het pakket), minstens
   één schermafbeelding van 1280 × 800 en een kleine promotegel van 440 × 280.
4. **Privacy**: het enige doel, de reden per toestemming, *Remote code*: **No**, de gegevens
   hieronder en de URL van je privacybeleid (de pagina *Privacy* van je documentatiesite, sectie
   *Browser extension*).
5. **Distribution**: zichtbaarheid **Unlisted** (geen plaats in de winkel, wie de link heeft, kan
   installeren) of **Private** (enkel testers of een Google-groep die je opgeeft). Voor een eigen
   VaultX is Unlisted het eenvoudigst.
6. **Submit for review**. Daarna installeer je de Invuller via de link van de winkel en verwijder je
   de uitgepakte versie (je meldt je één keer opnieuw aan).

## Edge Add-ons

1. Registreer je als ontwikkelaar in [Partner Center](https://partner.microsoft.com/dashboard/microsoftedge/overview)
   (gratis, als persoon of bedrijf).
2. **Create new extension** en laad dezelfde store-zip op.
3. **Availability**: **Hidden** (niet te vinden in de winkel, enkel via de link van de pagina) of
   Public.
4. **Properties**, **Privacy** (URL van je privacybeleid) en **Store listings**: dezelfde teksten.
5. **Publish**. De keuring duurt tot zeven werkdagen.

Edge installeert ook extensies uit de Chrome Web Store (*Extensies uit andere winkels toestaan*);
dan werkt Edge ze bij vanuit die winkel en heb je Edge Add-ons niet nodig.

## Teksten voor de winkelpagina

**Naam**: VaultX Invuller · **Categorie**: Productivity (Edge: Productivity)

**Korte beschrijving** (EN, max. 132 tekens):

> Fills logins, cards and identities from your own self-hosted VaultX vault. Unlock with Authentik.

**Korte beschrijving** (NL):

> Vult logins, kaarten en identiteiten in uit je eigen VaultX-kluis. Ontgrendelen met Authentik.

**Beschrijving** (EN):

> VaultX Invuller is the browser extension for VaultX, a self-hosted, Bitwarden-compatible password
> vault. It only works with a VaultX server you run yourself and talks to no other service.
>
> - Fill logins, cards and identities; copy username, password and verification code
> - Unlock with your master password, a PIN, or your Authentik sign-in
> - Save new logins and updated passwords from the page
> - Sign in with passkeys stored in your vault
> - Generate passwords and usernames, share with Send, save links to VaultX Links
> - Optional: sync bookmarks and settings between your browsers, encrypted with your vault key
>
> Your vault stays end-to-end encrypted: the server never sees your master password or your items.

**Beschrijving** (NL):

> VaultX Invuller is de browserextensie van VaultX, een zelf-gehoste kluis die werkt zoals
> Bitwarden. Ze werkt enkel met een VaultX-server die je zelf draait en praat met geen andere dienst.
>
> - Logins, kaarten en identiteiten invullen; gebruikersnaam, wachtwoord en verificatiecode kopiëren
> - Ontgrendelen met je master password, een pincode of je aanmelding bij Authentik
> - Nieuwe logins en gewijzigde wachtwoorden bewaren vanuit de pagina
> - Aanmelden met passkeys uit je kluis
> - Wachtwoorden en gebruikersnamen maken, delen met Send, links bewaren in VaultX Links
> - Optioneel: bladwijzers en instellingen syncen tussen je browsers, versleuteld met je kluissleutel
>
> Je kluis blijft end-to-end versleuteld: de server ziet nooit je master password of je items.

## Privacy-formulier

**Single purpose** (EN):

> Fill and save the user's logins, cards and identities from their own self-hosted VaultX password
> vault.

**Reden per toestemming** (EN, zo in te vullen):

| Toestemming | Justification |
|-------------|---------------|
| `storage` | Stores the server address, settings and the encrypted vault cache; the vault key is kept in session storage only. |
| `unlimitedStorage` | The encrypted vault cache (with attachments metadata and passkeys) and the VaultX profile history can exceed the default quota. |
| `alarms` | Periodic vault sync, the auto-lock timer, clearing the clipboard and the daily version check. |
| `tabs` | Reads the address of the active tab to suggest the matching logins and to open vault items in a tab. |
| `webNavigation` | Lists the frames of a tab to fill only frames of the same origin as the page, never a foreign iframe. |
| `bookmarks` | Optional VaultX profile: syncs the user's bookmarks between their browsers, encrypted with their vault key. |
| `idle` | Locks the vault when the computer is locked or idle. |
| `clipboardWrite` | Copies a username, password or verification code when the user asks for it. |
| `contextMenus` | Right-click menu to fill a login or generate a password in a field. |
| `offscreen` | Writes and clears the clipboard from the service worker (Chromium has no clipboard API there). |
| Host `<all_urls>` | Detects and fills login forms on any site the user signs in to, and connects to the user's own VaultX server, whose address the user enters. |

**Gegevens** (Data usage, wat de extensie verwerkt, enkel voor de gebruiker zelf en enkel naar zijn
eigen server):

- Authentication information: logins, passkeys en verificatiecodes uit de kluis.
- Personally identifiable information en Financial and payment information: identiteiten en
  kaarten uit de kluis, om in te vullen.
- Web history: de host waar de Invuller een login invulde (op *Mijn kluis*) en, met het
  VaultX-profiel aan, de bladwijzers.

Vink de drie verklaringen aan: niet verkocht, niet gebruikt voor iets anders dan dit doel, niet
gebruikt voor kredietwaardigheid.

## Zie ook

- [invuller.md](invuller.md): installeren, bijwerken, wat de extensie doet en toestemmingen.
- [wat-ziet-de-server.md](wat-ziet-de-server.md): wat de server van je kluis ziet.
