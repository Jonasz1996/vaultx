#!/usr/bin/env bash
# Zelfupdate-helper van VaultX (root). Zie docs/over-updates.md.
#
# Gestart door vaultx-selfupdate.path zodra VaultX (Beheer > Over & updates > Nu bijwerken) een
# verzoek schrijft in $REQ_DIR/request. Dat verzoek is enkel een release-tag; deze helper beslist:
#
#   1. de tag moet bestaan op de git-origin van $APP_DIR en nieuwer zijn dan wat er draait
#      (geen downgrade, geen willekeurige commit of branch);
#   2. back-up: pg_dump van de database + vaultx.env, nginx-site en systemd-unit;
#   3. update: code naar de tag, pip enkel als backend/requirements.txt verandert, frontend bouwen
#      (de vorige build blijft bewaard), herstarten (de service migreert zelf);
#   4. healthcheck: /health/ready antwoordt 200 met de commit van de tag;
#   5. lukt dat niet: automatisch terug. Eerst `alembic downgrade` naar de revisie van vóór de update
#      (met de nieuwe code, die de downgrade kent); lukt dat niet, dan de dump terugzetten. Daarna
#      de vorige code, pakketten, frontend en config, en opnieuw de healthcheck.
#
# Zijn stand schrijft hij in $STATE_DIR/status.json (VaultX toont die), het logboek in
# $STATE_DIR/update.log. Met de hand (als root) kan ook: selfupdate.sh v1.2.3
set -euo pipefail

