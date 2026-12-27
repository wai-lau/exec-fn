import calendar
import contextvars
import copy
import json
import re
import threading
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
DATA_DIR = Path("/app/data")
# Logs of the host jobs: root writes the security refresh and cc probe logs in /var/log/exec-fn, the
# deploy user writes graphify's and the board copy's in /var/log/exec-fn/<job>, and the container
# sees them here read-only (docker-compose.yml). They used to go to data/cron, a directory the
# container can write, which let it aim the host jobs' log writes.
HOST_LOG_DIR = Path("/app/host-logs")


def cron_log_dirs() -> list:
    """Where the nightly job logs live: data/cron (in-container jobs), then the read-only host
    log dirs (root's, then the deploy user's two)."""
    return [DATA_DIR / "cron", HOST_LOG_DIR, HOST_LOG_DIR / "graphify",
            HOST_LOG_DIR / "boardcopy"]

# Duration comes only from estimated_time; when absent, fall back to this flat
# default. Importance (size) is never mapped to a duration.
_DEFAULT_MINUTES = 90


def _prep_min(c: dict) -> int:
    """Minutes of decomposed lead-up before the event block (0 if unset)."""
    return max(0, int(c.get("prep_time") or 0))


def _work_min(c: dict) -> int:
    """Minutes of the atomic event block = estimated_time minus prep (never < 0)."""
    return max(0, int(c.get("estimated_time") or _DEFAULT_MINUTES) - _prep_min(c))


def _now_et() -> datetime:
    return datetime.now(ET).replace(tzinfo=None)


def _ts() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _today() -> str:
    return date.today().strftime("%Y%m%d")


def _rollover_cutoff() -> datetime:
    """Most recent 4:30 AM ET expressed as a naive UTC datetime."""
    now_et = datetime.now(ET)
    cutoff_et = now_et.replace(hour=4, minute=30, second=0, microsecond=0)
    if now_et < cutoff_et:
        cutoff_et -= timedelta(days=1)
    return cutoff_et.astimezone(timezone.utc).replace(tzinfo=None)


def _day_window() -> tuple[datetime, datetime]:
    """(yesterday 4:30 AM ET, now) as naive UTC datetimes."""
    day_start = _rollover_cutoff() - timedelta(days=1)
    day_end = datetime.now(timezone.utc).replace(tzinfo=None)
    return day_start, day_end


def _parse_file_ts(stem: str) -> datetime | None:
    try:
        parts = stem.split("_")
        return datetime.strptime(f"{parts[-2]}_{parts[-1]}", "%Y%m%d_%H%M%S")
    except Exception:
        return None


def _parse_json(text: str) -> dict | list:
    """Extract and parse the first JSON object or array from a string."""
    raw = re.sub(r'^```\w*\n?', '', text.strip())
    raw = re.sub(r'\n?```$', '', raw).strip()
    decoder = json.JSONDecoder()
    for i, ch in enumerate(raw):
        if ch in ('{', '['):
            try:
                val, _ = decoder.raw_decode(raw, i)
                return val
            except json.JSONDecodeError:
                continue
    raise ValueError(f"No JSON found in: {text[:200]}")


def _read_json_or_set_aside(path: Path, empty):
    """The JSON value in `path`; `empty` when the file is missing or damaged.

    A damaged file (not JSON, or not the same type as `empty`) is renamed to
    `<name>.unreadable-<timestamp>` first, so the next write starts clean and the
    old bytes stay on disk. The suffix keeps it out of the `*.json` globs. Hold
    the store's lock: a writer may be replacing the file."""
    try:
        data = json.loads(path.read_text())
        if isinstance(data, type(empty)):
            return data
    except FileNotFoundError:
        return empty
    except ValueError:   # bad JSON or bad UTF-8
        pass
    aside = path.with_name(f"{path.name}.unreadable-{_ts()}")
    n = 1
    while aside.exists():   # never rename over an earlier one
        n += 1
        aside = path.with_name(f"{path.name}.unreadable-{_ts()}-{n}")
    path.rename(aside)
    print(f"[data] {path.name} was unreadable, kept as {aside.name}")
    return empty


_json_cache: dict[str, tuple[float, object]] = {}


