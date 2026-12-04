#!/usr/bin/env bash
# CA-403 check: full Python suite (CA-103, CA-203, CA-303, CA-403) from a fresh venv, then the contracts check.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$(mktemp -d)/venv"
trap 'rm -rf "$(dirname "$VENV")"' EXIT

cd "$ROOT/services/api"
python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install --quiet -r requirements-dev.txt
"$VENV/bin/python" -m pytest -q

cd "$ROOT/packages/contracts"
if [ -f package-lock.json ]; then npm ci; else npm install; fi
npm run check
