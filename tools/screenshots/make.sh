#!/usr/bin/env bash
# make.sh -- the README's screenshots, from a made-up station (N0CALL, demo radios,
# plans and mail). Nothing of this computer's is used: each runs with a throw-away home.
#   tools/screenshots/make.sh            -> docs/screenshots/*.png  (needs xvfb-run)
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT=${OUT:-docs/screenshots}; mkdir -p "$OUT"
PY=${PYTHON:-python3}
for s in hf vhf vhf_net messages plan setup; do
    h=$(mktemp -d)
    HOME="$h" OUT="$OUT" TOUCH=1 LIMIT=12000 STEPS="$(cat "tools/screenshots/$s.py")" \
        timeout 40 xvfb-run -a -s "-screen 0 1280x800x24" "$PY" tools/screenshots/demo_station.py 2>&1 | grep -E "^SHOT|Error" || true
    rm -rf "$h"
done
ls -1 "$OUT"
