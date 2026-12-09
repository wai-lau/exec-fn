#!/usr/bin/env bash
# Root cron wrapper for the /security refresh (05:10, /etc/cron.d/exec-fn-security).
# Installed with refresh.py into /usr/local/lib/exec-fn by scripts/host-jobs/install.sh. Never
# run it from the repo: api/ is mounted read-write into the api container.
set -uo pipefail
umask 022
LOG_DIR=/var/log/exec-fn
mkdir -p "$LOG_DIR"
exec >>"$LOG_DIR/$(date +%F)__security.log" 2>&1

exec 9>/run/lock/exec-fn-security.lock
if ! flock -n 9; then
  echo "$(date -Is) another run holds the lock; skipping"
  exit 0
fi

# SECURITY_OWNER_IP stays out of the public repo.
if [[ -r /etc/exec-fn/security.env ]]; then
  set -a
  # shellcheck disable=SC1091
  . /etc/exec-fn/security.env
  set +a
fi
# The output goes where the container reads it (written to a temp file, then renamed, so a
# link planted at that name is replaced, not followed). The geo cache is root's own.
export SECURITY_OUT=/exec-fn/api/data/security.json
export SECURITY_GEO_CACHE=/var/lib/exec-fn/geo_cache.json

# This directory is root's; nothing in the container prunes it. Keep 30 days.
find "$LOG_DIR" -maxdepth 1 -name '*.log' -mtime +30 -delete

/usr/bin/python3 -I /usr/local/lib/exec-fn/refresh.py
