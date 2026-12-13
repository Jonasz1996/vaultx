# Een release maken (publieke release)

Versies volgen [semver](https://semver.org): `MAJOR.MINOR.PATCH` (bv. `0.9.0`). Een release is een
git-tag `vX.Y.Z` op `main`; de workflow `.github/workflows/release.yml` doet de rest.

## Stappen

1. Zet de versie in `backend/app/__init__.py` (`__version__ = "0.9.0"`), in
   `backend/pyproject.toml` en in
   `frontend/package.json`, in een PR.
2. Schrijf de release-notes in `docs/releases/v0.9.0.md` (Engels; kort: nieuw, verbeterd, bij de
   update). Zonder dat bestand neemt de workflow de bovenste sectie van `CHANGELOG.md`. In de notes
   vult de workflow `__VAULTX_VERSION__`, `__VAULTX_REPO__` en `__VAULTX_IMAGE__` in.
3. Na de merge: `git tag v0.9.0 <merge-commit> && git push origin v0.9.0`.
4. De workflow controleert dat de tag gelijk is aan `__version__`, bouwt de images
   `ghcr.io/<owner>/vaultx-backend` en `-web` (amd64 en arm64, ook `:latest` behalve voor een
   pre-release zoals `v0.9.0-rc.1`) en maakt de GitHub-release met de notes en de bijlagen
   `install.sh` en `compose.yaml` (owner en versie ingevuld).
5. Zet de GHCR-pakketten eenmalig op *Public* (GitHub > Packages > package settings), anders kan
   `docker pull` niet zonder login.

*Over & updates* in elke installatie toont de nieuwe release na *Op updates controleren*; zet
*Integraties > Over & updates > Releases op GitHub* op de publieke repo.

## Schermafbeeldingen en demo-GIF

`e2e/demo_media.py` start VaultX met een lege testdatabase en verzonnen demodata (gebruiker *Alex
Demo*, items voor `example.com`, voorbeeldnotities, links) en schrijft
`website/assets/screenshots/{en,nl}/*.png` en met `--gif` ook `demo.gif` (ffmpeg nodig). De README
en de docs-site gebruiken die beelden. Draai het opnieuw na een vertaalde pagina of een zichtbare
wijziging en commit het resultaat:

    cd frontend && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
      python e2e/demo_media.py --gif

CI draait het script ook (zonder GIF), zodat het niet stilletjes stukgaat.

## Documentatiesite

`website/` (Engels `x.md`, Nederlands `x.nl.md`) met `mkdocs.yml`. Een PR die de site raakt, bouwt
ze (`--strict`). Publiceren: Settings > Pages > Source *GitHub Actions*, daarna Actions > *Docs site*
> *Run workflow* met *Publiceren* aan.

## Eerste release: v0.9.0 (klaar, nog niet getagd)

Versie, notes (`docs/releases/v0.9.0.md`), schermafbeeldingen en docs-site staan klaar. De
zelfupdate in *Over & updates* werkt vanaf deze eerste tag: zonder tag is er geen release om naar
te updaten. Taggen gebeurt pas na de stappen hieronder.

## Vóór de eerste publieke release (op teken van de eigenaar)

- Repository-variabele `INTERNAL_HOST_PATTERNS` zetten (de CI-controle op interne hostnamen).
- De standaard van `updates_repo` in `backend/app/core/config.py` (nu de eigen repo) op de publieke
  repo zetten.
- `OWNER` in `README.md` en `website/install*.md` vervangen door de publieke organisatie.
- Private vulnerability reporting en eventueel Discussions aanzetten (Settings > General / Security).

## Licentie

**AGPL-3.0-only**, gekozen door de eigenaar op 13/12/2026. `LICENSE` is de officiële tekst van
gnu.org; `backend/pyproject.toml`, `frontend/package.json` en `obsidian-plugin/package.json`
noemen dezelfde SPDX-code. Met AGPL moet wie een aangepaste versie als netwerkdienst aanbiedt, die
wijzigingen ook delen; zelf hosten, aanpassen en gebruiken blijft vrij.
