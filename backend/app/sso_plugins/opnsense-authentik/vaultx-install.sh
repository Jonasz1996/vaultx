#!/bin/sh
# VaultX SSO-plugin: Authentik-knop voor OPNsense.
# VaultX kopieert deze map naar /root/vaultx-sso/opnsense-authentik/ en draait:
#   sh vaultx-install.sh install   SHA256SUMS controleren, bestanden plaatsen; config.json enkel als
#                                  er nog geen config is
#   sh vaultx-install.sh status    JSON met versie, SHA-256 van de bundel, wat er staat en welke
#                                  geplaatste bestanden niet meer kloppen met de bundel (changes)
#   sh vaultx-install.sh uninstall knop weghalen (config blijft), gewone login blijft werken
# PREFIX (leeg op de firewall) is enkel voor de tests van VaultX.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
P="${PREFIX:-}"
CFG="$P/usr/local/etc/authentik-sso.json"
VER="$P/usr/local/etc/authentik-sso.version"
SHA="$P/usr/local/etc/authentik-sso.sha256"
# SHA256SUMS van de geïnstalleerde bundel: daarmee ziet status wat er op het toestel gewijzigd is.
SUMS="$P/usr/local/etc/authentik-sso.sha256sums"
INC="$P/usr/local/etc/inc/authentik_sso.inc"
WWW="$P/usr/local/www/authentik-sso"
SSO="$P/usr/local/opnsense/mvc/app/library/OPNsense/Auth/SSOProviders/AuthentikOIDC.php"
VERSION=$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$HERE/plugin.json" | head -n 1)
# Bestand in de bundel : plaats op het toestel (zonder PREFIX).
PAIRS="authentik_sso.inc:/usr/local/etc/inc/authentik_sso.inc
login.php:/usr/local/www/authentik-sso/login.php
callback.php:/usr/local/www/authentik-sso/callback.php
AuthentikOIDC.php:/usr/local/opnsense/mvc/app/library/OPNsense/Auth/SSOProviders/AuthentikOIDC.php"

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

sum_of() {
    # Verwachte SHA-256 van files/$1 volgens het SHA256SUMS-bestand $2 (leeg als het er niet in staat).
    while read -r h rel; do
        if [ "$rel" = "files/$1" ]; then echo "$h"; return 0; fi
    done < "$2"
    return 0
}

changes() {
    # JSON-lijst van geplaatste bestanden die niet meer kloppen met de geïnstalleerde bundel.
    out=""
    for pair in $PAIRS; do
        name=${pair%%:*}; dst=${pair#*:}; w=$(sum_of "$name" "$SUMS")
        [ -n "$w" ] || continue
        if [ ! -f "$P$dst" ]; then
            state=ontbreekt
        elif [ "$(sha "$P$dst")" != "$w" ]; then
            state=gewijzigd
        else
            continue
        fi
        out="$out${out:+, }{\"path\": \"$dst\", \"state\": \"$state\"}"
    done
    echo "[$out]"
}

case "${1:-}" in
status)
    inst=false; cfg=false; v=""
    [ -f "$INC" ] && [ -f "$WWW/login.php" ] && [ -f "$WWW/callback.php" ] && [ -f "$SSO" ] && inst=true
    [ -f "$CFG" ] && cfg=true
    [ -f "$VER" ] && v=$(head -n 1 "$VER")
    h=""; [ -f "$SHA" ] && h=$(head -n 1 "$SHA")
    # checked: false als deze installer de plugin niet (of vóór VaultX 124) plaatste: dan is er geen
    # SHA256SUMS van de geïnstalleerde bundel om mee te vergelijken.
    checked=false; ch="[]"
    if [ -f "$VER" ] && [ -f "$SUMS" ]; then checked=true; ch=$(changes); fi
    printf '{"installed": %s, "config": %s, "version": "%s", "bundle": "%s", "sha256": "%s", "checked": %s, "changes": %s}\n' \
        "$inst" "$cfg" "$v" "$VERSION" "$h" "$checked" "$ch"
    ;;
install)
    verify
    if command -v php >/dev/null 2>&1; then
        for f in authentik_sso.inc login.php callback.php AuthentikOIDC.php; do
            php -l "$HERE/files/$f" >/dev/null
        done
    fi
    mkdir -p "$(dirname "$INC")" "$WWW" "$(dirname "$SSO")"
    for pair in $PAIRS; do
        src="$HERE/files/${pair%%:*}"; dst="$P${pair#*:}"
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
    cp "$HERE/SHA256SUMS" "$SUMS.vaultx-new"; chmod 0644 "$SUMS.vaultx-new"; own "$SUMS.vaultx-new"
    mv -f "$SUMS.vaultx-new" "$SUMS"
    sha "$HERE/SHA256SUMS" > "$SHA"
    echo "geinstalleerd $VERSION (bundel sha256 $(cat "$SHA"))"
    ;;
uninstall)
    rm -f "$SSO" "$INC" "$VER" "$SHA" "$SUMS"
    rm -rf "$WWW"
    echo "verwijderd (config blijft staan), gewone login werkt zoals voorheen"
    ;;
*)
    echo "gebruik: sh vaultx-install.sh install|status|uninstall" >&2
    exit 2
    ;;
esac
