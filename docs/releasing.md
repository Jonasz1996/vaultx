# Een release maken (publieke release)

Versies volgen [semver](https://semver.org): `MAJOR.MINOR.PATCH` (bv. `0.9.0`). De ontwikkeling
gebeurt in de ontwikkelrepo; een release gaat als schone kopie naar de publieke repo
`jbogaert-labs/vaultx`, met de gedeelde workflow van de organisatie (`jbogaert-labs/.github`,
*publish-to-public.yml*). De eigenaar publiceert de release zelf in de webinterface van GitHub;
geen workflow maakt of wijzigt een release.

## Stappen

1. **Versie**: dezelfde in `backend/app/__init__.py` (`__version__`), `backend/pyproject.toml` en
   `frontend/package.json`, in een PR.
2. **Release-notes**: een sectie `## [0.9.0] - <datum>` bovenaan `CHANGELOG.md`, in het Engels,
   met `###` voor kopjes erin (een `##` sluit de sectie af). De gedeelde workflow neemt die tekst
   voor de releasecommit en de tag; dezelfde tekst komt in de beschrijving van de release.
3. **Controle**: `.github/scripts/check-public-export.sh` maakt dezelfde export als de gedeelde
   workflow en doet dezelfde lekscan (zie hieronder), strenger. CI draait het op elke PR.
4. **Dry-run**: Actions > *Publiceren naar jbogaert-labs* > *Run workflow*, versie `0.9.0`,
   *dry_run* aan. Er wordt niets gepusht; het artifact `public-export-v0.9.0` bevat de export en
   `notes.md` om na te kijken.
5. **Publiceren**: dezelfde workflow met *dry_run* uit. De gedeelde workflow zet de commit
   "Release v0.9.0" en de tag `v0.9.0` in de publieke repo. Nodig in de ontwikkelrepo: de
   variabele `RELEASE_APP_ID` en het secret `RELEASE_APP_PRIVATE_KEY` (de GitHub-app van de
   organisatie).
6. **Release**: in de publieke repo *Releases > Draft a new release*, tag `v0.9.0`, titel
   `VaultX v0.9.0`, de sectie uit `CHANGELOG.md` als beschrijving, en *Publish release*. Een
   pre-release (`1.0.0-rc.1`, of het vakje *Set as a pre-release*) krijgt geen `:latest`.
7. **Images en docs**: daar draait `.github/workflows/release.yml` (in de ontwikkelrepo
   `.github/public-workflows/release.yml`). Die controleert dat de tag gelijk is aan `__version__`,
   bouwt `ghcr.io/jbogaert-labs/vaultx-backend` en `-web` (amd64 en arm64; tags `v0.9.0`, `0.9.0`,
   `0.9` en `latest`, met een herkomstattest) en zet de documentatiesite op GitHub Pages (de
   gedeelde workflow *public-release.yml*).

Eenmalig in de publieke repo: de repo zelf publiek vóór de eerste release (Pages en de
herkomstattesten werken op het gratis plan enkel in een publieke repo); na de eerste release de
GHCR-pakketten op *Public* (Packages > package settings), anders kan `docker pull` niet zonder
login; Pages met bron *GitHub Actions*, en in de omgeving *github-pages* een regel die tags `v*`
toelaat (een release draait op de tag, niet op `main`); private vulnerability reporting aan
(Settings > Security, zie `SECURITY.md`). In de ontwikkelrepo houdt de variabele
`INTERNAL_HOST_PATTERNS` de CI-controle op interne hostnamen bij.

*Over & updates* in elke installatie toont de nieuwe release na *Op updates controleren*
(`VAULTX_UPDATES_REPO`, standaard de publieke repo).

## Wat in de publieke repo komt

- Alles wat in git staat, behalve wat de gedeelde workflow altijd weglaat (`.github/workflows/`,
  `.env` en `.env.*`, `*.pem`, `*.key`, `.publicignore`, `.release-allow`) en wat in
  `.publicignore` staat: het ontwerpdossier, `BACKLOG.md`, `.github/dependabot.yml` en het
  controlescript zelf.
- `.github/public-workflows/` wordt daar `.github/workflows/`: de publieke repo draait enkel de
  release-workflow.
- De lekscan weigert interne IP-adressen (`10.x`, `172.16-31.x`, `192.168.x`), de domeinnaam en de
  GitHub-namen van de eigenaar, en wat gitleaks als geheim ziet. Bewuste uitzonderingen:
  - `.release-allow`: één regex per regel, zonder commentaar of lege regels (een lege regel laat
    alles door). Nu: `docs.jbogaert.be` (de documentatiesite) en de voorbeeldadressen
    `192.168.0.x` en `192.168.1.x`, `10.0.0.x`, `172.16.0.x` en `172.17.0.x`.
  - `.gitleaks.toml`: verzonnen testwaarden, exact; of `gitleaks:allow` in een commentaar op de
    regel.
- Gebruik in nieuwe code, tests en docs `example.com` en die voorbeeldadressen. De controle hier
  is strenger dan de gedeelde workflow: op een regel met een toegestane vorm mag niets anders
  staan dat de scan weigert.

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
gebruikt `dashboard`, `my-apps`, `vault`, `sso-overview` en `browser-extensions`, de docs-site ook
`demo.gif` (een rondleiding langs de pagina's die al in het Engels staan). Het SSO-overzicht en
Mijn apps lezen een nep-Authentik (de testversie over HTTP). Draai het opnieuw na een vertaalde
pagina of een zichtbare wijziging en commit het resultaat:

    cd frontend && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \
      python e2e/demo_media.py --gif

CI draait het script ook (zonder GIF), zodat het niet stilletjes stukgaat.

## Documentatiesite

`docs/` met `mkdocs.yml` in de root: Engels `pagina.md`, Nederlands `pagina.nl.md`, thema material
en `mkdocs-static-i18n`. Enkel de pagina's in `exclude_docs` (met `!`) en de installatiescripts
komen op de site; de Nederlandse handleidingen in `docs/` blijven in de repo. De release-workflow
van de publieke repo bouwt de site met de gedeelde workflow *public-release.yml* en zet ze op
GitHub Pages (https://docs.jbogaert.be/vaultx/). Een wijziging aan de site of aan de
installatiescripts staat dus pas online na de volgende release. Deze repo heeft enkel een
bouwcontrole (`mkdocs build --strict`) in de workflow *Docs site*. Lokaal:
`pip install -r docs/requirements.txt && mkdocs serve`.

## Licentie

**AGPL-3.0-only**, gekozen door de eigenaar op 13/12/2026. `LICENSE` is de officiële tekst van
gnu.org; `backend/pyproject.toml`, `frontend/package.json` en `obsidian-plugin/package.json`
noemen dezelfde SPDX-code. Met AGPL moet wie een aangepaste versie als netwerkdienst aanbiedt, die
wijzigingen ook delen; zelf hosten, aanpassen en gebruiken blijft vrij.
