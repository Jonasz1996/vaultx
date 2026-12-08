#!/bin/sh
# VaultX SSO-plugin: Authentik-knop voor OPNsense.
# VaultX kopieert deze map naar /root/vaultx-sso/opnsense-authentik/ en draait:
#   sh vaultx-install.sh install   SHA256SUMS controleren, bestanden plaatsen; config.json enkel als
#                                  er nog geen config is
#   sh vaultx-install.sh status    JSON met versie, SHA-256 van de bundel en wat er staat
#   sh vaultx-install.sh uninstall knop weghalen (config blijft), gewone login blijft werken
# PREFIX (leeg op de firewall) is enkel voor de tests van VaultX.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
P="${PREFIX:-}"
CFG="$P/usr/local/etc/authentik-sso.json"
VER="$P/usr/local/etc/authentik-sso.version"
SHA="$P/usr/local/etc/authentik-sso.sha256"
INC="$P/usr/local/etc/inc/authentik_sso.inc"
WWW="$P/usr/local/www/authentik-sso"
SSO="$P/usr/local/opnsense/mvc/app/library/OPNsense/Auth/SSOProviders/AuthentikOIDC.php"
VERSION=$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$HERE/plugin.json" | head -n 1)

own() {
    # Op de firewall root:wheel; in de tests van VaultX bestaat wheel niet altijd.
    if [ -z "$P" ]; then chown root:wheel "$@"; fi
}

sha() {
    # sha256sum (Linux, FreeBSD 14) of sha256 (oudere FreeBSD/OPNsense).
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | cut -d' ' -f1
    else
        sha256 -q "$1"
    fi
}

verify() {
    # Elk bestand van de bundel tegen SHA256SUMS; bij een afwijking niets plaatsen.
    [ -f "$HERE/SHA256SUMS" ] || { echo "SHA256SUMS ontbreekt: bundel onvolledig" >&2; exit 3; }
    while read -r want rel; do
        case "$rel" in '' | /* | *..*) echo "onverwacht pad in SHA256SUMS: $rel" >&2; exit 3 ;; esac
        if [ ! -f "$HERE/$rel" ] || [ "$(sha "$HERE/$rel")" != "$want" ]; then
            echo "bundel beschadigd: $rel klopt niet met SHA256SUMS, niets geïnstalleerd" >&2
            exit 3
        fi
    done < "$HERE/SHA256SUMS"
}

case "${1:-}" in
status)
    inst=false; cfg=false; v=""
    [ -f "$INC" ] && [ -f "$WWW/login.php" ] && [ -f "$WWW/callback.php" ] && [ -f "$SSO" ] && inst=true
    [ -f "$CFG" ] && cfg=true
    [ -f "$VER" ] && v=$(head -n 1 "$VER")
    h=""; [ -f "$SHA" ] && h=$(head -n 1 "$SHA")
    printf '{"installed": %s, "config": %s, "version": "%s", "bundle": "%s", "sha256": "%s"}\n' \
        "$inst" "$cfg" "$v" "$VERSION" "$h"
    ;;
install)
    verify
    if command -v php >/dev/null 2>&1; then
        for f in authentik_sso.inc login.php callback.php AuthentikOIDC.php; do
            php -l "$HERE/files/$f" >/dev/null
        done
    fi
    mkdir -p "$(dirname "$INC")" "$WWW" "$(dirname "$SSO")"
    for pair in "authentik_sso.inc:$INC" "login.php:$WWW/login.php" \
                "callback.php:$WWW/callback.php" "AuthentikOIDC.php:$SSO"; do
        src="$HERE/files/${pair%%:*}"; dst="${pair#*:}"
        cp "$src" "$dst.vaultx-new"; chmod 0644 "$dst.vaultx-new"; own "$dst.vaultx-new"
        mv -f "$dst.vaultx-new" "$dst"
    done
    if [ ! -f "$CFG" ] && [ -f "$HERE/config.json" ]; then
        cp "$HERE/config.json" "$CFG"; chmod 0640 "$CFG"; own "$CFG"
        echo "config aangemaakt"
    elif [ -f "$CFG" ]; then
        echo "bestaande config behouden"
    fi
    echo "$VERSION" > "$VER"
    sha "$HERE/SHA256SUMS" > "$SHA"
    echo "geinstalleerd $VERSION (bundel sha256 $(cat "$SHA"))"
    ;;
uninstall)
    rm -f "$SSO" "$INC" "$VER" "$SHA"
    rm -rf "$WWW"
    echo "verwijderd (config blijft staan), gewone login werkt zoals voorheen"
    ;;
*)
    echo "gebruik: sh vaultx-install.sh install|status|uninstall" >&2
    exit 2
    ;;
esac
