#!/usr/bin/env bash
# make-public.sh TAG -- turn a Forgejo tag into one commit on the "public" branch,
# ready to push to GitHub. Nothing is pushed; it prints the push commands.
#
#   tools/make-public.sh v1.0
#   tools/make-public.sh --check [REF]   only check what would go public (default HEAD); makes nothing
#
# The public branch has its own history: one commit per release, made from the
# tag's files minus tools/public-exclude.txt, checked by tools/release-check.py
# (with your ~/.config/offgrid-comms/release-private.txt). Forgejo's history --
# every commit, message and author address -- never goes to GitHub.
#
# The first time, add GitHub and fetch it, so the release goes on top of what's there:
#   git remote add github git@github.com:<you>/offgrid-comms.git && git fetch github
#
# Commits are made as the author in   git config offgrid.publicAuthor
# (once:  git config offgrid.publicAuthor "AG7JC <you@users.noreply.github.com>")
set -euo pipefail

die() { echo "!! $*" >&2; exit "${2:-1}"; }
CHECK=; [ "${1:-}" = "--check" ] && { CHECK=1; shift; set -- "${1:-HEAD}"; }
TAG=${1:-}; [ -n "$TAG" ] || die "usage: $0 TAG   (e.g. v1.0; git tag -l lists them)   or  $0 --check [REF]" 2
REPO=$(git rev-parse --show-toplevel)
cd "$REPO"
git rev-parse --verify --quiet "$TAG^{commit}" >/dev/null || die "no tag or commit $TAG here"
AUTHOR=$(git config offgrid.publicAuthor || true)
[ -n "$CHECK" ] && AUTHOR=${AUTHOR:-"check <only>"}
[ -n "$AUTHOR" ] || die "set the public author first:  git config offgrid.publicAuthor \"AG7JC <you@users.noreply.github.com>\""
name=${AUTHOR% <*}; mail=${AUTHOR##*<}; mail=${mail%>}
[ "$name" != "$AUTHOR" ] && [ -n "$mail" ] || die "offgrid.publicAuthor must look like: Name <address>"
PUB=release-$TAG
[ -z "$CHECK" ] && git rev-parse --verify --quiet "refs/tags/$PUB" >/dev/null && die "$PUB already exists -- that release was made"

work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
mkdir "$work/tree"
git archive "$TAG" | tar -x -C "$work/tree"
# the exclude list as the tag has it, else as the checkout has it
excl="$work/tree/tools/public-exclude.txt"; [ -f "$excl" ] || excl="$REPO/tools/public-exclude.txt"
cp "$excl" "$work/exclude.txt"
grep -v '^\s*#' "$work/exclude.txt" | grep . | while read -r p; do
    case "$p" in /*|*..*) die "bad path in public-exclude.txt: $p" ;; esac
    rm -rf "${work:?}/tree/$p"
done
echo "== checking what would go public"
if [ -n "$CHECK" ]; then
    python3 "$REPO/tools/release-check.py" "$work/tree"; exit $?
fi
python3 "$REPO/tools/release-check.py" "$work/tree" || die "not made: fix those first (on Forgejo), tag again, run this again"

export GIT_INDEX_FILE="$work/index"
git --work-tree="$work/tree" add -A .
tree=$(git write-tree)
parent=()
if ! git rev-parse --verify --quiet refs/heads/public >/dev/null \
        && git rev-parse --verify --quiet refs/remotes/github/main >/dev/null; then
    git branch --no-track public refs/remotes/github/main   # the first release here: start from what GitHub has
    echo "== public starts from GitHub's main ($(git log -1 --format='%h %s' public)), so the push adds to it"
fi
if git rev-parse --verify --quiet refs/heads/public >/dev/null; then
    parent=(-p refs/heads/public)
    [ "$(git rev-parse "refs/heads/public^{tree}")" = "$tree" ] && die "public already has exactly these files"
fi
msg="OffGrid Comms $TAG"
[ -f "$work/tree/RELEASE-NOTES.md" ] && msg="$msg

$(cat "$work/tree/RELEASE-NOTES.md")"
commit=$(GIT_AUTHOR_NAME="$name" GIT_AUTHOR_EMAIL="$mail" GIT_COMMITTER_NAME="$name" GIT_COMMITTER_EMAIL="$mail" \
         git commit-tree "$tree" "${parent[@]}" -m "$msg")
git update-ref refs/heads/public "$commit"
GIT_COMMITTER_NAME="$name" GIT_COMMITTER_EMAIL="$mail" git tag -a "$PUB" -m "$msg" "$commit"   # the tagger too
unset GIT_INDEX_FILE
echo "== public is now $(git log -1 --format='%h %s' public) ($(git ls-tree -r --name-only public | wc -l) files)"
echo
echo "Look it over:   git log --stat public   (or git show public --stat)"
echo "Then push it to GitHub yourself:"
echo "   git push github public:main"
echo "   git push github $PUB:refs/tags/$TAG"
echo "(once:  git remote add github git@github.com:<you>/offgrid-comms.git)"
