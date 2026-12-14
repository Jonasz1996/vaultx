# SSO with Authentik

VaultX works without single sign-on: you always log in with e-mail, master password and a second
factor, also when Authentik or the reverse proxy is down. [Authentik](https://goauthentik.io/) is
an addition, never a requirement.

## Log in to VaultX with Authentik

1. In Authentik, create an **OAuth2/OpenID provider**: client type *Confidential*, grant type
   *authorization_code*, a signing key (VaultX only accepts asymmetrically signed tokens), scopes
   `openid`, `email` and `profile`, and the redirect URI `https://vault.example.com/auth/callback`.
   Then create an **application** with that provider.
2. Set `VAULTX_OIDC_ISSUER` (the issuer from the provider page, with the trailing slash),
   `VAULTX_OIDC_CLIENT_ID` and `VAULTX_OIDC_CLIENT_SECRET` in `.env`, then run
   `docker compose up -d` again.
3. The login page shows **Log in with Authentik**; **Log in without Authentik** stays right under it.

An Authentik account that VaultX doesn't know never gets an account by itself: you link it to your
existing account (menu under your name, *Authentik accounts*). Members of the Authentik group
`vaultx-admins` are administrators of VaultX; the groups `vaultx:<organization>` become memberships.

## The Authentik API

For everything beyond logging in, VaultX talks to the API of Authentik: *Settings > Integrations >
Authentik* (the address and the token of a service account). With it:

- **SSO overview** (menu *SSO*): every application in Authentik with its method (OIDC, SAML, LDAP,
  forward auth), its groups and whether it works (discovery or metadata reachable, provider in an
  outpost, a group bound, the app answers). Per app you choose the **autofill account** (the vault
  item the browser extension fills in, for apps without SSO) and the **emergency login** (a local
  account of the app, with its password in your vault).
- **My apps**: every user sees the apps Authentik lets them into, and the apps with their own login.
- **Automatic login per app** (catalog): VaultX creates the OIDC provider and application in
  Authentik and shows the settings to paste into the app.
- **Protect with Authentik** (Nginx Proxy Manager): forward auth on a proxy host, with a preview and
  rollback. Never on the host of VaultX itself.
- **LDAP outpost** and **SSO migration**: move the apps of your homelab to Authentik one by one,
  each with an emergency login.

VaultX never changes the apps themselves; their own login keeps working. The in-depth guides (in
Dutch) are in the repository: `docs/authentik.md`, `docs/sso-beheer.md` and
`docs/sso-migratie.md`.
