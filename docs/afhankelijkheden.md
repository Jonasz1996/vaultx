# Kwetsbare afhankelijkheden: de wekelijkse audit

VaultX hangt af van Python-pakketten (de backend op de nodes) en npm-pakketten (de webinterface,
de VaultX Sync-plugin voor Obsidian en de testen). Elke maandag om 04:41 UTC kijkt de workflow
**Afhankelijkheden-audit** (`.github/workflows/afhankelijkheden-audit.yml`, backlog 155) of daar
een bekende kwetsbaarheid in zit:

- **Python**: `pip-audit` op `backend/requirements.txt`, met de versies die `pip install` nu zou
  kiezen binnen de grenzen van dat bestand (de bron is de advisory-databank van PyPI en OSV).
- **npm**: `npm audit` op elk pakket met een `package-lock.json` (`frontend`, `e2e`,
  `obsidian-plugin`). Wat in de build meegaat (`dependencies`) faalt vanaf *moderate*;
  bouw- en testgereedschap (`devDependencies`) pas vanaf *high*. Een test houdt de lijst gelijk
  met de lockfiles in de repo.

Wat je ziet:

- **Groen**: niets bekend. De samenvatting van de run zegt *Geen bekende kwetsbaarheden*.
- **Rood**: GitHub mailt de eigenaar van de repo. De samenvatting van de run noemt per pakket de
  kwetsbare afhankelijkheden en hun ernst (bij npm ook via welk pakket ze binnenkomen). Verhoog de
  versie (de grens in `requirements.txt`, of `npm update <pakket>` met een nieuwe lockfile) in een
  PR; de volgende run, of **Run workflow** onder *Actions*, zegt of het opgelost is.

Bewust niet op elke PR: een melding die vandaag verschijnt, zou anders een PR blokkeren die er
niets mee te maken heeft. Enkel een PR die de workflow zelf wijzigt, draait hem. De automatische
beveiligingsupdates van Dependabot (*Dependabot security updates*) staan uit in de repo; de
wekelijkse voorstellen voor nieuwere versies (`.github/dependabot.yml`) blijven.

Wat de nodes echt draaien, kan ouder zijn dan wat de audit nakijkt: `pip install` op een node
gebeurt bij een update met een nieuwe `requirements.txt` (de preflight zegt dan `pip_install:
true`, zie [clusterforge.md](clusterforge.md)).
