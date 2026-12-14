# SSO: overzicht, migratie en SSO-plugins

Menu **SSO** met drie tabs:

| Tab | Plugin | Wat |
|-----|--------|-----|
| **Overzicht** | `sso-beheer` | Alle apps met de echte stand uit Authentik (dit document). |
| **Migratie** | `sso-migratie` | Apps één voor één omzetten, break-glass, dry-run ([sso-migratie.md](sso-migratie.md)). |
| **SSO-plugins** | `sso-plugins` | Eigen SSO-scripts per toestel ([sso-plugins.md](sso-plugins.md)). |

Een uitgezette plugin verdwijnt als tab; het menu blijft zolang er één tab aan staat. Oude adressen
(`/sso-beheer`, `/sso-plugins`) sturen door.

Authentik doet de SSO zelf; VaultX, Authentik en NPM blijven aparte stukken. Lokale login blijft altijd
werken: VaultX past nooit iets aan in de apps zelf.

## Echte stand uit Authentik

Is Authentik gekoppeld (Instellingen > Integraties, plugin `authentik` aan), dan leest het overzicht
bij elke keer openen alle **applicaties en providers in Authentik**, ook die je met de hand maakte
(bv. `proxmoxve`, `pbsoidc`, `zabbixsaml`, `truecommandsaml`, `opnsense-fw2`): methode (OIDC, SAML,
LDAP, forward-auth), redirect URI's, external host, client-id (nooit het secret) en de groepen met
toegang. VaultX vraagt de volledige lijst (`superuser_full_list`); toont Authentik toch niet elke
applicatie aan het token (apps enkel voor een groep zoals `homeassistant-admins`), dan komen ze uit de
providers (`assigned_application_slug`), zodat elke app met een provider erin staat. Mist het token een
leesrecht, dan valt enkel dat stuk weg en staat bovenaan welk (bv. *Policy bindings lezen*: groepen
onbekend). VaultX koppelt ze aan de apps uit de catalogus op slug (wat je bij *Instellen* invulde of wat
VaultX zelf aanmaakte) en anders op host. Apps die enkel in Authentik staan, staan er ook in (*enkel in
Authentik*); met *Instellen* > *In de catalogus zetten* krijgen ze een autofill-account en noodlogin.

**Werkt het?** (kolom *Werkt*, instantiebeheerder) controleert per Authentik-app, enkel lezend:

- OIDC: de discovery van Authentik (`/application/o/<slug>/.well-known/openid-configuration`) en
  minstens één redirect URI;
- SAML: de metadata (`/application/saml/<slug>/metadata/`);
- forward-auth en LDAP: de provider zit in een outpost;
- een groep gekoppeld (zonder groep mag iedereen met een Authentik-account erin: *let op*);
- het adres van de app antwoordt vanaf VaultX (enkel de statuscode: een app die eindeloos streamt,
  zoals een camera of iptv, houdt de controle niet op).

De pagina controleert in stukken van tien apps (twee tegelijk) en vult de kolom in zodra een stuk
klaar is; de knop toont hoe ver het is (*Controleren… (40/95)*). Eén app duurt nooit langer dan 15
seconden: daarna staat er *Controle afgebroken* bij die app en gaat de rest door. Een vreemd adres
(een regex als redirect URI, een ongeldige hostnaam) of een onverwachte fout wordt een *let op* bij
die ene app. Lukt een heel stuk niet (bv. een proxy ertussen geeft een fout of time-out), dan staat
er *controle mislukt* met de reden bij die apps en een melding boven de tabel; *Opnieuw controleren*
probeert alles opnieuw. Na *Toepassen in Authentik* wordt enkel die app opnieuw gecontroleerd.

**Aanpassen in Authentik**: bij *Instellen* per Authentik-app het adres (launch URL), de redirect
URI's (OIDC), de external host (forward-auth) en de groepen. Eerst *Voorbeeld* (wijzigt niets), dan
*Toepassen in Authentik*. VaultX weigert de laatste groep weg te halen (dan mag iedereen erin) en de
laatste redirect URI (dan werkt de login niet meer). Elke wijziging staat in de audit
(`sso_beheer.authentik`).

**Pictogrammen** (backlog 268): VaultX kent het pictogram van je eigen apps al (hetzelfde als naast je
kluisitems, `/icons/<domein>/icon.png`, opgehaald bij de app zelf via het adres waar NPM naartoe
doorstuurt). **Pictogrammen uit VaultX…** bovenaan toont de apps in Authentik zonder pictogram waarvoor
VaultX er een kent, en zet ze met **Zetten in Authentik**; per app kan het ook bij *Instellen* (*Pictogram
van VaultX zetten*). Een app die VaultX zelf in Authentik aanmaakt (*Beschermen met Authentik*,
automatisch inloggen), krijgt het meteen. Regels:

- een pictogram dat al in Authentik staat, blijft altijd staan; een app die het token van VaultX niet in
  de applicatielijst ziet, raakt VaultX ook niet aan;
- Authentik toont het pictogram vanaf het adres van VaultX (`VAULTX_PUBLIC_URL`), dus enkel als dat een
  https-adres is, en enkel als VaultX echt een pictogram vond (anders houdt Authentik zijn letter);
- Authentik 2025.12 en nieuwer bewaart het adres in `meta_icon`; oudere versies krijgen het via
  `set_icon_url`. VaultX kiest zelf. Het token heeft het recht nodig om applicaties te wijzigen (dat
  heeft het al voor *Aanpassen in Authentik*);
- in de audit: `sso_beheer.authentik_icons` (welke apps) of `sso_beheer.authentik` (per app).

**SSO-plugins herkennen**: een OIDC-provider met de redirect URI van een SSO-plugin (bv.
`/authentik-sso/callback.php` van de OPNsense-knop) betekent dat die plugin op dat toestel staat. Het
overzicht en de tab *SSO-plugins* tonen zulke toestellen die nog niet in de lijst staan; *Registreren*
voegt ze toe met "staat er al": VaultX installeert niets, controleert meteen de loginpagina en de knop,
en toont de versie als onbekend tot je zelf uitrolt.

## Per app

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

- `GET /api/v1/sso-beheer[?organization_id=]` (met `authentik_apps` per app en `detected_plugins`)
- `POST /api/v1/sso-beheer/check` (instantiebeheerder)
- `POST /api/v1/sso-beheer/authentik/{slug}/preview` en `PUT /api/v1/sso-beheer/authentik/{slug}`
  `{launch_url, redirect_uris, external_host, groups}` (instantiebeheerder; leeg veld = niet aanpassen)
- `PUT /api/v1/organizations/{org}/applications/{app}/sso-beheer` `{authentik_slug, notes}` (beheerder van de organisatie)
- `PUT /api/v1/organizations/{org}/applications/{app}/sso-beheer/autofill` `{cipher_id}` (leeg = wissen)
