# Integraties instellen in VaultX zelf

VaultX is standalone in te stellen: de koppelingen met andere diensten zet een instantiebeheerder
in de webinterface, zonder env-bestand en zonder ClusterForge. Menu links: **Integraties**
(`/instellingen/integraties`).

| Groep | Instellingen | Env-variabele (fallback) |
|-------|--------------|--------------------------|
| Authentik-API | URL, API-token, publieke URL, TLS controleren | `VAULTX_AUTHENTIK_API_URL`, `VAULTX_AUTHENTIK_API_TOKEN`, `VAULTX_AUTHENTIK_PUBLIC_URL`, `VAULTX_AUTHENTIK_VERIFY_TLS` |
| Meldingen via ntfy | topic-URL, access token | `VAULTX_NTFY_URL`, `VAULTX_NTFY_TOKEN` |
| Have I Been Pwned | gelekte wachtwoorden opzoeken aan/uit | `VAULTX_HIBP_ENABLED` |

NPM koppel je op de pagina *NPM*; ClusterForge en dashboards gebruiken een API-sleutel van je
accountpagina. Die stonden al in de database.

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
- **Testen**: *Verbinding testen* (Authentik: token geldig, outposts leesbaar, versie) en
  *Testmelding sturen* (ntfy) gebruiken wat in het formulier staat, of anders de opgeslagen
  waarde. Zo test je een nieuw token vóór je het opslaat.

## Authentik-API-token maken

1. In Authentik: *Directory > Users* > een serviceaccount (bv. `vaultx-api`) met de rechten uit
   [npm.md](npm.md#6-authentik-kant-automatisch-aanmaken). Geen superuser-token.
2. *Directory > Tokens and App passwords* > *Create* > intent **API**, user het serviceaccount.
   Kopieer de key.
3. In VaultX: *Integraties* > *Authentik-API* > URL (bv. `https://authentik.jbogaert.be`) en het
   token > *Verbinding testen* > *Opslaan*.

Inloggen met Authentik (OIDC: issuer, client ID en secret) staat hier los van en blijft in de
env-variabelen `VAULTX_OIDC_*`.
