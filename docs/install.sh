#!/usr/bin/env bash
# VaultX installer (v2) for Linux, with Docker:
#
#   curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | bash
#
# Run the same command again to update: it fetches the newest compose.yaml and images and keeps
# your .env. What it does, in order:
#   1. shows this machine next to the minimum and recommended requirements (CPU, memory, disk);
#   2. asks to install Docker with https://get.docker.com when it is missing;
#   3. checks Docker Compose v2;
#   4. new install: checks that the ports are free and lets you choose others when they are not;
#   5. asks to serve VaultX over HTTPS with a self-signed certificate made with openssl;
#   6. downloads compose.yaml from the VaultX repository (branch main) to /opt/vaultx;
#   7. creates /opt/vaultx/.env with random secrets (mode 600), unless it already exists;
#   8. runs "docker compose pull" and "docker compose up -d". When the VaultX images cannot be
#      downloaded (no published release yet, or no access to ghcr.io), it builds them from the
#      source code on GitHub instead: a few minutes, with about 2 GB free memory;
#   9. creates the first admin account (new install), or creates or resets one (update).
#
# Options (arguments after "bash -s --", e.g. curl ... | bash -s -- --reset-admin):
#   --reset-admin        only create an admin account or reset a password, then stop
#   --https              set up HTTPS (also on an existing install), without asking
#   --no-https           do not set up HTTPS and do not ask
#   --renew-cert         make a new self-signed certificate (e.g. after a new IP address)
#   --yes                answer every question with its default (same as NONINTERACTIVE=1)
#
# Optional settings (environment variables):
#   VAULTX_DIR           install directory (default /opt/vaultx)
#   VAULTX_HTTP_PORT     port of the web interface over http for a new install (default 8080)
#   VAULTX_HTTPS_PORT    port over https when HTTPS is set up (default 8443)
#   VAULTX_HTTPS         1: set up HTTPS without asking; 0: do not
#   VAULTX_TLS_NAMES     extra host names or IP addresses for the certificate, comma separated
#   VAULTX_PUBLIC_URL    address people use to open VaultX, for a new install
#                        (default http(s)://<this host>:<port>)
#   VAULTX_ADMIN_USER, VAULTX_ADMIN_EMAIL, VAULTX_ADMIN_PASSWORD
#                        create this admin account without asking (new install)
#   NONINTERACTIVE=1     no questions: install Docker when it is missing, take the next free port
#   VAULTX_SKIP_CHECKS=1 continue when this machine is below the minimum requirements
#   VAULTX_REPO, VAULTX_BRANCH, VAULTX_COMPOSE_URL   where compose.yaml comes from
#   VAULTX_IMAGE, VAULTX_VERSION                     images for a new .env
#                        (default ghcr.io/jbogaert-labs/vaultx, latest)
#   VAULTX_BUILD         auto (default): build the images from the source code when they cannot be
#                        downloaded; always: build without downloading them first; never: stop
#   VAULTX_SOURCE_URL    .tar.gz with the source code to build (default: VAULTX_REPO at the
#                        version in .env, or at VAULTX_BRANCH for "latest")
#
# Everything runs inside main(), so a download that breaks off halfway does nothing.
set -euo pipefail

# Requirements, the same values as in README.md and docs/install.md: the minimum is VaultX without
# optional parts (every plugin off), the recommendation is VaultX with everything (every plugin on,
# with attachments, Links files and backups). Below the minimum the script stops; below the
# recommendation it warns.
MIN_CPUS=1
REC_CPUS=2
MIN_RAM_MB=1024
REC_RAM_MB=2048
MIN_DISK_MB=2048
REC_DISK_MB=10240
# Building the images from the source code (only when they cannot be downloaded) needs more for a
# while: about 2 GB of free memory on top of what already runs.
BUILD_RAM_MB=2048
BUILD_DISK_MB=6144

DOCS_URL="https://docs.jbogaert.be/vaultx/"

say() { printf '==> %s\n' "$*"; }
warn() { printf 'Warning: %s\n' "$*" >&2; }
die() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

# Run a command as root: directly when we are root, otherwise with sudo.
as_root() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  else
    sudo "$@"
  fi
}

has_tty() {
  [ "${NONINTERACTIVE:-0}" != 1 ] && (exec </dev/tty) 2>/dev/null
}

# Ask a yes/no question on the terminal (stdin is this script when it comes from curl). $2 is the
# answer for Enter and without a terminal: y or n.
ask_yes() {
  local answer="" default=${2:-n}
  if ! has_tty; then
    [ "$default" = y ]
    return
  fi
  printf '%s' "$1" >/dev/tty
  read -r answer </dev/tty || answer=""
  [ -n "$answer" ] || answer=$default
  case "$answer" in
    [yY] | [yY][eE][sS]) return 0 ;;
    *) return 1 ;;
  esac
}

