# Toegang: wie kan waar in

*Toegang* in het menu toont per organisatie een matrix van gebruikers en apps, en per app de
"deuren" met wie erdoor mag. VaultX leest enkel uit Authentik en NPM; er verandert niets.

## Deuren

| Deur | Waar VaultX het ziet | Wie mag erdoor |
|---|---|---|
| Authentik voor NPM | proxy host met `auth_request /outpost.goauthentik.io/...` | de Authentik-applicatie van de provider op dat domein, of van een domain-level provider via zijn cookie-domein |
| Aanmelden via Authentik (OIDC) | automatische login of SSO-migratie | de Authentik-applicatie die VaultX aanmaakte |
| LDAP via Authentik | app op LDAP in de SSO-migratie | de applicatie van de LDAP-outpost |
| NPM access list | proxy host met een access list | IP- of basic-auth-regels in NPM, buiten Authentik |
| Geen Authentik | proxy host zonder beide | iedereen die het adres kent; enkel de login van de app beslist |

## Hoe VaultX "wie" uitrekent

Zoals Authentik het doet:

- geen bindings op de applicatie = iedereen met een Authentik-account;
- een groepsbinding telt ook de leden van subgroepen;
- *Policy engine mode* "all": je moet aan elke binding voldoen, anders aan één;
- een binding met *negate* draait om;
- een policy (expressie, reputatie, ...) kan VaultX niet uitrekenen: in de matrix staat dan `?`;
- serviceaccounts (zoals het bind-account van de LDAP-outpost) tellen niet mee.

In de matrix: `✓` = mag binnen via Authentik, `open` = bereikbaar zonder Authentik, `?` = hangt af
van een policy, `·` = geen toegang.

## Wat je ermee doet

- Een app op *zonder Authentik* of *deels zonder Authentik*: bescherm de proxy host (catalogus >
  *Beschermen met Authentik*) of zet hem om op de *SSO-migratie*-pagina.
- Iemand die nergens meer in hoort te kunnen: haal hem in Authentik uit de groep.

Enkel instantie- en organisatiebeheerders zien de pagina. Ligt Authentik plat, dan toont ze enkel
wat NPM weet.

## Wie heeft geen tweede factor?

Instantiebeheerders zien bovenaan de kaart **Tweede factor in Authentik**: de actieve
Authentik-gebruikers zonder tweede factor, de beheerders (superusers) eerst, met een link naar de
gebruiker in Authentik. Er verandert niets.

- Telt als tweede factor: een bevestigd toestel voor TOTP, WebAuthn (ook passkeys), Duo, sms of e-mail.
- Telt niet: enkel herstelcodes, een toestel waarvan de inschrijving niet afgemaakt is, en het
  vertrouwen in een toestel (Google Device Trust). De kaart zegt per persoon waarom.
- Serviceaccounts (ook die van een outpost) staan er niet in; uitgeschakelde gebruikers ook niet.
- Een tweede factor verplichten doe je in Authentik: in de MFA-stap (*Authenticator Validation*) van de
  aanmeldflow zet je *Not configured action* op *Force the user to configure an authenticator*.

Rechten van het VaultX-serviceaccount (een token van een beheerder mag alles):

```
authentik_core.view_user
authentik_stages_authenticator_totp.view_totpdevice
authentik_stages_authenticator_webauthn.view_webauthndevice
authentik_stages_authenticator_duo.view_duodevice
authentik_stages_authenticator_sms.view_smsdevice
authentik_stages_authenticator_email.view_emaildevice
authentik_stages_authenticator_static.view_staticdevice
```

Zonder die rechten laat Authentik toestellen stil weg uit de lijst, en zou iedereen zonder tweede
factor lijken. VaultX kijkt daarom eerst na welke lijsten het token mag lezen en toont dan geen lijst,
maar de rechten die ontbreken. API: `GET /api/v1/authentik-mfa` (enkel instantiebeheerders).

## Welke apps vragen geen tweede factor?

De kaart **Tweede factor per app** zegt per applicatie in Authentik of wie zich aanmeldt een tweede
factor moet geven. Apps waar een wachtwoord volstaat, staan bovenaan. Alleen lezen; er verandert niets.

