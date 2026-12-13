# Inloggen van buitenaf en thuis

**Principe (Jonas, 1/12): Authentik en LDAP zijn een toevoeging, geen omzetting.** Je gewone
VaultX-login (e-mail of gebruikersnaam, wachtwoord en een tweede stap) blijft altijd werken: voor de
extensie, als Authentik of de LDAP-cluster plat ligt, en ook van buitenaf (op afstand, 4G).

## Standaard

- **Authentik blijft de standaardknop.** Onder de knop staat *Inloggen zonder Authentik*: die
  opent het formulier voor je VaultX-wachtwoord. Met `/login?lokaal=1`, op een adres waar
  Authentik niet kan (het LAN-IP) of na een fout (bv. *Authentik is momenteel niet bereikbaar*)
  staat het formulier meteen open.
- **Van buitenaf** (een domeinnaam zoals `https://vaultx.example.com`, via NPM):
  - **Tweede stap verplicht**: na je wachtwoord altijd een code uit je authenticator-app of je
    beveiligingssleutel (of de herstelcode). Zonder tweede stap weigert VaultX met de uitleg hoe
    je er een instelt (thuis, of na een login via Authentik, op je accountpagina).
  - **Limiet per IP**: na 10 mislukte logins vanaf één IP binnen 15 minuten even geen pogingen
    meer (`VAULTX_EXTERNAL_LOGIN_MAX_FAILED_PER_IP`, `VAULTX_EXTERNAL_LOGIN_WINDOW_MINUTES`),
    bovenop de vergrendeling per account (5 fouten, 15 minuten).
  - **Melding naar ntfy** bij een geslaagde lokale login van buitenaf (hoe: wachtwoord + code of
    sleutel; per account en toestel hoogstens één keer per uur). Wie, vanaf welk IP en met welke
    browser staat in de auditlog, niet in de melding. Instellen: plugin *Meldingen (ntfy)*,
    `NTFY_TOKEN` of *Integraties* > *Meldingen (ntfy)* ([ntfy.md](ntfy.md)).
  - In de auditlog: `auth.login` met `van_buitenaf: true`, of geweigerd met de reden.
  - **LDAP-login en een tijdelijk wachtwoord** (accountherstel) kunnen enkel thuis.
  - Een wachtwoordsessie zonder tweede stap (thuis gestart) werkt van buitenaf niet: daar log
    je opnieuw in.
- **Op het thuisnetwerk** (bv. `https://192.168.1.160`): alles zoals voorheen, ook zonder
  tweede stap en via *Authentik (LDAP)*.
- **Niet geraakt:** de Bitwarden-clients (extensie, app) met je master password, de kluis zelf
  en de dashboard-API met een API-sleutel.

Tweede stap van buitenaf niet verplicht maken (afgeraden): `VAULTX_EXTERNAL_LOGIN_REQUIRE_MFA=false`.

## Strenge modus: van buitenaf enkel Authentik

Met `VAULTX_PASSWORD_LOGIN_LAN_ONLY=true` geldt het oude gedrag (SSO stap 4): van buitenaf enkel
*Inloggen met Authentik*, de loginpagina stuurt meteen door, `/auth/password`, `/auth/ldap`, het
herstelverzoek en de tweede stap antwoorden met 403 en een wachtwoord- of LDAP-sessie werkt van
buitenaf niet. Let op: ligt Authentik dan plat, dan kan je van buitenaf niet in VaultX.

## Standalone: nooit doorsturen naar de domeinnaam

VaultX werkt op elk adres op zichzelf, ook als Authentik, NPM of de domeinnaam plat ligt.
Op een IP-adres of LAN-naam (`https://192.168.1.160`, `http://192.168.1.157`, `vaultx.lan`):

- stuurt de loginpagina **nooit** door: niet naar `VAULTX_PUBLIC_URL`, niet naar Authentik, ook
  niet stil. Je krijgt altijd het formulier voor e-mail + hoofdwachtwoord (+ tweede stap);
- blijft `?lokaal=1` gelden tot je het tabblad sluit: ook als je sessie verloopt en de webapp je
  terug naar de loginpagina stuurt, gaat ze niet naar Authentik;
- de knop *Inloggen via Authentik (op vaultx.example.com)* blijft een gewone link die je zelf
  aanklikt.

Het vroegere doorsturen van plain http op een IP-adres naar https (#69, `VAULTX_HTTP_REDIRECT`) is
geschrapt: de variabele doet niets meer. Wil je geen wachtwoord over plain http typen, gebruik dan
`https://<IP>` (zelfondertekend certificaat) of de domeinnaam.

## Wat telt als thuisnetwerk

1. Het adres in de browser is een privé-IP of loopback (`192.168.x.x`, `10.x`, `127.0.0.1`), een
   naam zonder punt, of eindigt op `.lan`, `.local`, `.home.arpa` of `.internal`.
2. Op elke andere domeinnaam (ook uit `VAULTX_EXTRA_ORIGINS`): enkel als `VAULTX_TRUSTED_PROXIES` gezet is (het IP van NPM, kommagescheiden)
   en het echte IP van de client uit `X-Forwarded-For` in `VAULTX_LAN_NETWORKS` ligt (standaard
   de privé-netwerken). Zonder `VAULTX_TRUSTED_PROXIES` is een domeinnaam altijd "van buitenaf":
   achter NPM ziet VaultX anders het IP van NPM, en dat staat zelf op het LAN.

Wil je dat VaultX op `vaultx.example.com` vanuit huis (split DNS) als thuisnetwerk telt (geen
verplichte tweede stap, geen ntfy-melding), zet dan
`VAULTX_TRUSTED_PROXIES=<IP van NPM>`. De standaard nginx-config van VaultX
(`deploy/debian/nginx-vaultx.conf` met `nginx-realip.conf`) haalt het echte client-IP al uit
`X-Forwarded-For` van NPM en geeft enkel dat door; beperk `set_real_ip_from` in
`/etc/vaultx/nginx-realip.conf` dan best tot het IP van NPM. Zonder die instelling telt een login
op de domeinnaam altijd als "van buitenaf".

### Cloudflare vóór NPM

Staat Cloudflare (proxy, oranje wolk) vóór NPM, dan komt elk verzoek bij NPM binnen van een adres van
Cloudflare. VaultX neemt dan het adres dat Cloudflare zelf in `CF-Connecting-IP` zet, voor de auditlog,
de sessies, de rate limits op logins en de meldingen (webcheck 13/12). Enkel als het verzoek echt van
een adres van Cloudflare komt (de lijst van https://www.cloudflare.com/ips/ zit in VaultX): wie
rechtstreeks verbindt, kan die header niet gebruiken om een ander adres op te geven. Je hoeft daarvoor
niets in te stellen. Wil je dat ook NPM zelf het echte adres ziet (logs, access lists), zet dan in NPM
`set_real_ip_from` voor de adressen van Cloudflare met `real_ip_header CF-Connecting-IP`.

`X-Forwarded-Proto` (http of https) gelooft de nginx van VaultX enkel als het verzoek via een
adres uit `set_real_ip_from` kwam. Wie rechtstreeks op de node verbindt en zelf
`X-Forwarded-Proto: https` meestuurt, krijgt het echte schema. Een test in CI (job *docker*)
controleert dat. Of het via NPM klopt, zegt `doctor` (controle `proxy`): staat er *VaultX ziet
verzoeken als http*, dan staat het IP van NPM niet in `set_real_ip_from`.


