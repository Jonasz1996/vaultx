# Runbook: LDAP-login lukt niet meer

Voor als je niet meer binnen raakt in een app die via de LDAP-outpost van Authentik aanmeldt
(OPNsense, TrueNAS, ...), of in VaultX via de tab **Authentik (LDAP)**. Volg de stappen in
volgorde; stap 1 brengt je altijd binnen, de rest zoekt de oorzaak.

Ligt Authentik zelf plat (de webinterface antwoordt niet)? Dan eerst
[runbook-authentik-plat.md](runbook-authentik-plat.md).

## 1. Toch binnen raken

- **In de app:** open in je kluis het item **"Break-glass: &lt;app&gt;"** en log in met dat lokale
  account. Dat staat los van LDAP en Authentik. OPNsense: ook `root` met zijn eigen wachtwoord.
- **In VaultX:** op het LAN `https://<VIP of node-IP>/login?lokaal=1`, tab **VaultX-account**, of
  van buitenaf via *Inloggen met Authentik* (OIDC, gebruikt de outpost niet).

## 2. Eén persoon of iedereen?

| Wat je ziet | Waarschijnlijke oorzaak | Ga naar |
|---|---|---|
| Iedereen, ook het bind-account (bewaking op de SSO-migratiepagina: "antwoordt niet") | Outpost draait niet, bereikt Authentik niet of heeft een ander token | 3 |
| Iedereen, sinds MFA verplicht is | Flow te streng, of de apps sturen geen `wachtwoord;code` | 4 |
| Eén persoon | Geen authenticator, verkeerde code, niet in de groep, wachtwoord net gewijzigd | 5 |
| Enkel over 636 (LDAPS), 389 werkt | Certificaat van de outpost verlopen of niet vertrouwd door de app | 6 |

*Bind testen* op de SSO-migratiepagina (kaart LDAP-outpost) test het bind-account en, als je die
invult, een gewone gebruiker. De auditlog heeft `ldap.health` bij elke wissel van werkt naar plat.
*Systeemstatus* (of `python -m app.cli doctor --only ldap` op een node) zegt in één keer of de
outpost antwoordt, of het bind-account bindt en gebruikers ziet, en of Authentik de outpost ziet
draaien, met hostnaam, versie en wanneer hij zich laatst meldde.

## 3. De outpost zelf

Op de host waar de container draait (het `docker compose`-fragment uit *Uitrollen en status*):

```bash
docker compose ps authentik-ldap
docker compose logs --tail 100 authentik-ldap
```

- **`token invalid` / `403`**: het token in `AUTHENTIK_TOKEN` hoort niet (meer) bij de outpost,
  bv. na *Weghalen* en opnieuw opzetten. Kopieer het fragment opnieuw uit *Uitrollen en status* en
  `docker compose up -d`.
- **`connection refused` / `no such host` naar Authentik**: de container bereikt
  `AUTHENTIK_HOST` niet (DNS, netwerkwissel, firewall). Test vanaf de host:
  `curl -sI https://authentik.jbogaert.be/-/health/live/`.
- **Versie**: het image hoort dezelfde versie te hebben als Authentik. Na een Authentik-update:
  `image: ghcr.io/goauthentik/ldap:<nieuwe versie>` en `docker compose up -d`.
- In Authentik: *Applications > Outposts*, de outpost "VaultX LDAP-outpost" moet een recente
  *Last seen* hebben.

Een bind met de hand (vervang de base DN; het bindwachtwoord toont VaultX onder *Bindwachtwoord
tonen*, dat komt in de auditlog):

```bash
ldapsearch -x -H ldap://<outpost-host>:389 \
  -D "cn=vaultx-ldap-bind-<organisatie>,ou=users,<base DN>" -W \
  -b "<base DN>" "(cn=<gebruikersnaam>)" cn memberOf
```

`Invalid credentials (49)` voor het bind-account: kijk in Authentik of de gebruiker
`vaultx-ldap-bind-<organisatie>` nog bestaat en actief is, en of zijn app-wachtwoord niet
verlopen is. Sinds wanneer? Zet de outpost dan opnieuw op vanuit VaultX.

