# Gewone accounts (inloggen zonder Authentik)

Naast "Inloggen met Authentik" kan je in VaultX inloggen met een gebruikersnaam (of e-mailadres)
en een VaultX-wachtwoord. Handig voor iemand zonder Authentik-account, en als noodtoegang wanneer
Authentik even niet bereikbaar is.

## Hoe het werkt

- **Authentik is een toevoeging, geen omzetting.** Je gewone login (e-mail of gebruikersnaam,
  wachtwoord en tweede stap) blijft altijd werken, ook als Authentik plat ligt en ook van
  buitenaf (daar met verplichte tweede stap en een ntfy-melding, zie [lan-login.md](lan-login.md)). Een ander
  Authentik-account (bv. akadmin) koppel je aan je account in plaats van er een nieuw account
  mee te maken ([authentik.md](authentik.md#meerdere-authentik-accounts-één-vaultx-account)).

- **Geen open registratie.** Een instantiebeheerder maakt gewone accounts aan via *Gebruikers →
  Account aanmaken* (gebruikersnaam, e-mail, weergavenaam, wachtwoord, optioneel beheerder).
- **Een Authentik-account kan er ook een wachtwoord bij krijgen.** Op de pagina van de gebruiker:
  *Toegang → Wachtwoord instellen*. Het blijft hetzelfde account, met dezelfde kluis, notities,
  lidmaatschappen en rechten; je kan dan via Authentik of met het wachtwoord inloggen.
  Een beheerder kan dat ook voor zichzelf doen (klik op je naam linksonder).
- **Beheerdersrechten** komen uit de Authentik-groep `vaultx-admins` (VAULTX_OIDC_ADMIN_GROUPS) of
  worden in VaultX toegekend (*Beheerder maken in VaultX*). Een toekenning in VaultX blijft staan
  na een Authentik-login; je eigen rechten intrekken kan niet.
- **Wachtwoord wijzigen**: wie een wachtwoord heeft, wijzigt het zelf via zijn eigen pagina (met
  het huidige wachtwoord). Een beheerder kan elk wachtwoord resetten, of bij een Authentik-account
  de wachtwoordlogin weer weghalen. Bij een gewoon account zonder Authentik kan dat niet; deactiveer
  het dan.
- **Deactiveren** (*Gebruikers* > de gebruiker > *Deactiveren…*) stopt alle sessies in VaultX en meldt de
  Bitwarden-apps af; wie via Authentik inlogt, kan je daar meteen ook overal afmelden
  ([toegang.md](toegang.md#bij-deactiveren-ook-afmelden-in-authentik)).
- **Kluis en Bitwarden-apps** werken voor gewone accounts op dezelfde manier: activeer de kluis op
  *Mijn kluis*; het e-mailadres van het account wordt het kluisadres. Het VaultX-wachtwoord is
  **niet** je master password: kies voor de kluis een ander wachtwoord. Het master password
  verlaat je browser nooit, het VaultX-wachtwoord wel (over HTTPS naar de server).

## Beveiliging

- Wachtwoorden staan als Argon2id-hash in de database.
- Geen eisen aan het wachtwoord (lengte, tekens of gebruikersnaam); het mag alleen niet leeg zijn.
- Na 5 foute wachtwoorden na elkaar (VAULTX_LOCAL_LOGIN_MAX_FAILED) is wachtwoordlogin voor dat
  account 15 minuten vergrendeld (VAULTX_LOCAL_LOGIN_LOCKOUT_MINUTES). Inloggen via Authentik blijft
  werken; een beheerder die het wachtwoord reset, heft de vergrendeling op.
- Een onbekende gebruikersnaam en een fout wachtwoord geven hetzelfde antwoord, even snel.
- Elke login, fout wachtwoord, vergrendeling en wachtwoordwijziging staat in de auditlog.
  Pogingen met een onbekende gebruikersnaam niet (anders kan iedereen de log volschrijven).
- Na een wachtwoordwijziging of -reset vervallen de sessies die met het oude wachtwoord begonnen
  (je eigen huidige sessie blijft). Authentik-sessies blijven.
- Uitloggen uit een wachtwoordsessie gaat niet langs Authentik.
- Tweede stap: koppel een YubiKey, andere FIDO2-sleutel of passkey op je eigen gebruikerspagina
  (klik op je naam linksonder → *Beveiligingssleutels voor het wachtwoordlogin*). Daarna vraagt
  de loginpagina na je wachtwoord om de sleutel. Zie hieronder.
- Een beheerder met een wachtwoord maar zonder tweede stap ziet bovenaan elke pagina een gele
  vraag om die in te stellen (*Nu instellen* springt naar de juiste plek op je gebruikerspagina,
  *Later* verbergt de vraag tot je de browser sluit). Wie enkel via Authentik inlogt, krijgt de
  vraag niet: daar regelt Authentik de MFA.

## Beveiligingssleutel na het wachtwoord

Op je eigen gebruikerspagina: *Sleutel of passkey toevoegen*, je wachtwoord invullen en de sleutel
aanraken. Bij de eerste sleutel krijg je eenmalig een **herstelcode**; bewaar die buiten VaultX.

- Inloggen: gebruikersnaam en wachtwoord, daarna vraagt de browser om de sleutel. Pas dan is er
  een sessie; zonder sleutel blijft het bij "wachtwoord klopt". Een fout antwoord telt mee voor
  dezelfde vergrendeling als een fout wachtwoord.
- Werkt enkel op de domeinnaam van VaultX (de host van `VAULTX_PUBLIC_URL`, of
  `VAULTX_WEBAUTHN_RP_ID`). Op het IP-adres van de CT kan de browser de sleutel niet gebruiken;
  koppel daarvoor ook een authenticator-app (hieronder). Zonder app log je daar in met de
  herstelcode (die zet de tweede stap uit) of je gaat naar de domeinnaam.
- Weghalen: wachtwoord plus een gekoppelde sleutel, een code uit je app of de herstelcode.
- Sleutel én herstelcode kwijt: op de CT als root
  `/opt/vaultx/venv/bin/python -m app.cli reset-login-2fa <gebruikersnaam>` (zie hieronder voor de
  omgeving). Het wachtwoord blijft nodig.
- Via Authentik inloggen vraagt deze stap niet: stel daarvoor in Authentik zelf een WebAuthn-
  stage in (dan vraagt Authentik je YubiKey). De sleutels van je kluis stel je apart in op Mijn
  kluis. Alle soorten naast elkaar: [passkeys.md](passkeys.md).

## Authenticator-app na het wachtwoord

Voor inloggen op het IP-adres (bv. `https://192.168.1.160/login?lokaal=1`), waar een sleutel
niet werkt. Op je eigen gebruikerspagina: *Authenticator-app voor het wachtwoordlogin* →
*Authenticator-app koppelen*, wachtwoord invullen, de QR-code scannen (Authenticator, Aegis, 2FAS, …) en een code
ter bevestiging invullen. Was dit je eerste tweede stap, dan krijg je ook een herstelcode.

- Inloggen: na het wachtwoord vul je de zescijferige code in. Een code werkt maar één keer.
- Heb je ook een sleutel, dan kies je op de loginpagina zelf: *Met mijn sleutel* of *Code uit de
  app*.
- Weghalen: wachtwoord plus een code (of de herstelcode). De herstelcode en
  `reset-login-2fa` zetten ook de app uit.
- Dit staat los van de authenticator van je kluis (Mijn kluis), die de Bitwarden-apps vragen.

Op het IP toont de loginpagina geen gewone Authentik-knop, want Authentik stuurt je na het
inloggen altijd terug naar de domeinnaam. Is `VAULTX_PUBLIC_URL` een https-domeinnaam, dan zie je
wel *Inloggen via Authentik (op vaultx.example.com)*: die knop gaat expliciet naar de domeinnaam.

Wachtwoordlogin helemaal uitzetten: `VAULTX_LOCAL_LOGIN_ENABLED=false`. De loginpagina toont dan
enkel Authentik en bestaande wachtwoorden werken niet meer (ze blijven wel bewaard).

## Je sessies: waar je aangemeld bent

Op je eigen gebruikerspagina (klik op je naam linksonder) staat **Actieve sessies**: elke browser waar je
in de webinterface aangemeld bent, met wanneer je begon, via wachtwoord of Authentik, laatst actief, IP
en browser. *Deze sessie* is de browser waarin je kijkt. Dit geldt voor alle accounts, ook die enkel via
Authentik inloggen.

- **Afmelden** bij een sessie meldt enkel die browser af, bv. een pc die je vergat of een gsm die je
  kwijt bent. Daar moet je daarna opnieuw inloggen.
- **Alle andere afmelden** meldt elke andere browser af; deze sessie blijft.
- Een beheerder ziet dezelfde lijst op de pagina van een gebruiker, met *Afmelden* per sessie en
  *Alle sessies intrekken*.
- Je sessie bij Authentik zelf blijft bestaan: wie via Authentik inlogde, komt met één klik terug
  binnen. Daar ook afmelden: *Toegang* > *Sessies in Authentik* (zie
  [toegang.md](toegang.md#wie-is-aangemeld-in-authentik)). De Bitwarden-apps en -extensie meld je af bij
  *Mijn kluis* > *Apps, apparaten en beveiliging* > *Apparaten*.
- Elke afmelding staat in de auditlog (*Een sessie afmelden*, *Alle andere sessies beëindigen*).

## Accountherstel: kan niet meer inloggen

Wachtwoord vergeten, of je beveiligingssleutel én herstelcode kwijt? Dan reset een beheerder je
account met één commando op de server. Er gaat geen e-mail uit.

**Voor de gebruiker.** Op de gewone loginpagina (met automatisch doorsturen naar Authentik:
`/login?lokaal=1`, of meteen `/login?herstel=1`) staat de link *Wachtwoord vergeten of kan je niet
inloggen?*. Daar vul je je gebruikersnaam of e-mailadres in en klik je *Herstelcode aanvragen*.
Je krijgt een **herstelcode** zoals `carol@example.com.K7QM-3XPA-9D2F-HJ4N`, met het commando
voor je beheerder erbij. Geef de code aan je beheerder.

- De code hoort bij een openstaand verzoek op de server: 24 uur geldig, werkt één keer, en een
  nieuwe aanvraag voor dezelfde login maakt de vorige ongeldig. In de database staat enkel een
  hash van het geheime deel. Een zelfverzonnen code (andere naam, ander geheim deel) werkt niet.
- Elke invoer krijgt dezelfde bevestiging en een code van dezelfde vorm: de server zoekt het
  account bij de aanvraag niet op. Zo kan niemand er e-mailadressen mee uitproberen.
- Hoogstens 500 openstaande verzoeken tegelijk; daarboven wordt een code wel getoond maar niet
  bewaard (bescherming tegen iemand die de tabel volschrijft).

**Voor de beheerder**: plak de code in één commando op de VaultX-server (bij een
ClusterForge-cluster op één van de nodes), als root. De loginpagina toont het volledige commando:

```bash
set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend && \
  /opt/vaultx/venv/bin/python -m app.cli reset-account 'carol@example.com.K7QM-3XPA-9D2F-HJ4N'
```

VaultX zoekt het account bij het verzoek, toont wie het is, wanneer en vanaf welk adres de code
werd aangevraagd, en meteen het tijdelijke wachtwoord. Geef dat wachtwoord enkel aan de persoon
zelf: wie de code inlevert, is nog niet bewezen de eigenaar van het account. Zonder code kan het
ook rechtstreeks: `reset-account --login carol@example.com`.

Dat doet in één keer:

- een **tijdelijk wachtwoord** maken en tonen (vier groepen van vijf tekens). Het werkt
  **één uur** (`--minutes 30` voor korter, hoogstens 7 dagen) en geeft zelf geen toegang: bij de
  eerste login moet de gebruiker meteen een eigen wachtwoord kiezen, pas daarna is er een sessie.
  Verlopen? Dan voer je het commando opnieuw uit;
- de **MFA van het VaultX-login** weghalen: beveiligingssleutels, passkeys en herstelcode;
- de **tweestapsverificatie van de kluis** uitzetten (authenticator-app/TOTP, sleutels en
  herstelcode voor de Bitwarden-apps), tenzij je `--keep-vault-2fa` meegeeft;
- **alle VaultX-sessies** van de gebruiker intrekken, ook die via Authentik, en een
  vergrendeling na foute wachtwoorden opheffen (een gedeactiveerd account wordt weer actief);
- alles in de **auditlog** zetten (`user.account_reset`, met wat er gereset is en het verzoek
  achter de code; daarna
  `user.password_change` als de gebruiker een eigen wachtwoord kiest).

Zelf het tijdelijke wachtwoord kiezen kan met `--password-stdin`. Geef het tijdelijke wachtwoord
persoonlijk door. Na het nieuwe wachtwoord komt de gebruiker op zijn eigen pagina, met de vraag
om zijn beveiligingssleutel en de tweestapsverificatie van zijn kluis opnieuw in te stellen.

**Wat niet gereset wordt: de kluis.** VaultX heeft twee lagen:

| Laag | Wachtwoord | Reset door beheerder? |
| --- | --- | --- |
| VaultX-login (deze pagina's, fase 8) | VaultX-wachtwoord, op de server als Argon2id-hash | Ja, met `reset-account` |
| Kluis (Mijn kluis, Bitwarden-apps) | master password, verlaat de browser nooit | **Nee** |

De kluis is in je browser versleuteld met een sleutel uit je master password; de server kent die
sleutel niet. Een beheerder kan het master password dus niet resetten zonder dat de inhoud
verloren gaat, en `reset-account` raakt het nooit aan. Wie zijn master password kwijt is, kan
enkel de kluis opnieuw aanmaken, zonder de oude items.

Wie via Authentik inlogt, herstelt zijn Authentik-wachtwoord en -MFA in Authentik. `reset-account`
geeft zo'n account wel een tijdelijk VaultX-wachtwoord, als noodtoegang naast Authentik.

## Noodtoegang vanaf de commandolijn

Ligt Authentik plat en heeft niemand een wachtwoord, dan kan je op de server zelf een account
aanmaken of een wachtwoord zetten. Op de Debian-container, als root:

```bash
set -a; . /etc/vaultx/vaultx.env; set +a
cd /opt/vaultx/backend
# Wachtwoord van een bestaand account (gebruikersnaam of e-mail, ook een Authentik-account):
/opt/vaultx/venv/bin/python -m app.cli set-password jonas
# Of een nieuw gewoon account dat beheerder is:
/opt/vaultx/venv/bin/python -m app.cli create-user --username noodbeheer --email nood@jouwdomein.be --admin
```

Het wachtwoord wordt twee keer gevraagd (zonder echo). `set-password` activeert het account ook
weer als het gedeactiveerd was. In Docker: `docker compose exec backend python -m app.cli ...`.
