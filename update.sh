#!/usr/bin/env bash
# update.sh -- bring OffGrid Comms up to date in one step.
#
#   ./update.sh            pull, copy into the installed app, run the tests, show versions
#   ./update.sh --check    only say whether an update is waiting (exit 10 = yes, 0 = no, 2 = can't tell)
#   ./update.sh --versions only show what's installed
#   ./update.sh --to v1.0  go back (or forward) to a tag or commit on main and install that.
#                          The next plain ./update.sh brings it up to date again.
#
# The git checkout (OGC_REPO, default ~/offgrid-comms-repo) is where updates
# arrive; the app runs from a separate installed copy (OGC_APP, default
# ~/offgrid-comms). Your settings live in ~/.config/offgrid-comms/ and are
# never touched. The installed copy is backed up first as <app>.update-backup-<time>
# (the last 2 are kept; backups you made yourself are left alone).
#
# Asks for a password only to install missing packages, and only if you say
# yes. If git needs your Forgejo login it says so and stops. Save it once with:  git config --global credential.helper store
# (then one `git -C ~/offgrid-comms-repo fetch` that asks for it).
set -uo pipefail

REPO=${OGC_REPO:-$HOME/offgrid-comms-repo}
APP=${OGC_APP:-$HOME/offgrid-comms}
CONNECTOR=${OGC_CONNECTOR:-$HOME/mercury-connector}
LOG=${OGC_TEST_LOG:-/tmp/ogc-update-tests.log}
export GIT_TERMINAL_PROMPT=0          # never hang on a login prompt

red=$'\e[31m'; grn=$'\e[32m'; yel=$'\e[33m'; off=$'\e[0m'
[ -t 1 ] || { red=; grn=; yel=; off=; }
say()  { echo "$*"; }
die()  { echo "${red}!!${off} $*"; exit "${2:-1}"; }

versions() {
    local d
    d=$(git -C "$REPO" describe --tags --always 2>/dev/null || true)    # v1.0, or v1.0-3-g1a2b3c4 = 3 past v1.0
    say "OffGrid   ${d:+$d  }$(git -C "$REPO" log -1 --format='%h %cs %s' 2>/dev/null || echo '?')"
    say "Mercury   $(mercury -V 2>&1 | grep -iv configuration | head -1 || echo 'not found')"
    say "connector $(git -C "$CONNECTOR" log -1 --format='%h %cs' 2>/dev/null || echo '?')"
    say "Pat       $(pat version 2>/dev/null | head -1 || echo 'not installed')"
}

fetch() {   # 0 fetched; 3 the server can't be reached (offline); a login problem stops here
    [ -d "$REPO/.git" ] || die "no git checkout at $REPO (set OGC_REPO)" 2
    local err
    if ! err=$(timeout 30 git -C "$REPO" fetch --quiet origin 2>&1); then
        case "$err" in
            *"terminal prompts disabled"*|*"Authentication failed"*|*"could not read Username"*)
                die "git needs your Forgejo login -- see the top of update.sh" 2 ;;
            *) return 3 ;;
        esac
    fi
}

case "${1:-}" in
    --versions) versions; exit 0 ;;
    --check)
        fetch || die "can't reach the git server (offline?)" 2
        n=$(git -C "$REPO" rev-list --count HEAD..@{u} 2>/dev/null || echo 0)
        if [ "$n" -gt 0 ]; then
            say "$n update(s) waiting:"
            git -C "$REPO" log --format='  %h %cs %s' HEAD..@{u}
            exit 10
        fi
        say "up to date"; exit 0 ;;
    --to) [ -n "${2:-}" ] || die "usage: $0 --to TAG   (e.g. --to v1.0; git tag -l lists them)" ;;
    "") ;;
    *) die "usage: $0 [--check|--versions|--to TAG]" ;;
esac

offline=
fetch || offline=1
[ -z "$(git -C "$REPO" status --porcelain --untracked-files=no)" ] \
    || die "the checkout at $REPO has local changes -- commit or stash them first"
