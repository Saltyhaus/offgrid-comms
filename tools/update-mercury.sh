#!/usr/bin/env bash
# Build and install a Mercury release -- what OffGrid's Programs > Mercury > Update… runs.
#
#   update-mercury.sh build   <source folder> <tag> <git url>    (as you)
#   update-mercury.sh install <source folder> <binary> <old ver> (as root, via pkexec)
#   update-mercury.sh back    <kept binary> <binary>             (as root: go back to a kept one)
#
# build: clones the source if the folder isn't a clone yet, moves it to the tag
# (local changes stop it, nothing is lost), builds, and checks the new binary
# says the tag's version. install: keeps the running binary as <binary>-<old ver>
# (once), then installs the new one. mercury.ini is never touched.
set -euo pipefail
step=${1:?build, install or back}

case "$step" in
build)
    src=${2:?source folder}; tag=${3:?tag}; url=${4:-https://github.com/Rhizomatica/mercury}
    for t in git make gcc pkg-config; do
        command -v "$t" >/dev/null || { echo "!! $t is missing -- install the build packages first"; exit 2; }
    done
    if [ -d "$src/.git" ]; then
        cd "$src"
        if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
            echo "!! $src has local changes -- left as it is. Commit or stash them, then try again."
            exit 3
        fi
        echo ">> fetching the releases into $src"
        git fetch --tags --force origin
    elif [ -e "$src" ] && [ -n "$(ls -A "$src" 2>/dev/null)" ]; then
        echo "!! $src exists and isn't a git clone -- move it aside first"
        exit 4
    else
        echo ">> cloning $url into $src"
        mkdir -p "$(dirname "$src")"
        git clone "$url" "$src"
        cd "$src"
    fi
    git rev-parse -q --verify "refs/tags/$tag" >/dev/null || { echo "!! no tag $tag in $src"; exit 5; }
    echo ">> building $tag ($(git log -1 --format='%h %cs' "$tag"))"
    git checkout -q "$tag"
    make clean >/dev/null 2>&1 || true       # no objects left from the old version
    make -j"$(nproc 2>/dev/null || echo 2)"
    want=${tag#v}
    got=$(./mercury -V 2>&1 | grep -oE 'Mercury Version [0-9]+\.[0-9]+\.[0-9]+' | grep -oE '[0-9.]+$' || true)
    if [ "$got" != "$want" ]; then
        echo "!! the new binary says '${got:-nothing}', not $want -- not installing it"
        exit 6
    fi
    if ldd ./mercury 2>/dev/null | grep -q libsodium; then
        echo ">> with encryption built in (off unless you turn it on in OffGrid)"
    else
        echo ">> without encryption (libsodium-dev isn't installed) -- it can't be turned on"
    fi
    echo ">> built Mercury $got in $src -- next: installing it (your password)"
    ;;
install)
    src=${2:?source folder}; bin=${3:?binary}; old=${4:-}
    [ "$(id -u)" = 0 ] || { echo "!! install needs root (pkexec)"; exit 7; }
    [ -x "$src/mercury" ] || { echo "!! $src/mercury isn't there -- the build didn't finish"; exit 8; }
    if [ -n "$old" ] && [ -x "$bin" ] && [ ! -e "$bin-$old" ]; then
        cp -p "$bin" "$bin-$old"
        echo ">> kept the old one as $bin-$old"
    fi
    install -D -m 755 "$src/mercury" "$bin"
    echo ">> installed $bin"
    ;;
back)
    kept=${2:?kept binary}; bin=${3:?binary}
    [ "$(id -u)" = 0 ] || { echo "!! needs root (pkexec)"; exit 7; }
    [ -x "$kept" ] || { echo "!! $kept isn't there"; exit 8; }
    install -m 755 "$kept" "$bin"
    echo ">> $bin is $kept again"
    ;;
*)
    echo "!! unknown step $step"; exit 1 ;;
esac
