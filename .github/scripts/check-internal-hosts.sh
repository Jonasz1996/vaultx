#!/usr/bin/env bash
# Geen interne hostnamen of IP-adressen van een eigen netwerk in de repo (publieke release).
# Voorbeelden gebruiken example.com en 192.168.1.x. Welke namen intern zijn, staat niet in de repo
# zelf: de patronen (regex, | gescheiden) komen uit de repository-variabele INTERNAL_HOST_PATTERNS
# (Settings > Secrets and variables > Actions > Variables), in CI als VAULTX_INTERNAL_PATTERNS.
# Publiek en dus toegestaan, ook als een patroon ze raakt: de documentatiesite en de
# GitHub-organisatie van de publieke release (installatieopdrachten, README, docs).
set -euo pipefail
cd "$(dirname "$0")/../.."
pattern=${VAULTX_INTERNAL_PATTERNS:-}
public='docs[.]jbogaert[.]be|jbogaert-labs'
if [ -z "$pattern" ]; then
  echo "Geen patronen ingesteld (repository-variabele INTERNAL_HOST_PATTERNS); niets te controleren."
  exit 0
fi
hits=$(git grep -nIE "$pattern" -- . ':!*package-lock.json' ':!.github/scripts/check-internal-hosts.sh' |
  sed -E "s/$public//g" | grep -E "$pattern" || true)
if [ -n "$hits" ]; then
  printf '%s\n' "$hits"
  echo "::error::Interne hostnamen of IP-adressen gevonden (zie hierboven). Gebruik example.com of 192.168.1.x, of maak het instelbaar."
  exit 1
fi
echo "Geen interne hostnamen of IP-adressen gevonden."
