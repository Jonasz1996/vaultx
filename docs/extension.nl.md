# Browserextensie

**VaultX Invuller** is de browserextensie van VaultX. Ze vult je logins in (gebruikersnaam,
wachtwoord en de verificatiecode), biedt aan om nieuwe logins te bewaren en is een volledige kluis
in haar eigen venster, in het Nederlands of het Engels. Eén extensie voor Chrome, Edge, Brave en
andere Chromium-browsers, en voor Firefox.

De officiële browserextensie van Bitwarden werkt ook met VaultX: kies *Self-hosted* en vul het adres
van VaultX in.

## Installeren

Open in VaultX **Browserextensies** in het menu. De pagina ziet welke browser je gebruikt, biedt de
juiste download aan met zijn SHA-256, en toont welke versie er staat en welke van je browsers een
update nodig hebben.

**Chrome, Edge en andere Chromium-browsers**

1. Download de zip en pak hem uit naar een vaste plaats: de browser laadt de extensie daaruit.
2. Open `chrome://extensions` (Edge: `edge://extensions`) en zet **Ontwikkelaarsmodus** aan.
3. Klik **Uitgepakte extensie laden** en kies de map `vaultx-invuller`.
4. Maak VaultX Invuller vast in de werkbalk en meld je aan met je kluis.

Bijwerken: pak de nieuwe zip uit over dezelfde map en klik op ↻ bij VaultX Invuller. De extensie
meldt zelf wanneer VaultX een nieuwere versie aanbiedt.

**Firefox, LibreWolf en Zen** (Firefox 140 of nieuwer)

- Heeft een beheerder een door Mozilla ondertekende versie opgeladen: één klik op **Installeren**
  op de pagina Browserextensies.
- Zonder ondertekende versie: `about:debugging#/runtime/this-firefox` > **Tijdelijke add-on
  laden** (weg na een herstart), of blijvend in LibreWolf, Firefox Developer Edition, Nightly of
  ESR met `xpinstall.signatures.required` op `false` in `about:config`.

## Instellen

Klik op het VaultX-icoon en vul het adres van VaultX in (`https://...`; de extensie weigert
`http://`, behalve voor `localhost`), je e-mail en je master password. Heeft je kluis
tweestapsverificatie, dan vraagt ze de code uit je authenticator-app.

## Wat ze doet

- **Invullen**: op een nieuwe site wacht de extensie tot je op het kleine VaultX-icoon in het
  loginveld klikt, zodat er niets in de pagina staat voor je kiest. Per site kan je overschakelen
  op automatisch invullen.
- **Ontgrendelen met Authentik**: ben je via Authentik (met MFA) bij VaultX aangemeld, dan gaat de
  kluis open zonder master password. Na een herstart van de browser vraagt ze één keer je master
  password of pincode.
- **Bewaren**: na het aanmelden op een site die ze niet kent, vraagt ze *Opslaan in VaultX?*.
- **Vergrendelen** na 1 uur zonder activiteit, en een gekopieerd wachtwoord verdwijnt na 30
  seconden van het klembord (allebei aan te passen).
- Je kluis blijft versleuteld in de extensie, dus ontgrendelen lukt ook als VaultX onbereikbaar is.

Een beheerder kan de extensie uitzetten met de plugin *VaultX Invuller* (*Instellingen > Plugins*).
De uitgebreide handleiding staat in de repository: `docs/invuller.md`.