# Ask for a value on the terminal; prints the answer, or $2 for Enter and without a terminal.
ask_value() {
  local answer=""
  if has_tty; then
    printf '%s' "$1" >/dev/tty
    read -r answer </dev/tty || answer=""
  fi
  printf '%s' "${answer:-$2}"
}

# Ask for a password twice, without echo. Prints it; empty when there is no terminal.
ask_password() {
  local first="" second=""
  has_tty || return 0
  while :; do
    printf '%s' "$1" >/dev/tty
    read -rs first </dev/tty || first=""
    printf '\n' >/dev/tty
    printf 'Again: ' >/dev/tty
    read -rs second </dev/tty || second=""
    printf '\n' >/dev/tty
    if [ -z "$first" ]; then
      printf 'The password cannot be empty.\n' >/dev/tty
    elif [ "$first" != "$second" ]; then
      printf 'The passwords do not match, try again.\n' >/dev/tty
    else
      break
    fi
  done
  printf '%s' "$first"
}

# Free space in MB on the file system that holds $1 (or its nearest existing parent).
free_mb() {
  local path=$1
  while [ ! -e "$path" ] && [ "$path" != "/" ]; do
    path=$(dirname "$path")
  done
  df -Pk "$path" | awk 'NR == 2 { print int($4 / 1024) }'
}

# Value of KEY in an existing .env (last one wins), or the default.
env_value() {
  local file=$1 key=$2 default=$3 value
  value=$(as_root sed -n "s/^${key}=//p" "$file" | tail -n 1)
  printf '%s' "${value:-$default}"
}

random_hex() {
  od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'
}

check_requirements() {
  local docker_root=$1 machine arch cpus ram_mb disk_mb problems=()

  machine=$(uname -m)
  case "$machine" in
    x86_64 | amd64) arch=amd64 ;;
    aarch64 | arm64) arch=arm64 ;;
    *) die "this CPU ($machine) is not supported: VaultX images exist for amd64 and arm64." ;;
  esac

  cpus=$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)
  ram_mb=$(awk '/^MemTotal:/ { print int($2 / 1024) }' /proc/meminfo)
  disk_mb=$(free_mb "$docker_root")

  # Mark per line: ok (recommended or more), min (between minimum and recommended), LOW (below the
  # minimum). The kernel keeps part of the memory for itself: a machine with 1 GB shows a bit less.
  local cpu_mark=ok ram_mark=ok disk_mark=ok
  [ "$cpus" -ge "$REC_CPUS" ] || cpu_mark=min
  [ "$cpus" -ge "$MIN_CPUS" ] || cpu_mark=LOW
  [ $((ram_mb * 10)) -ge $((REC_RAM_MB * 9)) ] || ram_mark=min
  [ $((ram_mb * 10)) -ge $((MIN_RAM_MB * 9)) ] || ram_mark=LOW
  [ "$disk_mb" -ge "$REC_DISK_MB" ] || disk_mark=min
  [ "$disk_mb" -ge "$MIN_DISK_MB" ] || disk_mark=LOW

  say "This machine ($arch) and what VaultX needs:"
  printf '\n    %-16s %-16s %-12s %-14s\n' "" "This machine" "Minimum" "Recommended"
  printf '    %-16s %-16s %-12s %-14s %s\n' "CPU cores" "$cpus" "$MIN_CPUS" "$REC_CPUS" "$cpu_mark"
  printf '    %-16s %-16s %-12s %-14s %s\n' "Memory" "$ram_mb MB" "$MIN_RAM_MB MB" "$REC_RAM_MB MB" "$ram_mark"
  printf '    %-16s %-16s %-12s %-14s %s\n' "Free disk" "$disk_mb MB" "$MIN_DISK_MB MB" "$REC_DISK_MB MB" "$disk_mark"
  printf '    (free disk in %s)\n\n' "$docker_root"
  printf '    Minimum: VaultX with every plugin off. Recommended: every plugin on, with attachments,\n'
  printf '    Links files and backups.\n\n'

  [ "$cpu_mark" != LOW ] || problems+=("at least $MIN_CPUS CPU core is needed")
  [ "$ram_mark" != LOW ] || problems+=("at least $MIN_RAM_MB MB memory is needed (found $ram_mb MB)")
  [ "$disk_mark" != LOW ] || problems+=("at least $MIN_DISK_MB MB free disk space is needed in $docker_root (found $disk_mb MB)")
  if [ "${#problems[@]}" -gt 0 ]; then
    local p
    for p in "${problems[@]}"; do
      printf 'Error: %s\n' "$p" >&2
    done
    if [ "${VAULTX_SKIP_CHECKS:-0}" = 1 ]; then
      warn "continuing anyway (VAULTX_SKIP_CHECKS=1)"
    else
      die "this machine is below the minimum requirements ($DOCS_URL). Set VAULTX_SKIP_CHECKS=1 to install anyway."
    fi
  elif [ "$cpu_mark$ram_mark$disk_mark" = okokok ]; then
    say "Enough for VaultX with everything (every plugin on)."
  else
    say "Enough for VaultX; below the recommendation where it says 'min' (fine without every plugin on)."
  fi
}