| Uitkomst | Betekenis |
|---|---|
| geen | De flow heeft geen MFA-stap: een wachtwoord volstaat. |
| optioneel | De MFA-stap slaat over wie geen toestel heeft (*Not configured action* = *Continue*): enkel wie in Authentik een toestel heeft, moet het gebruiken. Wie er geen heeft, staat op de kaart *Tweede factor in Authentik*. |
| een beleid beslist | Verplicht, maar er hangt een beleid, groep of gebruiker aan de MFA-stap: die loopt enkel als dat beleid slaagt. |
| verplicht | Zonder tweede factor geen toegang (*Deny* of *Force the user to configure an authenticator*). |
| verplicht, bij elke toegang | De autorisatieflow van de app heeft een verplichte MFA-stap: die loopt bij elke toegang, ook met een sessie. |
| onbekend | De flow van de provider bestaat niet (meer) of is niet te lezen. |

Zo kiest Authentik de flow, en zo rekent VaultX:

- **Web-apps** (OIDC, SAML, proxy/forward-auth, extern bureaublad): wie nog niet aangemeld is, doorloopt de
  aanmeldflow van de provider of, als die er geen heeft, die van de brand (meestal
  `default-authentication-flow`; de kaart toont die bovenaan). **Een Authentik-sessie geldt voor alle
  apps**: wie al aangemeld is, slaat de aanmeldflow van de app over. Een strengere aanmeldflow op één app
  helpt dus niet zolang een andere aanmeldflow in gebruik minder vraagt; de kaart rekent dan met de zwakste
  en zegt dat. Heeft een app een eigen aanmeldflow die minder vraagt dan die van de brand, dan staat er
  bovenaan een waarschuwing.
- **Per app strenger** gaat wel met een MFA-stap in de autorisatieflow van die app: die loopt bij elke
  toegang (*verplicht, bij elke toegang*).
- **LDAP en RADIUS** binden elke keer via hun bindflow, los van sessies. De kaart zegt ook als de MFA-stap
  daar niet kan werken: enkel een code achter het wachtwoord (TOTP, herstelcode) of een Duo-push kan over
  LDAP, en codes werken enkel met *MFA-ondersteuning* aan op de provider (zie [ldap-outpost.md](ldap-outpost.md)).
- Apps zonder provider (enkel een link) en providers die enkel synchroniseren (SCIM) tellen niet mee.
- Wat de kaart niet ziet: bronnen (bv. aanmelden met Google) en herstel- of inschrijfflows met een
  aanmeldstap maken ook een sessie; beleid op een app zelf (wie mag erin) verandert niets aan de tweede factor.

Rechten van het VaultX-serviceaccount (een token van een beheerder mag alles):

```
authentik_core.view_provider
authentik_flows.view_flow
authentik_flows.view_flowstagebinding
authentik_stages_authenticator_validate.view_authenticatorvalidatestage
authentik_policies.view_policybinding
authentik_providers_ldap.view_ldapprovider      (enkel met LDAP-providers)
authentik_providers_radius.view_radiusprovider  (enkel met RADIUS-providers)
```

Zonder een van de eerste vijf toont de kaart geen lijst, maar de rechten die ontbreken: zonder
MFA-stappen of beleid zou een app sterker of zwakker lijken dan ze is. Zonder de laatste twee blijft de
lijst, met een opmerking bij die apps. API: `GET /api/v1/authentik-mfa/apps` (enkel instantiebeheerders).

## Herstellink voor een gebruiker

Is iemand zijn wachtwoord of zijn tweede factor kwijt (gsm verloren, nieuw toestel)? Instantiebeheerders
zien de kaart **Herstellink voor een gebruiker**: zoek de gebruiker (gebruikersnaam, naam of e-mailadres;
enkel actieve accounts, geen serviceaccounts) en klik **Herstellink maken**. Dat is hetzelfde als *Create
recovery link* in Authentik zelf: een eenmalige link naar de herstelflow, waar die persoon een nieuw
wachtwoord of een nieuw toestel instelt.

- **VaultX toont de link één keer**, met *Kopiëren* en *Verbergen*. Hij komt nooit in de database, de
  auditlog, een log of een melding. Geef hem enkel aan die persoon, via een veilig kanaal: wie de link
  heeft, stelt het wachtwoord en de tweede factor van dat account in.
- De link werkt één keer. Hoe lang, bepaalt Authentik (*System* > *Settings* > *Default token
  duration*). Een nieuwe link voor dezelfde gebruiker vervangt de vorige.
- De auditlog krijgt een regel `authentik.recovery_link` met voor wie (ook als Authentik weigert, met de
  reden). Staat ntfy aan, dan meldt VaultX dát er een herstellink gemaakt werd (prioriteit 3, zonder
  naam), zodat een misbruikt beheerdersaccount opvalt.