# Alles zit in main(): bash leest het script zo volledig in voor "git checkout" het vervangt.
main() {
  APP_DIR=${VAULTX_APP_DIR:-/opt/vaultx}
  ENV_FILE=${VAULTX_ENV_FILE:-/etc/vaultx/vaultx.env}
  BACKUP_DIR=${VAULTX_BACKUP_DIR:-/var/backups/vaultx}
  DB_NAME=${VAULTX_DB_NAME:-vaultx}
  NGINX_SITE=${VAULTX_NGINX_SITE:-/etc/nginx/sites-available/vaultx}
  REQ_DIR=${VAULTX_SELFUPDATE_REQUEST_DIR:-/var/lib/vaultx/selfupdate}
  STATE_DIR=${VAULTX_SELFUPDATE_STATE_DIR:-/var/lib/vaultx-selfupdate}
  SERVICE=${VAULTX_SERVICE:-vaultx}
  HEALTH_URL=${VAULTX_HEALTH_URL:-http://127.0.0.1:8000/health/ready}
  HEALTH_TRIES=${VAULTX_HEALTH_TRIES:-45}
  UNIT=${VAULTX_UNIT:-/etc/systemd/system/$SERVICE.service}
  PY=$APP_DIR/venv/bin/python
  STAMP=$(date +%Y%m%d-%H%M%S)
  STARTED=$(date -Is)

  [ "$(id -u)" -eq 0 ] || { echo "start als root" >&2; exit 1; }
  install -d -m 755 "$STATE_DIR"
  LOG=$STATE_DIR/update.log

  exec 9>"$STATE_DIR/lock"
  flock -n 9 || { echo "er loopt al een update" >&2; exit 0; }

  TAG=${1:-}
  if [ -z "$TAG" ]; then
    local req=$REQ_DIR/request
    [ -e "$req" ] || [ -L "$req" ] || exit 0
    if [ -L "$req" ] || [ ! -f "$req" ]; then rm -f "$req"; exit 0; fi
    TAG=$(head -c 120 "$req" | head -n 1 | tr -d '\r\n\t ')
    rm -f "$req"
  fi

  : >"$LOG"
  chmod 644 "$LOG"
  exec > >(tee -a "$LOG") 2>&1

  OLD_SHA=""
  NEW_SHA=""
  OLD_REV=""
  DUMP=""
  RESTARTED=0
  REQS_CHANGED=0

  status() { # status <state> <step> [bericht]
    STATE_FILE=$STATE_DIR/status.json "$PY" -I - "$1" "$2" "${3:-}" "$OLD_SHA" "$TAG" "$STARTED" "$DUMP" "$LOG" <<'PYEOF' || true
import json, os, sys, datetime
state, step, msg, old, tag, started, dump, log = sys.argv[1:9]
try:
    with open(log, encoding="utf-8", errors="replace") as f:
        tail = f.read()[-8000:]
except OSError:
    tail = ""
data = {"state": state, "step": step, "message": msg or None, "from": old[:12] or None, "to": tag,
        "started_at": started, "backup": dump or None, "log": tail,
        "finished_at": None if state == "bezig" else datetime.datetime.now().astimezone().isoformat()}
path = os.environ["STATE_FILE"]
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False)
os.chmod(tmp, 0o644)
os.replace(tmp, path)
PYEOF
  }
  log() { printf '\n==> %s\n' "$*"; status bezig "$*"; }
  fail() { # fout vóór er iets veranderd is
    printf 'FOUT: %s\n' "$1" >&2
    status mislukt "$1" "$1 Er is niets veranderd."
    exit 1
  }
  alembic() { # alembic met de omgeving van de service, als gebruiker vaultx (runuser -u houdt de omgeving)
    (
      cd "$APP_DIR/backend"
      set -a
      # shellcheck disable=SC1090
      . "$ENV_FILE"
      set +a
      runuser -u vaultx -- "$APP_DIR/venv/bin/alembic" "$@"
    )
  }
  healthy() { # healthy <sha>: /health/ready 200 met die commit
    local body
    for _ in $(seq 1 "$HEALTH_TRIES"); do
      if body=$(curl -fsS --max-time 5 "$HEALTH_URL" 2>/dev/null) && printf '%s' "$body" | grep -q "\"$1"; then
        return 0
      fi
      sleep 2
    done
    return 1
  }

  status bezig "controleren"
  [[ "$TAG" =~ ^v?[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]] || fail "Geen geldige release-tag: '$TAG'."
  cd "$APP_DIR"
  [ -z "$(git status --porcelain --untracked-files=no)" ] || fail "Lokale wijzigingen in $APP_DIR (git status)."
  OLD_SHA=$(git rev-parse HEAD)
  OLD_BRANCH=$(git symbolic-ref -q --short HEAD || true)

  log "Releases ophalen van $(git remote get-url origin 2>/dev/null || echo origin)"
  git fetch --prune --tags origin || fail "git fetch mislukt."
  NEW_SHA=$(git rev-parse -q --verify "refs/tags/$TAG^{commit}") || fail "Tag $TAG bestaat niet op de origin."
  [ "$NEW_SHA" != "$OLD_SHA" ] || { status gelukt "klaar" "$TAG draait al."; exit 0; }
  git merge-base --is-ancestor "$OLD_SHA" "$NEW_SHA" ||
    fail "$TAG is niet nieuwer dan wat hier draait; terug naar een oudere versie kan enkel met de hand."
  OLD_REV=$(alembic current 2>/dev/null | awk 'NF{print $1; exit}') || OLD_REV=""
  [ -n "$OLD_REV" ] || fail "Kan de huidige migratie niet lezen (alembic current)."
  echo "nu: $(git rev-parse --short "$OLD_SHA") (migratie $OLD_REV), straks: $TAG ($(git rev-parse --short "$NEW_SHA"))"

  log "Back-up naar $BACKUP_DIR"
  install -d -m 700 "$BACKUP_DIR"
  runuser -u postgres -- pg_dump -Fc "$DB_NAME" >"$BACKUP_DIR/vaultx-$STAMP-voor-$TAG.dump.part" ||
    fail "pg_dump mislukt."
  mv "$BACKUP_DIR/vaultx-$STAMP-voor-$TAG.dump.part" "$BACKUP_DIR/vaultx-$STAMP-voor-$TAG.dump"
  DUMP=$BACKUP_DIR/vaultx-$STAMP-voor-$TAG.dump
  install -m 600 "$ENV_FILE" "$BACKUP_DIR/vaultx-$STAMP.env"
  for f in "$UNIT" "$NGINX_SITE"; do
    if [ -e "$f" ]; then cp -a "$f" "$f.bak-$STAMP"; fi
  done
  echo "database: $DUMP"

  # Vanaf hier: bij elke fout automatisch terug.
  # shellcheck disable=SC2317,SC2329  # via trap ERR
  rollback() {
    trap - ERR
    set +e
    printf '\nFOUT bij het updaten: terug naar %s.\n' "$(git rev-parse --short "$OLD_SHA")" >&2
    status bezig "terugzetten"
    if [ "$RESTARTED" = 1 ]; then
      systemctl stop "$SERVICE"
      local now_rev
      now_rev=$(alembic current 2>/dev/null | awk 'NF{print $1; exit}')
      if [ -n "$now_rev" ] && [ "$now_rev" != "$OLD_REV" ]; then
        echo "migraties terugdraaien: $now_rev -> $OLD_REV"
        if ! alembic downgrade "$OLD_REV"; then
          echo "downgrade mislukt: de back-up terugzetten ($DUMP)" >&2
          runuser -u postgres -- dropdb --if-exists "$DB_NAME" &&
            runuser -u postgres -- createdb -O vaultx -E UTF8 -T template0 "$DB_NAME" &&
            runuser -u postgres -- pg_restore -d "$DB_NAME" "$DUMP"
        fi
      fi
    fi
    if [ -n "$OLD_BRANCH" ]; then git checkout -q -B "$OLD_BRANCH" "$OLD_SHA"; else git checkout -q --detach "$OLD_SHA"; fi
    [ "$REQS_CHANGED" = 1 ] && "$APP_DIR/venv/bin/pip" install --quiet -r backend/requirements.txt
    rm -rf frontend/dist.new
    if [ -d frontend/dist.prev ]; then rm -rf frontend/dist && mv frontend/dist.prev frontend/dist; fi
    for f in "$UNIT" "$NGINX_SITE"; do [ -e "$f.bak-$STAMP" ] && cp -a "$f.bak-$STAMP" "$f"; done
    systemctl daemon-reload
    nginx -t >/dev/null 2>&1 && systemctl reload nginx
    if [ "$RESTARTED" = 1 ]; then
      systemctl start "$SERVICE"
      if healthy "$OLD_SHA"; then
        status teruggezet "klaar" "De update naar $TAG lukte niet; VaultX draait weer op $(git rev-parse --short "$OLD_SHA"). Zie het logboek."
      else
        status mislukt "terugzetten" "De update naar $TAG lukte niet en de vorige versie komt ook niet op. Zet de back-up terug volgens docs/backup.md: $DUMP"
      fi
    else
      status teruggezet "klaar" "De update naar $TAG lukte niet vóór het herstarten; er is niets veranderd. Zie het logboek."
    fi
    exit 1
  }
  trap rollback ERR

  log "Code naar $TAG"
  git checkout -q --detach "$NEW_SHA"

  if ! git diff --quiet "$OLD_SHA" "$NEW_SHA" -- backend/requirements.txt; then
    REQS_CHANGED=1
    log "Python-afhankelijkheden"
    "$APP_DIR/venv/bin/pip" install --quiet -r backend/requirements.txt
  fi

  log "Frontend bouwen"
  rm -rf frontend/dist.new frontend/dist.prev
  (cd frontend && npm ci --no-audit --no-fund && npm run build -- --outDir dist.new --emptyOutDir)
  if [ -d frontend/dist ]; then mv frontend/dist frontend/dist.prev; fi
  mv frontend/dist.new frontend/dist

  log "systemd-unit en nginx-config"
  if ! cmp -s deploy/debian/vaultx.service "$UNIT"; then install -m 644 deploy/debian/vaultx.service "$UNIT"; fi
  if ! cmp -s deploy/debian/nginx-vaultx.conf "$NGINX_SITE"; then install -m 644 deploy/debian/nginx-vaultx.conf "$NGINX_SITE"; fi
  # De TLS-snippet opnieuw schrijven zoals update.sh (bv. de doorsturing naar https van 13/12),
  # enkel als er al https is; het certificaat blijft. Ook de vorige nginx-config werkt ermee.
  if [ -e "${VAULTX_TLS_DIR:-/etc/vaultx/tls}/nginx-tls.conf" ] && [ -e deploy/debian/tls-cert.sh ]; then
    VAULTX_TLS_NO_RELOAD=1 bash deploy/debian/tls-cert.sh >/dev/null
  fi
  systemctl daemon-reload
  nginx -t
  systemctl reload nginx

  log "Herstarten (de migraties lopen bij het starten)"
  RESTARTED=1
  systemctl restart "$SERVICE"
  log "Healthcheck"
  healthy "$NEW_SHA" || false

  trap - ERR
  rm -rf frontend/dist.prev
  for f in "$UNIT" "$NGINX_SITE"; do rm -f "$f.bak-$STAMP"; done
  status gelukt "klaar" "VaultX draait nu op $TAG. Back-up van ervoor: $DUMP"
  printf '\n==> Klaar: VaultX draait op %s\n' "$TAG"
}

main "$@"
