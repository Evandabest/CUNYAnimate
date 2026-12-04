#!/usr/bin/env bash
# CA-603 preparation check, from a fresh venv with no provider credentials and no network use by the tests:
#   1. the CA-603 reliability tests
#   2. the full services/api suite
#   3. packages/contracts check
# Generation tests are not part of this ticket's code and are covered by scripts/check-ca503.sh.
# Everything it exercises is synthetic preparation. It produces no candidate or pilot results.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$(mktemp -d)/venv"
trap 'rm -rf "$(dirname "$VENV")"' EXIT
unset OPENAI_API_KEY AZURE_SPEECH_KEY AZURE_SPEECH_REGION

python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install --quiet -r "$ROOT/services/api/requirements-dev.txt"

cd "$ROOT/services/api"
echo "== services/api: CA-603 reliability tests"
"$VENV/bin/python" -m pytest -q tests/test_ca603_reliability.py
echo "== services/api: full suite"
"$VENV/bin/python" -m pytest -q

echo "== packages/contracts"
cd "$ROOT/packages/contracts"
if [ ! -d node_modules ]; then npm ci; fi   # an installed tree is reused so an offline machine keeps working
npm run check

echo "SKIP: real trials (installer pending CA-501, production worker not wired into Flask, no ffmpeg on this host, live access not authorized)."
echo "CA-603 preparation check finished."
