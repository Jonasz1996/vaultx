# LDAP-outpost van Authentik (SSO stap 2)

Apps die geen OpenID Connect kennen (OPNsense, TrueNAS) melden aan via LDAP. Er komt geen aparte
OpenLDAP: de **LDAP-outpost van Authentik** beantwoordt de LDAP-vragen met de gebruikers en groepen
uit Authentik. Je LDAP-account en je SSO-account zijn dus hetzelfde, met hetzelfde wachtwoord.

VaultX zet dat per organisatie op, vanaf de pagina **SSO-migratie** (kaart *LDAP-outpost*, zichtbaar
zodra een app van die organisatie LDAP als doel heeft).

## Wat VaultX in Authentik aanmaakt

Eerst toont *Dry-run* alles wat zou gebeuren en wat het tegenhoudt; er verandert niets. Daarna
maakt *LDAP-outpost opzetten* in één keer (en draait alles terug als een stap mislukt):

1. Een **LDAP-provider** "VaultX LDAP" (met een nummer erbij als die naam al bestaat) met de gekozen base DN, binden en zoeken
   *cached* en MFA-ondersteuning aan (`wachtwoord;123456` als je TOTP gebruikt).
2. Een **applicatie** `vaultx-ldap-<organisatie>` met bindingen voor de groep `vaultx:<organisatie>`
   (of de gekozen groepen). Enkel die gebruikers kunnen binden.
3. Een **bind-account** `vaultx-ldap-bind-<organisatie>`: een serviceaccount zonder groepen, met een
   app-wachtwoord als bindwachtwoord en exact één recht: *zoeken in de hele directory* op deze ene
   provider (objectrecht `search_full_directory`, via een eigen rol `vaultx-ldap-bind-<organisatie>`).
   Geen beheerrechten, geen andere providers.
4. Een **outpost** "VaultX LDAP-outpost" van het type LDAP met die provider.

VaultX bewaart het bindwachtwoord versleuteld; opvragen staat in de auditlog.

## De outpost laten draaien

- **Met een service connection** (Docker of Kubernetes, ingesteld in Authentik): kies die bij het
  opzetten. Authentik start de container zelf.
- **Zonder** (aanbevolen in het homelab): *Uitrollen en status* geeft een `docker compose`-fragment met het
  outpost-token, voor de host naast Authentik:

  ```yaml
  services:
    authentik-ldap:
      image: ghcr.io/goauthentik/ldap:<versie van je Authentik>
      restart: unless-stopped
      ports:
        - "389:3389"
        - "636:6636"
      environment:
        AUTHENTIK_HOST: https://authentik.jbogaert.be
        AUTHENTIK_INSECURE: "false"
        AUTHENTIK_TOKEN: <outpost-token>
  ```

  `docker compose up -d`, en *Uitrollen en status* toont daarna wanneer de outpost zich het laatst meldde.
  Voor LDAPS (636) kies je in Authentik bij de provider een certificaat; zonder certificaat werkt
  enkel `ldap://` op 389 (VaultX waarschuwt daarvoor).

## Testen

Vul onder *Adres van de outpost* in hoe VaultX en de apps de outpost bereiken
(bv. `ldaps://192.168.115.162:636`). *Bind testen* bindt met het bind-account en telt de gebruikers
en groepen die het ziet. Met een gebruikersnaam en wachtwoord bindt het ook als die gebruiker, zoals
OPNsense dat doet. Pas na een geslaagde test kan een app op de SSO-migratiepagina naar LDAP.

## Bewaking

Elke 10 minuten bindt VaultX zelf als het bind-account op de outpost (zoals *Bind testen*, zonder
testgebruiker). De kaart toont onder *Bewaking* of de outpost antwoordt en sinds wanneer niet.
Antwoordt hij niet, dan staat er bovenaan het dashboard een waarschuwing met een link naar de
pagina. Enkel een wissel (werkt naar plat en terug) komt in de auditlog (`ldap.health`). Met
meerdere nodes controleert er per ronde maar één. Een ander interval:
`VAULTX_LDAP_CHECK_INTERVAL_MINUTES` (0 zet het uit). *Systeemstatus* en `python -m app.cli doctor
--only ldap` doen dezelfde bind op vraag en kijken ook of Authentik een draaiende instantie van de
outpost ziet en in welke versie (zie [bewaking.md](bewaking.md)). Wat je doet als het plat ligt:
[runbook-ldap-login.md](runbook-ldap-login.md) (enkel LDAP) en
[runbook-authentik-plat.md](runbook-authentik-plat.md) (heel Authentik).

