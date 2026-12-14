# VaultX op een Debian-container zonder Docker

Voor wie VaultX rechtstreeks op een Debian 13 (Trixie) LXC/CT wil draaien, met
Nginx Proxy Manager ervoor. Voor Docker: zie de README.

**Proxmox LXC:** zet bij de container *Options → Features → Nesting* aan. Zonder
nesting faalt de systemd-hardening van de service met `status=226/NAMESPACE`.
Proxmox-templates hebben geen `sudo`; de commando's hieronder gebruiken daarom
`runuser`.

## 1. Pakketten

```bash
apt update
apt install -y nginx git curl python3 python3-venv postgresql

# Node 22: de frontend (react-router, Mermaid) vraagt Node 22.12 of nieuwer, Debian 13 levert 20
curl -fsSL https://deb.nodesource.com/setup_22.x | bash -
apt install -y nodejs
```

Debian 13 levert PostgreSQL 17; dat werkt. Wil je PostgreSQL 18 (de keuze uit
het ontwerpdossier), gebruik dan de PGDG-repository.

## 2. Database

Controleer eerst de codering met `runuser -u postgres -- psql -l`. Een kale
Proxmox-template heeft geen locale, waardoor de cluster in `SQL_ASCII` staat;
de migratie faalt dan met `TypeError: cannot use a string pattern on a
bytes-like object`. Staat er `SQL_ASCII`, maak de cluster dan opnieuw aan in
UTF-8 (op een verse installatie gaat er niets verloren):

```bash
pg_dropcluster 17 main --stop
pg_createcluster 17 main --locale C.UTF-8 --start
```

Daarna de rol en de database:

```bash
runuser -u postgres -- createuser vaultx --pwprompt
runuser -u postgres -- createdb vaultx --owner vaultx --encoding UTF8 --locale C.UTF-8 --template template0
```

## 3. Code en Python-omgeving

```bash
useradd --system --home /opt/vaultx --shell /usr/sbin/nologin vaultx
git clone https://github.com/jbogaert-labs/vaultx.git /opt/vaultx
python3 -m venv /opt/vaultx/venv
/opt/vaultx/venv/bin/pip install -r /opt/vaultx/backend/requirements.txt

cd /opt/vaultx/frontend && npm ci && npm run build   # levert frontend/dist
```

## 4. Configuratie

```bash
mkdir -p /etc/vaultx
cp /opt/vaultx/deploy/debian/vaultx.env.example /etc/vaultx/vaultx.env
chmod 640 /etc/vaultx/vaultx.env && chgrp vaultx /etc/vaultx/vaultx.env
```

Vul in `/etc/vaultx/vaultx.env` minstens in:

```
VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:WACHTWOORD@127.0.0.1:5432/vaultx
VAULTX_PUBLIC_URL=https://vaultx.jouwdomein.be
VAULTX_SECRET_KEY=...            # openssl rand -base64 48
VAULTX_OIDC_ISSUER=https://auth.jouwdomein.be/application/o/vaultx/
VAULTX_OIDC_CLIENT_ID=...
VAULTX_OIDC_CLIENT_SECRET=...
```

De Authentik-kant staat in [authentik.md](authentik.md). Alle andere opties staan
met hun standaardwaarde in `deploy/debian/vaultx.env.example`. Zet je eigen account in
de Authentik-groep `vaultx-admins`, anders ben je na het inloggen geen beheerder.

Het sessiecookie is `Secure`: inloggen werkt enkel via HTTPS (via NPM). Test je
tijdelijk over gewoon http, zet dan `VAULTX_COOKIE_SECURE=false` en
`VAULTX_PUBLIC_URL=http://...`, en draai het terug zodra NPM ervoor staat.

## 5. systemd en nginx

```bash
cp /opt/vaultx/deploy/debian/vaultx.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now vaultx
curl http://127.0.0.1:8000/health

/opt/vaultx/deploy/debian/tls-cert.sh       # zelfondertekend certificaat voor https op de container
cp /opt/vaultx/deploy/debian/nginx-realip.conf /etc/vaultx/   # zet hier het IP van je NPM-host
cp /opt/vaultx/deploy/debian/nginx-vaultx.conf /etc/nginx/sites-available/vaultx
ln -s /etc/nginx/sites-available/vaultx /etc/nginx/sites-enabled/
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx
```

### Rechtstreeks via https op de container

De webkluis versleutelt in de browser met WebCrypto, en dat geeft een browser enkel
over https (op `localhost` na). Open je VaultX zonder NPM op het IP van de container,
dan moet dat dus `https://<IP>` zijn; over `http://<IP>` toont VaultX "WebCrypto is
niet beschikbaar". Daarom luistert de lokale nginx ook op poort 443 met een
zelfondertekend certificaat:

- `deploy/debian/tls-cert.sh` maakt het eenmalig aan in `/etc/vaultx/tls/`
  (`vaultx.crt`, `vaultx.key`), 9999 dagen geldig, voor de hostnaam en alle
  IP-adressen van de container. `update.sh` roept het bij elke update aan; een
  bestaand certificaat blijft staan.
- Kreeg de container een ander IP-adres: `/opt/vaultx/deploy/debian/tls-cert.sh --renew`.
- Een eigen certificaat gebruiken: zet het als `vaultx.crt` en `vaultx.key` in
  `/etc/vaultx/tls/`, dan raakt het script het niet aan.
- De browser waarschuwt de eerste keer ("verbinding is niet privé"): kies
  *Geavanceerd* en *Doorgaan naar ...*. Wil je de waarschuwing kwijt, importeer
  `/etc/vaultx/tls/vaultx.crt` dan als vertrouwd certificaat op je eigen pc.
