#!/usr/bin/env bash
# Eén e2e-script draaien; crasht Python/Chromium met een segfault (exitcode 139, Playwright +
# greenlet, af en toe op GitHub-runners), dan één keer opnieuw. Een gewone fout faalt meteen.
set -u
export PYTHONFAULTHANDLER=1
# Niet naar Have I Been Pwned op internet: de webkluis controleert anders vanzelf (backlog 117).
export VAULTX_HIBP_ENABLED="${VAULTX_HIBP_ENABLED:-false}"
# De e2e-tests lezen Nederlandse teksten; de standaardtaal voor nieuwe installaties is Engels (i18n).
export VAULTX_DEFAULT_LOCALE="${VAULTX_DEFAULT_LOCALE:-nl}"
python "$@"
code=$?
if [ "$code" -eq 139 ]; then
  echo "::warning::$1 crashte met een segfault (139); één keer opnieuw"
  python "$@"
  code=$?
fi
exit "$code"
