# Runbook: Authentik ligt plat

Voor als `https://authentik.jbogaert.be` niet antwoordt (server, worker of database
weg, of een netwerkwissel). Alles hieronder werkt zonder Authentik. Volg de stappen in volgorde.

Antwoordt Authentik wel, maar lukt enkel inloggen via LDAP niet? Zie
[runbook-ldap-login.md](runbook-ldap-login.md).

Merk je het via VaultX? Het dashboard toont "De LDAP-outpost van … antwoordt niet" zodra de
automatische controle (elke 10 minuten) mislukt. Dat kan ook de outpost alleen zijn: kijk eerst of
Authentik zelf nog antwoordt.

## 1. In VaultX geraken

| Waar | Hoe |
|---|---|
| Op het LAN | `https://<VIP of node-IP>/login?lokaal=1`, tab **VaultX-account**, met je VaultX-wachtwoord (en 2FA). Het automatisch doorsturen staat daar uit. |
| Van buitenaf | `https://vaultx.jbogaert.be/login?lokaal=1` (of *Inloggen zonder Authentik*), met je VaultX-wachtwoord **en** je tweede stap (authenticator-app of sleutel). Je krijgt een ntfy-melding. Enkel in de strenge modus (`VAULTX_PASSWORD_LOGIN_LAN_ONLY=true`) gaat dit niet; gebruik dan VPN. |
| Tab "Authentik (LDAP)" | Werkt niet als de outpost Authentik niet bereikt. De loginpagina zegt dan "Log in met je VaultX-wachtwoord". |

Een sessie die al open was via Authentik blijft geldig tot ze verloopt.

## 2. De kluis

- De Bitwarden-extensie, de VaultX Invuller en de webkluis ontgrendelen met je **master password**.
  "Ontgrendelen met Authentik" lukt niet zolang Authentik plat ligt; een open kluis blijft open.
- Per omgezette app staat er een item **"Break-glass: &lt;app&gt;"** met een lokaal account.

## 3. De apps

| Methode van de app | Wat je merkt | Wat je doet |
|---|---|---|
| OIDC (Proxmox, PBS, homepage, …) | De knop "Aanmelden met Authentik" geeft een fout. | Log in met het lokale account of het break-glass account. Proxmox: realm **Linux PAM** of **Proxmox VE authentication server**. |
| LDAP (OPNsense, TrueNAS) | Wie kort ervoor inlogde, kan vaak nog binnen (de outpost onthoudt binds in *cached*-modus tot hij herstart). Anderen niet. | Log in met het lokale account of het break-glass account (OPNsense: `root`, TrueNAS: de lokale beheerder). |
| Forward-auth via NPM (NPM, Uptime Kuma, …) | NPM geeft een foutpagina (500 of 502): de app is via haar domein onbereikbaar. | Ga rechtstreeks naar het LAN-adres van de app (bv. NPM-beheer op poort 81). Lang plat? Zie stap 4. |

SSH met sleutels staat los van Authentik en werkt gewoon.

## 4. Een app tijdelijk van Authentik losmaken

Enkel nodig als Authentik langer wegblijft en je een app via haar domein nodig hebt.

- **Forward-auth:** in VaultX, *SSO-migratie* > de app > **SSO terugdraaien…**. VaultX toont eerst
  wat er in NPM verandert en haalt daarna de Authentik-config van de proxy host. Dat gaat enkel via
  NPM, dus het werkt zonder Authentik. Het journaal op de NPM-pagina toont de wijziging; terugzetten
  kan daar ook.
- **OIDC en LDAP:** niets doen. Terugdraaien wil de provider in Authentik weghalen en lukt dus niet;
  het lokale account werkt intussen al.

## 5. Als Authentik terug is

1. Inloggen via Authentik op `https://vaultx.jbogaert.be` lukt weer.
2. Heb je in stap 4 een app losgemaakt: zet hem opnieuw om via *SSO-migratie* (dry-run, dan
   **Omzetten**). Het break-glass account blijft geldig.
3. Op *LDAP-outpost* > **Uitrollen en status**: de outpost moet weer "verbonden" tonen, en de knop
   **Bind testen** moet lukken.
4. Heb je een break-glass account gebruikt? Klik bij die app in *SSO-migratie* op **Nieuw break-glass
   account**, zet het nieuwe wachtwoord in de app en test het opnieuw.

## Wat je nooit doet

- Geen lokale login in een app uitzetten zolang Authentik plat ligt.
- Van buitenaf kom je ook zonder Authentik in VaultX: *Inloggen zonder Authentik*, je
  VaultX-wachtwoord en je tweede stap (zie [lan-login.md](lan-login.md)). Je krijgt dan een
  ntfy-melding. In de strenge modus (`VAULTX_PASSWORD_LOGIN_LAN_ONLY=true`) gaat dat niet: gebruik
  dan VPN.
