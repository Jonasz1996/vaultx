# Back-up en terugzetten

Alles wat VaultX bewaart, staat op twee plaatsen:

- **De PostgreSQL-database**: gebruikers, organisaties, catalogus, auditlog,
  de versleutelde kluis, notities en hun bijlagen. Bijlagen kunnen de database
  groot maken (standaard tot 1 GB per gebruiker).
- **`VAULTX_SECRET_KEY`** (in `/etc/vaultx/vaultx.env` of `docker/.env`).
  Daarmee zijn de NPM-wachtwoorden, de client secrets van automatische login en
  de sleutel van de kluistokens versleuteld. Een database zonder die sleutel kan
  je terugzetten, maar dan moet je elke NPM-koppeling en automatische login
  opnieuw invullen en loggen alle Bitwarden-apps opnieuw in.

Kluis en notities zijn end-to-end versleuteld met het master password van elke
gebruiker. Een back-up bevat dus nooit klare tekst, en zonder dat master
password kan niemand ze openen, ook jij niet.

Daarnaast exporteert VaultX elke nacht de config van NPM en Authentik naar JSON
(zonder geheimen), in dezelfde database: zie [config-export.md](config-export.md).

Bewaar back-ups en de env-file op een andere machine dan de container
(bv. Proxmox Backup Server of een NAS) en test af en toe of terugzetten lukt.

## Debian-container

### Elke nacht automatisch

```bash
cp /opt/vaultx/deploy/debian/vaultx-backup.service /opt/vaultx/deploy/debian/vaultx-backup.timer /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now vaultx-backup.timer
systemctl start vaultx-backup.service     # meteen een eerste back-up
ls -l /var/backups/vaultx
```

`deploy/debian/backup.sh` schrijft `vaultx-<tijd>.dump` (`pg_dump -Fc`) en
`vaultx-<tijd>.env` naar `/var/backups/vaultx` (enkel leesbaar voor root) en
houdt de laatste 14. Andere map of aantal: zet `VAULTX_BACKUP_DIR` of
`VAULTX_BACKUP_KEEP` met `systemctl edit vaultx-backup.service`
(`[Service]` + `Environment=VAULTX_BACKUP_KEEP=30`).

`deploy/debian/update.sh` maakt voor elke update ook een back-up in dezelfde map.

### Terugzetten

```bash
systemctl stop vaultx
runuser -u postgres -- dropdb vaultx
runuser -u postgres -- createdb -O vaultx -E UTF8 -T template0 vaultx
runuser -u postgres -- pg_restore -d vaultx --no-owner --role=vaultx /var/backups/vaultx/vaultx-<tijd>.dump
install -m 640 -g vaultx /var/backups/vaultx/vaultx-<tijd>.env /etc/vaultx/vaultx.env   # als de config weg is
systemctl start vaultx && curl -s http://127.0.0.1:8000/health/ready
```

Zet je een back-up van een oudere versie terug op nieuwere code, dan migreert
VaultX bij het starten verder. Een back-up van nieuwere code op oudere code
terugzetten werkt niet: zet dan eerst de code terug (`git checkout` van de
commit die `update.sh` toonde).

### Controleren of een back-up terug te zetten is

Een dump die niet terug te zetten is, is geen back-up. `verify-backup` zet hem terug in een
**aparte** database op dezelfde PostgreSQL-server en controleert hem. De live database blijft
onaangeroerd; terugzetten in een database waarvan de naam niet met `vaultx_verify` begint, weigert hij.

Eenmalig, als root op de node met PostgreSQL (een lege controledatabase, zodat de VaultX-gebruiker
geen extra rechten nodig heeft):

```bash
runuser -u postgres -- createdb -O vaultx vaultx_verify
```

Daarna, zo vaak je wil (bv. na de nachtelijke back-up):

```bash
set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend
/opt/vaultx/venv/bin/python -m app.cli verify-backup --into vaultx_verify --upgrade \
  "$(ls -1 /var/backups/vaultx/vaultx-*.dump | tail -n 1)"
```

Voorbeelduitvoer:

```text
OK      dump             vaultx-20261201-031500.dump: 4.2 MiB, database vaultx, gemaakt 01/12/2026 02:15 UTC
OK      terugzetten      Teruggezet in database vaultx_verify
OK      schema           Op de nieuwste migratie van deze code (0034)
OK      inhoud           3 gebruikers, 2 kluizen, 412 kluisitems, 9 bijlagen, 1 Sends, 57 notities, 830 links
OK      versleuteling    Alle kluisitems en sleutels zijn versleuteld (EncString)
OK      geheime sleutel  De huidige VAULTX_SECRET_KEY opent de geheimen in de dump
OK      migraties        Migraties van deze code lopen zonder fout op de teruggezette data
```

- **FOUT** (exitcode 1): de dump is onleesbaar, niet terug te zetten, bevat iets onversleuteld,
  of de huidige `VAULTX_SECRET_KEY` past niet (zet dan de `.env` van dezelfde nacht terug).
- **LET OP**: de dump is ouder dan 48 uur (`--max-age-hours`), of nieuwer dan deze code.
- `--upgrade` voert ook de migraties van deze code uit op de kopie: zo weet je vóór een update dat
  ze op je echte data werken. `--json` geeft hetzelfde als object, voor een ClusterForge-taak.
- Zonder `--into` maakt hij zelf een tijdelijke database `vaultx_verify_<tijd>` en verwijdert die
  daarna; dat vraagt `CREATEDB` voor de VaultX-databasegebruiker. `--keep` laat ze staan.
- De `pg_restore` op de node moet minstens de versie van de server hebben (Debian 13: 17).

Elke nacht automatisch, na de back-up (04:30, op de node met de back-ups):

```bash
cp /opt/vaultx/deploy/debian/vaultx-verify-backup.service /opt/vaultx/deploy/debian/vaultx-verify-backup.timer /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now vaultx-verify-backup.timer
systemctl start vaultx-verify-backup.service && journalctl -u vaultx-verify-backup -n 20
```

Een mislukte controle zie je met `systemctl --failed` of `journalctl -u vaultx-verify-backup`.

## Docker Compose

```bash
docker compose -f docker/docker-compose.yml exec -T db pg_dump -U vaultx -Fc vaultx > vaultx-$(date +%F).dump
cp docker/.env vaultx-$(date +%F).env
```

Terugzetten:

```bash
docker compose -f docker/docker-compose.yml stop backend
docker compose -f docker/docker-compose.yml exec -T db dropdb -U vaultx vaultx
docker compose -f docker/docker-compose.yml exec -T db createdb -U vaultx -E UTF8 -T template0 vaultx
docker compose -f docker/docker-compose.yml exec -T db pg_restore -U vaultx -d vaultx < vaultx-<datum>.dump
docker compose -f docker/docker-compose.yml start backend
```
