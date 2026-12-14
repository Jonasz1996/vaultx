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

## Browser extension (VaultX Invuller)

The extension only talks to the VaultX server whose address you enter in it. It has no telemetry
or analytics and sends nothing to the developers or to anyone else.

- **Your vault** (logins, cards, identities, notes, passkeys) comes from your own server,
  encrypted. The extension decrypts it in your browser and keeps the key in session memory only.
- **The page you are on**: the extension reads its address and login form to suggest and fill your
  logins. It reports only the host where it filled a login to your own server (shown on *My
  vault*), never full addresses or page content.
- **Bookmarks and settings** are synced only when you switch on the VaultX profile in that browser,
  encrypted with your vault key before they leave the browser.
- **Clipboard**: it copies only when you ask it to (a copy button, menu or shortcut) and clears the
  clipboard afterwards. It never reads what you paste.
- **Updates**: it asks your own server which version it offers, to show a notice when there is a
  newer one.
