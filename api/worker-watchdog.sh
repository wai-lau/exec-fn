#!/bin/bash
# Restarts the container when the site stops answering. Started by entrypoint.sh.
#
# `uvicorn --reload` only watches files: when its worker is killed (the OOM killer picks it) or
# hangs, the supervisor stays up as PID 1, docker sees a healthy container, and the site is down
# until someone edits a .py file. So this asks the site for a small file, and after MISSES
# failures in a row ends the supervisor; `restart: unless-stopped` brings the container back.
#
#   worker-watchdog.sh <supervisor pid> [url]
#
# Any HTTP answer counts as alive, a 500 too: only silence is a miss. A reload takes about 10 s,
# far less than the 4 misses. docs/architecture/01-deployment.md §1.
set -u
supervisor="$1"
url="${2:-http://127.0.0.1:8080/robots.txt}"
# Seconds, except MISSES. Settable so tests/test_worker_watchdog.py need not wait minutes.
START="${WATCHDOG_START:-60}"            # no checks this long after start
EVERY="${WATCHDOG_EVERY:-15}"            # between checks
TIMEOUT="${WATCHDOG_TIMEOUT:-10}"        # one check; a dead worker's socket accepts, then nothing
MISSES="${WATCHDOG_MISSES:-4}"
KILL_AFTER="${WATCHDOG_KILL_AFTER:-20}"  # from TERM to killing a worker that ignores it

sleep "$START"
missed=0
while kill -0 "$supervisor" 2>/dev/null; do
  if curl -s -o /dev/null -m "$TIMEOUT" "$url"; then
    missed=0
  else
    missed=$((missed + 1))
  fi
  [ "$missed" -ge "$MISSES" ] && break
  sleep "$EVERY"
done
kill -0 "$supervisor" 2>/dev/null || exit 0

echo "[watchdog] $(date '+%F %T') no answer from $url $missed times in a row; stopping the server"
kill -TERM "$supervisor"

# On TERM the supervisor passes it to the worker and waits for the worker without a limit, so a
# hung one would keep it up forever. PID 1 cannot be killed from inside, its children can.
sleep "$KILL_AFTER"
kill -0 "$supervisor" 2>/dev/null || exit 0
echo "[watchdog] $(date '+%F %T') still up after ${KILL_AFTER}s; killing its worker"
read -r -a children < "/proc/$supervisor/task/$supervisor/children"
for pid in "${children[@]}"; do
  [ "$pid" = "$$" ] || kill -KILL "$pid" 2>/dev/null
done