ensure_docker() {
  local tmpdir=$1 version major

  if ! command -v docker >/dev/null 2>&1; then
    say "Docker is not installed."
    if [ "${NONINTERACTIVE:-0}" != 1 ] &&
      ! { has_tty && ask_yes "Install Docker now with the official script from https://get.docker.com? [Y/n] " y; }; then
      die "VaultX needs Docker. Install it (https://docs.docker.com/engine/install/) and run this command again, or run it with NONINTERACTIVE=1 to install Docker without asking."
    fi
    say "Installing Docker"
    curl -fsSL https://get.docker.com -o "$tmpdir/get-docker.sh" || die "could not download https://get.docker.com"
    as_root sh "$tmpdir/get-docker.sh" </dev/null
  fi

  if ! as_root docker info >/dev/null 2>&1; then
    # Freshly installed or stopped: try to start the service.
    if command -v systemctl >/dev/null 2>&1; then
      as_root systemctl enable --now docker >/dev/null 2>&1 || true
    elif command -v service >/dev/null 2>&1; then
      as_root service docker start >/dev/null 2>&1 || true
    fi
    as_root docker info >/dev/null 2>&1 ||
      die "Docker is installed but not running. Start it (for example: sudo systemctl start docker) and run this command again."
  fi

  version=$(as_root docker compose version --short 2>/dev/null) ||
    die "Docker Compose v2 is missing (the 'docker compose' command). Install the docker-compose-plugin package (https://docs.docker.com/compose/install/linux/) and run this command again."
  version=${version#v}
  major=${version%%.*}
  case "$major" in
    '' | *[!0-9]*) die "could not read the version of Docker Compose ($version)." ;;
  esac
  [ "$major" -ge 2 ] || die "Docker Compose $version is too old: VaultX needs Compose v2 or newer."
  say "Docker $(as_root docker version --format '{{.Server.Version}}' 2>/dev/null || echo '?'), Compose $version"
}

port_in_use() {
  local port=$1
  if command -v ss >/dev/null 2>&1; then
    [ -n "$(ss -Hltn "sport = :$port" 2>/dev/null || true)" ] && return 0
  elif command -v netstat >/dev/null 2>&1; then
    netstat -ltn 2>/dev/null | awk '{ print $4 }' | grep -Eq "[:.]$port\$" && return 0
  fi
  # A port published by a stopped container is not listening yet but still taken by Docker.
  if command -v docker >/dev/null 2>&1; then
    as_root docker ps -a --format '{{.Ports}}' 2>/dev/null | grep -Eq "[:.]$port->" && return 0
  fi
  return 1
}

valid_port() {
  case "$1" in
    '' | *[!0-9]*) return 1 ;;
  esac
  [ "$1" -ge 1 ] && [ "$1" -le 65535 ]
}

# Pick a free port for $1 (a name for the messages), starting at $2; $3 is a port that is already
# taken by this installation (the http port when choosing https). Prints the port.
choose_port() {
  local what=$1 port=$2 taken=${3:-} start=$2 answer next
  while :; do
    if ! valid_port "$port"; then
      warn "'$port' is not a port number (1-65535)."
    elif [ "$port" = "$taken" ]; then
      warn "port $port is already used for the other address of VaultX."
    elif port_in_use "$port"; then
      warn "port $port ($what) is already in use on this machine."
    else
      printf '%s' "$port"
      return 0
    fi
    if valid_port "$port"; then next=$((port + 1)); else next=$start; fi
    while port_in_use "$next" || [ "$next" = "$taken" ]; do next=$((next + 1)); done
    if has_tty; then
      answer=$(ask_value "Port for $what [$next]: " "$next")
    else
      say "Taking port $next for $what instead." >&2
      answer=$next
    fi
    port=$answer
  done
}

# The address of this machine on the network (for the URL and the certificate).
host_address() {
  local host
  host=$(ip -4 route get 192.0.2.1 2>/dev/null | awk '{ for (i = 1; i < NF; i++) if ($i == "src") { print $(i + 1); exit } }' || true)
  [ -n "$host" ] || host=$(hostname -I 2>/dev/null | awk '{ print $1 }' || true)
  printf '%s' "${host:-localhost}"
}

