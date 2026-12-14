#!/usr/bin/env bash
# VaultX installer for Linux, with Docker:
#
#   curl -fsSL https://docs.jbogaert.be/vaultx/install.sh | bash
#
# Run the same command again to update: it fetches the newest compose.yaml and images and keeps
# your .env. What it does, in order:
#   1. checks the CPU (amd64 or arm64), the memory and the free disk space;
#   2. installs Docker with https://get.docker.com when it is missing (after asking you);
#   3. checks Docker Compose v2;
#   4. downloads compose.yaml from the VaultX repository (branch main) to /opt/vaultx;
#   5. creates /opt/vaultx/.env with random secrets (mode 600), unless it already exists;
#   6. runs "docker compose pull" and "docker compose up -d" and shows the address. When the VaultX
#      images cannot be downloaded (no published release yet, or no access to ghcr.io), it builds
#      them from the source code on GitHub instead: a few minutes, with about 2 GB free memory.
#
# Optional settings (environment variables):
#   VAULTX_DIR           install directory (default /opt/vaultx)
#   VAULTX_HTTP_PORT     port of the web interface for a new install (default 8080)
#   VAULTX_PUBLIC_URL    address people use to open VaultX, for a new install
#                        (default http://<this host>:<port>)
#   NONINTERACTIVE=1     install Docker without asking when it is missing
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

# Ask a yes/no question on the terminal (stdin is this script when it comes from curl).
ask_yes() {
  local answer=""
  if ! (exec </dev/tty) 2>/dev/null; then
    return 1
  fi
  printf '%s' "$1" >/dev/tty
  read -r answer </dev/tty || answer=""
  case "$answer" in
    [yY] | [yY][eE][sS]) return 0 ;;
    *) return 1 ;;
  esac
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
  say "This machine: $arch, $cpus CPU core(s), $ram_mb MB memory, $disk_mb MB free in $docker_root"

  # The kernel keeps part of the memory for itself: a machine with 1 GB shows a bit less.
  [ "$cpus" -ge "$MIN_CPUS" ] || problems+=("at least $MIN_CPUS CPU core is needed")
  [ $((ram_mb * 10)) -ge $((MIN_RAM_MB * 9)) ] || problems+=("at least $MIN_RAM_MB MB memory is needed (found $ram_mb MB)")
  [ "$disk_mb" -ge "$MIN_DISK_MB" ] || problems+=("at least $MIN_DISK_MB MB free disk space is needed in $docker_root (found $disk_mb MB)")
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
  fi

  local short=() list="" s
  [ "$cpus" -ge "$REC_CPUS" ] || short+=("$REC_CPUS CPU cores")
  [ $((ram_mb * 10)) -ge $((REC_RAM_MB * 9)) ] || short+=("$REC_RAM_MB MB memory")
  [ "$disk_mb" -ge "$REC_DISK_MB" ] || short+=("$REC_DISK_MB MB free disk space")
  if [ "${#short[@]}" -eq 0 ]; then
    say "Enough for VaultX with everything (every plugin on)."
    return
  fi
  for s in "${short[@]}"; do
    list="${list:+$list, }$s"
  done
  [ "${#problems[@]}" -gt 0 ] || say "Enough for VaultX without optional parts (every plugin off)."
  warn "with everything (every plugin on, with attachments, Links files and backups) VaultX recommends $list."
}

ensure_docker() {
  local tmpdir=$1 version major

  if ! command -v docker >/dev/null 2>&1; then
    say "Docker is not installed."
    if [ "${NONINTERACTIVE:-0}" != 1 ] &&
      ! ask_yes "Install Docker now with the official script from https://get.docker.com? [y/N] "; then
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
  command -v ss >/dev/null 2>&1 || return 1
  [ -n "$(ss -Hltn "sport = :$1" 2>/dev/null || true)" ]
}

