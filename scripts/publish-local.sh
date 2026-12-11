#!/usr/bin/env bash
# Build + publish a release from this checkout using YOUR az login (owner only).
# Normally the `release` GitHub workflow does this after a merge to main.
set -euo pipefail
SUB="a3cc3906-f16d-4b9a-a2f1-e5d79ebca7a5"
SA="${STORAGE_ACCOUNT:?set STORAGE_ACCOUNT}"
PY="${PYTHON:-python3}"
cd "$(dirname "$0")/.."
test "$(az account show --subscription "$SUB" --query id -o tsv)" = "$SUB"
up() { az storage blob upload --subscription "$SUB" --auth-mode login --account-name "$SA" "$@" -o none; }

$PY -m scripts.mcrelease lock
OUT=$(mktemp -d)
$PY -m scripts.mcrelease build --out "$OUT" > "$OUT/build-out.json"
RID=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["release_id"])' "$OUT/build-out.json")
D="$OUT/$RID"
az storage blob download --subscription "$SUB" --auth-mode login --account-name "$SA" -c releases -n pointers/desired.json \
  -f "$OUT/prev.json" -o none 2>/dev/null || rm -f "$OUT/prev.json"
$PY -m scripts.mcrelease pointer --build-dir "$D" --previous "$OUT/prev.json" --commit "$(git rev-parse HEAD 2>/dev/null || echo local)" \
  --published-at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --out "$OUT/pointer.json"
for f in bundle.tar.gz release.json; do up -c releases -n "releases/$RID/$f" -f "$D/$f" --overwrite false || echo "exists: $f"; done
MR=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["mrpack_name"])' "$OUT/build-out.json")
up -c clientpacks -n "$RID/$MR" -f "$D/$MR" --overwrite false || echo "exists: $MR"
up -c releases -n "pointers/history/$(date -u +%Y%m%dT%H%M%SZ)-$RID.json" -f "$OUT/pointer.json"
up -c releases -n pointers/desired.json -f "$OUT/pointer.json" --overwrite true
echo "published $RID"
