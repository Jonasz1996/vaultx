# Ontwikkelen aan VaultX

Zelf bouwen, de structuur van de repository, ontwikkelen en testen, en de belangrijkste
ontwerpkeuzes. Stond vroeger in README.nl.md. Kort in het Engels: [CONTRIBUTING.md](../CONTRIBUTING.md).

## Zelf bouwen met Docker Compose

Installeren met de images van een release: zie [Installeren](install.nl.md). Zelf bouwen uit de broncode:

```bash
cp docker/env.example docker/.env      # vul database-wachtwoord, secret key en Authentik in
docker compose -f docker/docker-compose.yml up -d --build
curl http://localhost:8080/health
```

Zet Nginx Proxy Manager voor poort 8080. De Authentik-kant staat in
[authentik.md](authentik.md), de NPM-koppeling in [npm.md](npm.md). Zonder Docker: [debian-ct.md](debian-ct.md). Back-up en terugzetten: [backup.md](backup.md). Als ClusterForge-cluster (updaten, terugdraaien, back-up): [clusterforge.md](clusterforge.md), config van NPM en Authentik: [config-export.md](config-export.md).

## Structuur

```
backend/
  app/
    api/            routers: health, auth (OIDC), v1 (me, vault, users, organizations, audit, catalog, npm),
                    bitwarden (/identity en /api voor Bitwarden-clients)
    core/           config, database, fouten, request-context
    models/         SQLAlchemy 2-modellen
    repositories/   data-toegang, geen businessregels
    schemas/        Pydantic-modellen voor de API
    services/       businesslogica, autorisatie, transacties, audit
    main.py
  alembic/          migraties
  tests/            pytest tegen PostgreSQL + een nep-OIDC-provider over HTTP
frontend/           React 19 + Vite + TanStack Query
docker/             Dockerfiles, Compose, nginx, lokale Authentik met blueprint
deploy/debian/      systemd-unit, nginx-site, update- en back-upscript voor een Debian-container
e2e/                browsertest tegen echte Authentik, connectortest tegen echte NPM,
                    Bitwarden CLI tegen de kluis
docs/               Authentik, NPM, automatische login, app publiceren, Bitwarden-clients,
                    notities, Debian-installatie, back-up
```

## Ontwikkelen

Backend (Python 3.13, zoals CI en de Docker-image, en een PostgreSQL-database):

```bash
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx
alembic upgrade head
uvicorn app.main:app --reload            # met de VAULTX_OIDC_* en VAULTX_SECRET_KEY variabelen gezet

# tests: aparte database, wordt bij elke test leeggemaakt
VAULTX_TEST_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_test pytest
ruff check . && ruff format --check .
```

Een `DeprecationWarning` uit de eigen code (`app`, `tests`) laat een test falen (`pytest.ini`), net als
twee routes met dezelfde operationId in de OpenAPI: zo zie je bij de eerste test dat een bibliotheek iets
afschaft, niet pas als het weg is.

Frontend:

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173, proxyt /api en /auth naar :8000
npm run build
npm run budget     # na de build: grens op de eerste download en per pagina (gzip); Mermaid, KaTeX,
                   # Cytoscape, elk en highlight.js mogen enkel via import() laden
```

Lokale Authentik met testgebruikers (`alice` is beheerder, `bob` gewoon lid):
zie [e2e/README.md](../e2e/README.md).

## Belangrijkste ontwerpkeuzes in phase-0

- **Sessies zitten server-side.** De cookie bevat een willekeurig token; de
  database bewaart enkel de SHA-256 ervan. Zo kan een sessie ingetrokken
  worden (door de gebruiker, een beheerder, deactivatie of Authentik).
- **CSRF**: cookies zijn `HttpOnly`, `SameSite=Lax`, en elke wijzigende
  request met cookie-authenticatie moet de header `X-VaultX-CSRF: 1` dragen.
- **Tokens**: enkel asymmetrisch ondertekende ID- en access tokens, met
  controle op issuer, audience, nonce en vervaldatum. JWKS wordt ververst bij
  een onbekende sleutel.
- **Audit**: elke wijziging schrijft in dezelfde transactie een auditregel.
  Een databasetrigger verbiedt `UPDATE`, `DELETE` en `TRUNCATE` op de
  audittabel; `/api/v1/audit/verify` herberekent de hashketen. Ondertekende
  checkpoints buiten de database (KB-26 in het dossier) volgen later.
- **Tenancy**: een teamlidmaatschap kan via een samengestelde foreign key
  enkel naar een team van dezelfde organisatie wijzen; een organisatie houdt
  altijd minstens één eigenaar.
