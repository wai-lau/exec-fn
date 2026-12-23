"""Overnight host-cron failures, reported by the next morning run.

The host jobs (board copy 4:45, graphify 5:00, security 5:10, cc probe 5:20, the /tarot voice
check 5:45) write only to `YYYY-MM-DD__<job>.log` (helpers.cron_log_dirs), which nobody reads
unprompted. On 2026-11-27 graphify outgrew its node ceiling: the log said
FAILED every night and /graph served a stale graph for four days, after a
week of "within 10%" warnings in the same log. The 4:30 morning run now scans
yesterday's logs for each job's own failure lines and returns them, and the
morning posts them to the Exec chat with its other errors.

Each marker is a line the job itself prints on a real fault, so a clean night
reports nothing. Notably NOT a marker: the tarot check's plain `SLOW` and a
`FAIL` on a mode other than homo (the box may be idle; §14e).
"""
from datetime import date, timedelta

import helpers

MARKERS = {
    "boardcopy": ("FAILED:",),
    "graphify": ("FAILED:", "WARNING:", "hit the 600MB cap", "layout bake failed", "Traceback"),
    "security": ("Traceback", "ERROR"),
    "ccprobe": ("!!! TOOL DRIFT", "Traceback"),
    "tarotvoice": ("FAIL (mode=homo)", "FAIL: check raised"),
}


def overnight_failures(day: date | None = None, cron_dir=None) -> list[str]:
    """`["graphify: FAILED: ...", ...]` for `day` (default yesterday), one
    entry per job: its first matching line, trimmed. `cron_dir` is one directory or a list
    (default: helpers.cron_log_dirs())."""
    day = day or date.today() - timedelta(days=1)
    if cron_dir is None:
        dirs = helpers.cron_log_dirs()
    else:
        dirs = cron_dir if isinstance(cron_dir, (list, tuple)) else [cron_dir]
    found = []
    for job, markers in MARKERS.items():
        lines = None
        for d in dirs:
            try:
                path = d / f"{day.isoformat()}__{job}.log"
                lines = path.read_text(errors="replace").splitlines()
                break
            except OSError:
                continue
        if lines is None:
            continue   # a job that did not run is not this check's call
        hit = next((ln.strip() for ln in lines if any(m in ln for m in markers)), None)
        if hit:
            found.append(f"{job}: {hit[:200]}")
    return found
