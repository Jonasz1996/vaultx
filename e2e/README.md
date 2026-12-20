# End-to-end test met echte Authentik

Deze test logt in een echte browser in via een echte Authentik-instantie en
controleert login, groepmapping, organisatie- en teambeheer, de auditketen,
uitloggen (RP-initiated logout) en back-channel logout.

```bash
# 1. Authentik met de VaultX-blueprint (alice = beheerder, bob = lid)
docker compose -f docker/authentik/compose.yml up -d
#    wacht tot http://localhost:9000/application/o/vaultx/.well-known/openid-configuration 200 geeft

# 2. VaultX-backend en UI op http://localhost:8080, met deze instellingen:
#    VAULTX_PUBLIC_URL=http://localhost:8080
#    VAULTX_OIDC_ISSUER=http://localhost:9000/application/o/vaultx/
#    VAULTX_OIDC_CLIENT_ID=vaultx-dev
#    VAULTX_OIDC_CLIENT_SECRET=vaultx-dev-client-secret-0123456789
#    VAULTX_COOKIE_SECURE=false
#    De backend moet op poort 8000 van de host luisteren (back-channel logout vanuit Authentik).
#    Bijvoorbeeld: backend met uvicorn op de host en `npm run dev -- --port 8080` voor de UI.

# 3. Test draaien (lege VaultX-database)
pip install playwright && playwright install chromium
python e2e/authentik_e2e.py ./e2e-shots
```

# End-to-end test met echte Nginx Proxy Manager

`npm_e2e.py` maakt in NPM een reeks proxy hosts onder `.vaultx-e2e.test` aan
(officieel Authentik-patroon, access list met "Satisfy Any", labels, een host
met een nginx-fout) en controleert wat de VaultX-connector eruit afleidt. Op
een verse NPM maakt het script eerst de eerste gebruiker aan. CI draait dit
tegen NPM 2.16.0.

```bash
docker run -d --name npm -p 81:81 -v npmdata:/data -v npmle:/etc/letsencrypt \
  docker.io/jc21/nginx-proxy-manager:2.16.0
cd backend && python ../e2e/npm_e2e.py http://localhost:81 admin@example.com een-lang-wachtwoord

# Enkel demo-hosts zetten (bv. om de UI te bekijken), zonder controle:
python ../e2e/npm_e2e.py http://localhost:81 admin@example.com een-lang-wachtwoord --seed-only
```

`npm_write_e2e.py` test het zetten van Authentik-bescherming via VaultX. Het
start een nep-outpost (die ook de applicatie achter NPM speelt), een
nep-Authentik (OIDC) en de VaultX-backend, maakt hosts aan onder
`.vaultx-write-e2e.test` (HTTP, HTTPS met eigen certificaat, een extra custom
location, een access list op "Satisfy Any") en controleert via NPM's
proxypoorten: bescherming zetten (zonder sessie naar Authentik, met sessie de
app met `X-authentik-*`-headers), weghalen (config weer zoals ervoor), een
outpost die nginx niet kan resolven en een outpost die 500 geeft (allebei
teruggezet) en een geweigerde host. NPM moet de app op de Docker-host kunnen
bereiken (`--docker-host`, standaard `172.17.0.1`).

```bash
docker run -d --name npm -p 81:81 -p 8080:80 -p 8443:443 \
  -v npmdata:/data -v npmle:/etc/letsencrypt docker.io/jc21/nginx-proxy-manager:2.16.0
# (op een machine zonder IPv6: -e DISABLE_IPV6=true)
cd backend
python ../e2e/npm_e2e.py http://localhost:81 admin@example.com een-lang-wachtwoord   # maakt de NPM-gebruiker aan
VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
  python ../e2e/npm_write_e2e.py http://localhost:81 admin@example.com een-lang-wachtwoord \
  --proxy 127.0.0.1 --http-port 8080 --https-port 8443
```

# End-to-end test fase 4: echte Authentik én echte NPM

