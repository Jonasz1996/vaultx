#!/usr/bin/env bash
# Draait in de nginx-container van CI (job docker) met de Debian-site van VaultX
# (deploy/debian/nginx-vaultx.conf als /etc/nginx/conf.d/default.conf en deploy/debian in $1).
# Controleert de doorsturing naar https, HSTS, Permissions-Policy en security.txt (security-bundel
# 13/12): eerst zonder certificaat (dan nooit doorsturen), daarna met dat van tls-cert.sh.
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
echo 'console.log(1)' >"$dist/assets/app.js"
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

# HSTS enkel over https op deze nginx zelf: niet via een proxy (die zet zijn eigen) en niet over http.
[ "$(header strict-transport-security https://127.0.0.1/)" = "max-age=31536000" ] || fail "geen HSTS op /"
[ -n "$(header strict-transport-security https://127.0.0.1/assets/app.js)" ] || fail "geen HSTS op /assets"
[ -n "$(header strict-transport-security https://127.0.0.1/health/ready)" ] || fail "geen HSTS op de API"
[ -z "$(header strict-transport-security "${proxied[@]}" http://127.0.0.1/)" ] || fail "HSTS via een proxy"
[ -z "$(header strict-transport-security "${proxied[@]}" http://127.0.0.1/health/ready)" ] || fail "HSTS via een proxy (API)"
echo "HSTS enkel over https op de node"

policy=$(header permissions-policy https://127.0.0.1/)
case "$policy" in *"camera=()"*"microphone=()"*) ;; *) fail "Permissions-Policy: '$policy'" ;; esac
type=$(header content-type https://127.0.0.1/.well-known/security.txt)
[ "$type" = "text/plain; charset=utf-8" ] || fail "security.txt: '$type'"
echo "Permissions-Policy en security.txt kloppen"
