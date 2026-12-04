#!/usr/bin/env bash
# CA-503 check, all from a fresh venv with no provider credentials and no network use by the tests:
#   1. full services/api suite (CA-103 .. CA-403 plus the CA-503 tests)
#   2. the CA-503 tests once per profile: clean, and a synthetic schema-3 profile with an indexed PDF
#   3. generation pytest (CA-204, CA-304). Tests that need ffmpeg or ffprobe are deselected and reported
#      as SKIP when those binaries are missing. They are never counted as passed.
#   4. contracts check
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$(mktemp -d)/venv"
trap 'rm -rf "$(dirname "$VENV")"' EXIT
unset OPENAI_API_KEY AZURE_SPEECH_KEY AZURE_SPEECH_REGION

python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install --quiet -r "$ROOT/services/api/requirements-dev.txt" -r "$ROOT/services/generation/ca204/requirements.txt"

cd "$ROOT/services/api"
echo "== services/api: full suite (both profiles for CA-503 tests)"
"$VENV/bin/python" -m pytest -q
for profile in clean schema3; do
  echo "== services/api: CA-503 tests, profile $profile"
  CA503_PROFILE="$profile" "$VENV/bin/python" -m pytest -q tests/test_ca503_*.py
done

cd "$ROOT"
echo "== services/generation"
deselect=()
if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
  echo "SKIP: ffmpeg or ffprobe not found. Deselecting the ffmpeg-dependent generation tests."
  deselect=(
    --deselect services/generation/ca304/tests/test_worker.py::test_scene_mapping_and_cumulative_samples
    --deselect services/generation/ca304/tests/test_worker.py::test_cue_timing_and_fresh_audio
    --deselect services/generation/ca304/tests/test_worker.py::test_invalid_staged_media_is_removed
  )
fi
"$VENV/bin/python" -m pytest -q services/generation ${deselect[@]+"${deselect[@]}"}

echo "== packages/contracts"
cd "$ROOT/packages/contracts"
if [ ! -d node_modules ]; then npm ci; fi   # an installed tree is reused so an offline machine keeps working
npm run check

echo "SKIP: packaged installer checks (health, course-to-video flow, caption playback, cancel, restart, deletion): installer pending CA-501."
echo "CA-503 check finished."
