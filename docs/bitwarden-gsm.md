# De Bitwarden-app op je gsm (Android en iPhone)

VaultX werkt met de officiële app **Bitwarden Password Manager** voor Android en iPhone, net als
met de extensie en de CLI. De app spreekt VaultX rechtstreeks aan. Je items staan versleuteld op je
gsm, en enkel je master password (of je pincode of vingerafdruk op dat toestel) maakt ze open.

Wat je hieronder leest, geldt voor beide. Waar Android en iPhone verschillen, staat het erbij.

## Vooraf

- **Kluis geactiveerd**: kies eerst een master password op *Mijn kluis* in VaultX. Een kluis
  aanmaken vanuit de app ("Account aanmaken") kan niet: de kluis hoort bij je VaultX-account.
- **De domeinnaam, niet het IP-adres**: gebruik als server-URL het https-adres achter Nginx Proxy
  Manager, bv. `https://vaultx.jbogaert.be` (dat staat ook op *Mijn kluis* > *Verbinden met een
  Bitwarden-app*). Op het IP-adres heeft VaultX een zelfondertekend certificaat, dat je gsm niet
  zonder meer vertrouwt. Een beveiligingssleutel of passkey als tweede stap werkt daar ook niet
  (zie [bitwarden.md](bitwarden.md#yubikey-andere-fido2-sleutels-en-passkeys-webauthn)).
- **Bereikbaar van buitenaf**: thuis en onderweg is dat hetzelfde adres. De strengere regels voor
  inloggen van buitenaf in de webinterface (tweede stap verplicht, of enkel Authentik) gelden niet
  voor de Bitwarden-apps. Daar beschermen je master password, de tweede stap van je kluis en de
  vergrendeling na 10 foute pogingen (zie [lan-login.md](lan-login.md)).

## Inloggen

1. Installeer *Bitwarden Password Manager* uit de Play Store of de App Store. *Bitwarden
   Authenticator* is een andere app: die maakt enkel codes.
2. Kies op het inlogscherm bij *Inloggen op* (Logging in on) **Self-hosted** (zelf gehost). Vul bij
   *Server-URL* het adres van VaultX in, zonder pad, en tik op *Opslaan*. De velden van *Custom
   environment* laat je leeg. *Certificaat* (een clientcertificaat) heeft VaultX niet nodig.
3. Log in met je e-mailadres en master password.
4. Heb je op *Mijn kluis* een tweede stap ingesteld, dan vraagt de app daarna de code uit je
   authenticator-app. Met *Onthoud mij* slaat je gsm dat 30 dagen over. Een herstelcode werkt ook
   als code, maar zet de tweede stap dan uit (zie
   [bitwarden.md](bitwarden.md#tweestapsverificatie)).
5. Zet daarna in de app ontgrendelen met een pincode of je vingerafdruk of gezicht aan. Dat blijft op
   je gsm; VaultX ziet het niet.

Je gsm staat daarna bij *Mijn kluis* > *Apps, apparaten en beveiliging* > **Apparaten**, met de
versie die de app meldt. Is die **ouder dan getest**, werk de app dan bij als er iets niet werkt.
Bovenaan *Mijn kluis* staat ook de melding **Nieuw apparaat aangemeld**, met het IP-adres.

Knoppen die je in de app ziet maar die VaultX niet kent:

- *Eenmalige aanmelding voor bedrijven* (*Enterprise single sign-on*): werkt met de plugin
  *Bitwarden-apps via Authentik*, zie [Inloggen via Authentik](#inloggen-via-authentik-plugin-bitwarden-sso).
- *Inloggen met apparaat*: werkt met de plugin *Inloggen met apparaat*, op een gsm die al eens
  aanmeldde. Een ander toestel (bv. de webkluis van VaultX) keurt goed na het vergelijken van de
  vingerafdrukzin; de gsm vraagt het antwoord zelf op. Zonder de plugin toont de app de knop niet.
  Omgekeerd keurt de gsm-app aanvragen van je andere toestellen goed: met de plugin *Pushmeldingen op
  gsm* krijg je er een melding van, anders zie je ze bij het openen van de app. Zie
  [bitwarden.md](bitwarden.md#inloggen-met-apparaat-plugin-inloggen-met-apparaat).
- *Account aanmaken*: de server verwijst naar VaultX.

## Tweede stap op de gsm

- **Code uit een authenticator-app** (Aegis, 2FAS, Google Authenticator, Bitwarden
  Authenticator, …): werkt zoals in de extensie. Dat is op de gsm de zekere keuze.
- **Beveiligingssleutel of passkey** (YubiKey met NFC, een passkey van je gsm): de app opent
  daarvoor `/webauthn-mobile-connector.html` van VaultX in de browser van je gsm. Dat is nog niet
  getest met de echte apps. Houd dus ook een authenticator-app of je herstelcode bij de hand.
- Wijzig je de tweede stap (iets erbij of weg, of een login met de herstelcode), dan vervalt
  *Onthoud mij* op alle toestellen, ook op je gsm. Dan vraagt de app opnieuw een code.

## Passkeys voor websites

De app kan je passkeys voor websites bewaren en gebruiken, als je ze kiest als dienst voor
wachtwoorden en passkeys:

- **Android 14 of nieuwer**: *Instellingen* > *Wachtwoorden, passkeys en accounts* > kies
  Bitwarden (de naam van het menu verschilt wat per merk).
- **iPhone met iOS 17 of nieuwer**: *Instellingen* > *Algemeen* > *Automatisch invullen en
  wachtwoorden* > zet Bitwarden aan.

Een passkey die je op je gsm aanmaakt, staat versleuteld bij het item in je VaultX-kluis. De extensie,
VaultX Invuller en de webkluis (plugin *Passkeys*) kennen ze dan ook. Ze dienen om op websites aan te
melden, niet om de app zelf te openen: daarvoor blijft je master password nodig.

## Automatisch invullen

- **Android**: in de app *Instellingen* > *Automatisch invullen*: zet de dienst voor automatisch
  invullen van Bitwarden aan, en als je toetsenbord het kent, *Inline automatisch invullen*.
- **iPhone**: dezelfde plek als voor passkeys: *Instellingen* > *Algemeen* > *Automatisch invullen
  en wachtwoorden* > Bitwarden.

Welke login bij welke site of app hoort, volgt uit de URI's van het item, zoals in de extensie.

## Synchroniseren zonder push

De extensie, de desktop-app en de webkluis horen een wijziging meteen, via een WebSocket naar
VaultX (zie [bitwarden.md](bitwarden.md#live-synchronisatie)). De app op je gsm niet: daar lopen live
meldingen bij Bitwarden via pushmeldingen van Google en Apple, over de relay van Bitwarden. VaultX
gebruikt die relay enkel met de plugin *Pushmeldingen op gsm*, en die staat standaard uit (zie
[Pushmeldingen](#pushmeldingen-plugin-push)). Zonder die plugin:

- De app synchroniseert bij het inloggen en geregeld zolang ze ontgrendeld is.
- **Meteen synchroniseren**: in de app *Instellingen* > *Overige* > *Nu synchroniseren*.
- **Naar beneden trekken** in de kluis werkt pas als je op dezelfde plek *Synchroniseren bij
  vernieuwen toestaan* (Allow sync on refresh) aanzet.
- Wat je **op je gsm** opslaat, gaat meteen naar VaultX, en de extensie en de desktop-app krijgen het
  live. Andersom, van je pc naar je gsm, ziet de app het pas na een synchronisatie.

## Pushmeldingen (plugin push)

Met de plugin **Pushmeldingen op gsm** (`push`) hoort de app op je gsm een wijziging meteen, zoals de
extensie. Na elke wijziging stuurt VaultX een korte melding naar de relay van Bitwarden, die ze via
Google (Android) of Apple (iPhone) aan je gsm geeft. De app haalt het item daarna zelf bij VaultX.
De plugin staat standaard **uit**: dan gaat er niets naar Bitwarden.

Aanzetten (een instantiebeheerder):

1. Vraag op [bitwarden.com/host](https://bitwarden.com/host/) gratis een **installatie-id en
   -sleutel** aan. Het formulier vraagt een e-mailadres en een *Data Region*: *bitwarden.com (United
   States)* of *bitwarden.eu (European Union)*. Een account bij Bitwarden heb je er niet voor nodig.
2. Zet in VaultX de plugin *Pushmeldingen op gsm* aan (*Instellingen > Plugins*, groep Kluis).
3. *Integraties* > **Pushmeldingen op gsm (Bitwarden-relay)**: dezelfde regio, de installatie-id en
   de sleutel > **Verbinding testen** > *Opslaan*. Zonder ClusterForge of webinterface kan het ook
   met `VAULTX_PUSH_REGION` (1 VS, 2 EU), `VAULTX_PUSH_INSTALLATION_ID` en
   `VAULTX_PUSH_INSTALLATION_KEY` (zie [integraties.md](integraties.md)).
4. **Log op je gsm uit en opnieuw in** in de Bitwarden-app. De app meldt haar pushtoken enkel bij het
   inloggen of als het verandert, en vroeger gooide VaultX het weg.
5. Op *Mijn kluis* > *Apparaten* staat je gsm daarna met **push**. Test het: wijzig een item in de
   extensie of de webkluis, en binnen enkele seconden staat het op je gsm.

Wat naar Bitwarden gaat:

- **Per gsm**: een eigen willekeurige id (niet die van het apparaat in VaultX), het pushtoken van de
  app, het soort toestel en de id van je account in VaultX (ook een willekeurige id).
- **Per wijziging**: het soort (item, map, Send, afmelden), de id van dat item of die map en een
  datum. Nooit namen, e-mailadressen, adressen van websites of inhoud.
- Een fout of trage relay houdt nooit een wijziging tegen: VaultX stuurt na het opslaan, met een
  timeout van 5 seconden, en de app synchroniseert ook zonder melding.

Afmelden:

- Meld je de gsm af op *Mijn kluis* > *Apparaten*, dan verdwijnt hij meteen uit de relay. Gericht
  één toestel verwittigen kan de relay niet: de app merkt het bij haar volgende contact met VaultX.
- Bij **Overal afmelden**, een nieuw master password, het wissen van je kluis of een gedeactiveerd
  account krijgt de app eerst nog een pushmelding om zich af te melden; daarna verdwijnt de gsm uit
  de relay.
- Zet je de plugin uit, dan stuurt VaultX niets meer naar Bitwarden. Een andere installatie-id of
  regio: de gsm's melden zich bij de volgende wijziging vanzelf opnieuw aan.

Werkt het niet?

- Enkel de apps uit de **Play Store** en de **App Store** (ook via Aurora Store) krijgen
  pushmeldingen. Een build van F-Droid of een andere winkel niet.
- Blokkeer `firebaseinstallations.googleapis.com` niet (Pi-hole, AdGuard, een DNS-filter): Android
  heeft het nodig.
- De nodes van VaultX moeten `identity.bitwarden.com` en `push.bitwarden.com` (of de `.eu`-adressen)
  over https bereiken. `python -m app.cli doctor --only push` en *Systeemstatus* (controle `push`)
  zeggen of Bitwarden de id en sleutel aanvaardt, hoeveel gsm's aangemeld zijn en of de laatste
  poging op die node lukte.
- Regio EU en toch een HTTP-fout van de relay: Vaultwarden gebruikt voor de EU
  `https://api.bitwarden.eu` als relay. Zet dat dan in `VAULTX_PUSH_RELAY_URI`.
- Staat er geen **push** bij je gsm: log nog eens uit en in. De auditlog toont *Pushmeldingen
  aangevraagd door een gsm-app* (`vault.device.push`) als de app haar token meldde.

## Zonder verbinding

De app bewaart een versleutelde kopie van je kluis. Zonder verbinding met VaultX (vliegtuigmodus,
VaultX of NPM plat) kan je items bekijken, kopiëren en invullen. Iets toevoegen of wijzigen vraagt een
verbinding: de app werkt dan alleen-lezen, zoals bij Bitwarden zelf.

## Inloggen via Authentik (plugin `bitwarden-sso`)

Met de plugin **Bitwarden-apps via Authentik** (*Instellingen > Plugins*, standaard uit) kan de app
ook via Authentik aanmelden:

1. Server-URL zoals hierboven (de domeinnaam: Authentik werkt niet op het IP-adres).
2. Tik op het inlogscherm op **Eenmalige aanmelding voor bedrijven** (*Enterprise single sign-on*).
3. De SSO-identificatie vult de app zelf in (`vaultx`). Vraagt ze erom, typ dan `vaultx`.
4. De app opent Authentik. Na het aanmelden ga je terug naar de app.
5. Ontgrendel met je **master password** (en de tweede stap van je kluis, als je die hebt). Daarna
   werken pincode, vingerafdruk of gezicht zoals altijd.

Dat lukt enkel met een Authentik-account dat aan je VaultX-account hangt, en met een kluis. Lukt het
niet, dan zegt de app waarom. Meer uitleg en de veiligheid: [bitwarden.md](bitwarden.md#inloggen-via-authentik-plugin-bitwarden-sso).

### Waarom gewoon inloggen de standaard blijft

Zonder de plugin logt de app in met je e-mailadres, master password en de tweede stap van je kluis,
rechtstreeks bij VaultX (`/identity/connect/token`). Ook met de plugin aan blijft dat werken. Dat is
bewust:

- **Lokale login blijft altijd werken.** Ligt Authentik plat, of is er iets mis met een
  Authentik-provider of met NPM, dan werkt je kluis op je gsm gewoon verder (zie
  [runbook-authentik-plat.md](runbook-authentik-plat.md)). Een app die al aangemeld is, heeft
  Authentik ook met de plugin daarna niet meer nodig.
- **Je master password moet toch mee.** Het maakt je items open, op je gsm zelf. Authentik kent het
  niet en mag het ook niet kennen. Ook na *Eenmalige aanmelding* blijft het nodig om te
  ontgrendelen: Authentik vervangt enkel de eerste stap.
- **Geen forward-auth op de host van VaultX.** Zet je in NPM Authentik voor VaultX, dan kan de app
  niet meer inloggen of synchroniseren (zie
  [authentik.md](authentik.md#nooit-forward-auth-voor-vaultx-zelf)). VaultX weigert dat zelf ook.
- **Authentik blijft wel de baas over je account.** Bij elke aanvraag van de app kijkt VaultX of je
  account nog actief is. Wordt het gedeactiveerd, dan stopt de app op je gsm meteen (zie
  [bitwarden.md](bitwarden.md#authentik-blijft-de-baas)).

## Gsm kwijt of vervangen

- **Afmelden**: *Mijn kluis* > *Apps, apparaten en beveiliging* > *Apparaten* > **Afmelden** bij je
  gsm. Bij het volgende contact met VaultX is de app afgemeld, en *Onthoud mij* vervalt. De kopie op
  het toestel blijft versleuteld met je master password. Met
  [pushmeldingen](#pushmeldingen-plugin-push) verdwijnt de gsm ook meteen uit de relay.
- Vrees je dat iemand je master password kent, wijzig het dan op *Mijn kluis*. Dat meldt alle
  apparaten af; met pushmeldingen krijgt de app op je gsm dat meteen te horen.
- **Authenticator-app stond op die gsm**: log in met de herstelcode als code, of laat een beheerder
  de tweede stap uitzetten (zie [bitwarden.md](bitwarden.md#tweestapsverificatie)).
- **Nieuwe gsm**: gewoon opnieuw inloggen zoals hierboven. De oude meld je af.

## Lukt het niet?

| Wat je ziet | Wat je doet |
|---|---|
| *Er is een fout opgetreden* of geen verbinding | Kijk de server-URL na: `https://`, de domeinnaam, geen pad. Open die URL in de browser van je gsm, ook op mobiele data. `python -m app.cli doctor` (controle `proxy`) of *Systeemstatus* toont wat er tussen zit. |
| Fout met het certificaat | Je gebruikt het IP-adres of een adres zonder geldig certificaat: gebruik de domeinnaam van NPM. |
| Login geweigerd | Kijk de auditlog na (`vault.login`). Is je kluis geactiveerd en je account actief? Na 10 foute pogingen is de kluis 15 minuten dicht. |
| De app vraagt elke keer een code | *Onthoud mij* vervalt als de tweede stap wijzigt of als je gsm afgemeld werd. |
| Een wijziging van je pc staat er nog niet | Zonder pushmeldingen normaal, zie [Synchroniseren zonder push](#synchroniseren-zonder-push): *Nu synchroniseren*. Met de plugin: zie [Pushmeldingen](#pushmeldingen-plugin-push). |
| De app werkt niet goed na een update | Staat ze op *Mijn kluis* als **ouder dan getest**, werk ze dan bij. Is ze nieuwer dan wat VaultX test, kijk dan in [bitwarden.md](bitwarden.md#compatibiliteit-bijhouden). |
