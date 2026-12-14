# Bitwarden-beveiligingsmeldingen van 2025 en 2026, nagekeken tegen VaultX

VaultX spreekt de API van Bitwarden, en de Bitwarden-apps (extensie, desktop, gsm, CLI) zijn
clients van VaultX. Wat bij Bitwarden zelf misliep, is dus een goede controlelijst, net als de
[meldingen van Vaultwarden](vaultwarden-meldingen-2026.md). Hieronder staat elke
beveiligingsmelding van Bitwarden voor de server, de clients en de CLI tot en met
**8 december 2026**, met waarom VaultX er (niet) onder valt. Uit 2025 is er één, en die is
betwist; de rest is van 2026. Daarnaast komen twee onderzoeken aan bod die ook Bitwarden
troffen: clickjacking van extensies (augustus 2025) en een kwaadaardige server (ETH Zürich,
februari 2026).

Nagekeken op **8 december 2026** tegen `main` na #303 (backlog 180). Bronnen: de
[releases van de Bitwarden-server](https://github.com/bitwarden/server/releases), de CVE-records
(zoek op het CVE-nummer bij [cve.org](https://www.cve.org/) of de NVD), de
[verklaring van Bitwarden over de CLI op npm](https://community.bitwarden.com/t/bitwarden-statement-on-checkmarx-supply-chain-incident/96127),
[CERT VU#516608](https://kb.cert.org/vuls/id/516608) en het artikel van ETH Zürich
([eprint 2026/058](https://eprint.iacr.org/2026/058)).

De tests staan in `backend/tests/test_bitwarden_advisories.py`, `extension/test/passkey.test.js`
en `e2e/invuller_e2e.py` (stap *Clickjacking*).

## Kort

- **Geen enkele melding over de server treft VaultX.** Bij elke melding staat waarom, met een
  test die dezelfde aanval tegen VaultX probeert.
- **Veel meldingen gaan over onderdelen die VaultX niet heeft:** SCIM, providers (MSP),
  facturatie, *inloggen met een ander toestel* (auth requests, Trusted Device Encryption),
  gebeurtenissen van de apps (`/collect`), import in een organisatie, koppelingen naar webhooks
  of een SIEM, Key Connector en accountherstel door een beheerder.
- **Twee verbeteringen zitten nu in VaultX (#304):**
  - CI installeert de Bitwarden-CLI zonder installatiescripts, de wekelijkse test enkel een
    versie die al 3 dagen op npm staat, en een gekende besmette versie kan nooit de geteste
    versie worden (CVE-2026-42994).
  - **Invuller 0.9.2** negeert een klik op het keuzemenu of op *Opslaan in VaultX?* als de
    pagina die verbergt of bedekt (clickjacking).
- **Ook de vingerafdrukzin zit er nu in (#311, backlog 187):** voor een beheerder een lid van een
  gedeelde kluis bevestigt en voor je noodtoegang geeft, toont de webkluis de vijf woorden van die
  persoon, dezelfde als in diens Bitwarden-app. Zie
  [Een kwaadaardige server](#een-kwaadaardige-server-eth-zürich-februari-2026).

## Server

| Melding | Waarover | VaultX |
|---|---|---|
| CVE-2026-43638, opgelost in 2026.4.1 | `POST /ciphers/import-organization` sloeg de controle over als de lijst collecties leeg was: iedereen kon items in een andere organisatie schrijven | **Niet van toepassing:** dat endpoint bestaat niet (test). `/ciphers/import` neemt enkel persoonlijke items aan, een item met `organizationId` wordt geweigerd. Een nieuw item van een organisatie vraagt minstens één collectie waar je mag bewerken (`_check_target`). |
| CVE-2026-43639, opgelost in 2026.4.0 | Een serviceaccount van een provider voegde een willekeurige organisatie toe aan zijn provider (`/providers/clients`) | **Niet van toepassing:** geen providers (enkel in de cloud van Bitwarden). |
| CVE-2026-43640, opgelost in 2026.4.1 | De SCIM-sleutel van een organisatie bekijken of vernieuwen zonder master password | **Niet van toepassing:** geen SCIM. De persoonlijke API-sleutel (`bw login --apikey`) vraagt het master password om te bekijken en te vernieuwen, in de webkluis en via de apps (`/api/accounts/api-key`, `/rotate-api-key`). Een fout wachtwoord vernieuwt niets (test) en telt mee in de vergrendeling. |
| CVE-2026-57520, opgelost in 2026.5.0 | Een eigen rol met *ManageUsers* haalde beheerders weg via het bulk-endpoint, dat de rangorde niet controleerde | **Niet kwetsbaar:** geen bulk-endpoint. Elke wijziging gaat één lid per keer langs dezelfde controle (`_member_for_change` in `app/services/tenancy.py`): een beheerder kan een eigenaar niet weghalen of lager zetten en niemand eigenaar maken, een teambeheerder beheert enkel zijn team, de laatste eigenaar kan niet weg, en een lidmaatschap uit een Authentik-groep verander je enkel in Authentik (test). |
| CVE-2026-57521, opgelost in 2026.5.0 | Factuurgegevens van elke organisatie opvragen | **Niet van toepassing:** geen facturatie. Een organisatie waarvan je geen lid bent, bestaat voor jou niet (404, `test_tenancy.py`). |
| CVE-2026-57522 (laag), opgelost in 2026.5.0 | Een naam met JSON-tekens kwam ongecodeerd in de berichten naar webhooks, Slack of een SIEM (`ReplaceTokens`) | **Niet kwetsbaar:** geen koppelingen voor gebeurtenissen. De meldingen die VaultX wel verstuurt (ntfy, de pushrelay) bouwt het als JSON-object met de standaard-encoder, nooit als tekstsjabloon; een naam blijft tekst (test). De pushrelay krijgt nooit namen. |
| CVE-2026-60104 (kritiek), opgelost in 2026.6.0 | `POST /auth-requests/admin-request` controleerde niet of het e-mailadres van de aanvrager was: een lid kreeg de kluissleutel en een token van een ander (Trusted Device Encryption) | **Niet van toepassing:** geen Trusted Device Encryption, dus geen `admin-request`: het endpoint geeft 404 (test), ook met de plugin *Inloggen met apparaat* (backlog 194). Die kent enkel aanvragen van een bekend toestel van de kluis zelf, die een ander toestel van dezelfde kluis goedkeurt. |
| CVE-2026-71959, opgelost in 2026.7.2 | `POST /collect` schreef vervalste gebeurtenissen in de auditlog van elke organisatie | **Niet van toepassing:** VaultX neemt geen gebeurtenissen van de apps aan (`/events/collect` geeft 404, test). De auditlog schrijft enkel de server zelf, voor wat hij zelf deed. |
| CVE-2026-101878, opgelost in 2026.5.0 (sinds 2025.6.0) | Bij SSO werd het id van de identity provider ingekort tot 50 tekens: wie met hetzelfde begin aanmeldde, kwam in een ander account | **Niet kwetsbaar:** een Authentik-account wordt gezocht op issuer én het hele subject; PostgreSQL kort in een vergelijking niets in. Ook de Bitwarden-apps via Authentik (#300) melden enkel aan op een gekoppeld account, nooit op e-mailadres (test met een subject dat begint zoals dat van een ander, met hetzelfde e-mailadres). |
| CVE-2026-119414, opgelost in 2026.10.1 | Met de Entity Framework-database kwam een item via `POST /ciphers/create` in een collectie waar je enkel mag lezen | **Niet kwetsbaar:** de rechten worden bij elke aanvraag uitgerekend uit lidmaatschap, bevestigde sleutel en toegang per collectie. Een nieuw item komt er enkel als je mag bewerken in élke gekozen collectie van die organisatie; collecties zonder organisatie worden geweigerd (test). |

## Clients en CLI

| Melding | Waarover | VaultX |
|---|---|---|
| CVE-2026-42994, CLI 2026.4.0 op npm | Een besmette `@bitwarden/cli` 2026.4.0 stond op 22 april 2026 's avonds op npm (volgens Bitwarden van 21:57 tot 23:30 UTC). Een preinstall-script stal geheimen van ontwikkelaars en CI (GitHub, npm, cloud, SSH). Opgelost in 2026.4.1. | **Raakte VaultX niet** (de CI van VaultX bestond toen nog niet), **maar had gekund:** CI installeert de CLI van npm voor de e2e-tests, en de wekelijkse test [Nieuwste Bitwarden-CLI](bitwarden.md) de nieuwste versie. Sinds #304: elke installatie in CI met `--ignore-scripts` (de CLI heeft geen installatiescript nodig), de wekelijkse test enkel een versie die al 3 dagen op npm staat (`--before`, ook voor de afhankelijkheden), en `.github/scripts/bitwarden_tested.py` weigert een gekende besmette versie (lijst `BAD`) als geteste versie of om te draaien. De job die installeert mag enkel lezen; de job die de PR opent, installeert niets. De server, de webkluis en de Invuller gebruiken de CLI niet. |
| CVE-2026-144661, extensie 2026.2.0 | `isValidRpId` controleerde een subdomein zonder punt-grens: een buur-host kon passkeys van een andere host vragen | **Niet kwetsbaar** (Invuller sinds 0.8.0): het rpId moet de host zelf zijn of een domein erboven, met een punt als grens, geen IP-adres en geen publiek achtervoegsel. Een passkey past enkel bij precies zijn rpId (tests met een buur-host en een achtervoegsel zonder punt). |
| CVE-2025-5138 (betwist), mei 2025 | XSS via een PDF-bestand dat iemand uploadt, in de webkluis tot 2.25.1. Bitwarden: zulke bestanden worden gedownload, niet in de browser getoond. | **Niet kwetsbaar:** bijlagen en de bestanden van een Send zijn end-to-end versleuteld, de server geeft ze nooit als pagina terug. De webkluis ontsleutelt ze in de browser en bewaart ze als download. Een gearchiveerde webpagina in *Links* komt met `Content-Security-Policy: sandbox` (geen scripts, een eigen herkomst). |
| Clickjacking van extensies ([CERT VU#516608](https://kb.cert.org/vuls/id/516608), DEF CON 33, augustus 2025) | Een pagina maakt de elementen van een extensie onzichtbaar, of legt er iets over dat de klik doorlaat, en lokt zo een klik uit die gegevens invult | **Deels, verholpen in Invuller 0.9.2:** het keuzemenu (enkel als meer logins bij de site passen) en de vraag *Opslaan in VaultX?* negeren een muisklik als de pagina ze (of `<html>`) doorzichtig, verborgen, gefilterd of bijgesneden heeft, als de browser ze bedekt ziet (IntersectionObserver v2, Chromium en Edge), of in de eerste halve seconde. Het menu zegt dan dat je met ↓ en Enter kiest; het toetsenbord blijft werken. Kaarten en identiteiten vult de Invuller enkel in vanuit het popupvenster, nooit vanuit de pagina (e2e-stap *Clickjacking*). **Invuller 0.9.14:** menu, icoon en vraag staan in de top layer van de browser (popover) met een `!important`-stijl vanuit de gesloten shadow root, zodat de pagina ze niet meer met CSS kan verbergen of met een gewoon element bedekken; in Firefox (geen IntersectionObserver v2) telt elke open popover, modale dialog, volledig scherm of view transition van de pagina als bedekking. |

### Automatisch invullen blijft een keuze

De Invuller vult standaard vanzelf in als het adres van een item exact past (zo werkt aanmelden
via Authentik in één beweging). Een script op een site die bij een item past, kan zo de gegevens
van dat ene item krijgen, met of zonder klik. Dat geldt voor elke wachtwoordmanager die vanzelf
invult; Bitwarden zet het daarom standaard uit. Wie dat liever niet heeft, zet *Automatisch
invullen als het adres past* uit in de instellingen van de Invuller (of `vx:invullen` = `nee` per
item, zie [invuller.md](invuller.md)).

## Een kwaadaardige server (ETH Zürich, februari 2026)

Het artikel *Zero Knowledge (About) Encryption* (Scarlata, Torrisi, Backendal en Paterson,
USENIX Security 2026) beschrijft 12 aanvallen op Bitwarden door iemand die de server in handen
heeft. Bij VaultX is dat je eigen server; het gaat dus over wat de clients nog beschermt als die
server overgenomen is. Bitwarden past de apps aan; voor de eigen clients van VaultX (webkluis en
Invuller) is het zo:

| Aanval | VaultX |
|---|---|
| Minder KDF-iteraties opleggen (BW07) | De webkluis en de Invuller weigeren PBKDF2 onder 600.000 iteraties en Argon2id onder 2 iteraties, 16 MiB of 1 thread. De Bitwarden-apps aanvaarden vanaf 5.000. |
| Terug naar versleuteling zonder MAC (BW11, BW12) | De webkluis en de Invuller aanvaarden enkel EncString type 2 (AES-CBC met HMAC-SHA256) en controleren de MAC vóór het ontsleutelen. |
| Een eigen publieke sleutel van de server laten gebruiken (BW01, BW08, BW09) | Geen automatische inschrijving, geen accountherstel en geen Key Connector (BW02, BW03). Wel het bevestigen van een lid van een gedeelde kluis en noodtoegang: de webkluis versleutelt dan voor de publieke sleutel die de server geeft. Daarom toont ze eerst de vingerafdrukzin van die persoon, uit precies die sleutel en dezelfde als in diens Bitwarden-app (testvector van de Bitwarden-SDK); je eigen zin komt uit je eigen private key (#311, backlog 187). Bij Bitwarden kan je die vraag uitzetten, in VaultX niet. |
| Velden of metadata van items verwisselen of aanpassen (BW04, BW05, BW06, BW10) | Eigen aan het formaat van Bitwarden, dat VaultX volgt om compatibel te blijven. Hetzelfde als bij Bitwarden. |

## Opnieuw nakijken

Bij een nieuwe melding van Bitwarden (server, clients of CLI) komt dit document terug in de
backlog, net als [dat van Vaultwarden](vaultwarden-meldingen-2026.md).
