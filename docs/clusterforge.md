# VaultX beheren met ClusterForge

Eén plaats voor het dagelijkse beheer van VaultX als ClusterForge-cluster: updaten, terugdraaien,
een back-up controleren en terugzetten. De details staan in de gelinkte documenten.

## Opbouw

| Wat | Waar |
|---|---|
| Nodes | `vaultx`, `vaultx2`, `vaultx3` op 192.168.1.157, .158, .159 |
| VIP (upstream in NPM) | 192.168.1.160, poort 80 |
| PostgreSQL (gedeeld) | 192.168.1.161:5432, op node 157 |
| Dienst op elke node | `cf-vaultx.service` (`vaultx.service` staat uit, dat is normaal) |
| Nachtelijke back-up | node 157, `/var/backups/vaultx` (rond 03:15) |

De commando's hieronder gebruiken de paden van de VaultX-template: code in `/opt/vaultx`, venv in
`/opt/vaultx/venv`, instellingen in `/etc/vaultx/vaultx.env`. Wijken ze af op een node, dan toont
`systemctl cat cf-vaultx` de juiste. Alle commando's als root.

Kort voor elk commando met de app (`doctor`, `verify-backup`, `audit-prune`, ...):

```bash
set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend
alias vx='/opt/vaultx/venv/bin/python -m app.cli'
```

## Updaten

