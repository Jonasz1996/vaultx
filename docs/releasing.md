# Een release maken (publieke release)

Versies volgen [semver](https://semver.org): `MAJOR.MINOR.PATCH` (bv. `0.9.0`). De eigenaar
publiceert elke release zelf in de webinterface van GitHub; de workflow
`.github/workflows/release.yml` maakt of wijzigt nooit een release, hij bouwt enkel de images
zodra een release gepubliceerd is (`release: types: [published]`).

## Stappen

1. Zet de versie in `backend/app/__init__.py` (`__version__ = "0.9.0"`), in
   `backend/pyproject.toml` en in
   `frontend/package.json`, in een PR.
2. Schrijf de release-notes in `docs/releases/v0.9.0.md` (Engels; kort: nieuw, verbeterd, bij de
   update).
3. Na de merge, op GitHub: *Releases > Draft a new release*, tag `v0.9.0` op `main` (nieuwe tag),
   titel `VaultX v0.9.0`, de tekst van `docs/releases/v0.9.0.md` als beschrijving, en
   *Publish release*. Een pre-release (`v1.0.0-rc.1`, of het vakje *Set as a pre-release*) krijgt
   geen `:latest`.
4. De workflow controleert dat de tag gelijk is aan `__version__` en bouwt de images
   `ghcr.io/<owner>/vaultx-backend` en `-web` (amd64 en arm64, met `:latest` behalve voor een
   pre-release).
5. Zet de GHCR-pakketten eenmalig op *Public* (GitHub > Packages > package settings), anders kan
   `docker pull` niet zonder login.

*Over & updates* in elke installatie toont de nieuwe release na *Op updates controleren*; zet
*Integraties > Over & updates > Releases op GitHub* op de publieke repo.

## Installeren in één regel

`docs/install.sh` (Linux) en `docs/install.ps1` (Windows) staan op de documentatiesite:

    curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | bash
    irm https://docs.jbogaert.be/vaultx/install.ps1 | iex

Ze halen `compose.yaml` uit de root van `main` (houd dat bestand dus bruikbaar met de images van
de laatste release) en zetten in een nieuwe `.env` `VAULTX_VERSION=latest`: dezelfde opdracht
opnieuw uitvoeren werkt bij naar de nieuwste release. De minimum- en aanbevolen waarden staan
bovenaan beide scripts; houd de tabel in `README.md`, `README.nl.md` en `docs/install(.nl).md`
gelijk als je ze aanpast. `install.sh` moet slagen voor `shellcheck -S warning` (CI en de
workflow *Docs site*). Lokaal testen zonder gepubliceerde images: bouw ze, zet ze in een eigen
registry en geef `VAULTX_IMAGE=localhost:5000/vaultx` en
`VAULTX_COMPOSE_URL=file://$PWD/compose.yaml` mee.

## Schermafbeeldingen en demo-GIF

`e2e/demo_media.py` start VaultX met een lege testdatabase en verzonnen demodata (gebruiker *Alex
Demo*, items voor `example.com`, voorbeeldnotities, links) en schrijft
`docs/assets/screenshots/{en,nl}/*.png` en met `--gif` ook `demo.gif` (ffmpeg nodig). De README
en de docs-site gebruiken die beelden. Draai het opnieuw na een vertaalde pagina of een zichtbare
wijziging en commit het resultaat:

    cd frontend && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
      python e2e/demo_media.py --gif

CI draait het script ook (zonder GIF), zodat het niet stilletjes stukgaat.

## Documentatiesite

`docs/` met `mkdocs.yml` in de root: Engels `pagina.md`, Nederlands `pagina.nl.md`, thema material
en `mkdocs-static-i18n`. Enkel de pagina's in `exclude_docs` (met `!`) en de installatiescripts
komen op de site; de Nederlandse handleidingen in `docs/` blijven in de repo. De centrale workflow
van de organisatie publiceert de site op https://docs.jbogaert.be/vaultx/; deze repo heeft geen
eigen Pages-workflow, enkel een bouwcontrole (`mkdocs build --strict`) in de workflow *Docs site*.
Lokaal: `pip install -r docs/requirements.txt && mkdocs serve`.

## Eerste release: v0.9.0 (klaar, nog niet getagd)

Versie, notes (`docs/releases/v0.9.0.md`), schermafbeeldingen en docs-site staan klaar. De
zelfupdate in *Over & updates* werkt vanaf deze eerste tag: zonder tag is er geen release om naar
te updaten. Taggen gebeurt pas na de stappen hieronder.

## Vóór de eerste publieke release (op teken van de eigenaar)

- Repository-variabele `INTERNAL_HOST_PATTERNS` zetten (de CI-controle op interne hostnamen).
- De standaard van `updates_repo` in `backend/app/core/config.py` (nu de eigen repo) op de publieke
  repo zetten.
- De Buy-me-a-coffee-link invullen in `README.md` en `README.nl.md` (nu de plaatshouder `BMC_LINK`).
- Private vulnerability reporting en eventueel Discussions aanzetten (Settings > General / Security).

## Licentie

**AGPL-3.0-only**, gekozen door de eigenaar op 13/12/2026. `LICENSE` is de officiële tekst van
gnu.org; `backend/pyproject.toml`, `frontend/package.json` en `obsidian-plugin/package.json`
noemen dezelfde SPDX-code. Met AGPL moet wie een aangepaste versie als netwerkdienst aanbiedt, die
wijzigingen ook delen; zelf hosten, aanpassen en gebruiken blijft vrij.
