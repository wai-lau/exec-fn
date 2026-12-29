import gzip
import json
from datetime import date, datetime, timedelta, timezone

from helpers import (
    DATA_DIR, _now_et,
    _LOG_LOCK, _RD_LOG, read_activity_log,
)
from chat import _dedupe_context


# ── morning pipeline ───────────────────────────────────────────────────────────


def _run_step(errors: dict, key: str, fn):
    try:
        return fn()
    except Exception as e:
        errors[key] = str(e)
        return None


def _backup_board(days: int = 30) -> None:
    """Keep a dated copy of the board and the profile, from before this run edits them.

    Both files are outside git and a bad save replaces them whole. The first copy
    of a day stays: a repeat run would copy what the first one already changed.
    Old copies go only once today's is in place, so a backup that keeps failing
    never eats the last good ones."""
    folder = DATA_DIR / "backups"
    folder.mkdir(exist_ok=True)
    today = _now_et().date()
    cutoff = (today - timedelta(days=days)).isoformat()
    for name in ("rd.json", "profile.json"):
        source = DATA_DIR / name
        if not source.exists():
            continue
        copy = folder / f"{today.isoformat()}__{name}.gz"
        if not copy.exists():
            tmp = copy.with_suffix(".gz.tmp")
            tmp.write_bytes(gzip.compress(source.read_bytes()))
            tmp.replace(copy)
        for old in folder.glob(f"????-??-??__{name}.gz"):
            if old.name[:10] < cutoff:
                old.unlink()


def _save_notes(profile_path, seen: list, notes: list) -> None:
    """Write `notes` in place of the `seen` ones the model was asked about.

    It answers for seconds, and Exec can add a note meanwhile: that one is kept, after the
    others. When the seen notes themselves changed, nothing is written and the next morning
    asks again."""
    profile = json.loads(profile_path.read_text()) if profile_path.exists() else {}
    now = profile.get("notes", [])
    if now[:len(seen)] != seen:
        return
    profile["notes"] = notes + now[len(seen):]
    tmp = profile_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(profile, indent=2))
    tmp.replace(profile_path)


def _morning_retrospective(log_entries: list, profile_path) -> None:
    if not log_entries:
        return
    import anthropic
    profile = json.loads(profile_path.read_text()) if profile_path.exists() else {"notes": []}
    existing = "\n".join(f"- [{n.get('date','')}] {n['note']}" for n in profile.get("notes", [])) or "None."
    log_text = "\n".join(
        f"- [{e.get('action','')}] {e.get('title','')} (source: {e.get('source','')})"
        + (f" {e.get('from_col','?')}→{e.get('to_col','?')}" if e.get('action') == 'moved' else "")
        for e in log_entries
    )
    today = _now_et().strftime("%Y-%m-%d")
    client = anthropic.Anthropic()
    resp = client.messages.create(
        model="claude-opus-4-8",
        max_tokens=512,
        messages=[{"role": "user", "content": (
            f"Today is {today}. Here is Wai's activity log from the past day:\n{log_text}\n\n"
            f"Existing profile notes:\n{existing}\n\n"
            "Extract 0–3 durable facts about Wai worth remembering long-term — ONLY preferences, relationships, "
            "or recurring habits. NEVER write: appointments, one-time events, upcoming plans, task status, "
            "travel dates, specific dated events, or anything time-bound. If the log only shows routine task "
            "management (creating/moving/archiving cards) with no new behavioral insight, reply with just: none\n"
            "Do NOT already include facts in the existing profile notes. Be ruthlessly selective — "
            "if unsure whether something is durable, omit it. "
            "Reply with one fact per line, plain text, no bullets or numbering."
        )}],
    )
    text = resp.content[0].text.strip()
    if text.lower() == "none" or not text:
        return
    learned = [{"date": today, "note": line.strip()} for line in text.splitlines() if line.strip()]
    seen = profile.get("notes", [])
    _save_notes(profile_path, seen, seen + learned)


def _purge_stale_notes(profile_path) -> None:
    if not profile_path.exists():
        return
    import anthropic
    profile = json.loads(profile_path.read_text())
    notes = profile.get("notes", [])
    if not notes:
        return
    today = _now_et().strftime("%Y-%m-%d")
    numbered = "\n".join(f"{i}: [{n.get('date','')}] {n['note']}" for i, n in enumerate(notes))
    client = anthropic.Anthropic()
    resp = client.messages.create(
        model="claude-opus-4-8",
        max_tokens=256,
        messages=[{"role": "user", "content": (
            f"Today is {today}. Below are profile notes (numbered 0-based).\n{numbered}\n\n"
            "List the 0-based index numbers of any notes that refer to a specific past event or date that is now over "
            "(e.g. appointments, birthdays that already passed this year, one-time events). "
            "Do NOT remove durable facts (preferences, relationships, recurring info). "
            "Reply with ONLY comma-separated numbers, or 'none'."
        )}],
    )
    text = resp.content[0].text.strip().lower()
    if text == "none" or not text:
        return
    to_remove = set()
    for part in text.split(","):
        part = part.strip()
        if part.isdigit():
            to_remove.add(int(part))
    if not to_remove:
        return
    _save_notes(profile_path, notes, [n for i, n in enumerate(notes) if i not in to_remove])