`authentik_npm_e2e.py` test "Beschermen met Authentik" in één stap. Het maakt
met het beheertoken van Authentik een serviceaccount met enkel de rechten uit
docs/npm.md (sectie 6) en start VaultX met dát token. Dan: outposts opvragen,
een host beschermen met toegang voor de organisatie (VaultX maakt provider,
applicatie, groepsbinding en outpost-toewijzing aan en controleert met de
echte ingebouwde outpost), met `--browser` aanmelden in Chromium (alice, lid
van `vaultx:<org>`, komt bij de app; eve wordt door Authentik geweigerd), een
host met toegang voor iedereen, weghalen (Authentik-objecten weg) en een
outpost-URL die niet antwoordt (NPM en Authentik teruggedraaid).

NPM moet http aanbieden (de browser gebruikt gewone http-URL's) en Authentik
bereiken op `--outpost-url` (standaard `http://172.17.0.1:9000`). Zoals in CI op
poort 8080 in plaats van 80 (backlog 235: 80 en 443 van een runner zijn soms
bezet): `--http-port 8080`. De browser gaat dan nog altijd naar
`http://app.<domein>/`; een regel voor Chromium (`resolver_rules`) stuurt poort 80
naar 8080, de Host-header blijft zonder poort.

```bash
# Authentik met een vast beheertoken (AUTHENTIK_BOOTSTRAP_TOKEN), bv. via docker/authentik/compose.yml
docker run -d --name npm -p 81:81 -p 8080:80 -p 8443:443 -v npmdata:/data -v npmle:/etc/letsencrypt \
  docker.io/jc21/nginx-proxy-manager:2.16.0
cd backend
python ../e2e/npm_e2e.py http://localhost:81 admin@example.com een-lang-wachtwoord   # maakt de NPM-gebruiker aan
pip install playwright==1.56.0 && playwright install chromium
VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
  python ../e2e/authentik_npm_e2e.py http://localhost:81 admin@example.com een-lang-wachtwoord \
  --authentik http://localhost:9000 --authentik-token <beheertoken> --http-port 8080 --browser
```

# End-to-end test: de rechten van VaultX in Authentik

`authentik_rechten_e2e.py` importeert de blueprint `deploy/authentik/vaultx-rechten.yaml` zoals
in docs/toegang.md (Blueprints > Import) en kijkt na dat elke rol precies de rechten uit het
bestand heeft (een naam die deze Authentik-versie niet kent, laat de import falen). Met een
token van het serviceaccount `vaultx-serviceaccount` (enkel de rol VaultX) leest het daarna de
kaarten op Toegang en de opruimlijst zonder ontbrekende rechten, zet het iemand in een groep en
weer eruit (Teams naar Authentik) en past het een app aan (SSO-beheer). Een herstellink lukt pas
met de rol "VaultX herstellink" erbij. Geen NPM of database nodig.

```bash
cd backend
python ../e2e/authentik_rechten_e2e.py --authentik http://localhost:9000 --authentik-token <beheertoken>
```

# End-to-end test: iemand uitnodigen via Authentik

`authentik_invite_e2e.py` importeert de blueprint `deploy/authentik/vaultx-uitnodiging.yaml` (de
inschrijvingsflow) zoals in docs/teams-authentik.md en start VaultX met een serviceaccount dat enkel de
rechten van de rol "VaultX uitnodigen" heeft. Zonder groep van het team maakt VaultX geen uitnodiging;
met de groep erbij wel, en het token van de link staat in geen lijst of auditregel. Chromium opent de
link: e-mail en naam staan al ingevuld, na het inschrijven zit de nieuwe gebruiker in de groep van het
team en is de uitnodiging weg; dezelfde link een tweede keer weigert Authentik. Daarna een uitnodiging
intrekken en de blueprint met Nederlandse teksten uit VaultX importeren. Nodig: een database
(`VAULTX_DATABASE_URL`) en Playwright met Chromium, geen NPM.

```bash
cd backend
python ../e2e/authentik_invite_e2e.py --authentik http://localhost:9000 --authentik-token <beheertoken>
```

# End-to-end test met de officiële Bitwarden CLI

`bitwarden_e2e.py` start zelf een nep-Authentik (OIDC) en de VaultX-backend met
een zelfondertekend TLS-certificaat (de clients weigeren `http://`). Het
activeert een kluis met exact de browsercode van de webinterface
(`frontend/src/vault/crypto.ts`, via Node) en doet daarna met `bw`: login, sync,
map en items aanmaken, wijzigen, lock/unlock, prullenbak, terugzetten en
definitief verwijderen. Daarna vervangt de code van de webkluis de sleutel van de
kluis (`frontend/src/vault/keyRotation.ts` via `e2e/vault_rotate.mts`, met
`e2e/ts_resolve.mjs` voor de imports zonder extensie): `bw` is afgemeld en leest na
een nieuwe login dezelfde items, mappen en bijlagen, met dezelfde vingerafdrukzin
(backlog 217). Tot slot wordt de gebruiker gedeactiveerd en moeten sync en login
falen. CI draait dit met CLI 2026.11.1.

```bash
npm install -g --ignore-scripts @bitwarden/cli@2026.11.1   # of BW=/pad/naar/bw
cd backend
VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
  python ../e2e/bitwarden_e2e.py
# E2E_SERVER_LOG=info toont elke request; handig om te zien welke endpoints een nieuwe client verwacht.
```

Vereist Node 22 of nieuwer en een lege database.

# End-to-end test fase 5: automatische login met echte Authentik

`autologin_e2e.py` test de automatische login. Het maakt in Authentik een
serviceaccount met enkel de rechten uit docs/autologin.md, groepen en drie
gebruikers, start VaultX met dat token en richt via de VaultX-API de login in:
provider, applicatie en groepsbinding in Authentik. De test speelt zelf de app:
een kleine OIDC-client op localhost die de instellingen uit VaultX krijgt,
bezoekers zonder sessie meteen naar Authentik stuurt en het ID-token
controleert. Met `--browser`: carol meldt zich eerst bij Authentik aan en zit
daarna meteen in de app (geen aanmeldstap), alice komt via de
Authentik-aanmelding binnen, eve wordt geweigerd. Daarna weghalen.

```bash
cd backend
VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
  python ../e2e/autologin_e2e.py --authentik http://localhost:9000 --authentik-token <beheertoken> --browser
```

# End-to-end test fase 6: app publiceren

`publish_e2e.py` gebruikt dezelfde opstelling als `authentik_npm_e2e.py`, maar
NPM moet ook https aanbieden (in CI op 8443: `--https-port 8443`). Het zet in NPM enkel een self-signed
wildcardcertificaat `*.vaultx-pub-e2e.test`; de hosts maakt VaultX zelf aan.
Het test: certificaten zonder sleutels opvragen, een app publiceren over https
met Authentik, thema en headers (met `--browser`: alice komt binnen en ziet het
thema, eve wordt geweigerd), een app zonder Authentik over http (thema en
headers in het antwoord), hetzelfde domein opnieuw (geweigerd), een outpost die
niet antwoordt (nieuwe host en Authentik-objecten weer weg) en depubliceren.

```bash
docker run -d --name npm -p 81:81 -p 8080:80 -p 8443:443 \
  -v npmdata:/data -v npmle:/etc/letsencrypt docker.io/jc21/nginx-proxy-manager:2.16.0
cd backend
VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
  python ../e2e/publish_e2e.py http://localhost:81 admin@example.com een-lang-wachtwoord \
  --authentik http://localhost:9000 --authentik-token <beheertoken> --http-port 8080 --https-port 8443 --browser
```

# End-to-end test fase 7: notities in de browser

`notes_e2e.py` start een nep-Authentik, de backend en de gebouwde webinterface
(`vite preview`, met de backend erachter) en doorloopt in Chromium: kluis
activeren, ontgrendelen (fout en juist wachtwoord), voorbeeldnotities met
wikilinks, een catalogus-link, callout, taken en een geheim, `[[`-suggesties,
hernoemen met links bijwerken, zoeken op tag, grafiek, import, versies,
prullenbak en vergrendelen. Daarna kijkt het in PostgreSQL dat er nergens klare
tekst staat. Tot slot publiceert het twee notities (plugin `notities-publiceren`) en opent het de
pagina's in een browser zonder login: afbeeldingen, diagram en wiskunde staan erop, links naar andere
notities zijn gewone tekst, het geheim en de bijlage niet; *Niet meer publiceren* haalt een pagina weg.

```bash
cd frontend && npm ci && npm run build && cd ..
pip install playwright && playwright install chromium
VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
  python e2e/notes_e2e.py ./notes-shots    # map voor screenshots is optioneel
```

# End-to-end test fase 10: links in de browser

`links_e2e.py` zet een nagebootste Linkwarden-database (in een eigen schema) met
archiefbestanden klaar en importeert die met `python -m app.cli import-linkwarden`,
importeert daarna een Linkwarden-export via de webinterface en controleert in Chromium:
collectieboom, filteren op collectie, tag en vastgepind, zoeken in de gearchiveerde tekst,
de gesaneerde leesbare versie, de screenshot, de sandbox op de volledige pagina, een
collectie en link toevoegen, vastpinnen, bewerken en tags samenvoegen.

```bash
VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
  python e2e/links_e2e.py ./notes-shots/links
```

# Meteen ingelogd via Authentik (echte Authentik, Chromium)

`sso_e2e.py` maakt in Authentik (met het beheertoken) een OAuth2/OpenID-provider
en applicatie voor VaultX zelf en start de backend met de gebouwde
webinterface. Het controleert: zonder Authentik-sessie een stille poging
(`prompt=none`) en dan de loginpagina (geen lus, geen mislukte login in de
auditlog); aangemeld bij Authentik meteen binnen zonder klik en zonder
aanmeldstap; `/login?lokaal=1` stuurt nooit door; met de gewone login uit meteen
naar het aanmelden bij Authentik; en met Authentik onbereikbaar werkt de
loginpagina nog.

```bash
cd frontend && npm ci && npm run build && cd ..
VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
  python e2e/sso_e2e.py --authentik http://localhost:9000 --authentik-token <beheertoken> ./sso-shots
```

# Kluis openen met Authentik (VaultX Invuller, echte Authentik)

`device_unlock_e2e.py` geeft een Authentik-gebruiker een authenticator-app
(via `docker exec` in de container van de Authentik-server, `--ak-container`,
standaard `ak-server`), meldt die met MFA aan bij VaultX en stelt de extensie
in. Het controleert: na het ontgrendelen met het master password registreert
de extensie zich; zelf vergrendeld blijft dicht; na het slot van 12 uur en
zonder VaultX-sessie opent de extensie de kluis stil via Authentik en vult in;
zonder MFA weigert VaultX en zegt de extensie waarom; een ingetrokken apparaat
vraagt het master password; en met Authentik gestopt werkt het master password
gewoon. Het script stopt en start de Authentik-server zelf.

```bash
cd backend && VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
  python ../e2e/device_unlock_e2e.py --authentik http://localhost:9000 --authentik-token <beheertoken> ../du-shots
```

# End-to-end test: Over & updates en crashrapporten

`about_e2e.py` start de backend met een nagebootste zelfupdate (een eigen statusmap met
`status.json` en `update.log`) en controleert in Chromium op *Beheer > Over & updates*: de
samenvatting van versies, de live uitvoer van een lopende update, de uitleg voor ClusterForge,
de twee steunknoppen, en de plugin `crashrapporten`: aanzetten, een fout in de browser die als
rapport binnenkomt, de link naar GitHub met een ingevuld bugrapport, exporteren, wissen en
uitzetten. Elke stap gaat ook door axe (toegankelijkheid).

```bash
cd frontend && npm ci && npm run build && cd ..
VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
  python e2e/about_e2e.py ./about-shots    # map voor screenshots is optioneel
```
