# FAQ

**Do I need Authentik?**
No. Authentik is an addition: local login (e-mail, master password, second factor) always works,
also when Authentik is down.

**Which apps work?**
The official Bitwarden browser extensions, desktop and mobile apps, and the Bitwarden CLI. Point
them to your VaultX address (*self-hosted*).

**Can the server read my passwords?**
No. Vault items are encrypted and decrypted in the app with a key derived from your master
password. See `docs/wat-ziet-de-server.md` for exactly what the server stores.

**What can I do with passkeys and security keys?**
Four things, each set up on its own: a second step after your VaultX password, a second step for
your vault (web vault and Bitwarden extension), unlocking the web vault without your master
password (plugin `kluis-passkey`, off by default), and passkeys for other websites stored in your
vault by the Bitwarden apps. They work on the domain name over HTTPS, not on an IP address. See
`docs/passkeys.md` (Dutch).

**Does VaultX phone home?**
No telemetry. See [Privacy](privacy.md).

**I lost my master password.**
Nobody can decrypt your vault without it, by design. Emergency access (a trusted contact) and the
recovery kit help to prepare for this.

**How do I add a language?**
Add one file `frontend/src/i18n/locales/<code>.json` (copy `en.json`). See `CONTRIBUTING.md`.

**Is this Bitwarden?**
No, an independent, compatible server. Bitwarden is a trademark of Bitwarden Inc.

**Which license?**
The GNU Affero General Public License v3.0 (AGPL-3.0-only). Self-host, change and share it freely;
if you offer a modified version as a network service, share its source too.
