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

Wat het installatiescript doet:

1. Het vergelijkt de CPU, het geheugen en de vrije schijfruimte met de [vereisten](#vereisten).
2. Linux: ontbreekt Docker, dan vraagt het om Docker te installeren met het officiële script van
   [get.docker.com](https://get.docker.com) (`NONINTERACTIVE=1` installeert zonder te vragen).
   Windows: ontbreekt Docker Desktop, dan biedt het `winget install -e --id Docker.DockerDesktop`
   aan; start daarna Docker Desktop en voer de opdracht opnieuw uit. Het meldt ook duidelijk als
   Docker niet draait.
3. Het controleert dat Docker Compose v2 (of nieuwer) er is.
4. Het haalt [`compose.yaml`](https://github.com/jbogaert-labs/vaultx/blob/main/compose.yaml) uit
   de repository naar `/opt/vaultx` (Windows: `%USERPROFILE%\vaultx`).
5. Het maakt daarnaast `.env` met willekeurige geheimen (Linux: rechten 600). Een bestaande `.env`
   wordt **nooit overschreven**.
6. Het doet `docker compose pull` en `docker compose up -d`: PostgreSQL, de databasemigraties, de
   backend en de webinterface op poort 8080. Daarna toont het het adres en deze documentatie
   (Windows opent ook de browser). Zijn de images van VaultX niet te downloaden, dan
   [bouwt het ze uit de broncode](#bouwen-uit-de-broncode).

Maak daarna het eerste account (beheerder) aan; het vraagt het wachtwoord:

```bash
cd /opt/vaultx && sudo docker compose exec backend python -m app.cli create-user --username admin --email jij@example.com --admin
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
| `VAULTX_HTTP_PORT` | `8080` | Poort van de webinterface |
| `VAULTX_PUBLIC_URL` | `http://<deze host>:<poort>` (Windows: `http://localhost:<poort>`) | Adres waarop mensen VaultX openen |
| `NONINTERACTIVE` | | `1`: Docker installeren zonder te vragen (Linux) |
| `VAULTX_SKIP_CHECKS` | | `1`: doorgaan onder de minimumvereisten |
| `VAULTX_VERSION` | `latest` | Versie van de images in een nieuwe `.env`, bv. `v0.9.0` om op één release te blijven |
| `VAULTX_BUILD` | `auto` | `auto`: de images uit de broncode bouwen als ze niet te downloaden zijn; `always`: bouwen zonder eerst te downloaden; `never`: dan stoppen |
| `VAULTX_REPO`, `VAULTX_BRANCH` | `jbogaert-labs/vaultx`, `main` | Repository en branch van `compose.yaml` en van de broncode om te bouwen |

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

!!! warning "HTTPS"
    De Bitwarden-apps en passkeys hebben HTTPS nodig. Zet VaultX achter een reverse proxy (bv.
    Nginx Proxy Manager) met een certificaat, zet `VAULTX_PUBLIC_URL=https://vault.example.com` en
    `VAULTX_COOKIE_SECURE=true` in `.env` en doe `docker compose up -d` in de installatiemap. Zet
    HSTS aan in de proxy (Nginx Proxy Manager: tab SSL, *HSTS Enabled*). De andere
    security-headers en `/.well-known/security.txt` levert VaultX zelf.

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
