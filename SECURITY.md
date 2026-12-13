# Security policy

VaultX stores passwords and secrets, so security reports get priority.

## Reporting a vulnerability

**Please do not open a public issue for a vulnerability.**

Use GitHub's private vulnerability reporting: on the repository page, open the **Security** tab and
click **Report a vulnerability**. Only the maintainers see the report. Every VaultX installation
points here from `/.well-known/security.txt` (RFC 9116).

Please include:

- the version or commit you tested (Admin > About & updates shows both),
- what an attacker can do and the conditions (for example: needs a logged-in account, needs to be on
  the LAN, needs access to the reverse proxy),
- steps to reproduce, ideally against a fresh test installation (never send real vault data).

You get an acknowledgement within a few days. Fixes are released as a new version with a note in
the release notes; with your permission you are credited.

## Supported versions

Only the newest release receives security fixes. Updating: see the documentation (*Updating*), or
Admin > About & updates.

## Scope

In scope: the VaultX server, the web interface, the VaultX browser extension (*Invuller*) and the
Obsidian plugin *VaultX Sync* in this repository.

Out of scope: the official Bitwarden apps, Authentik, Nginx Proxy Manager and other third-party
software (report those upstream), and findings that need an already compromised server or admin
account (see `docs/runbook-server-overgenomen.md` for what VaultX does protect then).

## Design notes

- Vault items are end-to-end encrypted in the client (Bitwarden-compatible); the server never sees
  your master password or decrypted items. See `docs/wat-ziet-de-server.md`.
- No telemetry. See the privacy section of the documentation.

---

**Nederlands:** meld een kwetsbaarheid nooit in een publiek issue, maar via het tabblad *Security* >
*Report a vulnerability* op GitHub. Vermeld versie/commit, impact en stappen om het na te doen,
zonder echte kluisgegevens.
