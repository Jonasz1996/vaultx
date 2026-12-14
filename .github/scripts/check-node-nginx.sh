#!/usr/bin/env bash
# Draait in de nginx-container van CI (job docker) met de Debian-site van VaultX
# (deploy/debian/nginx-vaultx.conf als /etc/nginx/conf.d/default.conf en deploy/debian in $1).
# Controleert de doorsturing naar https, geen eigen HSTS, Permissions-Policy, security.txt (security-bundel
# 13/12) en compressie enkel op /assets/ (pentest 14/12): eerst zonder certificaat (dan nooit doorsturen),
# daarna met dat van tls-cert.sh.
set -euo pipefail

src=${1:-/src}
dist=/opt/vaultx/frontend/dist
proxied=(-H "X-Forwarded-Proto: https" -H "X-Forwarded-For: 203.0.113.7")

fail() {
  printf 'FOUT: %s\n' "$*" >&2
  exit 1
}
# "<status> <Location>", zonder een doorsturing te volgen.
probe() { curl -sk -o /dev/null -w '%{http_code} %{redirect_url}' "$@"; }
# Antwoordt nginx met een certificaat op 443?
cert_ok() {
  local out
  out=$(echo | openssl s_client -connect 127.0.0.1:443 2>/dev/null || true)
  [[ $out == *"BEGIN CERTIFICATE"* ]]
}
# De waarde van één header (leeg als hij ontbreekt); daarna de curl-argumenten.
header() {
  local name=$1
  shift
  curl -sk -D - -o /dev/null "$@" | tr -d '\r' | sed -n "s/^${name}: //Ip" | head -n 1
}

mkdir -p "$dist/.well-known" "$dist/assets"
echo '<!doctype html><title>VaultX</title>' >"$dist/index.html"
for i in $(seq 1 200); do echo "console.log($i)"; done >"$dist/assets/app.js"
printf 'Contact: https://example.com/\n' >"$dist/.well-known/security.txt"

nginx -t
nginx
got=$(probe http://127.0.0.1/)
[ "$got" = "200 " ] || fail "zonder certificaat hoort http gewoon te antwoorden, kreeg: $got"
echo "zonder certificaat: geen doorsturing"

VAULTX_TLS_NO_RELOAD=1 bash "$src/tls-cert.sh" >/dev/null
nginx -t
# Opnieuw starten in plaats van herladen: na een reload beantwoorden de oude workers nog even
# verzoeken met de oude config (zonder certificaat, dus 200 op http), en dan faalt deze test soms.
nginx -s quit
for _ in $(seq 1 100); do
  pgrep -x nginx >/dev/null || break
  sleep 0.1
done
pgrep -x nginx >/dev/null && fail "nginx stopt niet"
nginx
for _ in $(seq 1 50); do
  cert_ok && break
  sleep 0.1
done
cert_ok || fail "geen https op 443"
echo "https op 443 antwoordt"

# Een pagina van de webapp rechtstreeks over http: naar https op hetzelfde adres, met de query.
got=$(probe 'http://127.0.0.1/login?lokaal=1')
[ "$got" = "301 https://127.0.0.1/login?lokaal=1" ] || fail "http-pagina: $got"
got=$(probe -I http://127.0.0.1/assets/app.js)
[ "${got%% *}" = 301 ] || fail "HEAD /assets: $got"
# Via een proxy (NPM stuurt altijd X-Forwarded-Proto en -For): nooit doorsturen.
got=$(probe "${proxied[@]}" http://127.0.0.1/)
[ "$got" = "200 " ] || fail "via een proxy: $got"
# Apps en healthchecks: nooit doorsturen (geen backend in deze test, dus 502), ook geen POST.
for path in /api/v1/me /api /identity/connect/token /health/ready '/health?x=1' /icons/example.com/icon.png /notifications/hub; do
  got=$(probe "http://127.0.0.1$path")
  [ "${got%% *}" != 301 ] || fail "$path werd doorgestuurd"
done
got=$(probe -X POST http://127.0.0.1/auth/password)
[ "${got%% *}" != 301 ] || fail "een POST werd doorgestuurd"
# Een pad dat enkel begint met de naam van een API-pad, is een pagina van de webapp.
got=$(probe http://127.0.0.1/apiary)
[ "${got%% *}" = 301 ] || fail "/apiary hoort door te sturen: $got"
echo "doorsturing naar https klopt"

# Geen HSTS van VaultX zelf (pentest 14/12): de proxy ervoor zet ze (NPM, of ClusterForge centraal),
# anders krijgt de browser twee headers.
for url in https://127.0.0.1/ https://127.0.0.1/assets/app.js https://127.0.0.1/health/ready; do
  [ -z "$(header strict-transport-security "$url")" ] || fail "HSTS van VaultX zelf op $url"
done
[ -z "$(header strict-transport-security "${proxied[@]}" http://127.0.0.1/)" ] || fail "HSTS via een proxy"
echo "geen HSTS van VaultX zelf"

policy=$(header permissions-policy https://127.0.0.1/)
case "$policy" in *"camera=()"*"microphone=()"*) ;; *) fail "Permissions-Policy: '$policy'" ;; esac
type=$(header content-type https://127.0.0.1/.well-known/security.txt)
[ "$type" = "text/plain; charset=utf-8" ] || fail "security.txt: '$type'"
echo "Permissions-Policy en security.txt kloppen"

# BREACH (pentest 14/12): enkel de statische bestanden gecomprimeerd, nooit een pagina van de webapp.
gz=(-H "Accept-Encoding: gzip, br")
[ -z "$(header content-encoding "${gz[@]}" https://127.0.0.1/)" ] || fail "de webapp-pagina wordt gecomprimeerd"
[ -z "$(header content-encoding "${gz[@]}" https://127.0.0.1/login)" ] || fail "een pagina wordt gecomprimeerd"
[ "$(header content-encoding "${gz[@]}" https://127.0.0.1/assets/app.js)" = gzip ] || fail "/assets/ niet gecomprimeerd"
case "$(header cache-control https://127.0.0.1/)" in *no-transform*) ;; *) fail "geen no-transform op de pagina" ;; esac
echo "compressie enkel op de statische bestanden"
