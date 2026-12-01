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
  en de dashboard-API met een API-sleutel. VaultX stuurt enkel vanzelf naar
  `vaultx.jbogaert.be` als je de webapp over plain http op een IP-adres opent (hieronder).

## Plain http op het IP: naar https

Open je de webapp over **plain http op een IP-adres** (bv. `http://192.168.115.160`), dan gaat de
browser meteen naar hetzelfde pad op de https-domeinnaam van `VAULTX_PUBLIC_URL`
(`https://vaultx.jbogaert.be/...`). Zo typ je je wachtwoord nooit over een onversleutelde
verbinding.

- Enkel de webapp. De API, `/health`, de Bitwarden-apps en de dashboard-API over http blijven
  werken zoals ze waren; NPM (dat de nodes over http aanspreekt met de domeinnaam als Host) ook.
- Geen doorsturen bij https op het IP (`https://192.168.115.160/login?lokaal=1`), bij een
  http-naam uit `VAULTX_EXTRA_ORIGINS`, of als `VAULTX_PUBLIC_URL` zelf geen https is.
- **Noodtoegang:** `http://<IP>/login?lokaal=1` stuurt niet door, ook als de domeinnaam of NPM
  plat ligt.
- Uitzetten: `VAULTX_HTTP_REDIRECT=false`.

## Wat telt als thuisnetwerk

1. Het adres in de browser is een privé-IP of loopback (`192.168.x.x`, `10.x`, `127.0.0.1`), een
   naam zonder punt, of eindigt op `.lan`, `.local`, `.home.arpa` of `.internal`.
2. Op elke andere domeinnaam (ook uit `VAULTX_EXTRA_ORIGINS`): enkel als `VAULTX_TRUSTED_PROXIES` gezet is (het IP van NPM, kommagescheiden)
   en het echte IP van de client uit `X-Forwarded-For` in `VAULTX_LAN_NETWORKS` ligt (standaard
   de privé-netwerken). Zonder `VAULTX_TRUSTED_PROXIES` is een domeinnaam altijd "van buitenaf":
   achter NPM ziet VaultX anders het IP van NPM, en dat staat zelf op het LAN.

Wil je ook op `vaultx.jbogaert.be` vanuit huis met je wachtwoord inloggen (split DNS), zet dan
`VAULTX_TRUSTED_PROXIES=<IP van NPM>`. De standaard nginx-config van VaultX
(`deploy/debian/nginx-vaultx.conf` met `nginx-realip.conf`) haalt het echte client-IP al uit
`X-Forwarded-For` van NPM en geeft enkel dat door; beperk `set_real_ip_from` in
`/etc/vaultx/nginx-realip.conf` dan best tot het IP van NPM. Zonder die instelling werkt
wachtwoordlogin thuis via het LAN-IP.

`X-Forwarded-Proto` (http of https) gelooft de nginx van VaultX enkel als het verzoek via een
adres uit `set_real_ip_from` kwam. Wie rechtstreeks op de node verbindt en zelf
`X-Forwarded-Proto: https` meestuurt, krijgt het echte schema. Een test in CI (job *docker*)
controleert dat.

Uitzetten (oude gedrag): `VAULTX_PASSWORD_LOGIN_LAN_ONLY=false`.