# Set KEY=VALUE in an existing .env: replace the line, or add it at the end.
env_set() {
  local file=$1 key=$2 value=$3 tmp
  tmp=$(mktemp)
  as_root cat "$file" >"$tmp"
  if grep -q "^${key}=" "$tmp"; then
    awk -v k="$key" -v v="$value" 'BEGIN { FS = OFS = "=" } $1 == k { print k "=" v; next } { print }' "$tmp" >"$tmp.new"
  else
    { cat "$tmp"; printf '%s=%s\n' "$key" "$value"; } >"$tmp.new"
  fi
  as_root install -m 600 "$tmp.new" "$file"
  rm -f "$tmp" "$tmp.new"
}

write_env() {
  local file=$1 port=$2 url=$3 https_port=$4 secure=false tmp
  [ -z "$https_port" ] || secure=true
  tmp=$(mktemp)
  cat >"$tmp" <<ENV
# VaultX settings, created by install.sh on $(date -u +%Y-%m-%d).
# Keep this file private and back it up: without VAULTX_SECRET_KEY the stored settings of the
# integrations cannot be decrypted. install.sh never overwrites it; after a change, run
# "docker compose up -d" in this directory (or the install command again).
VAULTX_IMAGE=${VAULTX_IMAGE:-ghcr.io/jbogaert-labs/vaultx}
# "latest" follows each new release when you run the install command again; or pin one, e.g. v0.9.0.
VAULTX_VERSION=${VAULTX_VERSION:-latest}
VAULTX_HTTP_PORT=$port
VAULTX_PUBLIC_URL=$url
POSTGRES_PASSWORD=$(random_hex 24)
VAULTX_SECRET_KEY=$(random_hex 32)
# true when VaultX is opened over https (the Bitwarden apps and passkeys need that). install.sh sets
# it with HTTPS; behind your own reverse proxy with TLS, set VAULTX_PUBLIC_URL to the https address
# and this to true.
VAULTX_COOKIE_SECURE=$secure
# Language of the web interface for people who did not choose one (en, nl).
VAULTX_DEFAULT_LOCALE=en
ENV
  if [ -n "$https_port" ]; then
    printf '# Port of the HTTPS proxy with the self-signed certificate (compose.override.yaml).\nVAULTX_HTTPS_PORT=%s\n' "$https_port" >>"$tmp"
  fi
  # mktemp creates the file with mode 600; install keeps the secrets unreadable for others.
  as_root install -m 600 "$tmp" "$file"
  rm -f "$tmp"
}

# openssl on this machine, installed with the package manager after asking.
ensure_openssl() {
  command -v openssl >/dev/null 2>&1 && return 0
  say "openssl is not installed; it is needed to make the certificate."
  if [ "${NONINTERACTIVE:-0}" != 1 ] && ! { has_tty && ask_yes "Install openssl now? [Y/n] " y; }; then
    return 1
  fi
  if command -v apt-get >/dev/null 2>&1; then
    as_root apt-get update -qq </dev/null && as_root apt-get install -y -qq openssl </dev/null
  elif command -v dnf >/dev/null 2>&1; then
    as_root dnf install -y -q openssl </dev/null
  elif command -v yum >/dev/null 2>&1; then
    as_root yum install -y -q openssl </dev/null
  elif command -v apk >/dev/null 2>&1; then
    as_root apk add -q openssl </dev/null
  elif command -v zypper >/dev/null 2>&1; then
    as_root zypper -q install -y openssl </dev/null
  elif command -v pacman >/dev/null 2>&1; then
    as_root pacman -S --noconfirm openssl </dev/null
  fi
  command -v openssl >/dev/null 2>&1
}

