# Privacy

**VaultX has no telemetry.** It does not count installations, users or usage, and sends nothing to
the developers.

VaultX only connects to other services that you use or switch on. All of them can be switched off:

| Connection | When | What is sent | Off |
|------------|------|--------------|-----|
| GitHub (releases) | Only when an admin clicks *Check for updates* on *About & updates* | A plain request for the release list; no version, user or token | Don't click; or plugin `over-updates` off |
| Have I Been Pwned | Password health and new passwords in the web vault | The first 5 characters of the SHA-1 hash (k-anonymity); never a password | *Settings > Integrations > Have I Been Pwned* |
| Website icons | When a vault item shows an icon | A request to that website (from the server, not from your browser) | `VAULTX_VAULT_ICONS=false` |
| Your own services | Authentik, Nginx Proxy Manager, ntfy, media, the Bitwarden push relay | Only when you configure them | Leave empty / plugin off |

Notifications never contain secrets, passwords or vault content.

The server stores your vault **encrypted**; it never sees your master password or decrypted items.
See `docs/wat-ziet-de-server.md` in the repository for the full list of what the server stores.