## 4. MFA terugzetten

Sinds *MFA verplicht maken…* bindt iedereen met `wachtwoord;123456` (code uit de authenticator-app),
of keurt een Duo-push goed. Lukt dat voor niemand, of wil je meteen terug:

**Met VaultX:** SSO-migratiepagina > LDAP-outpost > *Tweede factor bij LDAP-login* > *Vorige flow
terugzetten*. VaultX zet de vorige bindflow terug en verwijdert zijn eigen flow, stappen en beleid.

**Zonder VaultX** (VaultX plat, of je raakt er niet in):

1. Authentik-beheer > *Applications > Providers* > **VaultX LDAP** (of met een nummer) > *Edit*.
2. Zet **Bind flow** terug op `default-authentication-flow` (of de flow uit
   `VAULTX_AUTHENTIK_LDAP_BIND_FLOW` als je die veranderde) en klik *Update*.
3. Wacht een minuut (de outpost haalt zijn config op) of `docker compose restart authentik-ldap`.
4. Later, als VaultX weer werkt: de kaart zegt dan dat de provider niet meer op de flow van VaultX
   staat. Klik **Flow van VaultX opruimen**: dat verwijdert de flow `vaultx-ldap-mfa-<organisatie>`,
   zijn stappen en het beleid `vaultx-ldap-mfa-<organisatie>-geen-serviceaccounts`, en laat de
   bindflow die jij koos staan. Daarna kan *MFA verplicht maken…* weer.

## 5. Eén persoon

- **Geen authenticator** in Authentik terwijl MFA verplicht is: geweigerd. Laat de persoon een
  authenticator toevoegen (*Instellingen > MFA-apparaten*) via de webinterface van Authentik.
- **Code geweigerd**: de klok van de telefoon of van de outpost-host loopt achter. Een code geldt
  30 seconden; `timedatectl` op de host. Een herstelcode van Authentik werkt ook achter de `;`.
- **Niet in de groep**: enkel leden van `vaultx:<organisatie>` (of de gekozen groepen) kunnen binden.
  Controleer in Authentik de bindingen van de applicatie `vaultx-ldap-<organisatie>`.
- **Wachtwoord net gewijzigd, of net in de groep gezet**: de outpost werkt *cached* en kent de
  wijziging pas na zijn volgende vernieuwing (enkele minuten). Sneller:
  `docker compose restart authentik-ldap`.
- **Account vergrendeld of uitgeschakeld** in Authentik: *Directory > Users*, kijk naar *Active* en
  de *Events* van die gebruiker (*Events > Logs*, filter op `login_failed`).
- **VaultX zelf (tab Authentik (LDAP))**: na 5 foute pogingen 15 minuten wachten
  (`VAULTX_LDAP_LOGIN_MAX_FAILED`, `VAULTX_LDAP_LOGIN_LOCKOUT_MINUTES`).

## 6. Certificaat (LDAPS op 636)

De outpost gebruikt het certificaat dat bij de provider in Authentik staat (*Certificate* op de
LDAP-provider). Verlopen of een andere naam dan de app gebruikt: de app weigert de verbinding.

```bash
openssl s_client -connect <outpost-host>:636 -servername <naam in de app> </dev/null 2>/dev/null \
  | openssl x509 -noout -subject -enddate
```

Kies in Authentik een geldig certificaat voor de provider, of zet de app tijdelijk op 389 (enkel op
een vertrouwd LAN). OPNsense: *System > Access > Servers*, het CA-certificaat van de outpost moet
onder *System > Trust > Authorities* staan.

## Zie ook

- Opzetten, bewaking en MFA: [ldap-outpost.md](ldap-outpost.md)
- Authentik plat: [runbook-authentik-plat.md](runbook-authentik-plat.md)
- SSO per app terugdraaien: [sso-migratie.md](sso-migratie.md)
