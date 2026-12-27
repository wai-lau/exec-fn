"""Owner notes under each service on wai-lau.net/status (ARCHITECTURE.md section 20j).

Owner rule, 2026-11-30: the owner can post one update under each service, and an update goes away
once that service has been green for 30 minutes. The status page is static and written by the HOST
`status-box/wai-status.py` every minute; this module only stores the notes in
`data/status_notes.json`, which that script reads (as www-data, so the file stays 0644) and renders,
dropping a note once its service has been up for the 30 minutes after it was posted.

`status-box/status.js` calls GET here to learn whether the viewer is the owner (200 vs 401) and shows
an editor if so. Owner-only: both routes sit on the `protected` router.
"""
import json
import os
import re
import time

from fastapi import HTTPException

from helpers import DATA_DIR
from routers import protected

NOTES = DATA_DIR / "status_notes.json"
MAX_LEN = 500
_KEY = re.compile(r"^[a-z]{1,16}$")   # a COMPONENTS key in wai-status.py ("tv", "web")


def _load() -> dict:
    try:
        data = json.loads(NOTES.read_text())
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def _save(notes: dict) -> None:
    tmp = NOTES.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(notes, indent=2))
    os.chmod(tmp, 0o644)   # the host script reads it as www-data
    tmp.replace(NOTES)


@protected.get("/api/status/notes")
def get_status_notes():
    return {"notes": _load()}


@protected.post("/api/status/notes")
def set_status_note(body: dict):
    """Body {key, text}: set the note under one service; empty text clears it."""
    key = body.get("key")
    text = body.get("text")
    if not isinstance(key, str) or not _KEY.fullmatch(key) or not isinstance(text, str):
        raise HTTPException(400, "need {key, text}")
    text = text.strip()
    if len(text) > MAX_LEN:
        raise HTTPException(413, "note over %d chars" % MAX_LEN)
    notes = _load()
    if text:
        notes[key] = {"text": text, "ts": int(time.time())}
    else:
        notes.pop(key, None)
    _save(notes)
    return {"notes": notes}