1. **Preflight, vóór elke update**: vraag VaultX wat de nieuwe commit meebrengt. Via de API, zonder
   SSH (ClusterForge kan dit zelf doen vóór *Toepassen*), of op een node met `vx preflight`; hoe
   staat bij [Preflight](#preflight-wat-brengt-de-nieuwe-commit-mee). Er verandert niets. Lees het
   antwoord zo:

   | In het antwoord | Betekent | Doe |
   |---|---|---|
   | alles `false`, `migrations.added` leeg | enkel code | gewoon updaten; terugdraaien = de vorige commit terugzetten |
   | `migrations.added` niet leeg | nieuwe migraties; de eerste node die start voert ze uit onder de lock | stap 4 (verse dump) is dan verplicht. Noteer `current.migrations`: dat is de migratie om naar terug te gaan |
   | `pip_install: true` | andere Python-pakketten (`requirements.added`, `changed`, `removed`) | de update moet `pip install -r backend/requirements.txt` doen in de venv van **elke** node. Doet de template van ClusterForge dat niet bij het herbouwen, dan start `cf-vaultx` op de nieuwe code niet (`ModuleNotFoundError` in `journalctl -u cf-vaultx`): draai dan per node `/opt/vaultx/venv/bin/pip install -r /opt/vaultx/backend/requirements.txt && systemctl restart cf-vaultx`. Stap 3 faalt in dat geval ook: sla hem over. Daarna zegt `doctor --only pakketten` per node of de venv klopt |
   | `downgrade: true` | de commit is **ouder** dan wat er draait; zijn code kent de migraties in `migrations.removed` niet | meestal een verkeerde commit: stop en kijk *Versie van VaultX* na. Wil je echt terug, volg dan [Terugdraaien](#terugdraaien): eerst het schema terug (of de dump), pas daarna de oude commit. Anders weigert VaultX alle wijzigingen |
   | `database.matches_current: false` | de database staat niet op de migratie van de code die nu draait | een vorige update liep half, of een node draait nog oude code: eerst `vx doctor` op elke node en dat oplossen. Staat `matches_target` al op `true`, dan is deze update al (deels) gebeurd |
   | `migration_seconds` (vanaf #345), en per migratie `scans` | hoe lang de nieuwe migraties ongeveer duren: een migratie die elke rij van een tabel doorloopt (bv. 0068, de index over de tekst van links) zegt dat, en de preflight telt die rijen | niets, maar reken erop: zo lang is de eerste node na de update bezig voor hij antwoordt, de andere wachten op de lock. Vanaf 10 seconden staat het ook bij de notities |
   | `changelog.added` met `action: true` | een nieuwe PR zegt iets bij de update (kolom *Bij de update* van [CHANGELOG.md](../CHANGELOG.md), in `on_update`); `kind: doen` = er moet iets gebeuren, `kind: weten` = enkel uitleg (vanaf #270) | stap 2. De tekstversie toont dit onderaan, onder *Bij de update* |

2. **Wat er *Bij de update* moet gebeuren** (bv. een instelling, een nginx-regel of een nieuwe
   versie van de extensie): de preflight toont de PR's die erbij komen met hun kolom *Bij de update*
   uit [CHANGELOG.md](../CHANGELOG.md) (`changelog.added`; `action: false` = niets te doen). Doe wat
   er staat, vóór of na de update zoals de tekst zegt. Zonder `changelog` in het antwoord (een
   bundel zonder `CHANGELOG.md`): kijk zelf in CHANGELOG.md.
3. **Controleer de back-up van vannacht, met de migraties van de nieuwe versie** (optioneel, maar
   dan weet je vooraf dat de update op je echte data werkt). Op de node met de back-ups, met de
   code van de *nieuwe* versie in een tijdelijke map (uit de repo waar die commit staat):

   ```bash
   git -C /tmp clone -q https://github.com/jbogaert-labs/vaultx vaultx-nieuw && git -C /tmp/vaultx-nieuw checkout -q <commit>
   cd /tmp/vaultx-nieuw/backend && /opt/vaultx/venv/bin/python -m app.cli verify-backup --into vaultx_verify --upgrade \
     "$(ls -1 /var/backups/vaultx/vaultx-*.dump | tail -n 1)"
   ```

   Nieuwe Python-pakketten in die versie (`pip_install: true`)? Dan faalt dit met een
   `ModuleNotFoundError`; sla de stap dan over of gebruik de nachtelijke controle na de update.
4. **Verse dump vlak voor de update** (je terugweg als er een migratie in zit), op node 157:

   ```bash
   runuser -u postgres -- pg_dump -Fc vaultx > /var/backups/vaultx/vaultx-$(date +%Y%m%d-%H%M%S).dump
   ```

5. **ClusterForge**: open de cluster *vaultx* > **Wijzigen** > zet *Versie van VaultX* op de
   **merge-commit** (niet `main`: ClusterForge bouwt enkel opnieuw als de waarde verandert) >
   **Toepassen**. ClusterForge bouwt node per node opnieuw, zet de nginx-config en voert de
   migraties uit onder een slot (maar één node tegelijk).
6. **Nakijken**, op elke node of via de API (zie [bewaking.md](bewaking.md#na-een-update-doctor)):

   ```bash
   vx doctor
   curl -fsS http://192.168.1.157/health/ready; curl -fsS http://192.168.1.158/health/ready; curl -fsS http://192.168.1.159/health/ready
   ```

   Verwacht overal `OK` en `"migrations": "ok"`. De controle `nodes` zegt of elke node dezelfde
   commit draait (en of de service hier herstartte); een node die achterloopt staat er als *LET OP*,
   ook op het dashboard. Daarna in de Bitwarden-extensie *Synchroniseren*.

**Tijdens** de update draaien even oude en nieuwe nodes naast elkaar. Een node met oude code ziet
dat het schema al nieuwer is en weigert dan wijzigingen met "VaultX wordt bijgewerkt" (503, de
apps proberen opnieuw); lezen, inloggen en sync blijven werken. Zie
[bewaking.md](bewaking.md#schrijven-tijdens-een-rollende-update).

### Preflight: wat brengt de nieuwe commit mee?

Vóór je *Versie van VaultX* wijzigt, op één node (of door ClusterForge zelf):

```
git -C /opt/vaultx fetch origin && git -C /opt/vaultx worktree add /tmp/vaultx-nieuw <commit>
cd /opt/vaultx/backend && set -a && . /etc/vaultx/vaultx.env && set +a
/opt/vaultx/venv/bin/python -m app.cli preflight /tmp/vaultx-nieuw      # of --json
git -C /opt/vaultx worktree remove /tmp/vaultx-nieuw
```

Werkt ook met een uitgepakte tarball van die commit in plaats van een worktree. Je ziet de nieuwe
migraties (met omschrijving), nieuwe of gewijzigde regels in `backend/requirements.txt` (dan hoort
`pip install` bij de update, bv. `asyncssh[bcrypt]`), een waarschuwing als het terug naar oudere
code gaat, en onderaan **Bij de update**: de PR's die er volgens `CHANGELOG.md` bij komen en wat
je bij elk moet doen (de rest staat op één regel *Niets te doen voor …*). `--json` volgt [`contract/preflight.schema.json`](contract/preflight.schema.json).

**Hoe lang duurt de update?** (vanaf een node met #345) Een migratie die elke rij van een tabel leest
of herschrijft, zegt dat zelf (`preflight_scans` in het migratiebestand), en de preflight telt die
rijen in de database van de node. Onder de migratie staat dan bv.:

```text
  + migratie 0068: Zoeken in bewaarde pagina's in Links (backlog 206)
      bouwt een index over de tekst van 12.345 links: reken op ongeveer 50 seconden
* De nieuwe migraties doorlopen grote tabellen: reken op ongeveer 50 seconden voor de eerste node die start (de andere nodes wachten tot ze klaar is).
```

Het is een voorzichtige schatting (gemeten op een snelle machine, gedeeld door drie). Een heel grote
tabel (meer dan een miljoen rijen) telt de preflight niet: dan staat er *ongeveer* bij het aantal,
volgens de statistiek van PostgreSQL. Zonder database staat er *niet geteld*.

**Waarom zie ik *Bij de update* niet?** De preflight is code van de VaultX die **nu** op de node
staat (`/opt/vaultx`); de nieuwe commit wordt enkel gelezen. Een nieuw onderdeel van de preflight
zelf zie je dus pas bij de update ná de update die het binnenbracht. *Bij de update* kwam met #248
(merge-commit `8da8021`): draait de node een oudere commit, dan stopt de uitvoer na de migraties en
`pip`, ook via de API. Vergelijk dan zelf de twee `CHANGELOG.md`'s; de nieuwe rijen zijn precies
wat *Bij de update* zou tonen (laatste kolom = wat je moet doen):

```
diff /opt/vaultx/CHANGELOG.md /tmp/vaultx-nieuw/CHANGELOG.md | grep '^> | #'
```

Vanaf een node met `8da8021` of nieuwer toont de preflight het zelf, bijvoorbeeld van `8da8021`
naar een commit met #256 tot #263:

```text
Nu:     VaultX 0.7.0, migratie 0056
Straks: VaultX 0.7.0, migratie 0057
  + migratie 0057: Nodes: welke commit de service op elke VaultX-node draait (doctor en dashboard)
* 1 nieuwe migratie(s): de eerste node die start voert ze uit onder de lock; oude nodes blijven werken (database 'ahead').
* 2 PR('s) vragen iets bij de update (#262, #258): zie Bij de update (changelog.added).
Bij de update (CHANGELOG.md, 8 nieuwe PR('s)):
  #262 Draaien alle nodes dezelfde versie?, migratie 0057
      -> niets. De nodes melden zich vanzelf na de herstart; vanaf de update daarna ziet vx doctor (of --only nodes) een node die achterloopt
  #258 ntfy-melding bij een volledige export
      -> niets (standaard aan)
  Niets te doen voor #263, #261, #260, #259, #257, #256.
```

Een PR met meer dan enkel "niets" in *Bij de update* staat er apart bij, ook als het om uitleg
gaat ("niets (standaard aan)"): lees die regels, de rest zit samen op de laatste regel. Vanaf een
node met #270 splitst de preflight die regels in **Te doen** (er moet iets gebeuren) en **Goed om te
weten (niets te doen)** (de kolom begint met "niets" of "geen" en zegt er iets bij), en in `--json`
heeft elke rij `kind`: `doen`, `weten` of `niets` (`action` blijft `true` voor alles behalve
`niets`). Dezelfde update als hierboven ziet er dan zo uit:

```text
* 1 nieuwe migratie(s): de eerste node die start voert ze uit onder de lock; oude nodes blijven werken (database 'ahead').
* 2 PR('s) met uitleg, maar niets te doen (#262, #258): zie Bij de update.
Bij de update (CHANGELOG.md, 8 nieuwe PR('s)):
  Goed om te weten (niets te doen):
  #262 Draaien alle nodes dezelfde versie?, migratie 0057
      -> niets. De nodes melden zich vanzelf na de herstart; vanaf de update daarna ziet vx doctor (of --only nodes) een node die achterloopt
  #258 ntfy-melding bij een volledige export
      -> niets (standaard aan)
  Niets te doen voor #263, #261, #260, #259, #257, #256.
```

Schrijf je zelf een rij in `CHANGELOG.md`: begin *Bij de update* enkel met "niets" als er echt niets
te doen is (uitleg mag erachter); moet er iets gebeuren, zet dat dan vooraan. Voor `vx doctor`
geldt hetzelfde als voor de preflight: een nieuwe controle zoals `nodes` (#262) draait pas als de
code die haar binnenbracht op de node staat.
Dezelfde versie op alle nodes: `GET /health/ready` geeft per node `version`, `migrations` en
`commit` (uit de git-checkout in `/opt/vaultx`, of `VAULTX_COMMIT` als ClusterForge de code zonder
`.git` neerzet). Na een update hoort `commit` op elke node te beginnen met de commit uit *Versie van
VaultX*.

**Zonder SSH, via de API** (voor ClusterForge): stuur een kleine tarball van de nieuwe commit naar
een node, met een API-sleutel van een instantiebeheerder. De migraties worden gelezen, niet
uitgevoerd; het antwoord is hetzelfde JSON-object als `preflight --json` (422 als het geen
VaultX-bundel is).

```
git -C /pad/naar/vaultx archive <commit> CHANGELOG.md backend/requirements.txt backend/app/__init__.py \
    backend/alembic/versions | gzip > /tmp/preflight.tar.gz
curl -fsS -X POST -H "Authorization: Bearer vxk_..." -H "Content-Type: application/gzip" \
    --data-binary @/tmp/preflight.tar.gz https://vaultx.example.com/api/v1/health/preflight \
  | jq '{pip_install, downgrade, migraties: [.migrations.added[].id], database, notes,
         bij_de_update: [.changelog.added[]? | select(.action) | {pr, title, kind, on_update}]}'
```

Zonder `CHANGELOG.md` in de bundel ontbreekt `changelog` in het antwoord (de rest blijft gelijk).

Een volledige `git archive` (met of zonder `--prefix`) werkt ook, tot 50 MB; let dan op
`client_max_body_size` in nginx (standaard 1 MB), de kleine tarball hierboven blijft eronder.

## Terugdraaien

**Zonder migratie** in de PR's sinds de vorige versie: zet in ClusterForge *Versie van VaultX* terug
op de vorige commit en pas toe. Klaar.

**Met migratie**: oude code op een nieuwer schema weigert alle wijzigingen (zie hierboven). Twee
manieren, kies er één:

- **Schema terugzetten** (je houdt alle data van na de update). Op één node, *vóór* je de versie
  terugzet, met de nieuwe code die er nog staat:

  ```bash
  cd /opt/vaultx/backend && /opt/vaultx/venv/bin/alembic downgrade <migratie van de vorige versie>
  ```

  De migratie van de vorige versie vind je in [CHANGELOG.md](../CHANGELOG.md) (bv. `0034`). Zet
  daarna in ClusterForge de vorige commit en pas toe. Downgrades verwijderen de tabellen en
  kolommen van de nieuwe functies (bv. noodtoegang), met hun inhoud. CI draait de laatste tien
  migraties terug en weer op met een rij in elke tabel (`tests/test_migration_rollback.py`): de rest
  van je data blijft, en opnieuw bijwerken na zo'n downgrade lukt.
- **Dump van vlak voor de update terugzetten** (alles na die dump is weg): zie hieronder, met de
  dump uit stap 4 van *Updaten*, en zet de vorige commit in ClusterForge.

## Back-up controleren

Elke nacht om 04:30 zet node 157 de nieuwste dump terug in de aparte database `vaultx_verify` en
controleert hem (eenmalig instellen: [backup.md](backup.md#controleren-of-een-back-up-terug-te-zetten-is)).
Met de hand:

```bash
vx verify-backup --into vaultx_verify --upgrade "$(ls -1 /var/backups/vaultx/vaultx-*.dump | tail -n 1)"
```

De live database wordt daarbij nooit aangeraakt (enkel de meldingenstatus van ntfy). Met de
plugin *Meldingen (ntfy)* krijg je een melding als de controle mislukt, en *Opgelost* als ze weer
lukt.

## Meldingen (ntfy)

ClusterForge zet in `/etc/vaultx/vaultx.env` van elke node (zie [ntfy.md](ntfy.md)):

```bash
NTFY_URL=http://192.168.1.109
NTFY_TOKEN=<schrijf-token van app-vaultx, enkel in ClusterForge>
NTFY_TOPIC=vaultx
```

Leeg token = melden uit. Na de update: `vx ntfy-test` op één node, en `vx doctor --only ntfy`.

## Back-up terugzetten

Enkel als de live database echt kapot of weg is. Alles na de dump gaat verloren; de
Bitwarden-apps synchroniseren daarna gewoon (items die je na de dump maakte, zijn weg).

1. **Kijk de dump eerst na** met `vx verify-backup ...` (hierboven): alles `OK`?
2. **Zet VaultX op alle drie de nodes stil** (in ClusterForge, of op elke node
   `systemctl stop cf-vaultx`). Zo schrijft niemand tijdens het terugzetten.
3. **Op node 157**:

   ```bash
   runuser -u postgres -- pg_dump -Fc vaultx > /root/vaultx-voor-terugzetten-$(date +%F-%H%M).dump   # vangnet
   runuser -u postgres -- dropdb vaultx
   runuser -u postgres -- createdb -O vaultx -E UTF8 -T template0 vaultx
   runuser -u postgres -- pg_restore -d vaultx --no-owner --role=vaultx /var/backups/vaultx/vaultx-<tijd>.dump
   ```

   Gebruikt je cluster een andere database- of rolnaam, vervang dan `vaultx` (zie
   `VAULTX_DATABASE_URL` in `/etc/vaultx/vaultx.env`).
4. **`VAULTX_SECRET_KEY`** moet dezelfde zijn als toen de dump gemaakt werd (de `.env` van die nacht
   ligt ernaast in `/var/backups/vaultx`). `verify-backup` zegt of hij past.
5. **Start de nodes één voor één** en kijk na met `vx doctor` en `/health/ready`. Een dump van een
   oudere versie migreert vanzelf verder bij de start.

## Rechtstreeks op de VIP: https en headers (security-bundel 13/12)

NPM praat met de VIP over `http://<VIP>:80` en zet zelf TLS, HSTS en de headers voor de
publieke naam. Wie de VIP **rechtstreeks** opent (het LAN-IP, bv. voor noodtoegang op
`https://<VIP>/login?lokaal=1`), krijgt die van de nginx-template van ClusterForge.

**Algemeen = ClusterForge** (regel van 14/12): HSTS, de TLS-instellingen (protocollen,
cipher-volgorde, OCSP/CRL, certificaat), poorten en firewall zet ClusterForge centraal voor alle
apps. VaultX stuurt zelf **geen HSTS** (ook niet over https op de node): met de header van de
template of NPM erbij kreeg de browser er anders twee. Staan de HSTS-regels van 13/12 (`map $scheme
$vaultx_hsts` en `add_header Strict-Transport-Security $vaultx_hsts`) nog in de template voor VaultX,
haal ze dan weg; de centrale HSTS-header volstaat.

Wat specifiek is voor VaultX, hoort in de template zoals in `deploy/debian/nginx-vaultx.conf`:

```nginx
# Op http-niveau, naast de map $vaultx_proto:
map "$scheme $http_x_forwarded_proto$http_x_forwarded_for $request_method $request_uri" $vaultx_http_page {
    default 0;
    "~^http  (?:GET|HEAD) /(?!(?:api|identity|health|icons|notifications)(?:[/?]|$))" 1;
}

# In het server-blok van poort 80 (en 443, als dat hetzelfde blok is):
if ($vaultx_http_page) {
    return 301 https://$host$request_uri;
}

# In het server-blok: geen compressie op de webapp-pagina en de API (BREACH, pentest 14/12).
gzip off;
# In location /assets/ (statische bestanden, zonder geheimen):
gzip on;
gzip_vary on;
gzip_types text/css application/javascript image/svg+xml application/wasm application/json;

# In location /, naast de add_header-regels die er al staan (en "no-cache, no-transform" in plaats
# van "no-cache", zodat ook een proxy ervoor de pagina niet comprimeert):
charset utf-8;
add_header Permissions-Policy "accelerometer=(), camera=(), display-capture=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), midi=(), payment=(), usb=()" always;
```

- **Doorsturen naar https** gebeurt enkel voor een pagina van de webapp die rechtstreeks over
  http opent (geen `X-Forwarded-Proto` of `-For`; NPM stuurt die altijd), met GET of HEAD. De API,
  `/identity`, `/health`, `/icons` en `/notifications` sturen nooit door. Gebruikt de
  healthcheck van keepalived of ClusterForge `/` in plaats van `/health/ready`, dan krijgt hij
  nu een 301: zet hem op `/health/ready`.
- **HSTS** zet NPM voor de publieke naam (tab SSL, *HSTS Enabled*) en ClusterForge centraal op de
  VIP, nooit VaultX zelf. Een browser negeert HSTS op een IP-adres en over een zelfondertekend
  certificaat, dus noodtoegang via het IP blijft werken.
- **Compressie (BREACH)**: de webapp-pagina en de API nooit comprimeren, enkel `/assets/`. VaultX
  comprimeert zelf alleen de end-to-end versleutelde lijsten (sync, items, notities) en zet op elk
  ander antwoord `Cache-Control: no-store, no-transform`, zodat ook Cloudflare ze niet comprimeert.
  Zet de template compressie voor alle apps uit, dan is dat ook goed.
- **security.txt** (`/.well-known/security.txt`) zit in de build (`frontend/dist`), dus `location /`
  levert het al. Blokkeer `/.well-known/` niet (bv. met een `location ~ /\.` die alles met een punt
  weigert).
- **Het zelfondertekende certificaat** op 443 is voor noodtoegang. NPM gebruikt poort 80. Beperk
  je de poorten op de VIP, laat dan 80 toe voor NPM en de healthchecks, en 443 voor NPM en je
  beheer-LAN; anders werkt `https://<VIP>/login?lokaal=1` niet meer als NPM of Authentik plat ligt.
  Kijk eerst in de access-log van nginx op de nodes wie de VIP nog rechtstreeks gebruikt (bv. een
  dashboard op `/api/v1/stats` of Uptime Kuma).
- **PostgreSQL-config** (`/etc/postgresql/*/main/*.conf`) op `640`: VaultX leest die bestanden
  niet (de app verbindt via `VAULTX_DATABASE_URL`, de back-up draait `pg_dump` als `postgres`).
  `/etc/vaultx/vaultx.env` hoort `640 root:vaultx` te zijn (zie [debian-ct.md](debian-ct.md)).

Controleren, vanaf een pc op het LAN:

```bash
curl -sI 'http://<VIP>/login?lokaal=1' | grep -i '^location'          # https://<VIP>/login?lokaal=1
curl -skI https://<VIP>/ | grep -ci 'strict-transport'                 # hoogstens 1 (van de template)
curl -skI https://<VIP>/ | grep -i 'permissions-policy'
curl -sk -H 'Accept-Encoding: gzip' -D - -o /dev/null https://<VIP>/ | grep -ci content-encoding   # 0
curl -sk https://<VIP>/.well-known/security.txt                          # Contact: https://github.com/...
curl -s -o /dev/null -w '%{http_code}\n' http://<VIP>/health/ready      # 200, geen 301
```

## Wanneer wat

| Je ziet | Betekent | Doe |
|---|---|---|
| `cf-vaultx` start niet na een update, `ModuleNotFoundError` in de log | de nieuwe versie heeft Python-pakketten die de venv niet heeft (preflight: `pip_install: true`) | `/opt/vaultx/venv/bin/pip install -r /opt/vaultx/backend/requirements.txt && systemctl restart cf-vaultx` op die node |
| "VaultX wordt bijgewerkt" blijft staan | een node draait nog oude code op een nieuwer schema | werk die node bij in ClusterForge, of draai terug (zie boven) |
| `doctor`: **nodes LET OP**, nodes met een andere commit | de update is niet op elke node toegepast, of een service herstartte niet | die node opnieuw laten bouwen in ClusterForge, of `systemctl restart cf-vaultx` op de node die achterloopt |
| `doctor`: **migraties FOUT** | code nieuwer dan het schema, de migratie liep niet | ClusterForge-log nakijken; `alembic upgrade head` op één node |
| `doctor`: **npm ... niet te ontsleutelen** | andere `VAULTX_SECRET_KEY` op deze node | overal dezelfde sleutel zetten |
| `doctor`: **live-sync LET OP**, `GET /notifications/hub 404` in de log | een proxy laat de WebSocket-upgrade vallen: geen live sync voor de apps | staat NPM goed (geen melding **npm … websockets**), dan in het nginx-template een `location /notifications/` met `proxy_http_version 1.1`, `proxy_set_header Upgrade $http_upgrade` en `Connection` zoals in `deploy/debian/nginx-vaultx.conf` |
| `doctor`: **proxy LET OP**, *VaultX ziet verzoeken als http* | de nginx op de nodes gelooft `X-Forwarded-Proto` van NPM niet | in het nginx-template de map `$vaultx_proto` en `proxy_set_header X-Forwarded-Proto $vaultx_proto` zoals `deploy/debian/nginx-vaultx.conf`, en het IP van NPM in `set_real_ip_from` |
| `doctor`: **proxy INFO**, *CSP meldt niets* of *Reporting-Endpoints* | wat de browser blokkeert komt niet in de audit | in het nginx-template de CSP en `Reporting-Endpoints` van `location /` uit `deploy/debian/nginx-vaultx.conf` |
| `verify-backup`: **geheime sleutel FOUT** | de dump hoort bij een andere `VAULTX_SECRET_KEY` | bewaar de `.env` van dezelfde nacht bij de dump |
| `verify-backup`: **dump LET OP, ouder dan 48 uur** | de nachtelijke back-up liep niet | `systemctl status vaultx-backup.timer` op node 157 |
| *413* bij een bijlage of bestand-Send | de nginx-config van de node laat zo'n grote upload niet toe | in het nginx-template dezelfde `client_max_body_size 110m` voor `/api/ciphers/.../attachment` en `/api/sends/<id>/file/` als in `deploy/debian/nginx-vaultx.conf` |
| Apps vragen opnieuw in te loggen na terugzetten | sessies van na de dump bestaan niet meer | gewoon opnieuw inloggen |

## Apps uit ClusterForge in je kluis

ClusterForge kent al je selfhosted apps. Geeft het die lijst door aan VaultX, dan toont de
webkluis (*Mijn kluis* > *Items* > **Apps controleren…**) welke apps nog geen kluisitem hebben:

- **Item maken** opent een nieuw login-item met naam en adres al ingevuld; vul gebruikersnaam,
  wachtwoord (met de generator) en eventueel de TOTP-sleutel aan. Daarna vult de
  [Invuller](invuller.md) de app automatisch in.
- **Geen login** voor apps zonder aanmelding (een dashboard, een statuspagina). Ongedaan maken kan
  met **Heeft toch een login**. ClusterForge kan dit ook zelf meegeven (`"login": "none"`).
- Een item telt als het een adres met dezelfde host en poort heeft, zoals de Invuller vergelijkt.
  Die vergelijking gebeurt in je browser: de server ziet je kluis niet.

Apps uit de catalogus (NPM-koppeling) staan er ook bij. De apps van ClusterForge ziet enkel een
instantiebeheerder.

**Doorgeven vanuit ClusterForge.** Maak in VaultX op je accountpagina een API-sleutel (als
instantiebeheerder) en laat ClusterForge na elke wijziging, of elk uur, de volledige lijst sturen:

```bash
curl -fsS -X PUT https://vaultx.example.com/api/v1/inventory/clusterforge \
  -H "Authorization: Bearer vxk_..." -H "Content-Type: application/json" \
  -d '{"apps": [{"id": "grafana", "name": "Grafana", "url": "https://grafana.example.com", "group": "monitoring", "login": "app"},
                {"id": "homepage", "name": "Homepage", "url": "https://home.example.com", "login": "none"}]}'
```

Het antwoord telt wat erbij kwam, veranderde en verdween (`added`, `updated`, `removed`). Wat niet
meer in de lijst staat, verdwijnt uit VaultX; je kluisitems blijven. Het schema staat in
[`contract/clusterforge-inventory.schema.json`](contract/clusterforge-inventory.schema.json):
`id` (vaste sleutel), `name`, `url` (http of https), optioneel `group` en `login`
(`app`, `sso`, `none` of `unknown`). Nooit wachtwoorden. `GET` op hetzelfde adres toont wat VaultX
laatst kreeg; in de audit staat elke keer `inventory.clusterforge.sync`.

## Zie ook

- [bewaking.md](bewaking.md): `doctor`, `/health/ready`, `/api/v1/health/details`, metrics
- [ntfy.md](ntfy.md): meldingen naar je gsm
- [backup.md](backup.md): back-up, terugzetten en controleren in detail
- [audit.md](audit.md): auditlog exporteren en bewaartermijn
- [accounts.md](accounts.md): accountherstel als niemand meer kan inloggen
