#!/usr/bin/env bash
# Vóór het publiceren naar de publieke repo: controleert wat de gedeelde workflow van de organisatie
# (jbogaert-labs/.github, publish-to-public.yml) controleert, op dezelfde export, zodat een dry-run
# niet pas op GitHub faalt. Draait ook in CI.
#
# - de export: elk bestand in git, min de vaste uitsluitingen van de workflow en .publicignore, met
#   .github/public-workflows/ als .github/workflows/;
# - CHANGELOG.md heeft een sectie "## [<versie>]", README.md en LICENSE bestaan;
# - geen interne adressen of namen (BLOCKED, dezelfde regex als de workflow) buiten .release-allow.
#   Strenger dan de workflow: die laat een hele regel door zodra er een toegestane vorm op staat,
#   hier mag er naast die vorm niets anders geblokkeerds op de regel staan;
# - gitleaks (dezelfde versie als de workflow) vindt niets.
#
# Gebruik: .github/scripts/check-public-export.sh [versie]   (standaard __version__ van de backend)
# De export blijft staan in $EXPORT_DIR (standaard een tijdelijke map) om na te kijken.
set -euo pipefail

BLOCKED='(^|[^0-9])(10\.[0-9]{1,3}|192\.168|172\.(1[6-9]|2[0-9]|3[01]))\.[0-9]{1,3}\.[0-9]{1,3}|jbogaert\.be|pikaosz4|Jonasz1996'
GITLEAKS_VERSION=8.28.0

root=$(git rev-parse --show-toplevel)
cd "$root"
version=${1:-$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' backend/app/__init__.py)}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export_dir=${EXPORT_DIR:-$work/export}
fail=0
problem() {
  echo "FOUT: $*" >&2
  fail=1
}

# Versie en changelog, zoals de workflow.
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]] || problem "geen geldige semver: $version"
awk -v v="$version" '$0 ~ "^## \\[?"v"\\]?" {f=1; next} /^## /{if(f) exit} f' CHANGELOG.md >"$work/notes.md"
[ -s "$work/notes.md" ] || problem "geen sectie '## [$version]' in CHANGELOG.md"
for f in README.md LICENSE; do [ -f "$f" ] || problem "$f ontbreekt"; done

# .release-allow: een lege regel laat met grep -f alles door, een commentaarregel is ook een patroon.
if [ -f .release-allow ] && grep -nE '^[[:space:]]*(#|$)' .release-allow >&2; then
  problem ".release-allow: geen lege regels of commentaar (elke regel is een regex)"
fi

# De export: wat in git staat, zoals de checkout in de workflow.
mkdir -p "$work/tracked" "$export_dir"
git ls-files -z | rsync -a --from0 --files-from=- --ignore-missing-args ./ "$work/tracked/"
cat >"$work/always-exclude" <<'X'
.git/
.claude/
CLAUDE.md
.env
.env.*
*.pem
*.key
.github/workflows/
.github/public-workflows/
.publicignore
.release-allow
X
touch "$work/tracked/.publicignore"
rsync -a --delete --exclude-from="$work/always-exclude" --exclude-from="$work/tracked/.publicignore" \
  "$work/tracked/" "$export_dir/"
if [ -d .github/public-workflows ]; then
  mkdir -p "$export_dir/.github/workflows"
  cp -a .github/public-workflows/. "$export_dir/.github/workflows/"
fi
echo "Export: $(find "$export_dir" -type f | wc -l) bestanden in $export_dir"

# Interne adressen en namen.
(grep -rnIE "$BLOCKED" "$export_dir" || true) >"$work/hits"
if [ -f .release-allow ]; then
  (grep -vEf .release-allow "$work/hits" || true) >"$work/left"
  # Strenger: de toegestane vormen uit elke regel weghalen; wat dan nog geblokkeerd is, telt.
  cp "$work/hits" "$work/stripped"
  while IFS= read -r pattern; do
    sed -E -i "s$(printf '\001')${pattern}$(printf '\001')$(printf '\001')g" "$work/stripped"
  done <.release-allow
  (grep -nE "$BLOCKED" "$work/stripped" || true) | cut -d: -f1 >"$work/mixed-lines"
  if [ -s "$work/mixed-lines" ]; then
    while IFS= read -r n; do sed -n "${n}p" "$work/hits"; done <"$work/mixed-lines" >>"$work/left"
  fi
else
  cp "$work/hits" "$work/left"
fi
if [ -s "$work/left" ]; then
  sed "s#^$export_dir/##" "$work/left" | sort -u | head -50 >&2
  problem "interne adressen of namen in de export ($(sort -u "$work/left" | wc -l) regels): pas aan, of zet de vorm in .release-allow"
fi

# Geheimen.
gitleaks=${GITLEAKS:-$(command -v gitleaks || true)}
if [ -z "$gitleaks" ]; then
  curl -fsSL "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz" |
    tar -xz -C "$work" gitleaks
  gitleaks=$work/gitleaks
fi
"$gitleaks" dir "$export_dir" --redact --no-banner --exit-code 1 || problem "gitleaks vond mogelijke geheimen"

if [ "$fail" = 0 ]; then
  echo "Klaar voor publicatie van $version: export, changelog en lekscan in orde."
fi
exit "$fail"
