#!/usr/bin/env bash
# Reticulum (rnsd), LXMF and MeshChatX into their own Python venv -- what
# OffGrid's "Install…" runs. Run again to update them.
#   install-reticulum.sh <venv folder>
set -euo pipefail
venv=${1:-$HOME/reticulum-venv}
if [ ! -x "$venv/bin/python" ]; then
    echo ">> making $venv"
    python3 -m venv "$venv" || { echo "!! python3 -m venv failed -- install python3-venv first"; exit 2; }
fi
echo ">> installing Reticulum, LXMF and MeshChatX (this takes a minute)"
"$venv/bin/pip" install --upgrade pip >/dev/null
"$venv/bin/pip" install --upgrade rns lxmf reticulum-meshchatx
for b in rnsd meshchatx; do
    [ -x "$venv/bin/$b" ] && echo ">> $b: $venv/bin/$b" || echo "!! $b didn't install -- see above"
done