- Poort 80 blijft voor NPM: een verzoek via een proxy (met `X-Forwarded-Proto` of
  `X-Forwarded-For`, NPM stuurt die altijd) gaat gewoon door, en er verandert niets in NPM
  of in `vaultx.env`. Open je een pagina van de webapp **rechtstreeks** op `http://<IP>`,
  dan stuurt nginx je naar `https://<IP>` op hetzelfde adres (security-bundel 13/12), zodat
  je wachtwoord nooit onversleuteld over het netwerk gaat. De API, `/identity`, `/health`,
  `/icons` en `/notifications` sturen nooit door (apps en healthchecks volgen geen
  doorsturing naar een zelfondertekend certificaat), een POST ook niet, en zonder
  certificaat stuurt niets door. Inloggen met een wachtwoord werkt op `https://<IP>`
  meteen; inloggen via Authentik enkel als dat adres in `VAULTX_EXTRA_ORIGINS` en als
  redirect-URI in Authentik staat (zie [authentik.md](authentik.md)).
- HSTS zet de container zelf niet (pentest 14/12): dat doet de proxy ervoor (NPM, tab SSL, zie
  hieronder, of ClusterForge centraal), zodat de browser er maar één krijgt. Een browser negeert
  HSTS op een IP-adres en zolang hij het certificaat niet vertrouwt: noodtoegang op
  `https://<IP>/login?lokaal=1` blijft dus altijd werken.

### Headers en security.txt

De webapp krijgt van de nginx op de container een Content-Security-Policy, een
`Permissions-Policy` (camera, microfoon, locatie, betalen, USB en andere functies die
VaultX nooit gebruikt staan uit; passkeys en het klembord blijven werken),
`X-Frame-Options` en `Referrer-Policy`. Op `/.well-known/security.txt` (RFC 9116) staat
waar je een kwetsbaarheid meldt: privé via GitHub, zoals in `SECURITY.md`. De build
maakt het bestand bij elke update opnieuw, met `Expires` net geen jaar later. Een eigen
security.txt voor jouw installatie: zet die in NPM op dat pad.

Compressie (BREACH, pentest 14/12): de nginx op de container comprimeert enkel de statische
bestanden in `/assets/`, nooit de webapp-pagina of de API. VaultX comprimeert zelf alleen de
end-to-end versleutelde lijsten (sync, items, notities); elk ander antwoord krijgt
`Cache-Control: no-store, no-transform`, zodat ook een proxy ervoor (bv. Cloudflare) het niet
comprimeert. Wil je ook in NPM niets comprimeren voor VaultX, zet dan `gzip off;` in *Advanced*
van de host.

De service draait de migraties bij elke start (`ExecStartPre`), luistert enkel
op 127.0.0.1 en is met systemd-hardening afgeschermd.

## 6. Nginx Proxy Manager

Nieuwe Proxy Host:

- Domain: `vaultx.jouwdomein.be`
- Scheme `http`, Forward Hostname = IP van de container, poort `80`
- SSL: Let's Encrypt-certificaat, Force SSL en HSTS aan
- **Websockets Support** aan: live synchronisatie voor de Bitwarden-apps

Zet **geen** Authentik forward-auth (outpost) voor VaultX zelf: VaultX doet de
OIDC-login zelf, en forward-auth zou ook de back-channel logout van Authentik
naar `/auth/backchannel-logout` blokkeren.

## Updaten

Na één keer `update.sh` kan het ook met één klik: Beheer > **Over & updates** > *Bijwerken naar
vX.Y.Z* (back-up, update, healthcheck en automatisch terug als het misgaat; zie
[over-updates.md](over-updates.md)).

```bash
/opt/vaultx/deploy/debian/update.sh                          # huidige branch bijwerken
/opt/vaultx/deploy/debian/update.sh main                     # of: van een fase-branch naar main overstappen
```

Het script maakt eerst een back-up van de database en `/etc/vaultx/vaultx.env`
in `/var/backups/vaultx`, haalt de code op, installeert de Python-pakketten,
bouwt de frontend, vernieuwt de systemd-unit en de nginx-site (de vorige versie
blijft naast het bestand als `.bak-<tijd>`; weigert `nginx -t` de nieuwe, dan
zet het de oude terug), herstart VaultX (dat migreert de database) en wacht
tot `/health/ready` antwoordt. Lukt dat niet, dan toont het de log en hoe je
terugzet (zie [backup.md](backup.md)).

Faalt de Python-installatie, de frontend-build of `nginx -t`, dan zet het
script zelf de vorige code en pakketten terug; VaultX en de vorige UI blijven
gewoon draaien. De frontend wordt in een aparte map gebouwd en pas daarna
omgewisseld. Het script vernieuwt ook de nachtelijke back-uptimer en zet hem aan.

Welke proxy het echte client-IP mag doorgeven, staat in
`/etc/vaultx/nginx-realip.conf`. Het script maakt dat bestand eenmalig aan (met
alle privé-adressen) en overschrijft het daarna nooit. Zet er enkel het IP van je
NPM-host in, dan kan niemand op je LAN via een vals `X-Forwarded-For` de
rate limit op logins omzeilen of een vals IP in de auditlog zetten:

```bash
# vervang 192.168.1.244 door het IP van je NPM-host
echo 'set_real_ip_from 192.168.1.244;' > /etc/vaultx/nginx-realip.conf
nginx -t && systemctl reload nginx
```

Heb je in `/etc/nginx/sites-available/vaultx` zelf iets anders aangepast, zet
dat dan na het updaten opnieuw in de nieuwe versie; het oude bestand staat
ernaast als `.bak-<tijd>`.

## Back-up

Zie [backup.md](backup.md): een systemd-timer maakt elke nacht een `pg_dump`
en een kopie van de configuratie.
