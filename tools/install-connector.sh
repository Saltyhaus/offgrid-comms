#!/usr/bin/env bash
# Build mercury-connector from source -- what OffGrid's "Install…" runs.
#   install-connector.sh <folder> <git url> <branch>
# A folder that's already a clone moves forward (local changes stop it,
# nothing is lost); one that is ahead of the source, or offline, is built as it is; then the build, with the hamlib config.h shim that
# Debian/Ubuntu's libhamlib-dev needs.
set -euo pipefail
dest=${1:-$HOME/mercury-connector}
url=${2:-https://github.com/Saltyhaus/mercury-connector-fork.git}
branch=${3:-multi-peer}

for t in git make gcc; do
    command -v "$t" >/dev/null || { echo "!! $t is missing -- install git and build-essential first"; exit 2; }
done

if [ -d "$dest/.git" ]; then
    echo ">> $dest is already a clone: moving it forward"
    cd "$dest"
    if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
        echo "!! it has local changes -- left as it is. Commit or stash them, then try again."
        exit 3
    fi
    if ! git fetch "$url" "$branch"; then
        # offline, or the source is unreachable: the clone here still builds
        echo ">> couldn't reach $url -- building this clone as it is ($(git log -1 --format='%h %s'))"
    elif ! git merge-base --is-ancestor HEAD FETCH_HEAD; then
        # forward only: a clone with commits the source doesn't have (brought from
        # Forgejo or another station, Dec 29) is newer -- build it, never go back
        echo ">> this clone has commits $url ($branch) doesn't -- building it as it is:"
        git log --oneline FETCH_HEAD..HEAD | head -5 | sed 's/^/     /'
    elif [ "$(git rev-parse HEAD)" = "$(git rev-parse FETCH_HEAD)" ]; then
        echo ">> already up to date ($(git log -1 --format='%h %cs %s'))"
    else
        git checkout -q -B "$branch" FETCH_HEAD
    fi
elif [ -e "$dest" ] && [ -n "$(ls -A "$dest" 2>/dev/null)" ]; then
    echo "!! $dest exists and isn't a git clone -- move it aside first"
    exit 4
else
    echo ">> cloning $url ($branch) into $dest"
    git clone -b "$branch" "$url" "$dest"
    cd "$dest"
fi

echo ">> building ($(git log -1 --format='%h %cs %s'))"
mkdir -p shim/hamlib
[ -e shim/hamlib/config.h ] || : > shim/hamlib/config.h
make clean >/dev/null 2>&1 || true
make CFLAGS="-g -Wall -std=gnu11 -pthread -D_FORTIFY_SOURCE=2 -fstack-protector-strong -I./shim"
if [ -x "$dest/mercury-connector" ]; then
    echo ">> done: $dest/mercury-connector"
else
    echo "!! the build finished but $dest/mercury-connector isn't there -- see above"
    exit 5
fi