n=$(git -C "$REPO" rev-list --count HEAD..@{u} 2>/dev/null || echo 0)
gone=()                                   # files the --to version doesn't have
if [ "${1:-}" = "--to" ]; then
    to=$2
    where=here; [ -n "$offline" ] && where="here (and the git server is out of reach)"
    want=$(git -C "$REPO" rev-parse --verify --quiet "$to^{commit}") \
        || die "no tag or commit '$to' $where -- git -C $REPO tag -l lists the tags"
    up=$(git -C "$REPO" rev-parse --verify --quiet '@{u}') || die "the checkout at $REPO isn't following a branch on the server"
    git -C "$REPO" merge-base --is-ancestor "$want" "$up" \
        || die "$to isn't on main -- the next update couldn't come back from it"
    ahead=$(git -C "$REPO" rev-list --count '@{u}..HEAD')
    [ "$ahead" -eq 0 ] || die "this checkout has $ahead commit(s) that aren't on the server -- push them first, or they'd be lost"
    if [ "$(git -C "$REPO" rev-parse HEAD)" = "$want" ]; then
        say "${grn}==${off} already at $to -- copying it over anyway"
    else
        back=$(git -C "$REPO" rev-list --count "$want..HEAD")
        if [ "$back" -gt 0 ]; then
            say "${yel}==${off} going back to $to -- leaving out $back change(s):"
            git -C "$REPO" log --format='  %h %cs %s' "$want..HEAD"
        else
            say "${grn}==${off} going forward to $to:"
            git -C "$REPO" log --format='  %h %cs %s' "HEAD..$want"
        fi
        mapfile -t gone < <(git -C "$REPO" diff --name-only --diff-filter=A "$want" HEAD)
        git -C "$REPO" reset --quiet --hard "$want" || die "couldn't move $REPO to $to"
    fi
elif [ -n "$offline" ]; then
    # Dec 30, the tablet away from home: what's checked out here is still good -- install it
    say "${yel}==${off} can't reach $(git -C "$REPO" remote get-url origin 2>/dev/null || echo 'the git server')"
    say "   (offline, or away from home) -- installing this checkout as it is:"
    say "   $(git -C "$REPO" log -1 --format='%h %cs %s')"
elif [ "$n" -gt 0 ]; then
    say "${grn}==${off} $n update(s):"
    git -C "$REPO" log --format='  %h %cs %s' HEAD..@{u}
    git -C "$REPO" merge --ff-only --quiet @{u} || die "couldn't fast-forward $REPO"
else
    say "${grn}==${off} the checkout is already up to date -- copying it over anyway"
fi

bak="(no backup: nothing was installed yet)"
if [ -d "$APP" ]; then
    bak="$APP.update-backup-$(date +%Y%m%d-%H%M%S)"
    cp -a "$APP" "$bak" && say "${grn}==${off} backup: $bak"
    # keep the newest 2 of OUR backups (never touches backups you made by hand)
    ls -1d "$APP".update-backup-[0-9]* 2>/dev/null | sort | head -n -2 | xargs -r rm -rf
fi
mkdir -p "$APP"
copy_in() {
    if command -v rsync >/dev/null; then
        # --checksum: a file changed within the same second at the same size still gets copied
        rsync -a --checksum --exclude=.git --exclude=__pycache__ "$REPO"/ "$APP"/
    else
        (cd "$REPO" && tar --exclude=.git --exclude=__pycache__ -cf - .) | (cd "$APP" && tar -xf -)
    fi
}
copy_in || die "copy failed -- the backup is untouched"
for f in "${gone[@]}"; do rm -f "$APP/$f"; done   # added after the --to version: not part of it
say "${grn}==${off} installed into $APP"

say "${grn}==${off} tests"
# the tests run in a throw-away home folder, so nothing they do can touch this
# computer's plans, keys or settings
testhome=$(mktemp -d)
if (cd "$APP" && HOME="$testhome" OGC_TEST_LOG="$LOG.inner" python3 -m unittest discover -p 'test_*.py' >"$LOG" 2>&1); then
    say "   $(tail -1 "$LOG")"
else
    say "${yel}!!${off} some tests failed -- see $LOG (the backup is in $bak)"
fi
rm -rf "$testhome"

say "${grn}==${off} packages"
miss=$(cd "$APP" && python3 deps.py --apt 2>/dev/null)
if [ -n "$miss" ]; then
    (cd "$APP" && python3 deps.py) | sed 's/^/   /'
    if [ -t 0 ]; then
        # Throw away anything already typed or pasted (the next pasted command
        # line used to land here and count as a yes), then ask -- only a typed
        # y/yes installs; Enter or anything else skips.
        while read -r -t 0.2 _junk; do :; done
        say "   apt would install: $miss"
        read -r -p "   Install them now? Type y and Enter (anything else skips): " ans
        case "$ans" in
            [yY]|[yY][eE][sS])
                sudo -k            # always ask for the password, even if sudo was used a minute ago
                sudo apt-get install -y $miss && say "   ${grn}installed${off}" \
                    || say "${yel}!!${off} apt couldn't install them -- try: sudo apt install $miss" ;;
            *) say "   skipped -- later: sudo apt install $miss" ;;
        esac
    else
        say "   install with: sudo apt install $miss"
    fi
else
    say "   all installed"
fi

say "${grn}==${off} versions"
versions
say ""
[ "${back:-0}" -gt 0 ] && say "This station stays at $2 until you run ./update.sh again (that brings it up to date)."
say "Restart OffGrid Comms to use the update (menu > Stop everything and quit, then open it again)."
