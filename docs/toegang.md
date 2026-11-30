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
