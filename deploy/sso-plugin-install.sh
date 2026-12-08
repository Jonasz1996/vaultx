#!/bin/sh
# Een SSO-plugin van VaultX uitrollen zonder dat VaultX zelf SSH doet (backlog 98), bv. door
# ClusterForge of met de hand. Draait OP HET TOESTEL (bv. de firewall) als root:
#
#   VAULTX_URL=https://vaultx.jbogaert.be VAULTX_API_KEY=vxk_... \
#     sh sso-plugin-install.sh <doel-id> [install|status|uninstall]
#
# Haalt GET /api/v1/sso-plugins/targets/<doel-id>/bundle (bundel + config.json van dat toestel,
# zonder geheimen), controleert de SHA-256 uit X-VaultX-Bundle-SHA256, pakt uit in
# /root/vaultx-sso/ en draait <plugin>/vaultx-install.sh. Zelfde afspraken als de uitrol vanuit
# VaultX: bestaande config blijft, de gewone login van het toestel blijft werken.
#
# Zonder netwerk (tests, offline): VAULTX_BUNDLE_FILE=<tar.gz> en VAULTX_BUNDLE_SHA256=<hash>.
# VAULTX_SSO_DIR verandert de map (standaard /root/vaultx-sso).
# VAULTX_PLUGIN_SHA256=<hash> pint de bundel zelf (SHA-256 van SHA256SUMS, zoals in het register van
# VaultX en in X-VaultX-Plugin-SHA256): een andere bundel wordt dan niet uitgerold. De installer
# controleert daarna elk bestand tegen SHA256SUMS.
#
# Daarna geeft het script de stand van het toestel door aan VaultX (POST .../targets/<doel-id>/report:
# versie, bundel en welke geplaatste bestanden niet meer kloppen met de bundel), zodat VaultX dat ook
# zonder SSH toont en meldt. Bv. dagelijks `... status` vanuit ClusterForge. VAULTX_REPORT=0 = niet
# doorgeven; offline (VAULTX_BUNDLE_FILE) nooit.
set -eu
TARGET=${1:?gebruik: sh sso-plugin-install.sh <doel-id> [install|status|uninstall]}
ACTION=${2:-install}
DEST=${VAULTX_SSO_DIR:-/root/vaultx-sso}
case "$ACTION" in install | status | uninstall) ;; *)
    echo "onbekende actie: $ACTION" >&2
    exit 2
    ;;
esac
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT INT TERM

if [ -n "${VAULTX_BUNDLE_FILE:-}" ]; then
    cp "$VAULTX_BUNDLE_FILE" "$TMP/bundle.tar.gz"
    EXPECT=${VAULTX_BUNDLE_SHA256:-}
else
    : "${VAULTX_URL:?zet VAULTX_URL}" "${VAULTX_API_KEY:?zet VAULTX_API_KEY}"
    # De sleutel via een bestand aan curl, zodat hij niet in de proceslijst staat.
    printf 'header = "Authorization: Bearer %s"\n' "$VAULTX_API_KEY" > "$TMP/curl.cfg"
    curl -fsS -K "$TMP/curl.cfg" -D "$TMP/headers" -o "$TMP/bundle.tar.gz" \
        "${VAULTX_URL%/}/api/v1/sso-plugins/targets/$TARGET/bundle"
    rm -f "$TMP/curl.cfg" # de sleutel niet langer dan nodig op schijf
    EXPECT=$(tr -d '\r' < "$TMP/headers" | sed -n 's/^[Xx]-[Vv][Aa][Uu][Ll][Tt][Xx]-[Bb][Uu][Nn][Dd][Ll][Ee]-[Ss][Hh][Aa]256: *//p' | head -n 1)
fi
if command -v sha256sum >/dev/null 2>&1; then
    GOT=$(sha256sum "$TMP/bundle.tar.gz" | cut -d' ' -f1)
else
    GOT=$(sha256 -q "$TMP/bundle.tar.gz") # FreeBSD/OPNsense
fi
if [ -z "$EXPECT" ] || [ "$GOT" != "$EXPECT" ]; then
    echo "SHA-256 klopt niet (verwacht ${EXPECT:-niets}, gekregen $GOT): niets uitgerold" >&2
    exit 1
fi
KEY=$(tar -tzf "$TMP/bundle.tar.gz" | head -n 1 | cut -d/ -f1)
case "$KEY" in '' | . | .. | */* | -*)
    echo "onverwachte inhoud in de bundel" >&2
    exit 1
    ;;
esac
if tar -tzf "$TMP/bundle.tar.gz" | grep -v "^$KEY/" | grep -q .; then
    echo "bundel bevat bestanden buiten $KEY/" >&2
    exit 1
fi
umask 077
mkdir -p "$TMP/x"
tar -xzf "$TMP/bundle.tar.gz" -C "$TMP/x"
if [ -f "$TMP/x/$KEY/SHA256SUMS" ]; then
    if command -v sha256sum >/dev/null 2>&1; then
        PLUGIN=$(sha256sum "$TMP/x/$KEY/SHA256SUMS" | cut -d' ' -f1)
    else
        PLUGIN=$(sha256 -q "$TMP/x/$KEY/SHA256SUMS")
    fi
else
    PLUGIN=""
fi
if [ -n "${VAULTX_PLUGIN_SHA256:-}" ] && [ "$PLUGIN" != "$VAULTX_PLUGIN_SHA256" ]; then
    echo "andere bundel dan gepind (verwacht $VAULTX_PLUGIN_SHA256, gekregen ${PLUGIN:-geen SHA256SUMS}): niets uitgerold" >&2
    exit 1
fi
echo "bundel $KEY sha256 ${PLUGIN:-onbekend}" >&2
# De vorige bundel vervangen (geen oude bestanden laten staan), pas daarna de installer.
mkdir -p "$DEST"
rm -rf "$DEST/$KEY.nieuw"
cp -R "$TMP/x/$KEY" "$DEST/$KEY.nieuw"
rm -rf "$DEST/$KEY"
mv "$DEST/$KEY.nieuw" "$DEST/$KEY"
cd "$DEST/$KEY"
# Geen exec: dan ruimt de trap $TMP op (ook als de installer faalt, door set -e).
sh ./vaultx-install.sh "$ACTION"

if [ -z "${VAULTX_BUNDLE_FILE:-}" ] && [ "${VAULTX_REPORT:-1}" != 0 ]; then
    sh ./vaultx-install.sh status > "$TMP/status.json"
    printf 'header = "Authorization: Bearer %s"\n' "$VAULTX_API_KEY" > "$TMP/curl.cfg"
    if curl -fsS -K "$TMP/curl.cfg" -H "Content-Type: application/json" --data-binary "@$TMP/status.json" \
        -o /dev/null "${VAULTX_URL%/}/api/v1/sso-plugins/targets/$TARGET/report"; then
        echo "stand doorgegeven aan VaultX" >&2
    else
        # De uitrol zelf is gebeurd; enkel VaultX weet het nog niet.
        echo "stand doorgeven aan VaultX mislukt (de actie zelf is wel uitgevoerd)" >&2
    fi
    rm -f "$TMP/curl.cfg"
fi