# Self-signed certificate in $dir/tls (vaultx.crt, vaultx.key), valid 10 years, with the host name,
# every IP address of this machine and VAULTX_TLS_NAMES as names. An existing certificate is kept
# (put your own there and it stays), unless $2 is 1.
make_certificate() {
  local dir=$1 renew=$2 tmpdir=$3 host fqdn san ip name
  if [ "$renew" != 1 ] && as_root test -s "$dir/tls/vaultx.crt" && as_root test -s "$dir/tls/vaultx.key"; then
    say "Keeping the existing certificate in $dir/tls"
    return 0
  fi
  ensure_openssl || die "openssl is needed for HTTPS. Install it, or run the command again with --no-https."
  host=$(hostname -s 2>/dev/null || hostname)
  fqdn=$(hostname -f 2>/dev/null || echo "$host")
  san="DNS:$host,DNS:localhost,IP:127.0.0.1,IP:::1"
  [ "$fqdn" = "$host" ] || san="$san,DNS:$fqdn"
  for ip in $(hostname -I 2>/dev/null || true); do
    case ",$san," in *",IP:$ip,"*) ;; *) san="$san,IP:$ip" ;; esac
  done
  local IFS_OLD=$IFS
  IFS=,
  for name in ${VAULTX_TLS_NAMES:-}; do
    name=$(printf '%s' "$name" | tr -d ' ')
    [ -n "$name" ] || continue
    if [[ $name =~ ^[0-9.]+$ || $name == *:* ]]; then
      san="$san,IP:$name"
    else
      san="$san,DNS:$name"
    fi
  done
  IFS=$IFS_OLD
  openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 3650 \
    -keyout "$tmpdir/vaultx.key" -out "$tmpdir/vaultx.crt" \
    -subj "/CN=$host" -addext "subjectAltName=$san" \
    -addext "keyUsage=digitalSignature,keyEncipherment" -addext "extendedKeyUsage=serverAuth" \
    >/dev/null 2>&1 || die "openssl could not make the certificate (it needs OpenSSL 1.1.1 or newer)."
  as_root install -d -m 750 "$dir/tls"
  as_root install -m 644 "$tmpdir/vaultx.crt" "$dir/tls/vaultx.crt"
  as_root install -m 600 "$tmpdir/vaultx.key" "$dir/tls/vaultx.key"
  rm -f "$tmpdir/vaultx.key"
  say "Made a self-signed certificate for: ${san//,/, }"
}

# An nginx in front of the web interface that serves https with the certificate in $dir/tls. Docker
# Compose reads compose.override.yaml next to compose.yaml by itself; install.sh only rewrites these
# two files, never .env.
write_https_proxy() {
  local dir=$1 tmp
  tmp=$(mktemp)
  cat >"$tmp" <<'NGINX'
# HTTPS in front of the VaultX web interface, written by install.sh (it rewrites this file).
map $http_upgrade $vaultx_connection {
    default upgrade;
    ""      "";
}

server {
    listen 8443 ssl;
    http2 on;
    server_name _;
    server_tokens off;

    ssl_certificate     /etc/vaultx-tls/vaultx.crt;
    ssl_certificate_key /etc/vaultx-tls/vaultx.key;
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_session_cache   shared:vaultx_tls:1m;

    # The web interface sets the limits per path; this proxy passes everything on.
    client_max_body_size 0;

    location / {
        proxy_pass http://web:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $vaultx_connection;
        proxy_request_buffering off;
        proxy_buffering off;
        proxy_read_timeout 1h;
    }
}
NGINX
  as_root install -m 644 "$tmp" "$dir/tls/nginx.conf"
  cat >"$tmp" <<'YAML'
# HTTPS for VaultX with a self-signed certificate, written by install.sh (it rewrites this file).
# Docker Compose reads it next to compose.yaml. Remove it (and VAULTX_HTTPS_PORT from .env) to stop
# serving https; then run "docker compose up -d --remove-orphans".
services:
  tls:
    image: nginx:stable-alpine
    restart: unless-stopped
    ports:
      - "${VAULTX_HTTPS_PORT:-8443}:8443"
    volumes:
      - ./tls/nginx.conf:/etc/nginx/conf.d/default.conf:ro
      - ./tls/vaultx.crt:/etc/vaultx-tls/vaultx.crt:ro
      - ./tls/vaultx.key:/etc/vaultx-tls/vaultx.key:ro
    depends_on:
      - web
    networks: [egress]
YAML
  as_root install -m 644 "$tmp" "$dir/compose.override.yaml"
  rm -f "$tmp"
}

# Run "python -m app.cli $@" in the backend, with the password on stdin.
cli_with_password() {
  local dir=$1 password=$2
  shift 2
  printf '%s\n' "$password" | (cd "$dir" && as_root docker compose exec -T backend python -m app.cli "$@" --password-stdin)
}

create_admin() {
  local dir=$1 user=${VAULTX_ADMIN_USER:-} email=${VAULTX_ADMIN_EMAIL:-} password=${VAULTX_ADMIN_PASSWORD:-} tries=0
  if [ -n "$user" ] && [ -n "$email" ] && [ -n "$password" ]; then
    cli_with_password "$dir" "$password" create-user --username "$user" --email "$email" --admin
    return
  fi
  has_tty || return 1
  user=$(ask_value "Username [admin]: " admin)
  while [ -z "$email" ]; do
    email=$(ask_value "Email address: " "")
  done
  while [ "$tries" -lt 3 ]; do
    password=$(ask_password "Password: ")
    if cli_with_password "$dir" "$password" create-user --username "$user" --email "$email" --admin; then
      return 0
    fi
    tries=$((tries + 1))
    [ "$tries" -lt 3 ] && warn "that did not work (see above); try again."
  done
  return 1
}