## Instellingen voor de apps

*LDAP-instellingen tonen* geeft alles om over te nemen, met kopieerknop en *In mijn kluis bewaren*
(kluisitem "LDAP-bindaccount (Authentik)", niet automatisch ingevuld):

| | OPNsense (System > Access > Servers) | TrueNAS (Credentials > Directory Services > LDAP) |
|---|---|---|
| Server | host en poort van de outpost, *SSL - Encrypted* voor 636 | hostname van de outpost, SSL *ON* |
| Base DN | de base DN | de base DN |
| Bind | bind DN en bindwachtwoord | bind DN en bindwachtwoord |
| Gebruikers | *User naming attribute* `cn`, *Authentication containers* `ou=users,<base DN>` | |
| Groepen | *Read properties*, *Synchronize groups* aan | groepsprivileges op `vaultx:<organisatie>` |

OPNsense blijft als laatste: zet het pas om als alle andere apps werken en het break-glass account
getest is.

## Rechten van het VaultX-serviceaccount in Authentik

Bovenop de rechten uit [npm.md](npm.md) en [autologin.md](autologin.md):

```
authentik_providers_ldap.view_ldapprovider
authentik_providers_ldap.add_ldapprovider
authentik_providers_ldap.delete_ldapprovider
authentik_outposts.add_outpost
authentik_outposts.delete_outpost
authentik_outposts.view_outpostserviceconnection
authentik_core.view_user
authentik_core.add_user
authentik_core.delete_user
authentik_rbac.view_role
authentik_rbac.add_role
authentik_rbac.change_role
authentik_rbac.delete_role
authentik_rbac.assign_role_permissions
authentik_core.add_token
authentik_core.view_token
authentik_core.view_token_key
```

Rechten lopen in Authentik via rollen: VaultX maakt per organisatie een rol
`vaultx-ldap-bind-<organisatie>` met enkel `search_full_directory` op deze ene provider en zet
alleen het bind-account in die rol. Gebruik je een token van een beheerder, dan heb je deze lijst
niet nodig.

## MFA op de LDAP-outpost

De provider die VaultX maakt, heeft MFA-ondersteuning aan. Of een tweede factor ook *verplicht*
is, bepaalt de bindflow. De standaardflow van Authentik vraagt enkel een tweede factor aan wie al
een authenticator heeft; wie er geen heeft, bindt met enkel het wachtwoord. De kaart toont onder
*Tweede factor bij LDAP-login* hoe het nu staat: **geen**, **optioneel** of **verplicht**, en of dat
met een code, een Duo-push of allebei werkt.

Zo log je in op een LDAP-app:

- **Code**: wachtwoord, puntkomma, de 6 cijfers uit je authenticator-app: `wachtwoord;123456`.
  Een herstelcode van Authentik werkt ook.
- **Push (Duo)**: enkel het wachtwoord; Authentik stuurt een push die je goedkeurt.
- WebAuthn/FIDO2 kan niet over LDAP.

*MFA verplicht maken…* toont eerst wat VaultX doet en maakt dan na *Ja* een eigen flow
`vaultx-ldap-mfa-<organisatie>`: identificatie, wachtwoord (ook app-wachtwoorden), authenticatorcontrole
(code, herstelcode of Duo; zonder authenticator: geweigerd) en aanmelden. Het bind-account van VaultX
is een serviceaccount en slaat de authenticatorcontrole over (expressiebeleid
`vaultx-ldap-mfa-<organisatie>-geen-serviceaccounts`); anders zou de bewaking falen. Mislukt een
stap, dan ruimt VaultX alles weer op en blijft de oude flow staan.

Let op: wie in Authentik nog geen authenticator heeft, kan daarna niet meer via LDAP inloggen. Zet
eerst een authenticator op in Authentik (*Instellingen > MFA-apparaten*). Het break-glass account
van de app blijft werken.

