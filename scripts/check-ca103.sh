#!/usr/bin/env bash
# CA-103 check: Flask service tests plus contract fixtures in Python and TypeScript.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cd "$ROOT/services/api"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install --quiet -r requirements-dev.txt
.venv/bin/python -m pytest -q

cd "$ROOT/packages/contracts"
if [ -f package-lock.json ]; then npm ci; else npm install; fi
npm run check
