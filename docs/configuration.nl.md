# Configuratie

Bijna alles stel je in VaultX zelf in, je hoeft zelden bestanden aan te passen:

- **Instellingen > Integraties**: Authentik-API, inloggen via Authentik, meldingen via ntfy, Have I
  Been Pwned, Bitwarden-pushrelay, sync met media, *Over & updates* (releases-URL, documentatie,
  GitHub Sponsors, Buy me a coffee) en de **standaardtaal**. De waarden staan versleuteld in de
  database en winnen van de omgevingsvariabelen.
- **Instellingen > Plugins**: functies aan- of uitzetten. Een plugin die uit staat, verdwijnt uit
  het menu en doet niets.
- **Je taal**: onder je naam in het menu (English, Nederlands). Wie niets kiest, krijgt de
  standaardtaal van de installatie.

## Omgevingsvariabelen (`.env`)

Enkel wat nodig is om te starten:

| Variabele | Betekenis |
|-----------|-----------|
| `VAULTX_PUBLIC_URL` | Adres dat gebruikers openen, bv. `https://vault.example.com` |
| `VAULTX_SECRET_KEY` | Minstens 32 willekeurige tekens; versleutelt de bewaarde instellingen. Bewaar ze. |
| `VAULTX_DATABASE_URL` | PostgreSQL (zet het compose-bestand) |
| `VAULTX_COOKIE_SECURE` | `true` achter HTTPS |
| `VAULTX_DEFAULT_LOCALE` | `en` of `nl` |
| `VAULTX_OIDC_ISSUER`, `VAULTX_OIDC_CLIENT_ID`, `VAULTX_OIDC_CLIENT_SECRET` | Optioneel: inloggen via Authentik |

De volledige lijst met uitleg staat in `deploy/debian/vaultx.env.example` en `docker/.env.example`.
