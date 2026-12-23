#!/usr/bin/env bash
# Nightly: put one encrypted copy of the board outside this server (owner rule, 2026-12-22).
#
# The 4:30 morning run leaves YYYY-MM-DD__rd.json.gz and __profile.json.gz in api/data/backups, on
# the same disk as the board itself. This packs that pair, encrypts it with the site's login key
# (API_KEY: the owner has it on her own devices, so a lost server does not take it along) and
# pushes it to a private repo as a branch of its own, board-copy/YYYY-MM-DD, with one commit and
# no history. Nothing else in that repo is touched. Kept there: seven days, and the first copy
# of every month.
#
# Restore, on any computer that can read that repo:
#   git clone -b board-copy/<date> --single-branch <repo> board && cd board
#   gpg -d board.tar.gpg | tar x                    (it asks for the site's login key)
#   gunzip -c <date>__rd.json.gz > .../api/data/rd.json
#
# Runs from /etc/cron.d/exec-fn-boardcopy as the deploy user. "FAILED:" in its log is what
# api/cron_health.py looks for the next morning.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUPS="${BOARD_COPY_DIR:-$ROOT/api/data/backups}"
ENV_FILE="${BOARD_COPY_ENV:-$ROOT/.env}"
REPO_FILE="${BOARD_COPY_REPO_FILE:-$HOME/.config/exec-fn/board-copy-repo}"   # owner/name
GITHUB="${BOARD_COPY_GITHUB:-git@github.com:}"   # a folder in the tests
LOG_DIR="${BOARD_COPY_LOG_DIR:-/var/log/exec-fn/boardcopy}"
DAY="$(date +%F)"
LOG="$LOG_DIR/${DAY}__boardcopy.log"

log() { echo "[board copy] $(date '+%F %T') $*" >> "$LOG"; }
fail() { log "FAILED: $*"; exit 1; }

find "$LOG_DIR" -maxdepth 1 -name '*__boardcopy.log' -mtime +30 -delete 2>/dev/null

repo="$(head -n 1 "$REPO_FILE" 2>/dev/null)"
[ -n "$repo" ] || fail "no repo named in $REPO_FILE"
key="$(sed -n 's/^API_KEY=//p' "$ENV_FILE" 2>/dev/null | head -n 1 | tr -d "\"'\r")"
[ -n "$key" ] || fail "no API_KEY to encrypt with"

# The container writes that folder, so take plain files only: a link could name any file of ours.
files=("${DAY}__rd.json.gz" "${DAY}__profile.json.gz")
for f in "${files[@]}"; do
  if [ -L "$BACKUPS/$f" ] || [ ! -s "$BACKUPS/$f" ]; then fail "no backup $f from this morning"; fi
  gzip -t "$BACKUPS/$f" 2>/dev/null || fail "$f is damaged"
done

# Never to a public place, encrypted or not: a stranger must get "not found" for that repo.
seen="$(curl -s -o /dev/null -m 20 -w '%{http_code}' "https://github.com/$repo")"
[ "$seen" = 404 ] || fail "the target repo may not be private (a stranger's visit got $seen)"

work="$(mktemp -d)" || fail "no temp folder"
export GNUPGHOME="$work/gpg"
trap 'gpgconf --kill gpg-agent 2>/dev/null; rm -rf "${work:?}"' EXIT
mkdir -m 700 "$GNUPGHOME" "$work/copy"
tar -C "$BACKUPS" -cf "$work/board.tar" "${files[@]}" || fail "could not pack the backup"
crypt() {
  gpg --batch --quiet --pinentry-mode loopback --passphrase-fd 3 "$@" 3<<<"$key" 2>>"$LOG"
}
crypt --cipher-algo AES256 --symmetric -o "$work/copy/board.tar.gpg" "$work/board.tar" \
  || fail "could not encrypt"
crypt --decrypt "$work/copy/board.tar.gpg" | cmp -s - "$work/board.tar" \
  || fail "the encrypted file does not open again"

cd "$work/copy" || fail "no temp folder"
branch="board-copy/$DAY"
{ git init -q . && git add board.tar.gpg \
  && git -c user.name=board-copy -c user.email=board-copy@localhost -c commit.gpgsign=false \
    commit -q -m "board copy $DAY"; } >>"$LOG" 2>&1 || fail "could not make the commit"
remote="$GITHUB$repo.git"
mine="$(git rev-parse HEAD)"
there="$(git ls-remote --heads "$remote" "$branch" 2>>"$LOG" | cut -f 1)"
if [ -n "$there" ]; then log "ok: today's copy is already there"; exit 0; fi
git push -q "$remote" "HEAD:refs/heads/$branch" >>"$LOG" 2>&1 || fail "could not push"
there="$(git ls-remote --heads "$remote" "$branch" 2>>"$LOG" | cut -f 1)"
[ "$there" = "$mine" ] || fail "GitHub does not have the copy just pushed"
log "ok: $branch, $(stat -c %s board.tar.gpg) bytes"

# Only after today's is in place, and only names this script makes.
cutoff="$(date -d '7 days ago' +%F)"
git ls-remote --heads "$remote" 'board-copy/*' 2>>"$LOG" | cut -f 2 | while read -r ref; do
  d="${ref#refs/heads/board-copy/}"
  [[ "$d" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ && "$d" < "$cutoff" && "${d:8}" != 01 ]] || continue
  if git push -q "$remote" --delete "$ref" >>"$LOG" 2>&1; then log "dropped $d"
  else log "FAILED: could not drop $d"; fi
done
