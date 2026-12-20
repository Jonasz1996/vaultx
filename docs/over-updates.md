# Over & updates (plugin `over-updates`)

Beheer > **Over & updates** (enkel instantiebeheerders) toont:

1. **Deze installatie**: versie, commit, builddatum (wanneer de webinterface gebouwd werd, of
   `VAULTX_BUILD_DATE`), de node die antwoordde en wie deze installatie bijwerkt.
2. **Releases**: met *Op updates controleren* vraagt VaultX aan GitHub welke releases er zijn
   (`GET /repos/<eigenaar>/<repo>/releases`), met hun release-notes. Zonder klik vraagt VaultX niets;
   er gaat nooit een token, versie of gebruiker mee. Een uur onthouden; GitHub plat = *niet
   gecontroleerd*, nooit een fout.
   Na de controle staat bovenaan *Hier draait 0.9.5 · nieuwste v0.9.6*.
3. **Bijwerken**, afhankelijk van wie de installatie beheert (zie hieronder). Onder elke manier staat
   ook *Draait VaultX in ClusterForge?*: de stappen voor ClusterForge en waarom je daar nooit op een
   node zelf bijwerkt (de nodes zouden andere code draaien op dezelfde database).
4. **VaultX steunen**: twee knoppen, **💖 Sponsor op GitHub** en **☕ Buy me a coffee**, met één
   zin tekst ("Koop me een koffie als je updates, nieuwe features en projecten wil blijven
   ontvangen."). Geen pop-ups.
5. **Crashrapporten** (plugin `crashrapporten`, standaard uit): aanzetten, bekijken, exporteren en
   als bug op GitHub melden, zie [crashrapporten.md](crashrapporten.md).
6. **Hulp**: de documentatie, alle releases, een probleem melden.

## Instellingen

Instellingen > Integraties > **Over & updates** (versleuteld in de database), env-variabelen als
fallback:

| Veld | Env | Leeg = |
|------|-----|--------|
| Releases op GitHub | `VAULTX_RELEASES_URL` | `VAULTX_UPDATES_REPO` |
| Documentatie | `VAULTX_DOCS_URL` | de map `docs/` van die repo op GitHub |
| GitHub Sponsors | `VAULTX_SPONSOR_URL` | de sponsorpagina van het project (een lege env-variabele verbergt de knop) |
| Buy me a coffee | `VAULTX_COFFEE_URL` | de pagina van het project (een lege env-variabele verbergt de knop) |

Alleen voor de uitrol (env): `VAULTX_MANAGED_BY`, `VAULTX_MANAGED_URL`,
`VAULTX_SELFUPDATE_REQUEST_DIR` (standaard `/var/lib/vaultx/selfupdate`),
`VAULTX_SELFUPDATE_STATE_DIR` (standaard `/var/lib/vaultx-selfupdate`).

## Wie werkt bij?

VaultX kiest in deze volgorde:

| Stand | Herkend aan | Knop *Bijwerken*? |
|-------|-------------|-------------------|
| **Beheerd door ClusterForge** | `VAULTX_MANAGED_BY=clusterforge`, of `cf-vaultx.service` bestaat | Nee: waarschuwing *Niet via hier updaten* en de exacte ClusterForge-stappen met de commit van de nieuwste release (of, zonder releases, de nieuwste commit van `VAULTX_UPDATES_BRANCH`) |
| Eigen uitrol | `VAULTX_MANAGED_BY=<naam>` (bv. `ansible`) | Nee |
| Docker | `/.dockerenv` | Nee: `docker compose pull && docker compose up -d` |
| Cluster | meer dan één actieve node | Nee |
| Zelfupdate nog niet ingericht | geen `helper.json` | Nee: draai één keer `deploy/debian/update.sh` |
| **Zelfupdate** | `/var/lib/vaultx-selfupdate/helper.json` (gezet door `update.sh`) | Ja |

### Wat ClusterForge zet

`VAULTX_MANAGED_BY=clusterforge` in `/etc/vaultx/vaultx.env` (en optioneel `VAULTX_MANAGED_URL` =
de pagina van het cluster in ClusterForge, dan toont VaultX een link). Zonder die variabele herkent
VaultX ClusterForge nog aan `cf-vaultx.service`.

## Zelfupdate (één node, zonder ClusterForge)

VaultX draait als gebruiker `vaultx` en kan zelf geen code, pakketten of database als root
aanpassen. De knop schrijft enkel een verzoek: de release-tag, in
`/var/lib/vaultx/selfupdate/request`. De rest doet de helper:

- `vaultx-selfupdate.path` (systemd) start `vaultx-selfupdate.service` zodra het verzoek er staat;
- die draait `deploy/debian/selfupdate.sh` als root:
  1. de tag moet een versienummer zijn (`v1.2.3`), bestaan op de git-origin van `/opt/vaultx` en
     nieuwer zijn dan wat er draait (geen downgrade, geen branch of losse commit);
  2. **back-up**: `pg_dump` naar `/var/backups/vaultx/vaultx-<tijd>-voor-<tag>.dump`, plus
     `vaultx.env`, de systemd-unit en de nginx-site;
  3. **update**: code naar de tag, `pip install` enkel als `backend/requirements.txt` verandert,
     frontend bouwen (de vorige build blijft bewaard), unit en nginx-config vernieuwen;
  4. herstarten (de service draait `alembic upgrade head`) en **healthcheck**: `/health/ready`
     antwoordt 200 met de commit van de tag;
  5. lukt dat niet, dan **automatisch terug**: `alembic downgrade` naar de revisie van vóór de update
     (met de nieuwe code, die de downgrade kent); lukt ook dat niet, dan de dump terugzetten. Daarna
     de vorige code, pakketten, webinterface en config, herstarten en opnieuw de healthcheck.
- De stand staat in `/var/lib/vaultx-selfupdate/status.json` (*bezig*, *gelukt*, *teruggezet*,
  *mislukt*). Het logboek leest VaultX uit `update.log` in dezelfde map, dat selfupdate.sh regel per
  regel schrijft: tijdens de update toont de pagina het **live** (elke 2 seconden, met *Einde volgen*),
  ook terwijl VaultX zelf herstart. Daarna klapt het logboek dicht, of blijft het open als de update
  teruggezet werd of mislukte.

Met de hand kan ook: `sudo /opt/vaultx/deploy/debian/selfupdate.sh v1.2.3`.

Inrichten: draai één keer `sudo /opt/vaultx/deploy/debian/update.sh`. Dat installeert de twee
units, zet `StateDirectory=vaultx` in `vaultx.service` en schrijft `helper.json`.

## Audit

Elke klik op *Nu bijwerken* staat in de audit (`system.selfupdate`, met de tag), ook een geweigerde
(bv. onder ClusterForge).
