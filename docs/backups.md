# Backup

What to keep:

1. **The database** (PostgreSQL): all vaults (encrypted), settings, audit log.
2. **`VAULTX_SECRET_KEY`** (in `.env`): without it, stored settings (tokens, passwords of
   integrations) cannot be decrypted. Vault items stay readable with your master password.

## Docker

```bash
docker compose exec db pg_dump -U vaultx -Fc vaultx > vaultx-$(date +%F).dump
cp .env vaultx-env-$(date +%F).bak
```

Restore into an empty installation:

```bash
docker compose stop backend web
docker compose exec -T db pg_restore -U vaultx -d vaultx --clean --if-exists < vaultx-2026-01-01.dump
docker compose start backend web
```

## Debian / LXC

`deploy/debian/backup.sh` runs nightly (systemd timer `vaultx-backup.timer`) and writes to
`/var/backups/vaultx`; `vaultx-verify-backup.timer` restores the newest dump into a temporary
database to prove it works. The self-update also makes a backup first.

!!! tip "Off-site"
    Copy the dumps to another machine. The optional plugin *Sync with media* also keeps an
    encrypted, read-only snapshot elsewhere.
