# SSO met Authentik

VaultX werkt zonder single sign-on: je meldt altijd aan met e-mail, master password en een tweede
stap, ook als Authentik of de reverse proxy plat ligt. [Authentik](https://goauthentik.io/) is een
aanvulling, nooit een vereiste.

## Aanmelden bij VaultX met Authentik

1. Maak in Authentik een **OAuth2/OpenID-provider**: client type *Confidential*, grant type
   *authorization_code*, een signing key (VaultX aanvaardt enkel asymmetrisch ondertekende tokens),
   de scopes `openid`, `email` en `profile`, en de redirect-URI
   `https://vault.example.com/auth/callback`. Maak daarna een **applicatie** met die provider.
2. Zet `VAULTX_OIDC_ISSUER` (de issuer van de providerpagina, met de slash op het einde),
   `VAULTX_OIDC_CLIENT_ID` en `VAULTX_OIDC_CLIENT_SECRET` in `.env` en voer
   `docker compose up -d` opnieuw uit.
3. De aanmeldpagina toont **Inloggen met Authentik**; **Inloggen zonder Authentik** blijft er net
   onder staan.

Een Authentik-account dat VaultX niet kent, krijgt nooit vanzelf een account: je koppelt het aan je
bestaande account (menu onder je naam, *Authentik-accounts*). Leden van de Authentik-groep
`vaultx-admins` zijn beheerders van VaultX; de groepen `vaultx:<organisatie>` worden
lidmaatschappen.

## De API van Authentik

Voor alles naast het aanmelden praat VaultX met de API van Authentik: *Instellingen > Integraties >
Authentik* (het adres en het token van een serviceaccount). Daarmee:

- **SSO-overzicht** (menu *SSO*): elke applicatie in Authentik met haar methode (OIDC, SAML, LDAP,
  forward auth), haar groepen en of ze werkt (discovery of metadata bereikbaar, provider in een
  outpost, een groep gekoppeld, de app antwoordt). Per app kies je het **autofill-account** (het
  kluisitem dat de browserextensie invult, voor apps zonder SSO) en de **noodlogin** (een lokaal
  account van de app, met het wachtwoord in je kluis).
- **Mijn apps**: elke gebruiker ziet de apps waar Authentik hem binnenlaat, en de apps met een eigen
  login.
- **Automatisch inloggen per app** (catalogus): VaultX maakt de OIDC-provider en de applicatie in
  Authentik en toont de instellingen om in de app te plakken.
- **Beschermen met Authentik** (Nginx Proxy Manager): forward auth op een proxy host, met een
  voorbeeld vooraf en terugdraaien. Nooit op de host van VaultX zelf.
- **LDAP-outpost** en **SSO-migratie**: de apps van je homelab één voor één naar Authentik, elk met
  een noodlogin.

VaultX past de apps zelf nooit aan; hun eigen login blijft werken. De uitgebreide handleidingen
staan in de repository: `docs/authentik.md`, `docs/sso-beheer.md` en `docs/sso-migratie.md`.