def _archive_passed_no_rollover(cards: list, today_iso: str) -> list:
    """Archive every rd/hq No-Rollover card whose day has passed; returns the
    activity-log entries for the moves.

    A fixed occurrence that is over is done, not pending: left in hq it sat
    outside the visible week, /hq's auto-placer (consult_oracle) handed it a
    later day -- the rollover the flag forbids -- and archiving it by hand then
    recorded THAT day (2026-11-10: "Board games with Sam", due Nov 8, archived
    under Nov 10). Its day is scheduled_day, else the due date; scheduled_day is
    kept (stamped from the due date when missing) as the record of the day it
    happened. Same moves as the archive_card tool: the nudge block is resolved
    and a recurring card revives its next occurrence."""
    from helpers import recurring_clone
    entries = []
    for c in list(cards):
        if not c.get("no_rollover") or c.get("column") not in ("rd", "hq"):
            continue
        day = c.get("scheduled_day") or (c.get("due_date") or "")[:10]
        if not day or day >= today_iso:
            continue
        from_col = c["column"]
        c["column"] = "archives"
        c["scheduled_day"] = day
        c.pop("dir_start_min", None)
        n = c.get("nudge")
        if n:
            n["stage"] = "resolved"
            n["awaiting_reply"] = False
            n["next_nudge_at"] = None
        entries.append({"action": "moved", "title": c.get("title", ""), "source": "morning",
                        "from_col": from_col, "to_col": "archives", "id": c["id"],
                        "is_reminder": bool(c.get("is_reminder")), "category": c.get("category")})
        clone = recurring_clone(c, cards)
        if clone:
            cards.append(clone)
            entries.append({"action": "revived", "title": c.get("title", ""), "source": "morning",
                            "id": c["id"], "next_due": clone["due_date"]})
    return entries


def _roll_and_schedule(cards: list, today_iso: str) -> set:
    """Roll past-dated scheduled_day forward; auto-schedule rd cards due
    within the 7-day window (rd->hq) on their due day. Returns ids needing
    a today restack."""
    from scheduler import schedule_to_day
    restack: set[str] = set()
    for c in cards:
        sd = c.get("scheduled_day")
        # No-Rollover cards don't roll: a missed fixed occurrence stays in the past
        # rather than moving to today.
        if sd and sd < today_iso and c.get("column") in ("rd", "hq") and not c.get("no_rollover"):
            c["scheduled_day"] = today_iso
            restack.add(c["id"])
    for c in cards:
        dd = c.get("due_date")
        # All dated cards auto-promote rd->hq within the window. A No-Rollover
        # card whose due date has already passed is left alone here too —
        # schedule_to_day clamps an overdue target to today, which is exactly
        # the rollover this flag exists to prevent.
        if not dd or c.get("scheduled_day") or c.get("column") != "rd":
            continue
        if c.get("no_rollover") and dd[:10] < today_iso:
            continue
        result = schedule_to_day(c, cards, dd, today_iso=today_iso)
        if result.get("scheduled_day") == today_iso:
            restack.add(c["id"])
    return restack


def _purge_done_todos(path) -> None:
    """Drop the scratch notes checked off since the last morning run. Checking
    one only marks it done, so it stays (struck through) for the rest of the
    day; this is where it actually leaves."""
    if not path.exists():
        return
    data = json.loads(path.read_text())
    items = data.get("items", [])
    kept = [t for t in items if not t.get("done")]
    if len(kept) != len(items):
        data["items"] = kept
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        tmp.replace(path)


def _prune_cron_logs(days: int = 30) -> None:
    """Keep a month of cron output and drop the rest.

    One file per job per day is tiny, but nothing else ever deletes them, and
    an append-only directory on a 1967MB box is a slow leak rather than a
    decision. Named `YYYY-MM-DD__job.log`, so the date is a string compare --
    no stat() per file, and no clock skew between the writer and the sweeper.
    """
    from helpers import DATA_DIR

    cutoff = (date.today() - timedelta(days=days)).isoformat()
    for path in (DATA_DIR / "cron").glob("*.log"):
        day = path.stem.partition("__")[0]
        if len(day) == 10 and day < cutoff:
            try:
                path.unlink()
            except OSError:
                pass   # a file we cannot remove is not worth failing the morning over


