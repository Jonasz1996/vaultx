# Back-up

Wat je bewaart:

1. **De database** (PostgreSQL): alle kluizen (versleuteld), instellingen, auditlog.
2. **`VAULTX_SECRET_KEY`** (in `.env`): zonder kunnen de bewaarde instellingen (tokens, wachtwoorden
   van integraties) niet ontsleuteld worden. Kluisitems blijven leesbaar met je master password.

## Docker

```bash
docker compose exec db pg_dump -U vaultx -Fc vaultx > vaultx-$(date +%F).dump
cp .env vaultx-env-$(date +%F).bak
```

Terugzetten in een lege installatie:

```bash
docker compose stop backend web
docker compose exec -T db pg_restore -U vaultx -d vaultx --clean --if-exists < vaultx-2026-01-01.dump
docker compose start backend web
```

## Debian / LXC

`deploy/debian/backup.sh` draait elke nacht (systemd-timer `vaultx-backup.timer`) en schrijft naar
`/var/backups/vaultx`; `vaultx-verify-backup.timer` zet de nieuwste dump terug in een tijdelijke
database om te bewijzen dat hij werkt. De zelfupdate maakt eerst ook een back-up.

!!! tip "Buiten de server"
    Kopieer de dumps naar een andere machine. De optionele plugin *Sync met media* bewaart ook een
    versleutelde, alleen-lezen snapshot elders.
