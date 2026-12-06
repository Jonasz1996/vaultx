#!/usr/bin/env bash
# Eén e2e-script draaien; crasht Python/Chromium met een segfault (exitcode 139, Playwright +
# greenlet, af en toe op GitHub-runners), dan één keer opnieuw. Een gewone fout faalt meteen.
set -u
export PYTHONFAULTHANDLER=1
python "$@"
code=$?
if [ "$code" -eq 139 ]; then
  echo "::warning::$1 crashte met een segfault (139); één keer opnieuw"
  python "$@"
  code=$?
fi
exit "$code"
