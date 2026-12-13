# Een release maken (publieke release)

Versies volgen [semver](https://semver.org): `MAJOR.MINOR.PATCH` (bv. `0.8.0`). Een release is een
git-tag `vX.Y.Z` op `main`; de workflow `.github/workflows/release.yml` doet de rest.

## Stappen

1. Zet de versie in `backend/app/__init__.py` (`__version__ = "0.8.0"`) en in
   `frontend/package.json`, in een PR.
2. Schrijf de release-notes in `docs/releases/v0.8.0.md` (Engels; kort: nieuw, verbeterd, bij de
   update). Zonder dat bestand neemt de workflow de bovenste sectie van `CHANGELOG.md`.
3. Na de merge: `git tag v0.8.0 <merge-commit> && git push origin v0.8.0`.
4. De workflow controleert dat de tag gelijk is aan `__version__`, bouwt de images
   `ghcr.io/<owner>/vaultx-backend` en `-web` (amd64 en arm64, ook `:latest` behalve voor een
   pre-release zoals `v0.9.0-rc.1`) en maakt de GitHub-release met de notes en de bijlagen
   `install.sh` en `compose.yaml` (owner en versie ingevuld).
5. Zet de GHCR-pakketten eenmalig op *Public* (GitHub > Packages > package settings), anders kan
   `docker pull` niet zonder login.

*Over & updates* in elke installatie toont de nieuwe release na *Op updates controleren*; zet
*Integraties > Over & updates > Releases op GitHub* op de publieke repo.

## Documentatiesite

`website/` (Engels `x.md`, Nederlands `x.nl.md`) met `mkdocs.yml`. Een PR die de site raakt, bouwt
ze (`--strict`). Publiceren: Settings > Pages > Source *GitHub Actions*, daarna Actions > *Docs site*
> *Run workflow* met *Publiceren* aan.

## Vóór de eerste publieke release (op teken van de eigenaar)

- Licentie kiezen en `LICENSE` toevoegen (voorstel in de thread: AGPL-3.0 of MIT).
- Repository-variabele `INTERNAL_HOST_PATTERNS` zetten (de CI-controle op interne hostnamen).
- De standaard van `updates_repo` in `backend/app/core/config.py` (nu de eigen repo) op de publieke
  repo zetten.
- `OWNER` in `README.md` en `website/install*.md` vervangen door de publieke organisatie.
- Private vulnerability reporting en eventueel Discussions aanzetten (Settings > General / Security).
