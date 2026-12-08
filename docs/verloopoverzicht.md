# Verloopoverzicht

Eén pagina met alles wat verloopt, en een herinnering op je gsm (via [ntfy](ntfy.md)) voordat het
zover is. Het is een plugin (`verloopoverzicht`, *Instellingen > Plugins*): uit = geen pagina, geen
herinneringen en het dashboard meldt certificaten weer zelf.

Menu **Verloopoverzicht**, gesorteerd op vervaldatum: verlopen (rood), binnen 7 dagen (oranje),
binnen 30 dagen, in orde, verloopt niet.

## Wat erin staat

| Wat | Wie ziet het | Herinneringen |
|-----|--------------|---------------|
| Certificaten van NPM-hosts die in gebruik zijn | instantiebeheerder | Let's Encrypt: 14, 7 en 1 dag vooraf (NPM vernieuwt zelf rond 30 dagen, dus 14 dagen = het vernieuwen liep mis). Zelf opgeladen: 30, 7 en 1 dag. Verlopen = **dringend** (de site ligt plat). |
| Certificaten in Authentik (*System > Certificates*) | instantiebeheerder | enkel voor wat een provider (OAuth2, SAML, LDAP, proxy) of brand gebruikt |
| Het API-token van VaultX in Authentik | instantiebeheerder | als Authentik de vervaldatum toont (zie hieronder) |
| API-sleutels (`vxk_`, plugin *Dashboard-API*) | de eigenaar | over de sleutels van instantiebeheerders |
| Kluisitems met een vervaldatum | de eigenaar | over de items van instantiebeheerders |
| Lopende aanvragen voor noodtoegang tot je kluis (plugin *Noodtoegang*) | de eigenaar van de kluis | 1 dag voor de toegang opengaat en als ze open is (prioriteit 5 als de vertrouwde persoon mag overnemen); de aanvraag zelf meldt [ntfy](ntfy.md) al. *Opgelost* als je ze goedkeurt, weigert of intrekt. |

Herinneringen gaan over ntfy, en dat topic is van de instantie: daarom enkel over dingen van
instantiebeheerders. Een gewone gebruiker ziet zijn eigen API-sleutels en kluisitems wel op de
pagina.

## Kluisitems een vervaldatum geven

Twee manieren, in de webkluis, de Bitwarden-apps of de Invuller:

- een eigen veld **`vx:verloopt`** met een datum: `2027-03-31`, `31/03/2027`, `31-03-27`, of enkel
  een maand (`03/2027`, dan het einde van die maand). Handig voor een paspoort, een domeinnaam, een
  licentie of een token van een andere dienst;
- een **kaart** met vervalmaand en -jaar: verloopt op de laatste dag van die maand.

De webkluis rekent dat uit in de browser en geeft enkel het **id van het item en de datum** door
(`PUT /api/v1/verloop/kluis`), na elke keer dat de kluis geladen wordt en enkel als er iets
veranderde. Naam en inhoud blijven end-to-end versleuteld: op de pagina staat de naam enkel als je
kluis in deze browser ontgrendeld is, en in een ntfy-melding staat "Kluisitem verloopt" zonder naam.
Een item in de prullenbak telt niet mee.

## Herinneringen

- Elke stap één keer, met de vaste prioriteitentabel ([ntfy.md](ntfy.md)): 30 dagen 2 (info),
  7 dagen en 1 dag 3 (waarschuwing), verlopen 4 (degraded), of 5 als de vertrouwde persoon je kluis
  mag overnemen. Prioriteiten onder de minimale prioriteit van ntfy gaan niet weg.
- **Certificaten** (NPM en Authentik) zijn infra: die meldt ClusterForge. De pagina toont ze wel,
  met *meldt ClusterForge*; enkel met `VAULTX_NTFY_INFRA` (VaultX zonder ClusterForge) stuurt VaultX
  er zelf herinneringen over (5 als een site met een verlopen certificaat plat ligt).
- **Vernieuwd** (een latere vervaldatum): één melding *Opgelost: ...* met de nieuwe datum. **Weg**
  (sleutel ingetrokken, item verwijderd, certificaat niet meer in gebruik): ook *Opgelost*.
- Elk uur kijkt één node alles na. Ligt Authentik plat, dan beslist VaultX niets over de
  Authentik-regels (geen valse *Opgelost*). Staat ntfy niet ingesteld, dan onthoudt VaultX ook
  niets: de herinneringen komen zodra ntfy werkt.
- In de melding staat enkel wat er verloopt (certificaatnaam, naam van de API-sleutel) en waar je
  het vernieuwt, nooit een persoon, e-mailadres of token.

## Het Authentik-token van VaultX

VaultX zoekt zijn eigen token: het vraagt aan Authentik wie het is (`/core/users/me/`), welke
API-tokens dat account heeft, en vergelijkt hun sleutel (`view_key`, dat mag voor je eigen tokens).
Gevonden en *verloopt* aangevinkt: die datum. Verloopt het niet, dan staat er "verloopt niet". Mag
het token dat niet lezen (of is het een token van een ander account), dan staat er waarom, zonder
herinneringen. Een nieuw token zet je in *Integraties > Authentik-API* (of
`VAULTX_AUTHENTIK_API_TOKEN`).

## Wat er niet in staat

- Het token van media en het ntfy-token: hun vervaldatum kent enkel media of ntfy zelf.
- Toestellen van VaultX Sync en andere Bitwarden-apps: hun tokens verlopen niet, je meldt ze af in
  *Notities* of *Mijn kluis > Apps, apparaten en beveiliging*.

## In de database

- `expiry_reminders`: per ding (soort plus id, geen persoonsgegevens) de vervaldatum en tot welke
  stap er gemeld is.
- `vault_expiry_marks`: per gebruiker het id van een kluisitem, de datum en of ze uit het veld of de
  kaart komt.
