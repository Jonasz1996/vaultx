# Authentik koppelen aan VaultX

VaultX logt in via OpenID Connect (authorization code + PKCE) en leest de
Authentik-groepen om beheerders en lidmaatschappen te bepalen. Deze pagina
beschrijft de provider in Authentik. Een kant-en-klare versie als blueprint
staat in [`docker/authentik/blueprints/vaultx-dev.yaml`](../docker/authentik/blueprints/vaultx-dev.yaml);
die is getest tegen Authentik 2026.8.3.

## Provider (Applications → Providers → OAuth2/OpenID Provider)

| Veld | Waarde |
|---|---|
| Authorization flow | `default-provider-authorization-implicit-consent` (of explicit) |
| Client type | **Confidential** |
| Grant types | **authorization_code** (sinds 2026.x verplicht aan te vinken; zonder dit weigert Authentik met `invalid_request`) |
| Redirect URI (Authorization, strict) | `https://vaultx.jouwdomein.be/auth/callback` |
| Redirect URI (Logout, strict) | `https://vaultx.jouwdomein.be/login?logged_out=1` |
| Signing key | een certificaat, bv. `authentik Self-signed Certificate`. **Verplicht**: VaultX aanvaardt enkel asymmetrisch ondertekende tokens (RS/ES/PS), geen HS256 met het client secret |
| Scopes | `openid`, `email`, `profile` (de standaard `profile`-mapping levert de claim `groups`) |
| Subject mode | standaard (`hashed_user_id`) is goed; VaultX koppelt gebruikers op (issuer, sub) |
| Logout URI | `https://vaultx.jouwdomein.be/auth/backchannel-logout` |
| Logout method | **Back-channel** |
| Include claims in id_token | aan |

**E-mailadres als geverifieerd melden.** De standaard `email`-mapping van Authentik
stuurt altijd `email_verified: false`. VaultX laat een kluis enkel activeren op een
geverifieerd adres (of voor beheerders en accounts van `create-user`). Kunnen je
gebruikers hun e-mailadres in Authentik niet zelf wijzigen, maak dan onder
*Customization > Property Mappings* een **Scope Mapping** met scope name `email`:

```python
return {"email": request.user.email, "email_verified": True}
```

en kies die in de provider in plaats van de standaard `email`-mapping. Anders laat
je de standaard staan, of zet je `VAULTX_VAULT_REQUIRE_VERIFIED_EMAIL=false`.

**Nakijken.** `python -m app.cli doctor --only authentik-provider` (of *Systeemstatus*) leest de
provider met het API-token van *Integraties > Authentik-API* en zegt wat hier ontbreekt: de
redirect-URI's, de scopes, de signing key, *Include claims in id_token*, grant type
`authorization_code`, of de e-mailmapping `email_verified` doorgeeft, en het afmelden. Het
serviceaccount heeft daarvoor leesrecht nodig op de OAuth2-provider (`view_oauth2provider`) en op
de scope-mappings (`view_scopemapping`); zonder dat zegt de controle *INFO*, nooit *FOUT*.

Open je VaultX ook op een ander adres (bv. `https://vaultx.lan` of
`http://192.168.0.50`)? Inloggen met een VaultX-wachtwoord werkt daar zonder meer.
Voor Authentik op dat adres zet je het in `VAULTX_EXTRA_ORIGINS` (kommagescheiden) en
voeg je in de provider per adres een extra redirect-URI toe (Authorization, strict)
`https://vaultx.lan/auth/callback` en (Logout, strict) `https://vaultx.lan/login?logged_out=1`.
Op een adres dat niet in die lijst staat, verbergt de loginpagina de Authentik-knop; VaultX
springt nooit vanzelf naar `VAULTX_PUBLIC_URL`. De loginpagina en de wachtwoordlogin hebben
Authentik en NPM niet nodig, dus inloggen via het LAN-IP werkt ook als die plat liggen.

Over http (zonder NPM ervoor, bv. `http://192.168.0.50`) zet VaultX de sessiecookie zonder
Secure-vlag, anders bewaart de browser hem niet. Dat gebeurt enkel voor privé- en loopback-IP's
en voor http-adressen in `VAULTX_EXTRA_ORIGINS`; een domeinnaam over http krijgt altijd een
Secure-cookie. Wachtwoord en sessie gaan dan wel onversleuteld over je LAN.

