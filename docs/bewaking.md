# Bewaking van de apps achter NPM

VaultX houdt zelf in het oog of je apps bereikbaar zijn en of de Authentik-bescherming die VaultX
zette er nog staat. Wat misloopt, staat bovenaan het **dashboard**, met een link naar de app.

## Bereikbaarheid per proxy host

Elke 15 minuten (`VAULTX_APP_CHECK_INTERVAL_MINUTES`, 0 = uit) vraagt VaultX elke actieve proxy
host met een app op, via NPM, zoals een bezoeker zonder sessie (dezelfde controle als na
*Beschermen met Authentik*). Het oordeel:

| Oordeel | Wanneer | Op het dashboard |
|---|---|---|
| niet bereikbaar | time-out of verbinding geweigerd | na 2 controles op rij |
| onderhoud | 503 met Retry-After: een onderhoudspagina (*Onderhoud…* in NPM beheren, of van de app zelf) | niets |
| 5xx | een andere 5xx: nginx bereikt de app of de Authentik-outpost niet | na 2 controles op rij |
| bescherming werkt niet | VaultX zette Authentik voor de host, maar een bezoeker zonder sessie wordt niet naar Authentik gestuurd | meteen |
| in orde | al de rest | niets |

De laatste controle staat ook per host op de pagina van de app in de catalogus. Elke wissel (in
orde naar stuk en terug) komt in de auditlog als `app.health`. Met meerdere nodes controleert er
per ronde maar één node elke host.

VaultX vraagt NPM op het adres van de koppeling (of het *Controleadres van NPM* op de koppeling),
dus de controle zegt of NPM de app bereikt, niet of je internetverbinding werkt.

## Drift: bescherming weg buiten VaultX

Zette VaultX Authentik voor een host (*Beschermen met Authentik*, of de SSO-migratie via
forward-auth), en ziet de NPM-sync daarna geen forward-auth meer op die host, dan toont het
dashboard "de Authentik-bescherming van VaultX staat niet meer in NPM". Iemand paste de host dan
aan in NPM zelf, of zette een oude config terug.

Oplossen:

- hoort Authentik ervoor: bescherm de host opnieuw (catalogus > de app > *Beschermen met Authentik*);
- hoort hij bewust zonder Authentik: *SSO-migratie* > de app > *SSO terugdraaien…*. VaultX legt
  dat dan vast in het NPM-journaal (er verandert niets in NPM) en de waarschuwing verdwijnt.

## Certificaten

Bij elke NPM-sync leest VaultX ook het certificaat van elke proxy host, met de
vervaldatum. Die staat in de catalogus bij de host (rood vanaf 14 dagen voor het
verloopt).

Het dashboard waarschuwt voor elk certificaat dat **binnen 14 dagen verloopt of
al verlopen is** en dat nog op een actieve host staat, met de hosts erbij en een
link naar **NPM beheren → Certificaten**. Eén waarschuwing per certificaat, ook
als een wildcard op tien hosts staat. Ongebruikte certificaten geven geen
waarschuwing.

NPM vernieuwt Let's Encrypt-certificaten zelf, zo'n 30 dagen voor ze verlopen.
Een Let's Encrypt-certificaat op het dashboard werd dus niet vernieuwd: meestal
komt poort 80 niet bij NPM uit, of de DNS-provider weigert (DNS-challenge).
Vernieuw het via **NPM beheren → Certificaten → Vernieuwen** en lees de
foutmelding. Een eigen certificaat vervang je met **Nieuw bestand**.

Na het vernieuwen verdwijnt de waarschuwing bij de volgende sync (of meteen met
**Nu opnieuw uitlezen** op de koppeling).

## Authentik: mislukte logins en geweigerde toegang

Beheerders zien op het dashboard de kaart **Authentik: mislukte logins en
geweigerde toegang**, voor de laatste 24 uur of 7 dagen. VaultX leest daarvoor
live de events-API van Authentik (`/api/v3/events/events/`) en bewaart niets:

- **Mislukte logins per gebruiker** (`login_failed`), met de IP-adressen. Bij een
  onbekende gebruiker staat de ingetikte naam er.
- **Geweigerde toegang per app** (`policy_execution` met `passing: false`), met de
  gebruikers. Authentik schrijft dat enkel voor een policy met **Execution
  logging** aan (Customization → Policies → bewerken). Een binding op een groep
  of gebruiker zonder policy logt Authentik niet: wie daardoor geweigerd wordt,
  zie je hier niet.