- Spreekt VaultX Authentik aan op een intern adres (*Integraties* > *Authentik-API*), dan bouwt Authentik
  de link met dat adres. VaultX zet er dan het publieke adres van Authentik voor (*Publieke URL van
  Authentik*, of het adres van de OIDC-issuer).

**Zonder herstelflow maakt Authentik geen herstellink.** De kaart kijkt dat vooraf na: Authentik kiest de
brand op het adres waarmee VaultX het aanspreekt, en heeft die brand geen herstelflow, dan zegt de kaart
dat in plaats van het zoekveld. Importeer in Authentik een herstelflow (bv. het voorbeeld *Recovery with
email verification*, of een eigen flow met een wachtwoord- en een MFA-stap; de e-mailstap is niet nodig
voor een link die je zelf doorgeeft) en kies hem bij *System* > *Brands* > de brand > *Default flows* >
*Recovery flow*.

Rechten van het VaultX-serviceaccount (een token van een beheerder mag alles):

```
authentik_core.view_user
authentik_core.reset_user_password
```

Zonder die rechten zegt de kaart welk recht ontbreekt. API: `GET /api/v1/authentik-recovery` (is er een
herstelflow?), `GET /api/v1/authentik-recovery/users?search=` en `POST
/api/v1/authentik-recovery/users/{pk}` (geeft `username` en `link`, enkel in dat antwoord; enkel
instantiebeheerders).

## Wie is aangemeld in Authentik?

Instantiebeheerders zien ook de kaart **Sessies in Authentik**: per gebruiker de sessies die Authentik
nu kent, de laatst gebruikte eerst, met het toestel (browser en systeem), het IP-adres (met plaats en
netwerk als Authentik GeoIP heeft), wanneer ze laatst gebruikt is en wanneer ze vervalt.

- **Afmelden** beëindigt één sessie in Authentik (twee keer klikken: de knop vraagt *Zeker?*).
  **Alles afmelden** doet dat voor alle sessies van die gebruiker, bv. bij een verloren laptop.