Maak daarna een **Application** (slug bv. `vaultx`) met deze provider. De
issuer staat op de provider-pagina, bv.
`https://auth.jouwdomein.be/application/o/vaultx/`; neem hem exact over
(met slash) in `VAULTX_OIDC_ISSUER`.

## Meerdere Authentik-accounts, één VaultX-account

Authentik is een **toevoeging**: je VaultX-account (e-mail, wachtwoord, kluis) blijft van jou, ook
als je bij Authentik met een ander account aanmeldt. VaultX herkent een Authentik-account aan de
issuer en de `sub`, niet aan het e-mailadres.

- **Een Authentik-account dat VaultX nog niet kent** (bv. `akadmin`) krijgt geen nieuw, leeg
  account meer, maar een keuzescherm (`/login/nieuw`):
  - *Koppelen aan mijn bestaande account*: eerst inloggen met je VaultX-account (e-mail en
    wachtwoord), daarna *Koppelen aan …*. Voortaan kom je met dat Authentik-account in je eigen
    account, met dezelfde kluis.
  - *Nieuw VaultX-account maken*: enkel als *Nieuwe accounts via Authentik toestaan* aan staat
    (*Integraties > Inloggen via Authentik* of `VAULTX_OIDC_NEW_ACCOUNTS=true`). Standaard uit:
    Authentik koppelt enkel aan een bestaand account, nieuwe accounts maakt een beheerder aan.
  - *Annuleren*.
  Enkel de allereerste gebruiker van een lege VaultX krijgt meteen een account. Ook inloggen via
  LDAP maakt nooit een account voor een onbekend Authentik-account. `VAULTX_OIDC_AUTO_CREATE=true`
  (samen met `VAULTX_OIDC_NEW_ACCOUNTS=true`) zet het oude gedrag terug.
- **Vanuit je account koppelen**: klik op je naam > *Authentik-accounts* > *Authentik-account
  koppelen*. Authentik vraagt opnieuw wie je bent: meld aan met het andere account (bv. akadmin).
  Ben je bij Authentik al als dat account aangemeld, dan gaat het meteen.
  - Had dat Authentik-account al een **leeg** VaultX-account (geen kluis, geen links), dan
    verhuist de identiteit naar jouw account en wordt dat lege account **gedeactiveerd**, niet
    verwijderd (in de auditlog: `user.identity_linked` met `deactivated_empty_account`). Verwijderen
    beslis je zelf, bv. met de opdracht hieronder.
  - Een account mét kluis of links verplaatst VaultX nooit: dan krijg je een foutmelding.
- **Loskoppelen** kan op dezelfde plek. Daarna is dat Authentik-account weer onbekend.
- Een gekoppeld account wijzigt je e-mailadres, naam en groepen **niet**: die komen enkel van je
  eigen Authentik-account. Beheerdersrechten blijven die van je VaultX-account.
- Waar VaultX je Authentik-gebruiker nodig heeft, telt een gekoppeld account net zo goed als je
  eigen Authentik-identiteit (eerst die eigen identiteit, dan de gekoppelde in volgorde van
  koppelen): *Mijn apps* (de apps waar een van je Authentik-accounts in mag), een toegangsaanvraag
  goedkeuren (dat account komt in de groep), de teamgroepen in Authentik en *Authentik-sessies
  beëindigen*. Ook een lokaal VaultX-account met enkel een gekoppeld Authentik-account.
- Een leeg account opruimen kan ook op een node (als root, met de env geladen):
  `python -m app.cli delete-empty-user <e-mail of gebruikersnaam>`. Een account met een kluis of
  links weigert het commando.

## Groepen

| Authentik-groep | Effect in VaultX |
|---|---|
| `vaultx-admins` (instelbaar met `VAULTX_OIDC_ADMIN_GROUPS`) | instantiebeheerder: ziet alle gebruikers, organisaties en de volledige audit |
| `vaultx:<org>` | lid van organisatie `<org>` |
| `vaultx:<org>:admin` / `:owner` / `:member` | organisatierol |
| `vaultx:<org>/<team>` | lid van team `<team>` (en dus ook van de organisatie) |
| `vaultx:<org>/<team>:maintainer` | teamrol maintainer |