- **Geopend per app** (`authorize_application`), ter vergelijking.
- De laatste 30 mislukte logins, weigeringen en verdachte verzoeken
  (`suspicious_request`).

Per soort telt VaultX de laatste 200 gebeurtenissen; zijn het er meer in de
gekozen periode, dan zegt de kaart dat. Het Authentik-token heeft daarvoor
`view_event` nodig. Ligt Authentik plat, dan zegt de kaart dat en blijft de rest
van het dashboard werken.

API: `GET /api/v1/authentik-events?hours=24` (1 tot 168, enkel beheerders).

## Na een update: `doctor`

Eén commando op een node (bij ClusterForge op elke node, als root) zegt of VaultX gezond draait.
Het wijzigt niets:

```bash
set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend && \
  /opt/vaultx/venv/bin/python -m app.cli doctor
```

```text
OK      database      Bereikbaar
OK      migraties     Schema op de nieuwste migratie (0025)
OK      instellingen  Geen testinstellingen actief
OK      authentik     API bereikbaar, token geldig, 2 outpost(s)
OK      npm NPM       http://192.168.10.x:81 aangemeld (NPM 2.16.0)
```

- **migraties LET OP**: de database is al nieuwer dan de code van deze node. Normaal tijdens een
  rollende update (een andere node is al bijgewerkt); werk deze node ook bij.
- **migraties FOUT**: de code is nieuwer dan het schema. ClusterForge voert de migraties uit bij een
  update; staat het er toch, dan liep die stap niet (zie het ClusterForge-log).
- **npm ... Wachtwoord niet te ontsleutelen**: deze node heeft een andere `VAULTX_SECRET_KEY` dan
  de node waarop de koppeling gemaakt werd. Zet op elke node dezelfde sleutel.
- **databasegrootte** (INFO): hoe groot de database is en de vijf grootste tabellen, met hun indexen,
  bv. `1,8 GB in totaal. Grootste tabellen: link_archives (kopieën en archieven van Links) 1,5 GB waarvan
  pdf 900,0 MB, volledige pagina 450,0 MB, ...`. Zo zie je waar de ruimte en de nachtelijke dump naartoe
  gaan (een Linkwarden-import met `--files` neemt alle archieven mee). Nooit een waarschuwing of fout.
