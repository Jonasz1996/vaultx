#!/usr/bin/env bash
# Controleert de nieuwste snapshot op media: halen, openen met de wachtzin en naast de live
# database leggen (python -m app.cli media-verify). Wijzigt niets. Gestart door
# vaultx-media-verify.timer; de uitkomst staat in doctor, het dashboard en de metrics.
# Zie docs/media-sync.md.
set -euo pipefail
ENV_FILE=${VAULTX_ENV_FILE:-/etc/vaultx/vaultx.env}
APP_DIR=${VAULTX_APP_DIR:-/opt/vaultx}
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a
cd "$APP_DIR/backend"
exec "$APP_DIR/venv/bin/python" -m app.cli media-verify
