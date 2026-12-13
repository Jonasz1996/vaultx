# Passkeys en beveiligingssleutels in VaultX

Een passkey of beveiligingssleutel (een YubiKey of andere FIDO2-sleutel, Windows Hello, je gsm, een
wachtwoordmanager) kan in VaultX vier dingen doen. Elk doel stel je apart in en heeft zijn eigen
regels. Deze pagina zet ze naast elkaar; de details staan in de handleiding die erbij hoort.

| Soort | Waarvoor | Instellen | Werkt in | Kwijt? |
|---|---|---|---|---|
| [1. Tweede stap van het VaultX-login](#1-tweede-stap-van-het-vaultx-login) | na je VaultX-wachtwoord op de loginpagina | je naam linksonder > *Beveiligingssleutels voor het wachtwoordlogin* | de webinterface, bij inloggen met een wachtwoord | herstelcode, authenticator-app of `reset-login-2fa` |
| [2. Tweede stap van de kluis](#2-tweede-stap-van-de-kluis) | na je master password | *Mijn kluis* > *Apps, apparaten en beveiliging* > *Tweestapsverificatie* | de webkluis en de Bitwarden-extensie; niet de CLI | herstelcode, authenticator-app of `reset-vault-2fa` |
| [3. De kluis ontgrendelen](#3-de-kluis-ontgrendelen-plugin-kluis-passkey) (plugin `kluis-passkey`, standaard uit) | in plaats van je master password | *Mijn kluis* > *Apps, apparaten en beveiliging* > *Ontgrendelen met een passkey* | de webkluis, *Notities* en de *Configs-kluis*; niet de Bitwarden-apps | je master password werkt altijd |
| [4. Passkeys in je kluis](#4-passkeys-in-je-kluis-voor-andere-sites-plugin-passkeys) (plugin `passkeys`, standaard aan) | aanmelden op andere websites | de Bitwarden-extensie of -app bewaart ze bij een login | de Bitwarden-apps en -extensie, VaultX Invuller | ze zitten in je kluis, de noodkit en de export |

Log je in via Authentik, dan vraagt Authentik zelf om je passkey: zie [En Authentik?](#en-authentik).

## Wat de eerste drie gemeen hebben

De eerste drie zijn sleutels van VaultX zelf (WebAuthn):

- **Apart per doel.** Een YubiKey die je als tweede stap van het login koppelt, is daarmee nog geen
  tweede stap van de kluis: koppel hem daar ook (VaultX bewaart per doel een eigen sleutel). Weghalen
  gaat ook per doel. Zo kan je bv. een YubiKey voor de kluis gebruiken en Windows Hello voor het login.
- **Enkel op de domeinnaam, over https.** Een sleutel hangt aan een domeinnaam, de *rp-id*: de host van
  `VAULTX_PUBLIC_URL`, of `VAULTX_WEBAUTHN_RP_ID` als je die zet (bv. `example.com` voor alle
  subdomeinen). Op het IP-adres van VaultX (bv. `https://192.168.1.160`) geeft de browser hem niet:
  gebruik daar een authenticator-app, je herstelcode of je master password. Verander je de rp-id, dan
  werken de bestaande sleutels niet meer en registreert iedereen ze opnieuw, van alle drie de soorten.
- **Nagekeken door `doctor`.** De controle `passkeys` (`python -m app.cli doctor --only passkeys`, of
  *Systeemstatus*) zegt aan welke naam ze hangen, op welke adressen ze werken en hoeveel er van elke
  soort zijn, en waarschuwt als iets niet klopt. Zie [bewaking.md](bewaking.md#na-een-update-doctor).
- **Niets geheims op de server.** VaultX bewaart per sleutel de publieke sleutel, de teller, de naam en
  wanneer hij laatst gebruikt werd ([wat-ziet-de-server.md](wat-ziet-de-server.md)). Een andere
  `VAULTX_SECRET_KEY` verandert daar niets aan
  ([backup.md](backup.md#een-andere-vaultx_secret_key)).
- **Hoeveel.** Hoogstens 20 sleutels per doel voor de tweede stap, en 10 passkeys om te ontgrendelen.

## 1. Tweede stap van het VaultX-login

Na je VaultX-wachtwoord vraagt de loginpagina om de sleutel; pas dan is er een sessie.

- **Kan**: de webinterface beschermen als je inlogt met een wachtwoord, ook van buitenaf. Bij de eerste
  sleutel krijg je een herstelcode: bewaar die buiten VaultX.
- **Kan niet**: je kluis openen (daarvoor blijft je master password nodig). Inloggen via Authentik vraagt
  deze stap niet; daar vraagt Authentik zijn eigen tweede stap.
- **Kwijt**: log in met de herstelcode of een code uit je authenticator-app, of een beheerder draait
  `python -m app.cli reset-login-2fa <gebruikersnaam>`. Je wachtwoord blijft nodig.

Meer: [accounts.md](accounts.md#beveiligingssleutel-na-het-wachtwoord).

## 2. Tweede stap van de kluis

Na je master password vraagt de kluis om de sleutel: de webkluis meteen, de Bitwarden-extensie via een
tabblad op VaultX (*Beveiligingssleutel gebruiken*).

- **Kan**: je kluis beschermen tegen wie je master password kent. *Dit apparaat 30 dagen onthouden*
  werkt zoals bij een code.
- **Kan niet**: de CLI (`bw`) kent geen beveiligingssleutels. De gsm-apps openen er een pagina van
  VaultX voor in de browser van je gsm; dat is nog niet getest met de echte apps. Houd daar een
  authenticator-app of je herstelcode bij de hand.
- **Kwijt**: de herstelcode (die zet de tweede stap uit), een code uit je authenticator-app, of
  `python -m app.cli reset-vault-2fa <e-mail>`. Je master password blijft nodig.
- Beheerders zien onder [*Kluizen*](bitwarden.md#kluisoverzicht-voor-beheerders) hoeveel sleutels een
  kluis heeft, nooit hun namen.

Meer: [bitwarden.md](bitwarden.md#yubikey-andere-fido2-sleutels-en-passkeys-webauthn), en voor de gsm
[bitwarden-gsm.md](bitwarden-gsm.md#tweede-stap-op-de-gsm).

## 3. De kluis ontgrendelen (plugin `kluis-passkey`)

Standaard uit: een beheerder zet hem aan onder *Instellingen > Plugins*. Een passkey met de uitbreiding
**PRF** opent de webkluis, *Notities* en de *Configs-kluis* zonder dat je je master password typt, zoals
*Log in with passkey* bij Bitwarden.

- **Kan**: ontgrendelen met de pincode, vingerafdruk of het gezicht van de passkey, als je al bij VaultX
  aangemeld bent. De tweede stap van de kluis komt er dan niet bij: de passkey en je sessie zijn er al
  twee.
- **Kan niet**: de Bitwarden-apps, -extensie of CLI ontgrendelen (die vragen je master password), of je
  aanmelden bij VaultX. Een passkey zonder PRF kan het niet; VaultX zegt dat bij het koppelen. Met PRF
  lukt het meestal met een YubiKey 5, Google Wachtwoordmanager op Android, de iCloud-sleutelhanger en
  Windows Hello op Windows 11.
- **Koppelen** vraagt je master password en, als die aan staat, de tweede stap van de kluis. Elke nieuwe
  passkey komt bij de beveiligingsmeldingen bovenaan *Mijn kluis*, en via ntfy als die aan staat.
- **Gaat vanzelf weg** als je je master password wijzigt, de sleutel van je kluis vervangt, iemand je
  kluis via noodtoegang overneemt of de kluis leeggemaakt wordt: koppel hem daarna opnieuw.
- **Kwijt**: niets aan de hand, je master password werkt altijd. Haal hem weg in dezelfde kaart; dat
  kan zonder master password.
- **Wat VaultX bewaart**: naast de publieke sleutel je user key, ingepakt met een sleutel die enkel de
  passkey kan maken. VaultX kan hem niet openen.
- Beheerders zien onder [*Kluizen*](bitwarden.md#kluisoverzicht-voor-beheerders) hoeveel passkeys om te
  ontgrendelen een kluis heeft, nooit hun namen.

Meer: [bitwarden.md](bitwarden.md#ontgrendelen-met-een-passkey-plugin-kluis-passkey).

## 4. Passkeys in je kluis, voor andere sites (plugin `passkeys`)

Standaard aan. Maak je op een website een passkey aan met de Bitwarden-extensie of -app, dan bewaart die
hem bij het login-item in je kluis, versleuteld zoals de rest van het item. Daarmee meld je je aan op
die website, niet bij VaultX.

- **Kan**: aanmelden met de Bitwarden-apps en -extensie, en met VaultX Invuller (vanaf 0.8.0). De
  webkluis toont per item welk account op welk domein, en je kan er een verwijderen. Ze gaan mee als je
  een item deelt met een gedeelde kluis, in de noodkit en in de export.
- **Kan niet**: VaultX Invuller maakt (nog) geen nieuwe passkeys aan; dat doen de Bitwarden-extensie en
  -apps. Een passkey uit je kluis ontgrendelt je kluis niet: daarvoor dient soort 3.
- **Kwijt** raak je ze enkel met je kluis. Verwijder je er een uit je kluis, verwijder hem dan ook op de
  website zelf (bij je beveiligingsinstellingen daar).
- **Wat VaultX bewaart**: niets leesbaars; de sleutel zit versleuteld in het item en enkel je browser of
  app ondertekent ermee.

Meer: [bitwarden.md](bitwarden.md#passkeys-plugin-passkeys),
[invuller.md](invuller.md#aanmelden-met-een-passkey-uit-de-kluis-080-plugin-passkeys) en
[bitwarden-gsm.md](bitwarden-gsm.md#passkeys-voor-websites).

## En Authentik?

Log je via Authentik in, dan vraagt Authentik zelf om je passkey of YubiKey: als tweede stap of zonder
wachtwoord. Dat stel je in Authentik in (de stage *WebAuthn / FIDO2 / Passkeys authenticator setup* om
ze te registreren, *Authenticator validation* om erom te vragen). VaultX bewaart daar niets van. Wel
toont *Toegang* welke Authentik-gebruikers geen tweede factor hebben, en daar telt een passkey mee:
zie [toegang.md](toegang.md#wie-heeft-geen-tweede-factor). Hetzelfde Authentik-login gebruiken de
Bitwarden-apps via Authentik (plugin `bitwarden-sso`) en het ontgrendelen met Authentik in VaultX
Invuller.

## Welke kies je?

- **Eén ding**: koppel een YubiKey als tweede stap van de kluis (soort 2). Dat beschermt de webkluis en
  de Bitwarden-extensie, waar je wachtwoorden staan.
- **Vooral de webinterface**: ontgrendelen met een passkey (soort 3) scheelt typen; je master password
  blijft je reserve.
- **Altijd een reserve**: een tweede sleutel of een authenticator-app, en de herstelcode buiten VaultX
  (bv. op papier). Koppel nieuwe sleutels op de domeinnaam, niet via het IP-adres.
