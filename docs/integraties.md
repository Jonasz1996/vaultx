# Integraties instellen in VaultX zelf

VaultX is standalone in te stellen: de koppelingen met andere diensten zet een instantiebeheerder
in de webinterface, zonder env-bestand en zonder ClusterForge. Menu links: **Integraties**
(`/instellingen/integraties`).

| Groep | Instellingen | Env-variabele (fallback) |
|-------|--------------|--------------------------|
| Authentik-API | URL, API-token, publieke URL, TLS controleren | `VAULTX_AUTHENTIK_API_URL`, `VAULTX_AUTHENTIK_API_TOKEN`, `VAULTX_AUTHENTIK_PUBLIC_URL`, `VAULTX_AUTHENTIK_VERIFY_TLS` |
| Meldingen (ntfy) | server, access token, topic, minimale prioriteit, melding bij een volledige export, ook infra melden | `NTFY_URL`, `NTFY_TOKEN`, `NTFY_TOPIC` (of `VAULTX_NTFY_*`), `VAULTX_NTFY_MIN_PRIORITY`, `VAULTX_NTFY_EXPORTS`, `VAULTX_NTFY_INFRA`; zie [ntfy.md](ntfy.md) |
| Have I Been Pwned | gelekte wachtwoorden opzoeken aan/uit | `VAULTX_HIBP_ENABLED` |
| Pushmeldingen op gsm (Bitwarden-relay) | regio, installatie-id en -sleutel; enkel met de plugin *Pushmeldingen op gsm* (standaard uit) | `VAULTX_PUSH_REGION`, `VAULTX_PUSH_INSTALLATION_ID`, `VAULTX_PUSH_INSTALLATION_KEY`; zie [bitwarden-gsm.md](bitwarden-gsm.md#pushmeldingen-plugin-push) |

**Nginx Proxy Manager** staat ook op deze pagina: de bestaande koppelingen met hun status en een
knop *Verbinding testen*, en een formulier om NPM te koppelen (en meteen de catalogus te vullen),
ook met *Verbinding testen* vóór je bewaart. Gebruik daarvoor een apart NPM-account zonder
tweestapsverificatie ([npm.md](npm.md#1-een-npm-account-voor-vaultx)). Het wachtwoord staat
versleuteld in de database. ClusterForge en dashboards gebruiken een API-sleutel van je
accountpagina.

## Hoe het werkt

- **Voorrang**: een waarde die je hier opslaat, wint van de env-variabele. *Wissen* haalt ze weg;
  dan geldt de env-variabele (of de standaard) weer. Elk veld toont waar de waarde vandaan komt:
  *ingesteld in VaultX*, *uit env-variabele* of *niet ingesteld*.
- **Versleuteld**: de waarden staan in de tabel `integration_settings`, versleuteld met
  AES-GCM en een sleutel afgeleid van `VAULTX_SECRET_KEY`. Elke node heeft dezelfde
  `VAULTX_SECRET_KEY` nodig (dat was al zo voor de NPM-wachtwoorden).
- **Geheimen komen nooit terug**: een token toont de pagina enkel als *ingesteld* met de laatste
  4 tekens. Leeg laten bij opslaan = ongewijzigd.
- **Alle nodes**: de node waarop je opslaat, gebruikt de waarde meteen; de andere nodes lezen de
  tabel opnieuw binnen 15 seconden (`VAULTX_INTEGRATION_REFRESH_SECONDS`).
- **Auditlog**: `integration.updated` met welke instellingen wijzigden, nooit de waarden.
- **Nooit eindeloos laden**: elke testknop (Authentik, ntfy, NPM, de LDAP-bind, de pushrelay) geeft na 10
  seconden op met een duidelijke fout, bv. *Geen verbinding met https://authentik.jbogaert.be
  (time-out na 10 s)*. Krijg je die, dan bereikt de VaultX-node dat adres niet (DNS, firewall,
  NPM ervoor): test vanaf de node met `curl -sS -m 10 <url>/api/v3/root/config/`.
- **Testen**: *Verbinding testen* (Authentik: token geldig, outposts leesbaar, versie; pushrelay:
  Bitwarden aanvaardt de installatie-id en -sleutel) en *Testmelding sturen* (ntfy) gebruiken wat in
  het formulier staat, of anders de opgeslagen waarde. Zo test je een nieuw token vóór je het
  opslaat. Een opgeslagen sleutel gaat enkel mee met de opgeslagen installatie-id en regio.

## Authentik-API-token maken

1. In Authentik: een serviceaccount met enkel de rechten die VaultX gebruikt. Het snelst met de
   blueprint `deploy/authentik/vaultx-rechten.yaml` (rollen, groep en serviceaccount
   `vaultx-serviceaccount`, zie [toegang.md](toegang.md#rechten-van-vaultx-in-authentik)); de
   rechten per functie staan daar in een tabel. Geen superuser-token.
2. *Directory > Tokens and App passwords* > *Create* > intent **API**, user het serviceaccount.
   Kopieer de key.
3. In VaultX: *Integraties* > *Authentik-API* > URL (bv. `https://authentik.jbogaert.be`) en het
   token > *Verbinding testen* > *Opslaan*.

Inloggen met Authentik (OIDC: issuer, client ID en secret) staat hier los van en blijft in de
env-variabelen `VAULTX_OIDC_*`.