reset_admin() {
  local dir=$1 login password tries=0
  login=$(ask_value "Username or email address of the account [admin]: " admin)
  while [ "$tries" -lt 3 ]; do
    password=$(ask_password "New password: ")
    if cli_with_password "$dir" "$password" set-password "$login"; then
      say "The other sessions of $login that used the old password are logged out."
      return 0
    fi
    tries=$((tries + 1))
    [ "$tries" -lt 3 ] && warn "that did not work (see above); try again."
  done
  return 1
}

# Admin account: a new install asks to create one; an update (or --reset-admin) asks whether to
# create or reset one.
admin_step() {
  local dir=$1 new_install=$2 forced=$3 sudo_hint=$4 choice
  local by_hand="cd $dir && ${sudo_hint}docker compose exec backend python -m app.cli create-user --username admin --email you@example.com --admin"
  if [ "$new_install" = 1 ]; then
    if [ -n "${VAULTX_ADMIN_USER:-}${VAULTX_ADMIN_PASSWORD:-}" ] || { has_tty && ask_yes "Create the first admin account now? [Y/n] " y; }; then
      say "Creating the admin account"
      create_admin "$dir" && return 0
      warn "no admin account was created. Make one later with: $by_hand"
    else
      printf '\nCreate the first (admin) account later; it asks for the password:\n\n  %s\n' "$by_hand"
    fi
    return 0
  fi
  if [ "$forced" = 1 ] || { has_tty && ask_yes "Create or reset an admin account now? [y/N] " n; }; then
    has_tty || die "creating or resetting an account needs a terminal (run the command in a terminal)."
    choice=$(ask_value "  1) reset the password of an existing account
  2) create a new admin account
Choose [1]: " 1)
    if [ "$choice" = 2 ]; then
      create_admin "$dir" || warn "no account was created."
    else
      reset_admin "$dir" || warn "the password was not changed."
    fi
  fi
}

# Build the images from the source code when they cannot be downloaded: VAULTX_REPO at the version
# in .env (a release tag such as v0.9.0), or at VAULTX_BRANCH for "latest".
build_images() {
  local dir=$1 repo=$2 ref=$3 tmpdir=$4 source_url=${VAULTX_SOURCE_URL:-} sha="" ram_mb disk_mb docker_root

  # Free memory now (MemAvailable; very old kernels only know MemFree), not the total.
  ram_mb=$(awk '/^MemAvailable:/ { a = $2 } /^MemFree:/ { f = $2 } END { print int((a ? a : f) / 1024) }' /proc/meminfo)
  [ "$ram_mb" -ge "$BUILD_RAM_MB" ] ||
    warn "building needs about $BUILD_RAM_MB MB free memory for a while ($ram_mb MB free now): it may fail or be slow. Stop other programs or add swap first."
  docker_root=$(as_root docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /var/lib/docker)
  disk_mb=$(free_mb "$docker_root")
  [ "$disk_mb" -ge "$BUILD_DISK_MB" ] ||
    warn "building needs about $BUILD_DISK_MB MB free disk space in $docker_root (found $disk_mb MB)."

  as_root docker buildx version >/dev/null 2>&1 ||
    die "building the images needs Docker Buildx (package docker-buildx-plugin, see https://docs.docker.com/engine/install/)."

  if [ -z "$source_url" ]; then
    # The exact commit, so that Settings > About & updates shows it. Not known: built anyway.
    sha=$(curl -fsSL --max-time 20 -H 'Accept: application/vnd.github.sha' \
      "https://api.github.com/repos/$repo/commits/$ref" 2>/dev/null || true)
    [[ $sha =~ ^[0-9a-f]{40}$ ]] || sha=""
    source_url="https://codeload.github.com/$repo/tar.gz/${sha:-$ref}"
    say "Building the images from the source code of https://github.com/$repo ($ref${sha:+, commit ${sha:0:7}}). This takes a few minutes."
  else
    say "Building the images from the source code in $source_url. This takes a few minutes."
  fi
  curl -fsSL "$source_url" -o "$tmpdir/source.tar.gz" ||
    die "could not download the source code ($source_url). Check the network, VAULTX_REPO and VAULTX_VERSION."
  mkdir -p "$tmpdir/source"
  tar -xzf "$tmpdir/source.tar.gz" -C "$tmpdir/source" --strip-components=1 ||
    die "could not unpack the source code ($source_url)."
  [ -f "$tmpdir/source/docker/backend.Dockerfile" ] && [ -f "$tmpdir/source/docker/frontend.Dockerfile" ] ||
    die "$source_url is not the source code of VaultX."

  # The database image is downloaded as usual; migrate uses the image of the backend.
  (cd "$dir" && as_root docker compose pull db </dev/null) ||
    die "could not download the database image (PostgreSQL). Check the network."
  (cd "$dir" && as_root env VAULTX_SOURCE="$tmpdir/source" VAULTX_COMMIT="$sha" \
    VAULTX_BUILD_DATE="$(date -u +%Y-%m-%dT%H:%M:%SZ)" docker compose build --pull backend web </dev/null) ||
    die "building the images failed (see above). The documentation lists what building needs: $DOCS_URL"
}