*Vorige flow terugzetten* zet de flow van daarvoor terug en verwijdert de flow, de stappen en het
beleid van VaultX. *Weghalen* van de outpost ruimt ze ook op. Zette je de bindflow met de hand in
Authentik terug (bv. omdat VaultX plat lag), dan toont de kaart **Flow van VaultX opruimen**: dat
ruimt enkel op en laat jouw keuze staan. Zie [runbook-ldap-login.md](runbook-ldap-login.md).

De invuller vult `wachtwoord;code` zelf in (zie [invuller.md](invuller.md), LDAP-apps).

Extra rechten voor het VaultX-serviceaccount:

```
authentik_providers_ldap.change_ldapprovider
authentik_flows.view_flow
authentik_flows.add_flow
authentik_flows.delete_flow
authentik_flows.view_flowstagebinding
authentik_flows.add_flowstagebinding
authentik_stages_identification.add_identificationstage
authentik_stages_identification.delete_identificationstage
authentik_stages_password.add_passwordstage
authentik_stages_password.delete_passwordstage
authentik_stages_authenticator_validate.view_authenticatorvalidatestage
authentik_stages_authenticator_validate.add_authenticatorvalidatestage
authentik_stages_authenticator_validate.delete_authenticatorvalidatestage
authentik_stages_user_login.add_userloginstage
authentik_stages_user_login.delete_userloginstage
authentik_policies_expression.add_expressionpolicy
authentik_policies_expression.delete_expressionpolicy
authentik_policies.add_policybinding
```

## Weghalen

*Weghalen* verwijdert outpost, bind-account, applicatie en provider in Authentik. Draaide de
outpost met de hand, stop dan ook de container. Apps die via LDAP aanmelden, werken daarna niet meer;
het break-glass account blijft.

## Test tegen echte Authentik

`e2e/ldap_outpost_e2e.py` (CI-job *autologin-e2e*): serviceaccount met exact de rechten hierboven,
opzetten, de outpost-container starten met het fragment uit VaultX, binden met het bind-account,
alice (lid) wel en eve (geen lid) niet, en weghalen.

## Inloggen in VaultX via LDAP (FR-606)

Naast *Inloggen met Authentik* (OIDC) kan je op de loginpagina kiezen voor **Authentik (LDAP)**:
gebruikersnaam en wachtwoord van je Authentik-account, en de code uit je authenticator-app als je
MFA gebruikt (VaultX bindt dan met `wachtwoord;code`). Handig als de webflow van Authentik niet
werkt maar de outpost wel (die cachet gebruikers), en op het LAN zonder doorsturen.

- **Welke outpost:** `VAULTX_LDAP_URL` en `VAULTX_LDAP_BASE_DN` (en `VAULTX_LDAP_VERIFY_TLS`) als je
  die zet; anders de eerste LDAP-outpost van de SSO-migratiepagina die getest is. Zonder outpost
  toont de loginpagina de keuze niet. Uitzetten: `VAULTX_LDAP_LOGIN_ENABLED=false`.
- **Hetzelfde account als via OIDC:** de `uid` die de outpost geeft, is de `sub` die Authentik
  standaard in OIDC meegeeft (*hashed user ID*), dus er komt geen tweede account bij. VaultX koppelt
  bewust enkel op die uid, niet op e-mail of gebruikersnaam (die kan een gebruiker soms zelf
  wijzigen). Staat de OIDC-provider van VaultX op een ander *Subject mode*, zet hem dan op
  *Based on the User's hashed ID*.
- **Groepensync:** `memberOf` geeft dezelfde groepen als OIDC: `vaultx:<org>`, rollen en teams, en
  `VAULTX_OIDC_ADMIN_GROUPS` voor beheerders, bij elke login bijgewerkt.
- **E-mail als login:** VaultX zoekt het e-mailadres op met het bind-account van de outpost (enkel
  bij een outpost van de SSO-migratiepagina).
- **Raden:** na 5 foute pogingen per gebruikersnaam (20 per IP) een kwartier geen pogingen meer
  (`VAULTX_LDAP_LOGIN_MAX_FAILED`, `VAULTX_LDAP_LOGIN_LOCKOUT_MINUTES`); alles in de auditlog met
  `method: ldap`.
- Een LDAP-login opent de kluis niet via Authentik (*Kluis openen met Authentik* vraagt een
  OIDC-login met MFA); je master password werkt zoals altijd.
