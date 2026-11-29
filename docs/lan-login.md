# Van buitenaf enkel Authentik (SSO stap 4)

Sinds deze stap geldt standaard (`VAULTX_PASSWORD_LOGIN_LAN_ONLY=true`):

- **Van buitenaf** (een domeinnaam zoals `https://vaultx.jbogaert.be`, via NPM): enkel
  *Inloggen met Authentik*. De loginpagina toont geen wachtwoord- of LDAP-formulier en stuurt
  meteen door naar Authentik (tenzij `VAULTX_OIDC_AUTO_REDIRECT=false`). `/auth/password`,
  `/auth/ldap`, het herstelverzoek en de tweede stap antwoorden met 403; de poging staat in de
  auditlog (`auth.login`, *van buitenaf: enkel Authentik*).
- **Op het thuisnetwerk** (bv. `https://192.168.115.160/login?lokaal=1`): alles zoals voorheen,
  ook het VaultX-wachtwoord, *Authentik (LDAP)* en de noodtoegang met `?lokaal=1`.
- Een sessie van een wachtwoord- of LDAP-login werkt van buitenaf niet: daar log je opnieuw in
  via Authentik. Authentik-sessies werken overal.
- **Niet geraakt:** de Bitwarden-clients (extensie, app) met je master password, de kluis zelf
  en de dashboard-API met een API-sleutel. VaultX stuurt nooit vanzelf naar
  `vaultx.jbogaert.be`.

## Wat telt als thuisnetwerk

1. Het adres in de browser is een privé-IP of loopback (`192.168.x.x`, `10.x`, `127.0.0.1`), een
   naam zonder punt, of eindigt op `.lan`, `.local`, `.home.arpa` of `.internal`.
2. Het adres staat in `VAULTX_EXTRA_ORIGINS` (zet daar dus geen publiek adres in).
3. Op een domeinnaam: enkel als `VAULTX_TRUSTED_PROXIES` gezet is (het IP van NPM, kommagescheiden)
   en het echte IP van de client uit `X-Forwarded-For` in `VAULTX_LAN_NETWORKS` ligt (standaard
   de privé-netwerken). Zonder `VAULTX_TRUSTED_PROXIES` is een domeinnaam altijd "van buitenaf":
   achter NPM ziet VaultX anders het IP van NPM, en dat staat zelf op het LAN.

Wil je ook op `vaultx.jbogaert.be` vanuit huis met je wachtwoord inloggen (split DNS), zet dan
`VAULTX_TRUSTED_PROXIES=<IP van NPM>`. De standaard nginx-config van VaultX
(`deploy/debian/nginx-vaultx.conf` met `nginx-realip.conf`) haalt het echte client-IP al uit
`X-Forwarded-For` van NPM en geeft enkel dat door; beperk `set_real_ip_from` in
`/etc/vaultx/nginx-realip.conf` dan best tot het IP van NPM. Zonder die instelling werkt
wachtwoordlogin thuis via het LAN-IP.

Uitzetten (oude gedrag): `VAULTX_PASSWORD_LOGIN_LAN_ONLY=false`.