- Wie de sessie gebruikte, moet opnieuw aanmelden in Authentik. Apps achter forward auth volgen meteen
  (Authentik verwittigt zijn outposts), net als OIDC-apps met back-channel logout, zoals VaultX zelf
  als je die volgens [authentik.md](authentik.md#uitloggen) instelde: meld je je eigen sessie af, dan
  ben je ook in VaultX afgemeld. Andere apps houden hun eigen sessie tot ze vervalt: meld de persoon
  daar apart af als dat nodig is. Een kluis blijft hoe dan ook versleuteld.
- Elke afmelding staat in de auditlog met de gebruikersnaam en het aantal sessies, zonder IP-adressen.
  Loopt *Alles afmelden* halverwege mis (Authentik plat), dan staat wat al afgemeld is er ook in, als
  *niet afgemaakt*.
- Sessies in VaultX zelf staan hier niet: die trek je in via *Gebruikers* > de gebruiker > *Actieve
  sessies* (je eigen: *Mijn kluis* > *Apps, apparaten en beveiliging* > *Overal afmelden*).

Rechten van het VaultX-serviceaccount (een token van een beheerder mag alles):

```
authentik_core.view_authenticatedsession
authentik_core.delete_authenticatedsession
authentik_core.view_user
```

Zonder het leesrecht geeft Authentik geen fout, maar stil enkel de eigen sessies van het token (een
serviceaccount heeft er geen). Ziet VaultX enkel sessies van het token zelf, of geen, dan staat er een
opmerking met dat recht bij de kaart in plaats van *Niemand is aangemeld*: VaultX kan niet zien of er echt
niemand anders aangemeld is. Geeft Authentik een 403 (oudere versies, of zonder `authentik_core.view_user`),
dan toont de kaart de rechten die ontbreken. Een token van een superuser ziet alles.
Zonder het recht om te verwijderen zegt *Afmelden* welk recht ontbreekt. API: `GET /api/v1/authentik-sessions`,
`DELETE /api/v1/authentik-sessions/{uuid}` en `POST /api/v1/authentik-sessions/users/{pk}/logout` (enkel
instantiebeheerders).

## Tokens die nooit verlopen

Instantiebeheerders zien ook de kaart **Tokens die nooit verlopen**: de API-tokens en app-wachtwoorden in
Authentik zonder vervaldatum (*Expiring* uit) of die pas over meer dan een jaar verlopen, met de eigenaar
(ook als die uitgeschakeld is) en een link naar die gebruiker in Authentik. Er verandert niets, en VaultX
vraagt nooit de sleutels op.

- Tokens die Authentik zelf beheert, zoals het token van elke outpost, staan er niet in: die horen zo.
  Verlopen tokens ook niet, en herstel- of verificatietokens van een flow ook niet.
- Het Authentik-token van VaultX zelf staat erbij als het nooit verloopt (badge *serviceaccount van
  VaultX*). Het *Verloopoverzicht* waarschuwt op tijd als dat token wel verloopt.
- Opruimen doe je in Authentik (*Directory* > *Tokens and App passwords*): zet *Expiring* aan met een
  datum (tot dan blijft het token werken), of verwijder het als niemand het nog gebruikt.
- Gewone gebruikers maken in Authentik standaard enkel tokens die verlopen. Met het attribuut
  `goauthentik.io/user/token-maximum-lifetime` (bv. `days=90`) op een groep zet je in recente versies
  een maximum.

Recht van het VaultX-serviceaccount (een token van een beheerder mag alles):

```
authentik_core.view_token
```

Zonder dat recht geeft Authentik geen fout, maar stil enkel de tokens van het token zelf. Ziet VaultX
enkel die, dan staat er een opmerking met het recht bij de kaart. API: `GET /api/v1/authentik-tokens`
(enkel instantiebeheerders).

## Mijn apps (voor elke gebruiker)

**Mijn apps** in het menu is de startpagina per gebruiker. Ze gebruikt dezelfde
berekening als het toegangsoverzicht, maar toont enkel jouw apps:

- **via Authentik**: Authentik laat je binnen (forward auth of OIDC), via een
  groep, een subgroep, je eigen gebruiker, of omdat de app geen bindings heeft;
- **Authentik-wachtwoord**: de app gebruikt de LDAP-outpost;
- **misschien**: een policy beslist, of Authentik was niet bereikbaar;
- **eigen login**: geen Authentik ervoor. Je wachtwoord zit dan misschien in je
  kluis (de koppeling met kluisitems maakt de browser, de server leest je kluis
  niet).

Apps waar Authentik je zeker niet binnenlaat, staan er niet. Een klik opent de
app in een nieuw tabblad.

VaultX vindt je Authentik-gebruiker via de OIDC-login (de `sub`, standaard de
uid), nooit via je e-mailadres. Log je enkel met een VaultX-wachtwoord in, dan
zie je enkel apps die iedereen mag openen en apps met een eigen login.

API: `GET /api/v1/me/apps`.

## Toegang aanvragen en tijdelijke toegang

Onder **Mijn apps → Andere apps** staan de apps van je organisaties waar
Authentik je niet binnenlaat. Met **Toegang aanvragen** (en optioneel een reden)
vraag je erom. Eén openstaande aanvraag per app.

Beheerders van de organisatie zien de aanvragen op het dashboard en op
**Toegang → Toegangsaanvragen**:

- **Goedkeuren**: kies een Authentik-groep die aan de app gebonden is (VaultX
  toont enkel die) en een duur: zonder einddatum, of 1, 7, 30 of 90 dagen.
  VaultX zet je Authentik-gebruiker meteen in die groep. Let op: een groep geeft
  vaak toegang tot meer dan die ene app (kijk in de matrix hierboven wat de
  groep nog opent). Wie niet meer actief is in de organisatie, kan je niet
  goedkeuren.
- **Weigeren**: er verandert niets in Authentik.
- **Intrekken**: VaultX haalt de gebruiker nu uit de groep.

Na de einddatum haalt VaultX de gebruiker uit de groep (controle om de 10
minuten; met meerdere nodes doet één node het). Zat de gebruiker al direct in
die groep voor de aanvraag, dan haalt VaultX hem er nooit uit. Lukt het uit de
groep halen niet (Authentik plat), dan probeert VaultX het bij de volgende ronde
opnieuw.

Heeft een app geen groepsbinding (iedereen of enkel een policy), dan kan je hem
niet via een aanvraag openzetten: bind eerst een groep in Authentik, of gebruik
**Teams naar Authentik** ([teams-authentik.md](teams-authentik.md)).

VaultX koppelt de aanvrager aan zijn Authentik-gebruiker via de OIDC-login,
nooit via e-mail. Het Authentik-token heeft daarvoor `view_user`, `view_group`
en `change_group` nodig (zelfde rechten als Teams naar Authentik).

Alles staat in de auditlog: `access_request.create`, `.approve`, `.deny`,
`.revoke` en `.expire`.