def _load_json(name: str, default=None):
    p = DATA_DIR / f"{name}.json"
    if not p.exists():
        return default if default is not None else {}
    mtime = p.stat().st_mtime
    cached = _json_cache.get(name)
    if cached and cached[0] == mtime:
        return cached[1]
    data = json.loads(p.read_text())
    _json_cache[name] = (mtime, data)
    return data


def _migrate_cards(rd: dict) -> dict:
    """In-memory schema compat. Maps the old `is_event` flag (a fixed-occurrence
    marker that also gated structure) onto `no_rollover` (its surviving meaning:
    a card that does NOT carry forward if missed). Idempotent; persisted on the
    next _save_rd, harmless if it isn't."""
    for c in rd.get("cards", []):
        if "is_event" in c:
            c.setdefault("no_rollover", bool(c.pop("is_event")))
    return rd


# Serializes every rd.json read-modify-write cycle. Cycles run on genuinely
# parallel OS threads (asyncio.to_thread nudge scans, sync-def routes on
# Starlette's thread pool, chat-tool dispatch), so two unlocked load->mutate->
# save sequences can interleave and the last save silently drops the other's
# changes. Every caller that mutates and saves must hold this around the WHOLE
# cycle (`with _RD_LOCK:`), and must NOT hold it across an LLM/network call —
# reload after the call instead (see nudge_loop._fire_nudge). RLock so a locked
# section may call helpers that also take it.
_RD_LOCK = threading.RLock()


def _load_rd() -> dict:
    """Load rd.json as a PRIVATE object: the caller may edit it freely, and one
    thread's in-progress edits never show in another's snapshot.

    Parses the file every time instead of copying the object the _load_json mtime
    cache shares: reading is about 1 ms, and a parse is several times cheaper than
    a deepcopy of the whole board. It also cannot hand back a stale board."""
    with _RD_LOCK:
        try:
            text = (DATA_DIR / "rd.json").read_text()
        except FileNotFoundError:
            return {"columns": ["rd", "hq", "archives", "exile"], "cards": []}
        return _migrate_cards(json.loads(text))


def _save_rd(rd: dict):
    """Atomic replace (tmp + rename) so a concurrent reader never sees a
    truncated/partial file. Compact on purpose: indentation made the encoding
    several times slower and the file, which GET /api/rd sends as it is, larger."""
    with _RD_LOCK:
        p = DATA_DIR / "rd.json"
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(rd, separators=(",", ":")))
        tmp.replace(p)
        # Drop the mtime cache entry, for any _load_json("rd") caller (_load_rd
        # itself reads the file): mtime granularity here is 1ms, so a save
        # landing in the same millisecond as the read that seeded the cache
        # leaves the stale pre-save board being served to the next load — two
        # quick cycles (a tool archiving a card, then re-reading it) would see
        # the card back where it started. Popping forces a real re-read.
        _json_cache.pop("rd", None)


def _find_card(rd: dict, card_id: str) -> dict | None:
    return next((c for c in rd.get("cards", []) if c["id"] == card_id), None)


def _merge_cards(disk_cards: list, incoming_cards: list) -> list:
    """PATCH /api/rd merge-patch contract: shallow-merge the incoming card(s)
    from a client onto the on-disk cards, by id, instead of replacing the
    whole array.

    Every client (rd.js, hq-board.js, hq-groups.js, card-dialog.js) holds a
    SNAPSHOT of the cards it fetched, mutates the one/few it actually touched,
    and PATCHes those back. Meanwhile the in-process nudge loop writes
    server-owned state (`card["nudge"]`: graph/stage/active_node/timestamps)
    to cards on disk roughly every 30s. Replacing the whole array with a
    stale client snapshot silently reverts those writes on every OTHER card
    the client didn't mean to touch.

    For an incoming card whose id exists on disk: `{**disk_card, **incoming}`
    — incoming top-level fields win, any field the incoming card OMITS is
    preserved from disk. This is a SHALLOW merge only: if a client sends a
    `nudge` key, it replaces the disk `nudge` wholesale (never deep-merged) —
    correct, because only nudge-authoring clients (card-dialog.js, via
    card-graph.js) ever send one.

    For an incoming id NOT found on disk, the card is new and is kept as-is
    (supports card creation through this endpoint, same as the old
    whole-array-replace behavior).

    Order: cards present in `incoming_cards` keep the incoming order;
    disk-only cards not mentioned in the body (untouched) are appended after,
    in their existing disk order.
    """
    disk_by_id = {c["id"]: c for c in disk_cards if c.get("id") is not None}
    touched_ids = set()
    merged = []
    for inc in incoming_cards:
        cid = inc.get("id")
        old = disk_by_id.get(cid) if cid is not None else None
        merged.append({**old, **inc} if old is not None else inc)
        if cid is not None:
            touched_ids.add(cid)
    merged.extend(c for c in disk_cards if c.get("id") not in touched_ids)
    return merged