write_env() {
  local file=$1 port=$2 url=$3 tmp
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
# Plain http, fine for a first test on your own network. The Bitwarden apps and passkeys need
# HTTPS: put VaultX behind a reverse proxy, set VAULTX_PUBLIC_URL to the https address and this to true.
VAULTX_COOKIE_SECURE=false
# Language of the web interface for people who did not choose one (en, nl).
VAULTX_DEFAULT_LOCALE=en
ENV
  # mktemp creates the file with mode 600; install keeps the secrets unreadable for others.
  as_root install -m 600 "$tmp" "$file"
  rm -f "$tmp"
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
  local docker_root=/var/lib/docker new_install=0 port url host tmpdir version sudo_hint=""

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

  tmpdir=$(mktemp -d)
  # shellcheck disable=SC2064 # expand now: tmpdir is local to main
  trap "rm -rf '$tmpdir'" EXIT

  if command -v docker >/dev/null 2>&1 && as_root docker info >/dev/null 2>&1; then
    docker_root=$(as_root docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /var/lib/docker)
  fi
  check_requirements "$docker_root"
  ensure_docker "$tmpdir"

  say "Downloading compose.yaml from $compose_url"
  curl -fsSL "$compose_url" -o "$tmpdir/compose.yaml" || die "could not download $compose_url"
  grep -q '^services:' "$tmpdir/compose.yaml" || die "$compose_url is not a compose file."
  as_root install -d -m 755 "$dir"
  as_root install -m 644 "$tmpdir/compose.yaml" "$dir/compose.yaml"

  if as_root test -e "$dir/.env"; then
    say "Keeping the existing $dir/.env"
  else
    new_install=1
    port=${VAULTX_HTTP_PORT:-8080}
    if port_in_use "$port"; then
      die "port $port is already in use. Run the command again with another port, for example: curl -fsSL ${DOCS_URL}install.sh | VAULTX_HTTP_PORT=8081 bash"
    fi
    host=$(ip -4 route get 192.0.2.1 2>/dev/null | awk '{ for (i = 1; i < NF; i++) if ($i == "src") { print $(i + 1); exit } }' || true)
    [ -n "$host" ] || host=$(hostname -I 2>/dev/null | awk '{ print $1 }' || true)
    url=${VAULTX_PUBLIC_URL:-http://${host:-localhost}:$port}
    write_env "$dir/.env" "$port" "$url"
    say "Created $dir/.env with random secrets (mode 600). Back it up."
  fi
  port=$(env_value "$dir/.env" VAULTX_HTTP_PORT 8080)
  url=$(env_value "$dir/.env" VAULTX_PUBLIC_URL "http://localhost:$port")
  version=$(env_value "$dir/.env" VAULTX_VERSION latest)
  # The source code for a build: the release tag of VAULTX_VERSION, or the branch for "latest".
  [ "$version" != latest ] || version=$branch

  if [ "$build" = always ]; then
    build_images "$dir" "$repo" "$version" "$tmpdir"
  else
    say "Downloading the images"
    if ! (cd "$dir" && as_root docker compose pull </dev/null); then
      [ "$build" = auto ] ||
        die "could not download the images. Check the network, and that VAULTX_IMAGE and VAULTX_VERSION in $dir/.env exist."
      warn "the VaultX images could not be downloaded (no published release yet, or no access to the registry): building them instead."
      build_images "$dir" "$repo" "$version" "$tmpdir"
    fi
  fi
  say "Starting VaultX (database, migrations, backend, web interface)"
  (cd "$dir" && as_root docker compose up -d --remove-orphans </dev/null)
  # Images of an earlier build that nothing uses any more: only those of VaultX, nothing else of Docker.
  as_root docker image prune -f --filter label=com.docker.compose.project=vaultx >/dev/null 2>&1 || true

  if wait_until_up "$port"; then
    say "VaultX is running."
  else
    warn "VaultX did not answer on port $port within 2 minutes. Look at: cd $dir && ${sudo_hint}docker compose logs"
  fi

  printf '\n  Open VaultX:    %s\n  Documentation:  %s\n  Files:          %s (compose.yaml, .env)\n' "$url" "$DOCS_URL" "$dir"
  if [ "$new_install" = 1 ]; then
    cat <<MSG

Create the first (admin) account; it asks for the password:

  cd $dir && ${sudo_hint}docker compose exec backend python -m app.cli create-user --username admin --email you@example.com --admin

For the Bitwarden apps and passkeys, put VaultX behind HTTPS (see the documentation).
MSG
  fi
  printf '\nTo update later, run the same install command again.\n'
}

main "$@"
