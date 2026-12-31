#!/usr/bin/env bash
# install.sh -- put OffGrid Comms on a new computer (Ubuntu / Debian). Safe to re-run.
#
#   git clone <repo> ~/offgrid-comms-repo     (or from a USB bundle)
#   cd ~/offgrid-comms-repo && ./install.sh
#
# Needs internet for apt and pip (a phone hotspot is fine); not your git server.
#
#   1. system packages: the GTK window, Python's venv and pip, and what the
#      features use (deps.py) -- plus git and a compiler for building the
#      mail connector from OffGrid's Install... button
#   2. ~/reticulum-venv: the Python the app runs in (it sees the system's GTK),
#      with the tray's packages. Reticulum and MeshChatX go in it from OffGrid
#      (Systems > Status > Programs > Install...) or: tools/install-reticulum.sh
#   3. the app: this checkout copied into ~/offgrid-comms (where update.sh
#      keeps it), and its launcher in the app grid
#
# It never writes your settings. The first start opens Set up OffGrid, where
# you set the station up by hand, import a station kit, or Restore a backup.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP=${OGC_APP:-$HOME/offgrid-comms}
VENV=${OGC_VENV:-$HOME/reticulum-venv}
PY=${OGC_PYTHON:-/usr/bin/python3}     # the system Python: the one its GTK bindings are built for

grn=$'\e[32m'; yel=$'\e[33m'; off=$'\e[0m'
[ -t 1 ] || { grn=; yel=; off=; }
step() { echo "${grn}== $*${off}"; }

step "1/3 system packages"
pkgs=(python3 python3-venv python3-pip python3-gi python3-gi-cairo
      gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-shumate-1.0 gir1.2-gtk-3.0
      gir1.2-ayatanaappindicator3-0.1 python3-tk
      rsync git build-essential pkg-config libhamlib-dev uthash-dev)
pkgs+=($(cd "$REPO" && "$PY" deps.py --apt 2>/dev/null || true))
sudo apt-get update -qq
sudo apt-get install -y "${pkgs[@]}"

# Dec 30, the tablet's KX3: "Permission denied" on its serial port -- a new Ubuntu user isn't in
# dialout, the group that may use serial ports (CAT cables, TNCs). Takes effect at the next login.
if ! id -nG "$USER" | tr ' ' '\n' | grep -qx dialout; then
    sudo usermod -aG dialout "$USER"
    need_login=1
    echo "   added $USER to dialout (serial ports) -- log out and back in before using a radio"
fi

step "2/3 Python venv: $VENV"
if [ ! -x "$VENV/bin/python3" ]; then
    "$PY" -m venv --system-site-packages "$VENV"
    echo "   made $VENV"
elif grep -q '^include-system-site-packages = false' "$VENV/pyvenv.cfg"; then
    cp "$VENV/pyvenv.cfg" "$VENV/pyvenv.cfg.bak"
    sed -i 's/^include-system-site-packages = false/include-system-site-packages = true/' "$VENV/pyvenv.cfg"
    echo "   it now sees the system's GTK (backup: pyvenv.cfg.bak)"
fi
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet -r "$REPO/requirements.txt"
"$VENV/bin/python3" - << 'PY'
import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw
print(f"   GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}, "
      f"libadwaita {Adw.get_major_version()}.{Adw.get_minor_version()}")
PY

step "3/3 the app: $APP"
mkdir -p "$APP"
rsync -a --checksum --exclude=.git --exclude=__pycache__ "$REPO"/ "$APP"/
chmod +x "$APP/run.sh" "$APP/main.py"
mkdir -p "$HOME/.local/share/applications" "$HOME/hf_spool/outgoing" "$HOME/hf_spool/incoming"
sed "s|@APP@|$APP|g" "$APP/offgrid-comms.desktop" \
    > "$HOME/.local/share/applications/offgrid-comms.desktop"
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
mkdir -p "$HOME/.local/bin" && ln -sf "$APP/tools/offgrid-programs" "$HOME/.local/bin/offgrid-programs"
echo "   copied, and OffGrid Comms is in the app grid (offgrid-programs in ~/.local/bin)"

echo
step "done"
cat << EOF
Start it once from a terminal, to see any errors:
    $APP/run.sh
$(if grep -qs '"mycall": *"[^"]' "$HOME/.config/offgrid-comms/config.json"; then
    echo "This station is already set up: restart OffGrid to use what changed."
  else
    echo "It opens Set up OffGrid: set up by hand, Import a station kit, or Restore a backup."
  fi)

Then Systems > Status > Programs lists what's still missing, with Install... for
Reticulum and MeshChatX, the mail connector, and Mercury (each Install... asks
for the packages it needs to build).
${yel}Later updates: ./update.sh in $REPO${off}
EOF
[ -z "${need_login:-}" ] || echo "${yel}!! Log out and back in first: your user was just added to dialout (serial ports).${off}"
