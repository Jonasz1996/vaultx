# Plugins

VaultX bestaat uit een **kern** die altijd aan staat en **plugins** die een beheerder aan- of
uitzet bij *Instellingen > Plugins* (menu *Plugins*, enkel voor instantiebeheerders).

![Instellingen > Plugins](img/plugins.png)

## Kern (altijd aan)

- Inloggen: e-mail + master password + tweede stap, ook zonder Authentik ("Inloggen zonder
  Authentik") en van buitenaf. Inloggen via Authentik (OIDC) hoort ook bij de kern en hangt af
  van *Integraties*, niet van een plugin.
- De kluis en de Bitwarden-compatibele API (extensies, apps, CLI).
- Gebruikers, organisaties, teams, audit, *Integraties*, *Plugins*.

## Plugins

| Sleutel | Naam | Wat | Hangt af van |
|---------|------|-----|--------------|
| `npm` | Nginx Proxy Manager | NPM-koppelingen, beheren, catalogus, header-login, netwerkwissel, app-bewaking | |
| `authentik` | Authentik-automatisering | Beschermen met Authentik, automatisch inloggen per app, teams als groepen, toegangsaanvragen, Toegang, Mijn apps, Authentik-gebeurtenissen | |
| `ldap` | LDAP-outpost | Outpost inrichten en bewaken, LDAP-login, MFA op de outpost | `authentik` |
| `sso-migratie` | SSO-migratie | Apps naar Authentik omzetten met break-glass | `npm`, `authentik` |
| `app-inventaris` | Apps in de kluis | Welke apps (bv. van ClusterForge) nog geen kluisitem hebben | |
| `invuller` | VaultX Invuller | Ontgrendelen met Authentik, inzicht in invullen | |
| `gedeelde-kluizen` | Gedeelde kluizen | Bitwarden-organisaties: collecties, rechten per persoon of team. Uit = enkel je eigen items in apps en webkluis | |
| `sends` | Send | Tekst en bestanden delen (ook vanuit de Bitwarden-apps) | |
| `noodtoegang` | Noodtoegang | Vertrouwde persoon met wachttijd | |
| `wachtwoordgezondheid` | Wachtwoordgezondheid | Zwak, hergebruikt, gelekt (HIBP) | |
| `rotatie` | Wachtwoorden roteren | Via de API van Proxmox, NPM, OPNsense | |
| `notities` | Notities | Versleutelde notities zoals Obsidian | |
| `dataview` | Dataview-lite | ```` ```dataview ````-blokken (LIST, TABLE) alleen-lezen in Notities | `notities` |
| `links` | Links | Bladwijzers en archief zoals Linkwarden | |
| `obsidian-sync` | Obsidian (VaultX Sync) | Plugin downloaden, VaultX Sync-tokens op de notitie-API | `notities` |
| `config-backup` | Config-back-up | Nachtelijke export van NPM- en Authentik-config | |
| `sso-plugins` | SSO-plugins | Eigen SSO-scripts per app uitrollen via SSH | |
| `media-sync` | Sync met media | Versleutelde snapshot naar media | |
| `dashboard-api` | Dashboard-API | `GET /api/v1/stats` met een API-sleutel | |

Alles staat standaard aan. Een plugin die uit staat:

- geeft `404` op zijn API-routes (met de melding dat de plugin uit staat),
- verdwijnt uit het menu,
- slaat zijn achtergrondtaak over (NPM-sync, app- en LDAP-bewaking, config-export, tijdelijke
  toegang),
- verwijdert **niets**: zet je hem terug aan, dan is alles er nog.

Een plugin waarvan een vereiste plugin uit staat, staat ook uit (de pagina zegt *wacht op …*).

## Instellen

- In VaultX: *Instellingen > Plugins*, vinkje aan of uit. Elke node neemt het over binnen
  `VAULTX_INTEGRATION_REFRESH_SECONDS` (15 s). *Terug naar standaard* volgt weer de env-variabele.
- Fallback zonder database-instelling: `VAULTX_PLUGINS_DISABLED=links,rotatie` (kommagescheiden
  sleutels). Een keuze in VaultX wint altijd.
- Elke wijziging komt in de audit (`plugin.updated`).
- `python -m app.cli doctor` toont welke plugins uit staan en welke aan staan maar op een andere
  wachten (enkel *INFO*, nooit een fout).
- De nachtelijke config-export (*Config-back-up*) bewaart de stand onder `vaultx.plugins`
  (`disabled` en per plugin `enabled`, `switched_on`, `source`).

## Voor ontwikkelaars

De lijst staat in `backend/app/plugins.py` (`PLUGINS`). Een nieuwe plugin:

1. Voeg een `Plugin(...)` toe met sleutel, naam, categorie, pagina's en achtergrondtaken.
2. Hang de routers op met `dependencies=[Depends(plugins.require("<sleutel>"))]`
   (`backend/app/api/v1/__init__.py`).
3. Laat een achtergrondlus elke ronde `await plugins.skip_round("<sleutel>", settings)` vragen.
4. Zet de menupaden in `PAGE_PLUGIN` (`frontend/src/api/hooks.ts`).
5. Lokale login en de kluis mogen nooit van een plugin afhangen.