def _rotate_activity_log(log_path) -> None:
    """Move the day's log to its dated archive and start an empty one.

    A second run on the same day appends to that archive: renaming over it would
    replace the day's entries with the few logged since the first run."""
    archive = log_path.with_name(f"activity_log_{_now_et().strftime('%Y%m%d')}.json")
    with _LOG_LOCK:   # an entry logged during the move must land in one of the two files
        if log_path.exists():
            if archive.exists():
                merged = read_activity_log(archive) + read_activity_log(log_path)
                tmp = archive.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(merged))
                tmp.replace(archive)
            else:
                log_path.rename(archive)
        log_path.write_text("[]")


def _dedupe_profile(profile_path) -> None:
    if not profile_path.exists():
        return
    ctx = json.loads(profile_path.read_text())
    if len(ctx.get("notes", [])) > 1:
        _save_notes(profile_path, ctx["notes"], _dedupe_context(ctx["notes"]))


def _import_calendar() -> None:
    """Bring in the calendar, and report one that could not be read: the others still come in,
    so nothing else would show that its events are missing."""
    import gcal
    unread = gcal.import_gcal_cards(days_ahead=14).get("unread")
    if unread:
        raise RuntimeError(f"could not read {', '.join(unread)}; the other calendars came in")


def settle_day(cards: list, today_iso: str) -> list:
    """The board's part of the 4:30 run, in place: passed fixed cards are archived, the rest
    rolls over and gets its slot, the nudges are re-timed. Returns the log entries of the
    archived cards. nudge_next.py runs it on a copy to see when the next nudge will come."""
    from scheduler import layout_day, is_dir_card, AUTOSTACK_ANCHOR
    from nudge_deadlines import morning_reconcile
    auto_archived = _archive_passed_no_rollover(cards, today_iso)
    restack = _roll_and_schedule(cards, today_iso)
    # Restack carryover + any today card missing a position; preserve pre-placed today cards.
    restack |= {c["id"] for c in cards
                if is_dir_card(c, today_iso) and c.get("dir_start_min") is None}
    layout_day(cards, anchor_min=AUTOSTACK_ANCHOR, today_iso=today_iso, only_ids=restack)
    morning_reconcile(cards, today_iso)
    return auto_archived


def build_morning() -> dict:
    chat_path = DATA_DIR / "chat.json"
    profile_path = DATA_DIR / "profile.json"
    old_ctx = DATA_DIR / "context.json"
    if old_ctx.exists() and not profile_path.exists():
        old_ctx.rename(profile_path)

    errors: dict = {}
    _run_step(errors, "backup", _backup_board)
    log_entries = read_activity_log()

    _run_step(errors, "retrospective", lambda: _morning_retrospective(log_entries, profile_path))
    _run_step(errors, "recalibrate", lambda: __import__("recalibration").recalibrate(log_entries))
    _run_step(errors, "purge_stale", lambda: _purge_stale_notes(profile_path))
    _run_step(errors, "gcal_import", _import_calendar)
    _run_step(errors, "prune_cron", _prune_cron_logs)
    _run_step(errors, "purge_done_todos", lambda: _purge_done_todos(DATA_DIR / "exec_todos.json"))
    overnight = _run_step(errors, "host_cron", lambda: __import__("cron_health").overnight_failures(_now_et().date() - timedelta(days=1)))
    if overnight:
        errors["host_cron"] = "; ".join(overnight)

    _rotate_activity_log(_RD_LOG)

    from helpers import _load_rd, _save_rd, _RD_LOCK
    today_iso = _now_et().strftime("%Y-%m-%d")
    # Locked whole cycle — the nudge loop's 30s tick runs on parallel threads
    # even at 4:30 AM; an unlocked save could drop its changes (or vice versa).
    with _RD_LOCK:
        rd = _load_rd()
        cards = rd.get("cards", [])
        auto_archived = settle_day(cards, today_iso)
        _save_rd(rd)
    if auto_archived:
        # actor=morning: the monitor must not congratulate Wai on moves she
        # did not make (monitor._by_exec).
        from helpers import _append_rd_log_batch, LOG_ACTOR
        token = LOG_ACTOR.set("morning")
        try:
            _append_rd_log_batch(auto_archived)
        finally:
            LOG_ACTOR.reset(token)

    if chat_path.exists():
        chat_path.unlink()

    _run_step(errors, "dedupe_notes", lambda: _dedupe_profile(profile_path))

    result = {"generated_at": datetime.now(timezone.utc).isoformat()}
    if errors:
        result["errors"] = errors
    return result
