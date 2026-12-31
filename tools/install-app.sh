#!/usr/bin/env bash
# install-app.sh KIND KEY SOURCE SHA256 FILE [VERSION] [REPLACES]
#   Puts Pat, WS, JS8Call or GridTracker on this computer, from OffGrid's
#   Programs (Install…, Update…, Install from a file…). See app_pins.py.
#
#   KIND    deb | appimage
#   SOURCE  a URL to download, or a file already here (a USB stick)
#   SHA256  the file's expected fingerprint (sha256, or md5:… as SourceForge gives), or -
#   FILE    the file's name (for the download, and for ~/Applications)
#   REPLACES a .deb taking over from an AppImage of the same app (its name,
#           e.g. GridTracker2): that AppImage and its menu entry are put away
#
#   deb:      apt installs it (asks for your password)
#   appimage: into ~/Applications (an older one of the same app moves to
#             ~/Applications/old), made runnable, and given its menu entry
#             and icon by tools/appimage-menu.sh. AppImages need FUSE 2.
set -euo pipefail

kind=$1 key=$2 src=$3 sha=$4 file=$5 ver=${6:-} replaces=${7:-}
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APPS=${APPIMAGE_DIR:-$HOME/Applications}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

if [ -f "$src" ]; then
    echo ">> from a file: $src"
    f="$tmp/$file"; cp "$src" "$f"
else
    echo ">> downloading $src"
    f="$tmp/$file"
    if ! curl -fL --retry 2 --connect-timeout 20 -o "$f" "$src"; then
        echo "!! couldn't download it -- no internet, or the file has moved."
        echo "   Get $file another way (a USB stick) and use Install from a file…"
        exit 3
    fi
fi

algo=sha256; want=$sha
case "$sha" in md5:*) algo=md5; want=${sha#md5:} ;; sha256:*) want=${sha#sha256:} ;; esac
got=$(${algo}sum "$f" | cut -d' ' -f1)
if [ "$sha" != "-" ]; then
    if [ "$got" != "$want" ]; then
        echo "!! the file isn't the one OffGrid expects -- not installed."
        echo "   expected $want ($algo)"
        echo "   got      $got"
        exit 4
    fi
    echo ">> fingerprint checked ($algo ${got:0:16}…)"
else
    echo ">> no fingerprint to check against -- sha256 $(sha256sum "$f" | cut -d' ' -f1)"
fi

case "$kind" in
deb)
    chmod 644 "$f"; chmod 755 "$tmp"           # apt's sandbox user reads it
    echo ">> installing with apt -- your system password is asked for"
    pkexec apt-get install -y "$f"
    if [ -n "$replaces" ]; then
        shopt -s nullglob nocaseglob
        for old in "$APPS/$replaces"[-_]*.AppImage; do
            mkdir -p "$APPS/old"; mv -f "$old" "$APPS/old/"
            echo ">> the AppImage it replaces is kept in $APPS/old: $(basename "$old")"
        done
        id="appimage-$(echo "$replaces" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9\n' '-')"
        if [ -f "$HOME/.local/share/applications/$id.desktop" ]; then
            rm -f "$HOME/.local/share/applications/$id.desktop"
            update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
            echo ">> its old menu entry ($id) is gone -- the package brings its own"
        fi
    fi
    ;;
appimage)
    if [ -z "${OGC_SKIP_FUSE:-}" ] && ! dpkg -s libfuse2t64 >/dev/null 2>&1 && ! dpkg -s libfuse2 >/dev/null 2>&1; then
        echo ">> AppImages need FUSE 2 -- installing it (your system password is asked for)"
        pkexec apt-get install -y libfuse2t64 || pkexec apt-get install -y libfuse2
    fi
    mkdir -p "$APPS"
    stem=$(echo "$file" | sed -E 's/[-_ ]v?[0-9][0-9.]*.*$//')    # JS8Call, GridTracker2
    shopt -s nullglob nocaseglob
    for old in "$APPS/$stem"[-_]*.AppImage; do
        [ "$(basename "$old")" = "$file" ] && continue
        mkdir -p "$APPS/old"; mv -f "$old" "$APPS/old/"
        echo ">> the older one is kept in $APPS/old: $(basename "$old")"
    done
    install -m 755 "$f" "$APPS/$file"
    echo ">> $APPS/$file"
    bash "$HERE/appimage-menu.sh" "$APPS/$file" || echo "   (its menu entry and icon didn't go in -- see above)"
    ;;
*)
    echo "!! unknown kind: $kind"; exit 2 ;;
esac
echo ">> done${ver:+: $key $ver}"
