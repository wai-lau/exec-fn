#!/usr/bin/env bash
# Install the root-run host jobs from git into root-owned places outside every container mount.
#
#   bash scripts/host-jobs/install.sh [<rev>]     (deploy.sh runs it after each update)
#
# Why: the security refresh and the cc probe run as host root. They used to run from
# /exec-fn/api/scripts and log into api/data/cron, and api/ was mounted read-write into the api
# container (which runs as root; api/data still is). Code that ran
# inside the app could rewrite the script or plant a link at a log name, and root would act on
# it the next morning.
#
# So every file comes from the git object store (`git show <rev>:path`, which no container
# mounts), never from the working tree. Each is written to a temp file in its target directory,
# owned root:root and not writable by others, then renamed into place.
set -euo pipefail
rev="${1:-HEAD}"
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

LIB=/usr/local/lib/exec-fn
LOG=/var/log/exec-fn
STATE=/var/lib/exec-fn
ETC=/etc/exec-fn

# put <mode> <dest>: stdin -> root-owned temp file next to <dest> -> rename onto <dest>.
# The temp name starts with a dot, so cron skips it while it sits in /etc/cron.d.
put() {
  local mode=$1 dest=$2 tmp
  tmp="$(sudo mktemp "$(dirname "$dest")/.install.XXXXXX")"
  sudo tee "$tmp" >/dev/null
  sudo chown root:root "$tmp"
  sudo chmod "$mode" "$tmp"
  sudo mv -f "$tmp" "$dest"
}

sudo install -d -o root -g root -m 0755 "$LIB" "$LOG" "$STATE"
sudo install -d -o root -g root -m 0700 "$ETC"
# graphify and the board copy run as this (deploy) user, so each gets its own subdirectory it can
# write: apart from root's logs, and still under the read-only mount.
sudo install -d -o "$(id -un)" -g "$(id -gn)" -m 0755 "$LOG/graphify" "$LOG/boardcopy"

# One-time moves, before the new cron file replaces the old one.
if ! sudo test -e "$ETC/security.env"; then
  { sudo grep -h '^SECURITY_OWNER_IP=' /etc/cron.d/exec-fn-security 2>/dev/null || true; } \
    | put 0600 "$ETC/security.env"
fi
# Read as this (deploy) user, not root, so a link planted at either name cannot make root
# copy a file it should not; a cache or stamp that will not read just starts empty.
if ! sudo test -e "$STATE/geo_cache.json" && [[ -f api/data/geo_cache.json ]]; then
  { cat api/data/geo_cache.json 2>/dev/null || true; } | put 0600 "$STATE/geo_cache.json"
fi
if ! sudo test -e "$STATE/ccprobe-sdk-stamp"; then
  { head -c 64 /srv/cc-agent/.sdk-probed 2>/dev/null || true; } \
    | put 0644 "$STATE/ccprobe-sdk-stamp"
fi

git show "$rev:api/scripts/security/refresh.py" | put 0755 "$LIB/refresh.py"
git show "$rev:scripts/host-jobs/run-security.sh" | put 0755 "$LIB/run-security.sh"
git show "$rev:scripts/cc-probe-daily.sh" | put 0755 "$LIB/cc-probe-daily.sh"
git show "$rev:scripts/host-jobs/exec-fn-security.cron" | put 0644 /etc/cron.d/exec-fn-security
git show "$rev:scripts/host-jobs/exec-fn-boardcopy.cron" \
  | sed "s/DEPLOY_USER/$(id -un)/" | put 0644 /etc/cron.d/exec-fn-boardcopy
# The probe's cron file is tracked in the claude-box submodule; take the commit this rev records.
git -C claude-box show "$(git rev-parse "$rev:claude-box"):exec-fn-ccprobe.cron" \
  | put 0644 /etc/cron.d/exec-fn-ccprobe
echo "host jobs: installed $LIB (refresh.py, run-security.sh, cc-probe-daily.sh) + 3 cron files"