_ACTIVITY_LOG = DATA_DIR / "activity_log.json"
_RD_LOG = _ACTIVITY_LOG  # alias kept for pipeline.py archival
# Appends come from parallel threads, like the rd.json writes above: hold this
# around every read or rewrite of the log. RLock so a locked section can append.
_LOG_LOCK = threading.RLock()


def read_activity_log(path: Path | None = None) -> list:
    """Entries of the activity log, or of the archive at `path`. A damaged one is
    set aside and reads as empty."""
    with _LOG_LOCK:
        return _read_json_or_set_aside(path or _ACTIVITY_LOG, [])


# Who is making the change, when it is not Wai. Set by exec_tools.run_tool for
# the length of one Exec tool call, so every entry that call logs is stamped
# `actor: "exec"` -- the monitor must not comment on Exec's own actions (it has
# already said what it did in its reply). NOT the same as `source`: the panel's
# done/exile buttons log source=Exec too, and those are Wai's taps.
LOG_ACTOR: contextvars.ContextVar = contextvars.ContextVar("rd_log_actor", default=None)


def _append_rd_log(action: str, title: str, source: str = "rd", **extra):
    _append_rd_log_batch([{"action": action, "title": title, "source": source, **extra}])


def _append_rd_log_batch(entries: list[dict]):
    if not entries:
        return
    actor = LOG_ACTOR.get()
    with _LOG_LOCK:
        log = read_activity_log()
        now = datetime.now(timezone.utc).isoformat()
        for e in entries:
            log.append({"ts": now, **e, **({"actor": actor} if actor else {})})
        tmp = _ACTIVITY_LOG.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(log[-500:]))
        tmp.replace(_ACTIVITY_LOG)


def get_rd_log(limit: int = 20, source: str | None = None) -> list:
    log = read_activity_log()
    if source:
        log = [e for e in log if e.get("source") == source]
    return log[-limit:][::-1]


def _recur_day(card: dict, base: date) -> int:
    """The day of the month a repeating card belongs on.

    `recur_day` is kept on a card whose month (or year) lacks its day: due the 31st,
    waiting on Feb 28th. It counts only while the card still sits on a month's last
    day; a card moved to another day has a new one."""
    kept = card.get("recur_day")
    last = calendar.monthrange(base.year, base.month)[1]
    return kept if isinstance(kept, int) and base.day == last and kept > last else base.day


def _advance_recurrence(d: date, recur_type: str, day: int | None = None) -> date | None:
    """Advance a date by one recurrence step. None for unknown type.

    A monthly or yearly step lands on `day` (default: d's own), or on the month's last
    day when that is earlier (owner rule, 2026-12-27)."""
    day = day or d.day
    if recur_type == "week":
        return d + timedelta(days=7)
    if recur_type == "bi-week":
        return d + timedelta(days=14)
    if recur_type == "month":
        month = d.month + 1 if d.month < 12 else 1
        year = d.year if d.month < 12 else d.year + 1
        return date(year, month, min(day, calendar.monthrange(year, month)[1]))
    if recur_type in ("holiday", "birthday"):
        return date(d.year + 1, d.month, min(day, calendar.monthrange(d.year + 1, d.month)[1]))
    return None