- **pakketten**: kloppen de Python-pakketten in de venv van deze node met `backend/requirements.txt`?
  Na een update met nieuwe versies (preflight: `pip_install: true`) moet elke node
  `pip install -r backend/requirements.txt` doen. **OK**: hoeveel pakketten kloppen. **LET OP**: welke
  pakketten ontbreken of een andere versie hebben (bv. `fastapi 0.149.0 (nodig >=0.166.0,<0.167)`), met
  het `pip`-commando voor die venv en `systemctl restart cf-vaultx`. **INFO**: geen `requirements.txt`
  naast de code. Nooit een fout: een node met oudere versies draait meestal gewoon (en ontbreekt een
  pakket, dan start VaultX niet en draait ook `doctor` niet: zie
  [clusterforge.md](clusterforge.md#wanneer-wat)).
- **geheime-sleutel**: gaat alles open wat VaultX zelf met `VAULTX_SECRET_KEY` versleutelde? Dat zijn
  de waarden in *Integraties*, de wachtwoorden van NPM-koppelingen, de client secrets van automatische
  login, het bindwachtwoord van de LDAP-outpost, de authenticator-apps van kluizen en van VaultX-logins
  en de API-sleutels van kluizen. **OK**: hoeveel er opengaan. **LET OP**: per soort hoeveel niet
  opengaan en wat je dan doet; de sleutel is veranderd (een terugzetting met een andere env-file, een
  nieuwe sleutel) of verschilt tussen de nodes. Zet eerst overal dezelfde, oude sleutel terug als je
  die nog hebt; anders vul je opnieuw in wat de melding noemt
  ([backup.md](backup.md#een-andere-vaultx_secret_key)). **INFO**: nog niets om na te kijken. Nooit
  een fout: de kluizen, sessies en het aanmelden met e-mail en master password werken gewoon.
- **authentik FOUT**: token verlopen of ingetrokken, of Authentik onbereikbaar
  (zie [runbook-authentik-plat.md](runbook-authentik-plat.md)). Het token mag in de omgeving of in
  *Integraties > Authentik-API* staan; ook `doctor` op de commandolijn leest Integraties.
- **authentik-provider LET OP**: de OAuth2-provider van VaultX in Authentik (gevonden op
  `VAULTX_OIDC_CLIENT_ID`) mist iets waardoor inloggen via Authentik faalt: de redirect-URI
  `<adres>/auth/callback` van `VAULTX_PUBLIC_URL` of van een adres in `VAULTX_EXTRA_ORIGINS`
  (Authorization, zoals Authentik vergelijkt: strict letterlijk, regex als volledige match), een
  scope van `VAULTX_OIDC_SCOPES` (zonder `email` geen kluis, zonder `profile` geen groepen), de
  signing key (VaultX weigert HS256), *Include claims in id_token* of grant type
  `authorization_code`. Lokaal inloggen werkt intussen gewoon. **authentik-provider INFO**: de
  e-mailmapping geeft `email_verified: false` (de standaard van Authentik; zie
  [authentik.md](authentik.md#provider-applications--providers--oauth2openid-provider)), er is geen
  Logout-redirect-URI `<adres>/login?logged_out=1` of geen back-channel logout, of het API-token mag
  de provider of de scope-mappings niet lezen. Nooit een fout.
- **ldap** (enkel met de plugin *LDAP-outpost* aan): kan VaultX aanmelden via de LDAP-outpost van
  Authentik (tab **Authentik (LDAP)** bij het inloggen)? **OK**: het bind-account van de outpost op de
  SSO-migratiepagina bindt en ziet gebruikers (met `VAULTX_LDAP_URL` en zonder bind-account: de
  outpost antwoordt), en Authentik ziet een draaiende instantie van de outpost, met hostnaam en
  versie. **LET OP**: de outpost antwoordt niet, de bind wordt geweigerd, het bind-account ziet
  niemand (dan lukt aanmelden met een e-mailadres niet, met de gebruikersnaam wel), het
  bindwachtwoord is niet te ontsleutelen (`VAULTX_SECRET_KEY` gewijzigd?), `VAULTX_LDAP_URL` is
  ongeldig, of Authentik ziet geen draaiende instantie, hoort al meer dan 10 minuten niets of kent de
  outpost niet meer. Wat je dan doet: [runbook-ldap-login.md](runbook-ldap-login.md). **INFO**:
  LDAP-login staat uit of wordt niet gebruikt (nog geen geteste outpost), geen bind-account (enkel
  aanmelden met de gebruikersnaam), `ldap://` zonder TLS, een certificaat dat niet gecontroleerd
  wordt, een oudere outpost dan Authentik (zet het image op de versie van Authentik), of geen
  API-token. Nooit een fout: inloggen via Authentik en met e-mail en master password werkt ook als
  de outpost plat ligt. De controle duurt hoogstens 15 seconden.
- **outposts** (met een Authentik-API-token): elke outpost van Authentik (proxy, LDAP, RADIUS, RAC, ook
  de ingebouwde), één regel per outpost. **OK**: het aantal instanties dat zich de laatste 10 minuten
  meldde, met hostnaam en versie. **LET OP**: Authentik ziet geen draaiende instantie terwijl er
  providers aan de outpost hangen (de container draait niet, of bereikt Authentik niet: `AUTHENTIK_HOST`,
  token), een of alle instanties meldden zich meer dan 10 minuten niet, of een instantie draait een
  andere versie dan Authentik verwacht (zet het image van de outpost op die versie, bv. `docker compose
  pull` en `up -d`). **INFO**: een outpost zonder providers en zonder instantie (niet in gebruik), geen
  API-token, of het token mag de outposts niet lezen (`authentik_outposts.view_outpost`). Nooit een
  fout: aanmelden met e-mail en master password werkt ook als een outpost plat ligt. Hoogstens 15
  seconden. Meldingen via ntfy over outposts komen van ClusterForge, niet van VaultX.
- **bitwarden INFO**: Bitwarden-apps die de laatste 30 dagen synchroniseerden met een oudere versie
  dan CI test (`BITWARDEN_TESTED`), met naam, soort, versie en eigenaar, bv. `chrome (Chrome-extensie
  2026.5.0, van jonas@…)`. Ze werken meestal nog; werk ze bij. Afgemelde toestellen en VaultX' eigen
  clients (VaultX Sync, Invuller) tellen niet mee.
- **bitwarden-sso** (enkel met de plugin *Bitwarden-apps via Authentik* aan): **OK** zegt hoeveel
  actieve accounts met kluis aan een Authentik-account hangen en dus via Authentik kunnen aanmelden
  in de Bitwarden-apps, hoeveel apps dat al deden, en welke server-URL en SSO-identificatie je in de
  apps gebruikt. **INFO**: nog geen enkel account is gekoppeld (gebruikersmenu > *Authentik-accounts*).
  **LET OP**: `VAULTX_PUBLIC_URL` is geen https; de apps willen https. Nooit een fout: inloggen met
  e-mail en master password werkt altijd (zie [bitwarden.md](bitwarden.md#inloggen-via-authentik-plugin-bitwarden-sso)).
- **nodes LET OP**: niet elke node draait dezelfde commit, bv. `vaultx-1 en vaultx-2: 4f2c9e1;
  vaultx-3: 8da8021`. Elke service meldt zich bij het opstarten en daarna om de 5 minuten in de
  database (hostnaam, commit, versie); een node telt mee als hij zich de laatste 15 minuten meldde.
  Tijdens een rollende update is dit even normaal; blijft het staan, pas de update dan toe op die
  node of herstart `cf-vaultx.service` daar. Een tweede **LET OP** zegt dat de service op *deze*
  node nog een oudere commit draait dan de code op schijf: de service herstartte niet na de update.
  **nodes INFO**: een node die zich al meer dan 15 minuten niet meldt (gestopt of verwijderd); na
  7 dagen verdwijnt hij uit de lijst. Het dashboard toont dezelfde waarschuwing aan beheerders.
- **klok**: loopt de klok van elke node gelijk met die van de database? Elke node meet het bij zijn
  melding om de 5 minuten (en de node die `doctor` draait, meet opnieuw); de kolom *Klok* in de tabel
  *Nodes* op *Systeemstatus* toont het verschil per node (`+0,2 s` = voor). **OK**: het grootste
  verschil. **LET OP** vanaf 5 seconden, met per node het verschil: codes van tweestapsverificatie
  gelden 30 seconden, dus vanaf 30 s mislukken ze (en aanmeldingen van de Bitwarden-apps) op die
  node alleen, wat via het VIP aanvoelt als "soms lukt het niet". Zet tijdsynchronisatie aan: in een
  LXC-container komt de klok van de Proxmox-host (`chronyc tracking` op die host), op een VM of server
  moet `timedatectl status` *System clock synchronized: yes* tonen (anders `timedatectl set-ntp true`
  of chrony). Wijken alle nodes evenveel af, dan loopt de klok van de databaseserver zelf fout. Het
  dashboard toont dezelfde waarschuwing aan beheerders; via ntfy meldt ClusterForge het (infra), niet
  VaultX. **INFO**: nog geen meting. Nooit een fout.
- **passkeys** (backlog 271): werken beveiligingssleutels en passkeys (WebAuthn) op het adres van VaultX?
  Ze hangen aan een domeinnaam, de *rp-id*: `VAULTX_WEBAUTHN_RP_ID` of anders de host van
  `VAULTX_PUBLIC_URL`. **OK**: aan welke naam ze hangen, op welke adressen ze werken en hoeveel er zijn
  (voor het VaultX-login, voor de kluis, om de kluis te ontgrendelen). Verander je die naam, dan moet
  iedereen ze opnieuw registreren. **LET OP** met wat je doet: `VAULTX_PUBLIC_URL` is geen https
  (browsers geven sleutels enkel over https of op localhost), de rp-id past niet bij het adres (laat
  `VAULTX_WEBAUTHN_RP_ID` leeg, of zet er de host of een hoger domein van in), de rp-id heeft geen punt
  (browsers weigeren zo'n naam), of er zijn sleutels terwijl VaultX enkel een IP-adres heeft.
  **INFO**: VaultX heeft enkel een IP-adres (dan loopt de tweede stap via de authenticator-app of de
  herstelcode), en per extra adres uit `VAULTX_EXTRA_ORIGINS` waar ze niet werken: een IP-adres zoals
  het LAN-adres van het VIP, een ander domein of geen https. Nooit een fout. Welke soorten er zijn:
  [passkeys.md](passkeys.md).
- **achtergrondtaken** (backlog 279): lopen de achtergrondtaken? Elke node draait ze zelf (NPM-sync,
  bewaking van de apps en de LDAP-outpost, tijdelijke toegang, SSO-plugins, ntfy, verloop, config-export,
  media-sync, RSS-feeds, leesbare kopieën, linkcontrole, auditlog opruimen, controle van de auditketen,
  prullenbak, sleutelrotaties) en meldt na elke ronde wanneer ze liep, hoe lang en of ze lukte. **OK**: hoeveel
  taken op tijd liepen, nog niet aan de beurt waren na het starten of uit staan (plugin of instelling, bv.
  `VAULTX_NPM_SYNC_INTERVAL_MINUTES=0` of ntfy niet ingesteld). **LET OP** per taak die 3 rondes plus 15
  minuten niet meer liep (of nog nooit, terwijl een node al zo lang draait), die op een actieve node vastzit
  terwijl een andere node ze wel draait (herstart dan `cf-vaultx.service` op die node), of die 3 keer na
  elkaar mislukte. Van een fout bewaart VaultX enkel de soort (bv. `TimeoutError`); de uitleg staat in de log
  van de node (`journalctl -u cf-vaultx.service`). **INFO** zolang migratie 0081 niet gedraaid is. Nooit een
  fout.
- **live-sync LET OP**: een WebSocket-handshake via `VAULTX_PUBLIC_URL` naar `/notifications/hub`
  komt niet aan bij VaultX, bv. `een 404 in plaats van de hub`. Dan krijgen de Bitwarden-apps geen
  live sync en staat in de log van VaultX `GET /notifications/hub 404`: een proxy onderweg liet de
  upgrade vallen. De melding zegt waar: in NPM (zie de melding **npm … websockets**) of, als NPM
  goed staat, in de nginx op de nodes (`location /notifications/` met `Upgrade` en `Connection`,
  zoals `deploy/debian/nginx-vaultx.conf`). Ook een doorsturing (forward-auth) of een weigering
  vóór VaultX (access list) geeft LET OP. De proef stuurt geen token mee; VaultX weigert hem met
  401 en de header `X-VaultX-Hub`, en daaraan ziet de proef dat hij tot bij de hub kwam.
  **live-sync INFO**: deze node bereikt de publieke URL zelf niet (DNS, firewall); niets aan de
  hand voor de apps, enkel geen proef.
- **npm … websockets LET OP**: de proxy host van VaultX in NPM geeft de WebSocket-upgrade niet door
  naar `/notifications/hub`: *Websockets Support* staat uit, of een eigen `location /` in *Advanced*
  zet zelf `proxy_set_header` (bv. voor een CSS-thema met `sub_filter`) en erft daardoor de
  websocket-regels van NPM niet. De melding geeft een `location /notifications/hub` om in Advanced
  te plakken. Op *Systeemstatus* staat bij die melding **Herstellen…** (plugins Systeemstatus en NPM,
  enkel instantiebeheerders, de koppeling moet *VaultX mag wijzigen* hebben): VaultX toont eerst wat
  het in NPM verandert en voert het dan uit via NPM beheren, met controle, journaal en terugzetten.
  Volstaat de schakelaar, dan zet het *Websockets Support* aan; anders zet het in Advanced het blok
  `vaultx:websockets` (`location ^~ /notifications/hub` met `Upgrade` en `Connection`). De rest van
  Advanced, zoals het thema en de headers, blijft staan.
- **proxy LET OP**: wat vóór VaultX staat (NPM, de nginx op de nodes), gezien via
  `VAULTX_PUBLIC_URL` zoals een browser. *VaultX ziet verzoeken als http, niet https*: de nginx op de
  nodes gelooft `X-Forwarded-Proto` van NPM niet. Zet het IP van NPM in
  `/etc/vaultx/nginx-realip.conf` (`set_real_ip_from`) of, met de nginx-template van ClusterForge, de
  map `$vaultx_proto` en `proxy_set_header X-Forwarded-Proto $vaultx_proto` zoals
  `deploy/debian/nginx-vaultx.conf` (#84). *Geen Content-Security-Policy*: de browser beschermt de
  webkluis niet tegen ingevoegde scripts. *Een CSP staat geen WebAssembly toe*: een account met
  Argon2id ontgrendelt de webkluis niet (vaak een tweede CSP uit Advanced in NPM).
  **proxy INFO**: meer dan één CSP (de browser past ze allemaal toe; laat ze enkel op de nodes), de
  CSP meldt geblokkeerde inhoud niet aan VaultX (`report-uri`/`report-to` of de header
  `Reporting-Endpoints` ontbreekt, #119), geen HSTS over https (NPM, tab SSL, *HSTS Enabled*), of
  deze node bereikt de publieke URL niet. `proto` in `/health` zegt welk schema VaultX ziet.

Elke `FOUT` geeft exitcode 1, dus een script kan erop stoppen. Geheimen (wachtwoorden, tokens)
komen nooit in de uitvoer.

**Eén controle draaien** (voor een timer, een monitor of ClusterForge): `doctor --only media-sync`,
of meerdere met komma's of een herhaalde `--only` (`--only npm,authentik`). Namen: `database`,
`migraties`, `databasegrootte`, `instellingen`, `pakketten`, `geheime-sleutel`, `authentik`, `authentik-provider`, `ldap`, `outposts`, `npm` (alle koppelingen), `live-sync`, `proxy`, `api-sleutels`,
`audit`, `plugins`, `media-sync`, `ntfy`, `push`, `bitwarden`, `bitwarden-sso`, `nodes`, `klok`, `passkeys`, `achtergrondtaken`; dezelfde als `x-vaultx-checks` in het contract. De exitcode telt dan enkel die
controles, behalve een onbereikbare database (die staat er altijd bij). Een onbekende naam geeft
exitcode 2. Via de API: `GET /api/v1/health/details?only=media-sync` (onbekend: 422).

### In de webinterface: *Systeemstatus*

Menu **Systeemstatus** (plugin `systeemstatus`, enkel instantiebeheerders, backlog 150) toont
dezelfde controles als `doctor`, met wat aandacht vraagt bovenaan, en **Opnieuw controleren**. Daaronder
de **nodes**: per node de commit, de versie, wanneer de service startte en wanneer hij zich laatst
meldde. Een node met een andere commit dan de rest krijgt *andere commit*; een node die zich een
kwartier niet meldde *meldt zich niet meer*. Geen SSH nodig.

De controles draait de node die het verzoek krijgt (achter het VIP de actieve); controles van de code
op schijf, zoals `migraties`, gelden dus voor die node. De nodes-tabel komt uit de database en toont
alle nodes. De pagina gebruikt `GET /api/v1/system/checks` (zoals `/api/v1/health/details`, maar
altijd `200`, ook met een fout, en los van de plugin Dashboard-API) en `GET /api/v1/system/nodes`.

**Achtergrondtaken** (backlog 279). Onder de nodes staat per achtergrondtaak (NPM-sync, RSS-feeds,
linkcontrole, ntfy, ...) en per node wanneer de laatste ronde liep, hoe lang ze duurde en of ze lukte, met
de stand van de taak: *op tijd*, *nog niet aan de beurt* (net gestart), *te laat* (3 rondes plus 15 minuten
niets), *mislukt* (3 keer na elkaar) of *uit* (plugin of instelling). Een node waar een taak vastzit
terwijl een andere node ze wel draait, krijgt *loopt hier niet meer*. Elke node draait alle taken zelf;
wat maar één keer mag gebeuren (een feed ophalen, een koppeling synchroniseren), claimt de taak in de
database, dus *op tijd* op elke node is normaal. Van een fout toont VaultX enkel de soort (bv.
`TimeoutError`); de uitleg staat in de log van die node. API: `GET /api/v1/system/jobs`. `doctor` zegt
hetzelfde in de controle `achtergrondtaken`.

**Nieuw in deze versie** (backlog 183). Na een update via ClusterForge staat bovenaan *Systeemstatus*
welke PR's er bij kwamen sinds de vorige versie die deze VaultX draaide: per PR het nummer (link naar
GitHub), wat het is, de migratie en de kolom *Bij de update* uit `CHANGELOG.md`, met *Te doen* of
*Goed om te weten* zoals de preflight. Het dashboard toont een melding voor beheerders (*VaultX is
bijgewerkt: …*) tot je **Gezien** kiest; dat geldt per beheerder. Daarna blijft de laatste update onderaan
*Systeemstatus* te bekijken. Hoe het werkt: elke node kijkt bij het opstarten (en bij elke melding van de
nodes, om de 5 minuten) of de `CHANGELOG.md` naast zijn code PR's bevat die VaultX nog niet kende. Een
node die tijdens een uitrol nog de oude code draait, voegt niets toe; nodes die tegelijk starten maken
samen één update. De eerste start met deze functie is het vertrekpunt: pas de update daarna toont iets.
Nooit via ntfy (een update is geen probleem, en ClusterForge meldt zelf wat het uitrolt). API:
`GET /api/v1/system/releases` en `POST /api/v1/system/releases/seen`.

**Nieuwere versie** (plugin `updates`, backlog 184, **standaard uit**). Aan, vraagt VaultX aan GitHub
welke commit er op `main` staat zodra een beheerder *Systeemstatus* opent, en leest de `CHANGELOG.md` van
die commit: welke PR's er bij komen tegenover de code die hier draait, met hun migratie en *Bij de update*,
en de volledige commit om in ClusterForge te zetten (*cluster > Wijzigen > Versie van VaultX*, met
**Kopiëren**). Het antwoord blijft een uur onthouden per node; **Opnieuw kijken** vraagt het meteen
opnieuw (hoogstens één keer per minuut). GitHub plat, traag (5 s) of de limiet van 60 vragen per uur op:
*niet nagekeken*, nooit een fout. VaultX stuurt niets mee: twee GET's zonder token, versie of gebruikers.
Een eigen fork: `VAULTX_UPDATES_REPO` (bv. `jij/vaultx`) en `VAULTX_UPDATES_BRANCH`. API:
`GET /api/v1/system/updates` (`?vernieuwen=true` om niet uit de cache te lezen).

Daaronder (backlog 270) **Authentik en Nginx Proxy Manager**: per onderdeel de versie die draait, de
nieuwste en of je achterloopt (*nieuwer*, *actueel*, *onbekend*), met een link naar de release-notes.

- **Authentik** zegt het zelf: VaultX vraagt `GET /api/v3/admin/version/` met zijn token. Kijkt Authentik
  zelf niet naar updates (`AUTHENTIK_DISABLE_UPDATE_CHECK`), dan neemt VaultX de laatste release van
  `goauthentik/authentik` op GitHub. De link gaat naar de release-notes van die jaar.maand, met wat je
  bij de update moet doen.
- **NPM**: per NPM-koppeling `GET /api/` (zonder aanmelden) voor de versie die draait; de nieuwste is de
  laatste release van `NginxProxyManager/nginx-proxy-manager` op GitHub, één vraag voor alle koppelingen.
- Voorlopige versies tellen niet (GitHub geeft bij *latest* enkel gewone releases). Draait er al iets
  nieuwers dan de laatste release, dan staat er *actueel*.
- VaultX werkt Authentik en NPM **niet** bij: dat doe je waar ze draaien (bv. hun container of
  ClusterForge), na de release-notes. Authentik, NPM of GitHub plat: *onbekend*, met de reden, nooit een
  fout. Hetzelfde uur in de cache en dezelfde knop *Opnieuw kijken*. API:
  `GET /api/v1/system/updates/components`.

### Voor ClusterForge: `--json` en `/api/v1/health/details`

`doctor --json` en `GET /api/v1/health/details` geven hetzelfde object:

```json
{
  "status": "warn",
  "ready": true,
  "version": "0.7.0",
  "node": "vaultx2",
  "migrations": {"expected": ["0027"]},
  "counts": {"ok": 4, "warn": 1, "fail": 0, "info": 0},
  "findings": [
    {"check": "database", "level": "ok", "message": "Bereikbaar"},
    {"check": "instellingen", "level": "warn", "message": "..."}
  ]
}
```

- `status`: `ok`, `warn` of `fail` (het ergste niveau). `ready`: geen enkele `fail`; enkel daarop
  beslissen, waarschuwingen (bv. een ongebruikte API-sleutel) houden een update niet tegen.
- Het endpoint vraagt een API-sleutel van een **instantiebeheerder** (`Authorization: Bearer
  vxk_...`, aan te maken op je gebruikerspagina) of de gewone login, en antwoordt `200` als `ready`
  waar is, anders `503`. Vraag het per node op het eigen IP, niet via de VIP:

```bash
curl -fsS -H "Authorization: Bearer $VAULTX_DOCTOR_KEY" http://192.168.1.157/api/v1/health/details
```

`curl -f` stopt dan met een fout zodra een node niet in orde is. Elke oproep praat met Authentik en
elke NPM-koppeling; vraag het dus na een update op, niet elke paar seconden (daarvoor is
`/health/ready`).

#### Contract (JSON-schema's)

De vorm van deze uitvoer ligt vast in de repo, zodat een ClusterForge-taak niet stil breekt:

- [contract/doctor-report.schema.json](contract/doctor-report.schema.json): `doctor --json`,
  `verify-backup --json` en `GET /api/v1/health/details`;
- [contract/health-ready.schema.json](contract/health-ready.schema.json): `GET /health/ready`.

`backend/tests/test_contract.py` controleert in CI dat de echte uitvoer (ook bij fouten, 503 en
ontbrekende instellingen) aan die schema's voldoet. Velden kunnen erbij komen; bestaande velden
veranderen niet zonder dat het schema mee verandert. Beslis in een taak op `ready`, `status`,
`counts` en `findings[].check`/`level`, nooit op de tekst van `message`.

### Metrics voor Prometheus: `/api/v1/metrics`

Voor een grafiek of een alarm over tijd. Enkel tellingen en toestanden, nooit inhoud of
e-mailadressen; praat niet met Authentik of NPM, dus elke 30 tot 60 seconden opvragen mag.
Dezelfde sleutel als hierboven (instantiebeheerder).

| Metric | Betekenis |
| --- | --- |
| `vaultx_info{version,node}` | Versie en node |
| `vaultx_migrations_ok` | 1 als het schema op de migratie van deze code staat |
| `vaultx_users{state="total|active|locked"}` | Gebruikers |
| `vaultx_sessions_active` | Actieve websessies |
| `vaultx_vault_accounts`, `vaultx_vault_items{owner="personal|shared"}` | Kluizen en items |
| `vaultx_vault_attachment_bytes`, `vaultx_shared_vaults` | Opslag van bijlagen, gedeelde kluizen |
| `vaultx_npm_sync_ok{connection}`, `vaultx_npm_sync_last_timestamp_seconds{connection}` | NPM-sync |
| `vaultx_ldap_outpost_ok{organization}` | 1 ok, 0 fout, -1 nog niet gecontroleerd |
| `vaultx_http_requests_total{status="2xx|3xx|4xx|5xx"}` | Verzoeken op **deze node** sinds de start |
| `vaultx_request_duration_seconds_sum/count{endpoint="sync|login"}` | Duur van sync en login |

De verzoeken tellen per node; vraag elke node dus apart op, op het eigen IP:

```yaml
# prometheus.yml
scrape_configs:
  - job_name: vaultx
    metrics_path: /api/v1/metrics
    authorization:
      credentials: vxk_...   # API-sleutel van een instantiebeheerder
    static_configs:
      - targets: ["192.168.1.157", "192.168.1.158", "192.168.1.159"]
```

Voorbeelden van alarmen: `vaultx_migrations_ok == 0` (een node draait nog oude code),
`vaultx_ldap_outpost_ok == 0`, `time() - vaultx_npm_sync_last_timestamp_seconds > 3600`,
`rate(vaultx_http_requests_total{status="5xx"}[5m]) > 0`.

## Zie ook

- LDAP-outpost: [ldap-outpost.md](ldap-outpost.md#bewaking)
- Nachtelijke config-export: [config-export.md](config-export.md)
- Als Authentik plat ligt: [runbook-authentik-plat.md](runbook-authentik-plat.md)

## `/health/ready` voor ClusterForge en load balancers

`GET /health/ready` (zonder login) antwoordt:

| Antwoord | Betekenis |
|---|---|
| `200`, `"migrations": "ok"` | database bereikbaar en op de migratie van deze code |
| `200`, `"migrations": "ahead"` | de database is al nieuwer (een andere node is al bijgewerkt); deze node draait nog de oude code, normaal tijdens een rollende update |
| `503`, `"migrations": "behind"` | de code verwacht een nieuwere migratie; `expected` en `schema` tonen welke |
| `503`, `"database": "down"` | database niet bereikbaar |

Na een update in ClusterForge mag een node pas terug in de VIP als hij `200` geeft. `update.sh`
wacht hier al op.

### Schrijven tijdens een rollende update

Staat de database al op een nieuwere migratie dan de code van een node (`"ahead"`), dan weigert die
node wijzigingen (`POST`, `PUT`, `PATCH`, `DELETE`) met `503`, `Retry-After: 30` en de melding
"VaultX wordt bijgewerkt". Lezen blijft werken, net als inloggen en tokens verversen (`/identity`,
`/auth`), zodat de Bitwarden-apps niet afgemeld worden. Zodra de node zelf bijgewerkt is, verdwijnt
de weigering vanzelf (de node kijkt elke 15 seconden opnieuw).
