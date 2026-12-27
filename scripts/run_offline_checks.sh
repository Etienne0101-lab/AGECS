#!/bin/sh
# Offline acceptance checks: no network required or used.
set -eu
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
python3 -m unittest discover -s tests -v
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
python3 -m agecs init --root "$TMP/data" --deterministic
python3 -m agecs ingest-text --root "$TMP/data" --deterministic \
  --text "The pendulum period depends on length and gravitational acceleration." \
  --source-id field-note-1
python3 -m agecs query --root "$TMP/data" --deterministic \
  --question "What does the pendulum period depend on?" --json
python3 -m agecs verify-ledger --root "$TMP/data" --deterministic --full
python3 -m agecs sync --root "$TMP/data" --deterministic
echo "offline checks: OK"
