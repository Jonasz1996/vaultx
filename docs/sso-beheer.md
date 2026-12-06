# SSO-beheer

Plugin `sso-beheer` (menu **SSO-beheer**). Eén overzicht van al je apps en hun aanmelding. Authentik
doet de SSO zelf; VaultX, Authentik en NPM blijven aparte stukken. Op deze pagina verandert er niets
in Authentik, NPM of de apps: VaultX legt enkel vast wat bij elke app hoort. Lokale login blijft altijd
werken.

Per app zie je:

| Kolom | Waar het vandaan komt |
|-------|------------------------|
| **SSO-methode** | De SSO-migratie: lokaal, OIDC/SAML, LDAP of forward-auth, met een waarschuwing bij dubbele login (forward-auth én native SSO). |
| **Authentik-app** | De slug van de applicatie in Authentik, met een link naar Authentik. Maakte VaultX de provider zelf aan (automatisch inloggen), dan staat die er al; anders vul je hem in (bv. `proxmoxve`, `pbsoidc`). |
| **Autofill-account** | Het kluisitem dat VaultX Invuller op die app invult. Vooral voor apps zonder SSO, zoals NPM. |
| **Noodlogin** | Het break-glass account van de SSO-migratie (lokaal account in de app), en of het getest is. |
| **SSO-plugin** | Uitgerolde SSO-plugins (bv. de Authentik-knop op OPNsense), zie [sso-plugins.md](sso-plugins.md). |

Bovenaan tellen apps zonder SSO en zonder autofill-account, en apps met SSO maar zonder noodlogin.

## Autofill-account (VaultX Invuller)

Klik **Instellen** bij een app en kies een login-item uit je kluis. Items die al op het adres van de
app passen, staan bovenaan. Vanaf VaultX Invuller 0.4.0 geldt dan op de hosts van die app (domeinen
uit NPM en de URL in de catalogus):

- passen er meerdere items, dan vult de Invuller het gekozen item in (de keuze in VaultX wint van een
  keuze die je eerder in de extensie maakte);
- past er geen item op adres (bv. het item heeft het IP-adres en je surft via de domeinnaam), dan vult
  de Invuller toch het gekozen item in.

De regels van het item blijven gelden: `vx:invullen = nee` en "opnieuw vragen" vullen nooit vanzelf in.
Aan de app zelf verandert niets.

Het autofill-account is per gebruiker, want het item staat in je eigen kluis. VaultX bewaart enkel het
id van het item; naam, gebruikersnaam en wachtwoord blijven versleuteld en deze pagina toont ze pas
als je webkluis open is. De Invuller haalt `GET /api/vaultx/autofill-accounts` op (enkel hosts en ids)
bij elke synchronisatie. Een item in de prullenbak valt weg; het overzicht toont dan *kluisitem weg*.

## Noodlogin

Heeft een app nog geen noodlogin, dan kies je in **Instellen** een bestaand kluisitem met het lokale
account (bv. `breakglass@pve`), of je maakt een nieuw break-glass account op **SSO-migratie**. Bevestig
daar ook dat je ermee binnenkomt; pas dan staat het op *getest*.

## Plugin

`sso-beheer` hangt af van `sso-migratie` (dat NPM en Authentik gebruikt). Staat de plugin uit, dan
verdwijnt de pagina, geven de routes 404 en krijgt de Invuller een lege lijst (hij vult dan weer enkel
op adres in). De gegevens blijven bewaard.

API (sessie in VaultX):

- `GET /api/v1/sso-beheer[?organization_id=]`
- `PUT /api/v1/organizations/{org}/applications/{app}/sso-beheer` `{authentik_slug, notes}` (beheerder van de organisatie)
- `PUT /api/v1/organizations/{org}/applications/{app}/sso-beheer/autofill` `{cipher_id}` (leeg = wissen)