wait_until_up() {
  local port=$1 i
  for i in $(seq 1 60); do
    if curl -fs -o /dev/null --noproxy '*' --max-time 3 "http://127.0.0.1:$port/health" 2>/dev/null; then
      return 0
    fi
    [ "$i" -lt 60 ] && sleep 2
  done
  return 1
}

main() {
  local repo=${VAULTX_REPO:-jbogaert-labs/vaultx}
  local branch=${VAULTX_BRANCH:-main}
  local compose_url=${VAULTX_COMPOSE_URL:-https://raw.githubusercontent.com/$repo/$branch/compose.yaml}
  local dir=${VAULTX_DIR:-/opt/vaultx}
  local build=${VAULTX_BUILD:-auto}
  local https=${VAULTX_HTTPS:-ask} renew_cert=0 only_admin=0
  local docker_root=/var/lib/docker new_install=0 port url host tmpdir version sudo_hint="" https_port="" arg

  for arg in "$@"; do
    case "$arg" in
      --reset-admin) only_admin=1 ;;
      --https) https=1 ;;
      --no-https) https=0 ;;
      --renew-cert) renew_cert=1 ;;
      --yes) export NONINTERACTIVE=1 ;;
      -h | --help)
        sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]:-/dev/null}" 2>/dev/null | sed 's/^# \{0,1\}//; /^set -euo/d' ||
          printf 'See %s\n' "$DOCS_URL"
        return 0
        ;;
      *) die "unknown option: $arg (see the top of install.sh or $DOCS_URL)" ;;
    esac
  done

  [ "$(uname -s)" = Linux ] || die "this installer is for Linux. On Windows use: irm ${DOCS_URL}install.ps1 | iex"
  case "$build" in
    auto | always | never) ;;
    *) die "VAULTX_BUILD must be auto, always or never (found '$build')." ;;
  esac
  command -v curl >/dev/null 2>&1 || die "curl is needed."
  if [ "$(id -u)" -ne 0 ]; then
    command -v sudo >/dev/null 2>&1 || die "run this as root, or install sudo."
    sudo_hint="sudo "
    say "Some steps need root: sudo may ask for your password."
    as_root true
  fi

  printf '\n  VaultX installer v2\n  %s\n\n' "$DOCS_URL"

  tmpdir=$(mktemp -d)
  # shellcheck disable=SC2064 # expand now: tmpdir is local to main
  trap "rm -rf '$tmpdir'" EXIT

  if [ "$only_admin" = 1 ]; then
    as_root test -e "$dir/compose.yaml" || die "VaultX is not installed in $dir (set VAULTX_DIR)."
    admin_step "$dir" 0 1 "$sudo_hint"
    return 0
  fi

  if command -v docker >/dev/null 2>&1 && as_root docker info >/dev/null 2>&1; then
    docker_root=$(as_root docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /var/lib/docker)
  fi
  check_requirements "$docker_root"
  ensure_docker "$tmpdir"

  as_root test -e "$dir/.env" || new_install=1

  # Ports and HTTPS. A new install chooses them; an update keeps .env and only adds HTTPS when asked.
  if [ "$new_install" = 1 ]; then
    port=$(choose_port "http" "${VAULTX_HTTP_PORT:-8080}")
    say "Web interface over http on port $port"
  else
    port=$(env_value "$dir/.env" VAULTX_HTTP_PORT 8080)
    https_port=$(env_value "$dir/.env" VAULTX_HTTPS_PORT "")
  fi
  if [ -z "$https_port" ]; then
    if [ "$https" = ask ]; then
      if [ "$new_install" = 1 ]; then
        printf '\n  The Bitwarden apps, passkeys and the web vault need https. Without your own reverse\n'
        printf '  proxy (such as Nginx Proxy Manager), VaultX can serve https itself with a\n'
        printf '  self-signed certificate made with openssl (the browser warns about it once).\n\n'
        ask_yes "Set up HTTPS with a self-signed certificate? [Y/n] " y && https=1 || https=0
      else
        https=0
      fi
    fi
    if [ "$https" = 1 ]; then
      https_port=$(choose_port "https" "${VAULTX_HTTPS_PORT:-8443}" "$port")
      say "Web interface over https on port $https_port"
    fi
  fi

  say "Downloading compose.yaml from $compose_url"
  curl -fsSL "$compose_url" -o "$tmpdir/compose.yaml" || die "could not download $compose_url"
  grep -q '^services:' "$tmpdir/compose.yaml" || die "$compose_url is not a compose file."
  as_root install -d -m 755 "$dir"
  as_root install -m 644 "$tmpdir/compose.yaml" "$dir/compose.yaml"

  host=$(host_address)
  if [ "$new_install" = 1 ]; then
    if [ -n "$https_port" ]; then
      url=${VAULTX_PUBLIC_URL:-https://$host:$https_port}
    else
      url=${VAULTX_PUBLIC_URL:-http://$host:$port}
    fi
    write_env "$dir/.env" "$port" "$url" "$https_port"
    say "Created $dir/.env with random secrets (mode 600). Back it up."
  else
    say "Keeping the existing $dir/.env"
    if [ -n "$https_port" ] && [ -z "$(env_value "$dir/.env" VAULTX_HTTPS_PORT "")" ]; then
      # HTTPS added to an existing install: point the address and the cookies at https.
      env_set "$dir/.env" VAULTX_HTTPS_PORT "$https_port"
      url=$(env_value "$dir/.env" VAULTX_PUBLIC_URL "")
      case "$url" in
        "" | http://*:"$port" | http://*:"$port"/) env_set "$dir/.env" VAULTX_PUBLIC_URL "https://$host:$https_port" ;;
        *) warn "VAULTX_PUBLIC_URL in $dir/.env stays $url; change it to the https address if people use that." ;;
      esac
      env_set "$dir/.env" VAULTX_COOKIE_SECURE true
      say "Added HTTPS to $dir/.env"
    fi
  fi
  if [ -n "$https_port" ]; then
    make_certificate "$dir" "$renew_cert" "$tmpdir"
    write_https_proxy "$dir"
  elif [ "$renew_cert" = 1 ]; then
    warn "--renew-cert: HTTPS is not set up here (no VAULTX_HTTPS_PORT in $dir/.env)."
  fi

  port=$(env_value "$dir/.env" VAULTX_HTTP_PORT 8080)
  url=$(env_value "$dir/.env" VAULTX_PUBLIC_URL "http://localhost:$port")
  version=$(env_value "$dir/.env" VAULTX_VERSION latest)
  # The source code for a build: the release tag of VAULTX_VERSION, or the branch for "latest".
  [ "$version" != latest ] || version=$branch

  if [ "$build" = always ]; then
    build_images "$dir" "$repo" "$version" "$tmpdir"
    [ -z "$https_port" ] || (cd "$dir" && as_root docker compose pull tls </dev/null) || die "could not download the nginx image for HTTPS."
  else
    say "Downloading the images"
    if ! (cd "$dir" && as_root docker compose pull </dev/null); then
      [ "$build" = auto ] ||
        die "could not download the images. Check the network, and that VAULTX_IMAGE and VAULTX_VERSION in $dir/.env exist."
      warn "the VaultX images could not be downloaded (no published release yet, or no access to the registry): building them instead."
      build_images "$dir" "$repo" "$version" "$tmpdir"
      [ -z "$https_port" ] || (cd "$dir" && as_root docker compose pull tls </dev/null) || die "could not download the nginx image for HTTPS."
    fi
  fi
  say "Starting VaultX (database, migrations, backend, web interface${https_port:+, https})"
  (cd "$dir" && as_root docker compose up -d --remove-orphans </dev/null)
  # A new certificate: the running proxy reads it only after a restart.
  [ "$renew_cert" != 1 ] || [ -z "$https_port" ] || (cd "$dir" && as_root docker compose restart tls >/dev/null 2>&1) || true
  # Images of an earlier build that nothing uses any more: only those of VaultX, nothing else of Docker.
  as_root docker image prune -f --filter label=com.docker.compose.project=vaultx >/dev/null 2>&1 || true

  if wait_until_up "$port"; then
    say "VaultX is running."
    admin_step "$dir" "$new_install" 0 "$sudo_hint"
  else
    warn "VaultX did not answer on port $port within 2 minutes. Look at: cd $dir && ${sudo_hint}docker compose logs"
  fi

  printf '\n  Open VaultX:    %s\n' "$url"
  [ -z "$https_port" ] || printf '                  (also http://%s:%s; the browser warns once about the self-signed certificate)\n' "$host" "$port"
  printf '  Documentation:  %s\n  Files:          %s (compose.yaml, .env%s)\n' "$DOCS_URL" "$dir" "${https_port:+, compose.override.yaml, tls/}"
  [ -n "$https_port" ] || printf '\nFor the Bitwarden apps and passkeys, VaultX needs HTTPS: run the command again with\n"bash -s -- --https", or put it behind your own reverse proxy (see the documentation).\n'
  printf '\nTo update later, run the same install command again. Admin account: add "bash -s -- --reset-admin".\n'
}

main "$@"