`<org>` en `<team>` zijn de slugs uit VaultX. Groepen voor organisaties of
teams die (nog) niet bestaan, worden genegeerd en verschijnen in de audit als
`user.idp_groups_unmatched`. Bij meerdere groepen voor dezelfde organisatie
wint de hoogste rol.

De synchronisatie gebeurt bij **elke login**. Lidmaatschappen uit groepen
(bron "Authentik" in de UI) kunnen niet in VaultX gewijzigd worden; handmatige
lidmaatschappen (bron "Manueel") laat de synchronisatie altijd ongemoeid.
Uitzetten kan met `VAULTX_OIDC_GROUP_SYNC=false`.

## Meteen ingelogd

Ben je al bij Authentik aangemeld, dan zit je zonder klik in VaultX. Opent een
browser zonder VaultX-sessie een pagina, dan:

1. probeert VaultX eerst **stil** bij Authentik (`prompt=none`). Is de browser
   daar aangemeld, dan komt hij meteen terug en is hij binnen, zonder
   Authentik-scherm;
2. antwoordt Authentik `login_required` (niet aangemeld), dan:
   - met de gewone login aan (`VAULTX_LOCAL_LOGIN_ENABLED=true`, standaard):
     de loginpagina, met het formulier en de knop "Inloggen met Authentik";
   - met `VAULTX_OIDC_AUTO_REDIRECT=true` (standaard aan als de gewone login
     uit staat): meteen het aanmelden bij Authentik, en daarna terug naar de
     pagina die je opende.

Een stille poging die niet lukt, is geen fout en komt niet in de auditlog. De
loginpagina doet hoogstens twee automatische pogingen per minuut, zodat er
nooit een lus tussen VaultX en Authentik ontstaat.

**Noodtoegang:** `https://vaultx.example.be/login?lokaal=1` toont altijd de
gewone loginpagina, zonder door te sturen. Ligt Authentik plat, dan toont de
loginpagina "Authentik is momenteel niet bereikbaar" en werkt de gewone login
gewoon verder. In Authentik zelf hoeft niets te veranderen; dit werkt enkel op
adressen waarop Authentik-login kan (`VAULTX_PUBLIC_URL` en
`VAULTX_EXTRA_ORIGINS`), op andere adressen (bv. het LAN-IP) stuurt VaultX
nooit door.

| Instelling | Standaard | Betekenis |
|---|---|---|
| `VAULTX_OIDC_SILENT_LOGIN` | `true` | eerst stil proberen (prompt=none) |
| `VAULTX_OIDC_AUTO_REDIRECT` | leeg = aan als de gewone login uit staat | zonder Authentik-sessie meteen naar het aanmelden |

## Kluis openen met Authentik (VaultX Invuller)

De extensie [VaultX Invuller](invuller.md) kan de kluis openen zonder master
password zolang je via Authentik bij VaultX aangemeld bent. Dat vraagt:

- een VaultX-sessie die via Authentik begon (niet met het wachtwoord van
  VaultX, niet via een API-sleutel of de Bitwarden-apps);
- **MFA** in die Authentik-login. VaultX leest dat uit de claim `amr` van het
  ID-token (`mfa`, `otp`, `hwk`, `swk` of `sc`). In Authentik: zet een stage
  "Authenticator validation" in de authenticatie-flow en geef de gebruiker een
  authenticator-app of beveiligingssleutel. De standaard-flow doet dat al
  zodra de gebruiker een apparaat heeft;
- een Authentik-login van hoogstens 12 uur geleden (`auth_time`).

| Instelling | Standaard | Betekenis |
|---|---|---|
| `VAULTX_DEVICE_UNLOCK` | `true` | Uit = geen enkel apparaat opent nog met Authentik |
| `VAULTX_DEVICE_UNLOCK_REQUIRE_MFA` | `true` | MFA in Authentik verplicht |
| `VAULTX_DEVICE_UNLOCK_MAX_AUTH_AGE_HOURS` | `12` | Hoe oud de Authentik-login mag zijn |

Per gebruiker staat het aan of uit bij **Mijn kluis → Ontgrendelen met
Authentik**; daar staan ook de apparaten, met "laatst geopend", en kan je ze
intrekken. Uitzetten of je master password wijzigen trekt alle apparaten in.
Elke opening en elke weigering staat in de auditlog.

