# VaultX als app installeren (plugin `app-installeren`)

VaultX kan als app op je gsm, tablet of pc: een eigen venster zonder adresbalk en een pictogram op je
startscherm, bureaublad of taakbalk. Het is dezelfde webinterface met dezelfde login (ook via
Authentik); er komt niets bij op de server. Op Android staat VaultX daarna ook bij **Delen**: een
pagina delen opent *Link toevoegen* in Links met adres en titel al ingevuld.

De plugin staat **standaard aan**. Uit zetten kan onder *Instellingen > Plugins* > *Installeren als
app*: dan biedt de browser VaultX niet meer als app aan. Een app die al geïnstalleerd is, blijft
gewoon een venster op de webinterface; verwijderen doe je op het toestel zelf.

## Installeren

Eerst inloggen: de browser ziet pas na het inloggen dat VaultX een app is.

| Waar | Hoe |
|------|-----|
| Android (Chrome, Edge, Samsung Internet) | menu ⋮ > *App installeren* (of *Toevoegen aan startscherm* > *Installeren*) |
| pc (Chrome) | het installatie-icoon rechts in de adresbalk, of menu ⋮ > *Opslaan en delen* (of *Casten, opslaan en delen*) > *VaultX installeren…* |
| pc (Edge) | menu … > *Apps* > *Deze site als app installeren* |
| iPhone en iPad (Safari) | deelknop > *Zet op beginscherm* |

De app opent op het dashboard. Firefox op de pc installeert geen web-apps; op Android kan het via
menu > *Toevoegen aan startscherm*.

## Delen naar Links (Android)

Met Links aan (plugin `links`): in Chrome, YouTube, een nieuwsapp, ... > **Delen** > **VaultX**. Links
opent met *Link toevoegen*:

- **adres**: het eerste `http(s)://`-adres in wat de app deelde (de meeste apps sturen het adres mee
  in de tekst, soms met tekst errond); leestekens erachter vallen weg;
- **titel**: de titel die de app meegaf (bij Chrome de titel van de pagina), anders de tekst zonder
  het adres;
- **beschrijving**: de tekst zonder het adres, als er ook een titel was.

**Niets wordt vanzelf bewaard**: je kiest eventueel een collectie en tags en klikt *Toevoegen*. Zat er
geen adres in wat je deelde, dan zegt het venster dat en vul je het zelf in. Ben je niet ingelogd, dan
log je eerst in en opent *Link toevoegen* daarna. Een heel lange gedeelde tekst (meer dan ongeveer
1000 tekens) overleeft het inloggen niet: deel dan opnieuw.

Op iPhone en iPad kan een web-app niet bij *Delen* staan; gebruik daar de deelknop > *Kopiëren* en
plak het adres in *Link toevoegen*. Op de pc bewaar je pagina's met
[VaultX Invuller](invuller.md#bewaren-in-links-095-plugin-links).

## Geen offline-modus

VaultX installeert geen *service worker*: de app bewaart niets offline en laadt na elke update de
nieuwe versie, net als de browser. Zonder verbinding toont de app de foutpagina van de browser.
Installeren via het menu vraagt geen service worker (Chrome 108 en later op Android, 112 en later op
de pc); het voorstel om te installeren dat sommige browsers vanzelf tonen, verschijnt daardoor niet
altijd: gebruik dan het menu.

## Achter NPM of ClusterForge

Niets in te stellen: het manifest en de pictogrammen zijn bestanden van de webinterface
(`/manifest.webmanifest`, `/app-192.png`, `/app-512.png`, `/app-maskable-512.png`, `/app-180.png`) en
gaan via dezelfde nginx als de rest. De Content-Security-Policy van VaultX (`default-src 'self'`) laat
ze toe. Een nieuw logo: pas `frontend/public/favicon.svg` en `frontend/scripts/app-icons.mjs` aan en
maak de pictogrammen opnieuw met `node scripts/app-icons.mjs` (in `frontend/`).
