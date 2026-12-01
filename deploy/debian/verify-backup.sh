#!/usr/bin/env bash
# Controleert de nieuwste back-up: terugzetten in de database vaultx_verify en nakijken
# (python -m app.cli verify-backup). Gestart door vaultx-verify-backup.timer na de nachtelijke
# back-up. Raakt de live database nooit. Zie docs/backup.md en docs/clusterforge.md.
set -euo pipefail
BACKUP_DIR=${VAULTX_BACKUP_DIR:-/var/backups/vaultx}
ENV_FILE=${VAULTX_ENV_FILE:-/etc/vaultx/vaultx.env}
APP_DIR=${VAULTX_APP_DIR:-/opt/vaultx}
INTO=${VAULTX_VERIFY_DB:-vaultx_verify}

# De namen bevatten de tijd, dus de laatste in alfabetische volgorde is de nieuwste.
name=$(find "$BACKUP_DIR" -maxdepth 1 -name 'vaultx-*.dump' -printf '%f\n' 2>/dev/null | sort | tail -n 1)
if [ -z "$name" ]; then
  echo "FOUT: geen back-up gevonden in $BACKUP_DIR" >&2
  exit 1
fi
latest="$BACKUP_DIR/$name"
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a
cd "$APP_DIR/backend"
exec "$APP_DIR/venv/bin/python" -m app.cli verify-backup --into "$INTO" --upgrade "$latest"