De sleutel blijft op het apparaat: VaultX bewaart enkel de user key,
versleuteld met een willekeurige sleutel van de extensie. VaultX alleen kan
de kluis dus niet openen, en de extensie alleen ook niet.

Sinds Invuller 0.9.12 staat die sleutel enkel in het geheugen van de browser
(`storage.session`), niet in het browserprofiel op schijf. Wie een kopie van
het profiel heeft (ook met de cookies van je Authentik-sessie), kan de kluis
er dus niet mee openen. Na het opnieuw starten van de browser maakt de
extensie, na één keer ontgrendelen met je master password of pincode, een
nieuwe sleutel; het apparaat staat dan opnieuw in de lijst (de vorige regel
krijgt "vervangen").

## Uitloggen

- Uitloggen in VaultX trekt de VaultX-sessie in en stuurt de browser naar het
  `end_session_endpoint` van Authentik (RP-initiated logout).
- Eindigt de sessie in Authentik (uitloggen, sessie verwijderd door een
  beheerder), dan roept Authentik `/auth/backchannel-logout` aan en trekt
  VaultX de bijhorende sessie in. Authentik moet VaultX daarvoor kunnen
  bereiken op de Logout URI.
- Een logout-token moet een `jti` hebben en is maar één keer bruikbaar: VaultX
  onthoudt de `jti` tot het token verloopt en weigert hetzelfde token een
  tweede keer (400). Heeft het token een `exp`, dan telt die; zonder `exp` mag
  het niet ouder zijn dan 5 minuten (`iat`). Authentik stuurt het meteen, dus
  dat merk je niet; wel als de klok van Authentik of VaultX ver afwijkt.
- **Overal afmelden** (*Mijn kluis > Apps, apparaten en beveiliging*): trekt in
  één keer elke VaultX-sessie in (alle browsers), meldt elke Bitwarden-app en
  -extensie af (opnieuw master password nodig, "2FA onthouden" vervalt), trekt
  elk apparaat in dat met Authentik ontgrendelt, en gaat daarna naar Authentik
  om ook daar af te melden. API-sleutels voor dashboards blijven; de auditlog
  heeft `auth.logout_everywhere` met de aantallen.

## API-clients

Naast de browsersessie aanvaardt de API `Authorization: Bearer <access token>`
met een access token van dezelfde provider (audience = client ID, of
`VAULTX_OIDC_API_AUDIENCE`). De gebruiker moet minstens één keer via de
browser ingelogd hebben. Service accounts (client credentials) volgen in een
latere fase.

## Nooit forward-auth voor VaultX zelf

VaultX meldt zelf aan via Authentik (OIDC). Zet in NPM **geen** Authentik forward-auth
(`auth_request /outpost.goauthentik.io/...`) op de proxy host van VaultX. Anders stuurt de outpost
ook de aanvragen van de Bitwarden-extensie, de apps en het ontgrendelen van de webkluis
(`/identity/connect/token`, `/api/...`) door naar Authentik: de browser blokkeert dat
(CSP `connect-src 'self'`) en je ziet **"Failed to fetch"**, terwijl inloggen in VaultX zelf nog
lukt.

- VaultX weigert sinds #154 om zijn eigen host (VAULTX_PUBLIC_URL, VAULTX_EXTRA_ORIGINS) met
  Authentik te beschermen, en `python -m app.cli doctor` meldt het als het toch zo staat.
- Oplossen: NPM > *Proxy Hosts* > de host van VaultX > *Advanced* (en elke custom location):
  haal de regels `auth_request`, `error_page 401 = @goauthentik_proxy_signin`, de
  `auth_request_set`/`proxy_set_header X-authentik-*`-regels en de blokken
  `location /outpost.goauthentik.io` en `location @goauthentik_proxy_signin` weg. Zette VaultX
  die bescherming (blok dat begint met `# >>> vaultx:authentik`), dan kan het ook in VaultX:
  *NPM* > de koppeling > die host > *Bescherming weghalen*.
- In Authentik mag de proxy provider en de applicatie voor VaultX weg (of de outpost-koppeling
  ervan), zodat niemand ze per ongeluk terugzet.
