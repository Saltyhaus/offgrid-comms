#!/usr/bin/env bash
# appimage-menu.sh -- put AppImages from ~/Applications in the app menu,
# each with its own icon (taken from inside the AppImage).
# (AG7JC's script from the MSI, Dec 29; OffGrid's Install… runs it after an AppImage goes in.)
#
#   ./appimage-menu.sh            every *.AppImage in ~/Applications
#   ./appimage-menu.sh FILE...    just these
#   ./appimage-menu.sh --remove   take the entries it made back out
#
# Writes ~/.local/share/applications/appimage-<name>.desktop and the icon
# under ~/.local/share/icons/hicolor (256x256 for PNG, scalable for SVG).
# Run it again after an update: it points the entry at the newest file.
set -euo pipefail

DIR="${APPIMAGE_DIR:-$HOME/Applications}"
APPS="$HOME/.local/share/applications"
ICONS="$HOME/.local/share/icons/hicolor/256x256/apps"
SVGS="$HOME/.local/share/icons/hicolor/scalable/apps"
mkdir -p "$APPS" "$ICONS" "$SVGS"

# The window name GNOME pairs with the entry (StartupWMClass), when the
# AppImage's own .desktop doesn't say and its Name= isn't it. On Wayland a
# native Qt app is matched by its app ID. (Dec 29, from the theme chat.)
wmclass_for() {
  case "$1" in
    js8call) echo "js8call" ;;
    *)       echo "" ;;
  esac
}

if [[ "${1:-}" == "--remove" ]]; then
  rm -fv "$APPS"/appimage-*.desktop "$ICONS"/appimage-*.png "$SVGS"/appimage-*.svg 2>/dev/null || true
  update-desktop-database "$APPS" 2>/dev/null || true
  exit 0
fi

if (($#)); then files=("$@"); else
  shopt -s nullglob nocaseglob
  files=("$DIR"/*.AppImage)
fi
((${#files[@]})) || { echo "No AppImages in $DIR"; exit 0; }

# newest file per app name, so an old version left behind doesn't win
declare -A newest
for f in "${files[@]}"; do
  f=$(readlink -f "$f")
  base=$(basename "$f")
  name=$(echo "$base" | sed -E 's/\.AppImage$//I; s/[-_ ]v?[0-9][0-9.]*.*$//; s/[-_ ](x86_64|amd64|linux).*$//I')
  [[ -n "$name" ]] || name="${base%.*}"
  key=$(echo "$name" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9\n' '-')
  if [[ -z "${newest[$key]:-}" || "$f" -nt "${newest[$key]}" ]]; then newest[$key]="$f"; fi
done

for key in "${!newest[@]}"; do
  f="${newest[$key]}"
  chmod +x "$f"
  tmp=$(mktemp -d)
  ( cd "$tmp" && "$f" --appimage-extract >/dev/null 2>&1 ) || true
  root="$tmp/squashfs-root"
  if [[ ! -d "$root" ]]; then
    echo "!! $f: couldn't look inside (is libfuse2t64 installed? is it an AppImage?)"
    rm -rf "$tmp"; continue
  fi

  # the AppImage's own .desktop file: name, categories, comment, window name
  inner=$(find "$root" -maxdepth 1 -name '*.desktop' | head -1)
  title=$(grep -m1 '^Name=' "$inner" 2>/dev/null | cut -d= -f2- || true)
  cats=$(grep -m1 '^Categories=' "$inner" 2>/dev/null | cut -d= -f2- || true)
  comment=$(grep -m1 '^Comment=' "$inner" 2>/dev/null | cut -d= -f2- || true)
  iname=$(grep -m1 '^Icon=' "$inner" 2>/dev/null | cut -d= -f2- || true)
  wmc=$(grep -m1 '^StartupWMClass=' "$inner" 2>/dev/null | cut -d= -f2- || true)
  [[ -n "$title" ]] || title=$(basename "$f" .AppImage | sed -E 's/[-_]v?[0-9].*$//')
  [[ -n "$wmc" ]] || wmc=$(wmclass_for "$key")
  [[ -n "$wmc" ]] || wmc="$title"

  # the icon: the one the .desktop names (biggest size), else .DirIcon, else the biggest png
  icon=""
  if [[ -n "$iname" ]]; then
    icon=$(find "$root" \( -name "$iname.svg" -o -name "$iname.png" \) -printf '%s %p\n' 2>/dev/null \
           | sort -n | tail -1 | cut -d' ' -f2-)
  fi
  [[ -n "$icon" ]] || { [[ -e "$root/.DirIcon" ]] && icon=$(readlink -f "$root/.DirIcon"); }
  [[ -n "$icon" && -f "$icon" ]] || icon=$(find "$root" -name '*.png' -printf '%s %p\n' | sort -n | tail -1 | cut -d' ' -f2-)

  id="appimage-$key"
  if [[ -n "$icon" && -f "$icon" ]]; then
    rm -f "$ICONS/$id.png" "$SVGS/$id.svg"
    if [[ "$icon" == *.svg ]]; then cp "$icon" "$SVGS/$id.svg"; else cp "$icon" "$ICONS/$id.png"; fi
  else
    echo "   (no icon found inside $f)"
  fi

  cat > "$APPS/$id.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=$title
Comment=${comment:-$title}
Exec="$f" %U
TryExec=$f
Icon=$id
Terminal=false
Categories=${cats:-HamRadio;Network;}
StartupWMClass=$wmc
X-AppImage-Path=$f
EOF
  chmod 644 "$APPS/$id.desktop"
  echo "ok  $title  ->  $f"
  rm -rf "$tmp"
done

update-desktop-database "$APPS" 2>/dev/null || true
gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
echo "Done. They're in the app menu (log out and in if an icon doesn't show yet)."
