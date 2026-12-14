# Configuration

Almost everything is set in VaultX itself, so you rarely edit files:

- **Settings > Integrations**: Authentik API, login via Authentik, ntfy notifications, Have I Been
  Pwned, Bitwarden push relay, sync with media, *About & updates* (releases URL, documentation,
  GitHub Sponsors, Buy me a coffee) and the **default language**. Values are stored encrypted in
  the database and win over environment variables.
- **Settings > Plugins**: switch features on or off. A plugin that is off disappears from the menu
  and does nothing.
- **Your language**: under your name in the menu (English, Nederlands). Users who did not choose
  get the default language of the installation.

## Environment variables (`.env`)

Only what is needed to start:

| Variable | Meaning |
|----------|---------|
| `VAULTX_PUBLIC_URL` | Address users open, e.g. `https://vault.example.com` |
| `VAULTX_SECRET_KEY` | At least 32 random characters; encrypts stored settings. Back it up. |
| `VAULTX_DATABASE_URL` | PostgreSQL (set by the compose file) |
| `VAULTX_COOKIE_SECURE` | `true` behind HTTPS |
| `VAULTX_DEFAULT_LOCALE` | `en` or `nl` |
| `VAULTX_OIDC_ISSUER`, `VAULTX_OIDC_CLIENT_ID`, `VAULTX_OIDC_CLIENT_SECRET` | Optional: login via Authentik |

The full list with explanations is in `deploy/debian/vaultx.env.example` and `docker/.env.example`.
