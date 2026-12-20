# Installatie

## Installeren in één regel

**Linux** (Debian, Ubuntu, Fedora, ... op amd64 of arm64):

```bash
curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | bash
```

**Windows** (PowerShell, met Docker Desktop):

```powershell
irm https://docs.jbogaert.be/vaultx/install.ps1 | iex
```

Dezelfde opdracht opnieuw uitvoeren **werkt bij**: ze haalt de nieuwste `compose.yaml` en images en
houdt je instellingen.

Wat het installatiescript (v2) doet:

1. Het toont deze machine naast de minimum- en aanbevolen [vereisten](#vereisten) (CPU-kernen,
   geheugen, vrije schijfruimte) en stopt onder het minimum.
2. Linux: ontbreekt Docker, dan vraagt het om Docker te installeren met het officiële script van
   [get.docker.com](https://get.docker.com) (`NONINTERACTIVE=1` installeert zonder te vragen).
   Windows: ontbreekt Docker Desktop, dan biedt het `winget install -e --id Docker.DockerDesktop`
   aan; start daarna Docker Desktop en voer de opdracht opnieuw uit. Het meldt ook duidelijk als
   Docker niet draait.
3. Het controleert dat Docker Compose v2 (of nieuwer) er is.
4. Nieuwe installatie: het controleert dat de poorten vrij zijn (8080 voor http, 8443 voor https)
   en laat je een andere kiezen als een poort al in gebruik is.
5. Nieuwe installatie (Linux): het vraagt of VaultX **HTTPS met een zelfondertekend certificaat**
   (gemaakt met openssl) moet krijgen; ontbreekt openssl, dan biedt het aan om het te installeren.
   Zie [HTTPS](#https).
6. Het haalt [`compose.yaml`](https://github.com/jbogaert-labs/vaultx/blob/main/compose.yaml) uit
   de repository naar `/opt/vaultx` (Windows: `%USERPROFILE%\vaultx`).
7. Het maakt daarnaast `.env` met willekeurige geheimen (Linux: rechten 600). Een bestaande `.env`
   wordt **nooit overschreven**.
8. Het doet `docker compose pull` en `docker compose up -d`: PostgreSQL, de databasemigraties, de
   backend en de webinterface. Zijn de images van VaultX niet te downloaden, dan
   [bouwt het ze uit de broncode](#bouwen-uit-de-broncode).
9. Linux: het vraagt om het eerste **beheerdersaccount** aan te maken (gebruikersnaam,
   e-mailadres, twee keer het wachtwoord). Bij een update vraagt het of je een beheerdersaccount
   wilt aanmaken of het wachtwoord van een account resetten.

Later een beheerdersaccount aanmaken of een wachtwoord resetten, zonder te updaten:

```bash
curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | bash -s -- --reset-admin
```

Met de hand, in de installatiemap (het vraagt het wachtwoord):

```bash
cd /opt/vaultx && sudo docker compose exec backend python -m app.cli create-user --username admin --email jij@example.com --admin
cd /opt/vaultx && sudo docker compose exec backend python -m app.cli set-password admin
```

!!! tip "Eerst lezen"
    Je kunt de scripts lezen voor je ze uitvoert:
    [install.sh](https://github.com/jbogaert-labs/vaultx/blob/main/docs/install.sh) en
    [install.ps1](https://github.com/jbogaert-labs/vaultx/blob/main/docs/install.ps1).

## Vereisten

| | Zonder optionele onderdelen (minimum) | Met alles (aanbevolen) |
|---|---|---|
| Wat je ermee kan | De kluis voor de Bitwarden-apps en VaultX Invuller, de webkluis, lokaal aanmelden met een tweede stap; alle plugins uit | Alle plugins aan, met echte gegevens: Links (leesbare kopieën, bestanden, RSS), notities met bijlagen, Send met bestanden, automatisering van Authentik en NPM, de nachtelijke controle van de back-up |
| CPU | 1 kern, 64-bit: amd64 (x86-64) of arm64 | 2 kernen |
| Geheugen (RAM) | 1 GB; Windows met Docker Desktop: 4 GB | 2 GB; Windows: 8 GB |
| Vrije schijfruimte | 2 GB | 10 GB, en meer naarmate bijlagen, bestanden in Links en back-ups groeien |
| Software, Linux | Docker Engine met Docker Compose v2 (het script kan Docker installeren) | de huidige Docker Engine |
| Software, Windows | Windows 10 of 11 (64-bit) met Docker Desktop (het script biedt het aan via winget) | Docker Desktop met de WSL 2-backend |

VaultX heeft geen optionele containers: plugins draaien in de backend, dus "met alles" vraagt
vooral meer schijfruimte, en wat meer geheugen en CPU voor de taken op de achtergrond.

- **Eerste installatie uit de broncode** (als de images niet te downloaden zijn): VaultX bouwen
  vraagt tijdelijk ongeveer 2 GB vrij geheugen en 6 GB vrije schijfruimte.
- **Cluster** (ClusterForge, 3 nodes): per node ongeveer hetzelfde als op één machine, plus 150 tot
  250 MB voor PostgreSQL met Patroni.

Dit zijn schattingen; na de eerste publieke release komen er gemeten waarden.

Onder de linkerkolom (het minimum) stopt het script, onder de rechterkolom (met alles) waarschuwt
het. Toch installeren: zet `VAULTX_SKIP_CHECKS=1`, bijvoorbeeld
`curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | VAULTX_SKIP_CHECKS=1 bash`.

## Opties

Omgevingsvariabelen, allemaal optioneel. De poort en het adres tellen enkel bij een nieuwe
installatie; daarna pas je ze aan in `.env`.

| Variabele | Standaard | Wat |
|---|---|---|
| `VAULTX_DIR` | `/opt/vaultx` (Windows: `%USERPROFILE%\vaultx`) | Installatiemap |
| `VAULTX_HTTP_PORT` | `8080` | Poort van de webinterface over http |
| `VAULTX_HTTPS_PORT` | `8443` | Poort over https, als HTTPS ingesteld is (Linux) |
| `VAULTX_HTTPS` | vraagt | `1`: HTTPS instellen zonder te vragen; `0`: niet (Linux) |
| `VAULTX_TLS_NAMES` | | Extra hostnamen of IP-adressen voor het certificaat, gescheiden door komma's (Linux) |
| `VAULTX_PUBLIC_URL` | `http(s)://<deze host>:<poort>` (Windows: `http://localhost:<poort>`) | Adres waarop mensen VaultX openen |
| `VAULTX_ADMIN_USER`, `VAULTX_ADMIN_EMAIL`, `VAULTX_ADMIN_PASSWORD` | | Dit beheerdersaccount aanmaken zonder te vragen, bij een nieuwe installatie (Linux) |
| `NONINTERACTIVE` | | `1`: geen vragen: Docker installeren als het ontbreekt, de volgende vrije poort nemen, geen HTTPS tenzij `VAULTX_HTTPS=1` (Linux) |
| `VAULTX_SKIP_CHECKS` | | `1`: doorgaan onder de minimumvereisten |
| `VAULTX_VERSION` | `latest` | Versie van de images in een nieuwe `.env`, bv. `v0.9.0` om op één release te blijven |
| `VAULTX_BUILD` | `auto` | `auto`: de images uit de broncode bouwen als ze niet te downloaden zijn; `always`: bouwen zonder eerst te downloaden; `never`: dan stoppen |
| `VAULTX_REPO`, `VAULTX_BRANCH` | `jbogaert-labs/vaultx`, `main` | Repository en branch van `compose.yaml` en van de broncode om te bouwen |

Argumenten (Linux), na `bash -s --`, bijvoorbeeld
`curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | bash -s -- --https`:

| Argument | Wat |
|---|---|
| `--reset-admin` | Enkel een beheerdersaccount aanmaken of een wachtwoord resetten, daarna stoppen |
| `--https` | HTTPS instellen zonder te vragen, ook bij een bestaande installatie |
| `--no-https` | Geen HTTPS instellen en er niet naar vragen |
| `--renew-cert` | Een nieuw zelfondertekend certificaat maken, bv. na een nieuw IP-adres |
| `--yes` | Elke vraag met de standaard beantwoorden (zoals `NONINTERACTIVE=1`) |

Voorbeeld: `curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | VAULTX_HTTP_PORT=8081 bash`.
In PowerShell: `$env:VAULTX_HTTP_PORT = "8081"; irm https://docs.jbogaert.be/vaultx/install.ps1 | iex`.

## Bouwen uit de broncode

Zijn de images niet te downloaden (vóór de eerste gepubliceerde release, of zonder toegang tot
`ghcr.io`), dan bouwt het script ze op je machine uit de broncode op GitHub: de release-tag van
`VAULTX_VERSION`, of de branch `main` voor `latest`. Dat duurt enkele minuten en vraagt ongeveer
2 GB vrij geheugen, 6 GB vrije schijfruimte en Docker Buildx (zit in Docker Desktop en in de pakketten
van get.docker.com). De installatieopdracht opnieuw uitvoeren bouwt opnieuw de nieuwste versie;
zodra de images te downloaden zijn, gebruikt het die.

`VAULTX_BUILD=always` bouwt zonder eerst te proberen downloaden, bijvoorbeeld om een branch te
proberen: `curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | VAULTX_BUILD=always VAULTX_BRANCH=<branch> bash`.

## HTTPS

De Bitwarden-apps, passkeys en de webkluis hebben HTTPS nodig. Er zijn twee manieren:

- **Zelfondertekend, door het installatiescript** (Linux): antwoord ja op de vraag over HTTPS, of
  voer de installatieopdracht uit met `bash -s -- --https` (ook bij een bestaande installatie). Het
  script maakt met openssl een certificaat in `/opt/vaultx/tls` (10 jaar geldig, voor de hostnaam,
  elk IP-adres van de machine en `VAULTX_TLS_NAMES`) en zet een kleine nginx in
  `compose.override.yaml` die VaultX op poort 8443 serveert. Het zet `VAULTX_PUBLIC_URL` op het
  https-adres en `VAULTX_COOKIE_SECURE=true`. De browser waarschuwt één keer over het certificaat;
  de Bitwarden-apps hebben het nodig als vertrouwd certificaat op het toestel. Een eigen
  certificaat: zet `vaultx.crt` en `vaultx.key` in `/opt/vaultx/tls`; het script laat het staan.
  `--renew-cert` maakt een nieuw zelfondertekend certificaat. Poort 8080 (http) blijft werken,
  bijvoorbeeld voor een reverse proxy.
- **Je eigen reverse proxy** (bv. Nginx Proxy Manager) met een echt certificaat: laat die naar
  poort 8080 wijzen, zet `VAULTX_PUBLIC_URL=https://vault.example.com` en
  `VAULTX_COOKIE_SECURE=true` in `.env` en doe `docker compose up -d` in de installatiemap. Zet HSTS
  aan in de proxy (Nginx Proxy Manager: tab SSL, *HSTS Enabled*). De andere security-headers en
  `/.well-known/security.txt` levert VaultX zelf.

## Docker Compose met de hand

Download [`compose.yaml`](https://github.com/jbogaert-labs/vaultx/blob/main/compose.yaml) in een
map en maak daarnaast `.env`:

```dotenv
VAULTX_VERSION=latest
VAULTX_PUBLIC_URL=https://vault.example.com
POSTGRES_PASSWORD=<openssl rand -hex 24>
VAULTX_SECRET_KEY=<openssl rand -hex 32>
VAULTX_COOKIE_SECURE=true
```

en doe `docker compose up -d`. In een checkout van de repository bouwt `docker compose up -d --build`
de images uit die checkout (met dezelfde `.env` naast `compose.yaml`).

## Debian / LXC zonder Docker

Zie [docs/debian-ct.md](https://github.com/jbogaert-labs/vaultx/blob/main/docs/debian-ct.md) in de
repository: VaultX in `/opt/vaultx` met systemd en nginx. Na de eerste `deploy/debian/update.sh`
kun je met één klik bijwerken (zie [Bijwerken](updating.md)).

## Zonder Authentik

VaultX werkt zonder Authentik: je logt in met e-mail, master password en een tweede factor.
Single sign-on via Authentik, Nginx Proxy Manager en de andere integraties stel je later in bij
*Instellingen > Integraties*.