def _next_recurrence(due_iso: str, recur_type: str, today: date | None = None,
                     card: dict | None = None) -> str | None:
    """Next ISO date for a recurring card.

    Advances one step from the card's due_date (or today, if it has no
    parseable due_date), then keeps stepping until the result is strictly
    in the future — so a card archived late lands on its next upcoming
    occurrence instead of staying overdue.
    """
    if today is None:
        today = _now_et().date()
    try:
        base = date.fromisoformat((due_iso or "")[:10])
    except Exception:
        base = today
    day = _recur_day(card or {}, base)
    nxt = _advance_recurrence(base, recur_type, day)
    if nxt is None:
        return None
    guard = 0
    while nxt <= today and guard < 1000:
        stepped = _advance_recurrence(nxt, recur_type, day)
        if stepped is None or stepped == nxt:
            break
        nxt = stepped
        guard += 1
    return nxt.isoformat()


def recurring_clone(card: dict, all_cards: list) -> dict | None:
    """The next occurrence of a card that was just archived, or None.

    Shared by BOTH archive paths — `PATCH /api/rd` (board/dialog) and the Exec
    `archive_card` tool — so a card archived through chat revives exactly like
    one archived by hand. Returns None when the card doesn't recur, the next
    date can't be computed, or an occurrence with that (title, date) already
    exists: the dedupe that keeps a re-archive from stacking duplicates.
    """
    if not card.get("recur_type"):
        return None
    # A scheduled card has no due date (scheduler.adopt_due): step from its
    # scheduled day instead, and carry its clock time onto the next due date.
    base = card.get("due_date") or card.get("scheduled_day") or ""
    next_due = _next_recurrence(base, card["recur_type"], card=card)
    if not next_due:
        return None
    try:
        own_day = _recur_day(card, date.fromisoformat(base[:10]))
    except ValueError:
        own_day = 0
    clock = card.get("scheduled_time") or (base.split("T")[1][:5] if "T" in base else "")
    if clock:
        next_due = f"{next_due}T{clock}"
    key = (card.get("title", "").lower(), next_due[:10])
    if key in {(c.get("title", "").lower(), (c.get("due_date") or "")[:10]) for c in all_cards}:
        return None
    clone = copy.deepcopy(card)
    # ms timestamp alone can collide when one patch archives two recurring
    # cards in the same millisecond — step until the id is actually free.
    ids = {c.get("id") for c in all_cards}
    stamp = int(datetime.now(timezone.utc).timestamp() * 1000)
    while f"card-{stamp}" in ids:
        stamp += 1
    clone["id"] = f"card-{stamp}"
    clone["column"] = "rd"
    clone["due_date"] = next_due
    clone.pop("recur_day", None)
    if card["recur_type"] not in ("week", "bi-week") and own_day > int(next_due[8:10]):
        clone["recur_day"] = own_day    # this month lacks its day; the next may not
    clone["scheduled_day"] = None
    clone.pop("scheduled_time", None)
    clone["order"] = min((c.get("order", 0) for c in all_cards if c.get("column") == "rd"), default=0) - 1
    clone.pop("nudge", None)  # next occurrence starts its own loop
    clone.pop("dir_start_min", None)
    clone.pop("completed_late", None)  # don't inherit the prior occurrence's flag
    return clone


def _apply_context_update(action: str, note: str = "", match: str = "") -> dict:
    ctx_path = DATA_DIR / "profile.json"
    ctx = json.loads(ctx_path.read_text()) if ctx_path.exists() else {"notes": []}
    notes = ctx.get("notes", [])

    if action == "add":
        if not note.strip():
            return {"error": "note required for add"}
        existing = {n["note"].strip().lower() for n in notes}
        if note.strip().lower() not in existing:
            notes.append({"date": date.today().isoformat(), "note": note.strip()})
    elif action in ("remove", "replace"):
        if not match.strip():
            return {"error": "match required for remove/replace"}
        before = len(notes)
        notes = [n for n in notes if match.strip().lower() not in n["note"].lower()]
        if len(notes) == before:
            return {"error": f"no note matched: {match!r}"}
        if action == "replace":
            if not note.strip():
                return {"error": "note required for replace"}
            notes.append({"date": date.today().isoformat(), "note": note.strip()})
    else:
        return {"error": f"unknown action: {action}"}

    ctx["notes"] = notes
    tmp = ctx_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(ctx, indent=2))
    tmp.replace(ctx_path)
    return {"ok": True, "action": action, "notes_count": len(notes)}
