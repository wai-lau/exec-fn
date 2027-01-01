"""Single home for dirs-timeline scheduling (dir_start_min).

Every dir_start_min decision flows through here so there is one place to grow
the future cron autoscheduler. `layout_day` is the entry point that autoscheduler
will own; `place_card_today` handles intraday single-card placement.
"""
from datetime import datetime, timedelta

from helpers import _now_et, _DEFAULT_MINUTES, _prep_min

TL_START_MIN = 4 * 60 + 30     # 4:30 AM — dirs timeline start / floor
AUTOSTACK_ANCHOR = 10 * 60     # 10:00 AM — morning autostack anchor
SNAP = 15
SCHED_WINDOW_DAYS = 6          # today + 6 = 7-day HQ/scheduling window


def _snap_up(m: int, snap: int = SNAP) -> int:
    return ((m + snap - 1) // snap) * snap


def logical_today_iso() -> str:
    """Yesterday if before 4:30 AM ET — matches dirs.html isoToday()."""
    now = _now_et()
    d = now.date()
    if now.hour * 60 + now.minute < TL_START_MIN:
        d -= timedelta(days=1)
    return d.isoformat()


def now_minutes() -> int:
    """Current ET minutes from midnight; wrapped past 24h if before 4:30 AM."""
    now = _now_et()
    m = now.hour * 60 + now.minute
    if m < TL_START_MIN:
        m += 24 * 60
    return m


def card_duration(c: dict) -> int:
    raw = c.get("estimated_time") or _DEFAULT_MINUTES
    return max(SNAP, _snap_up(raw))


def is_dir_card(c: dict, today_iso: str) -> bool:
    """A card that belongs on today's dirs timeline. No-Rollover cards (fixed
    occurrences) DO sit on the timeline now — their prep back-schedules before
    the event time; only reminders (alerts) and books (reading) stay off it."""
    return (
        c.get("scheduled_day") == today_iso
        and c.get("column") in ("rd", "hq")
        and not c.get("is_reminder")
        and not c.get("is_book")
    )


def event_clock(c: dict) -> datetime | None:
    """The card's fixed event start, or None. A scheduled card carries it as
    scheduled_day + scheduled_time ("HH:MM"); an unscheduled one as a timed
    due_date ("YYYY-MM-DDTHH:MM"). Never both: see adopt_due."""
    sd, st = c.get("scheduled_day"), c.get("scheduled_time")
    raw = f"{sd[:10]}T{st}" if sd and st else (c.get("due_date") or "")
    if "T" not in raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


# A birthday or holiday falls on its own date, whatever day the reminder was seen on.
YEARLY = ("birthday", "holiday")


def adopt_due(card: dict) -> None:
    """A scheduled card has NO due date (owner rule, 2026-11-28: a due date is
    only for unscheduled cards; once a card is scheduled it loses its due date
    and gains a scheduled date). Call after setting
    scheduled_day: the due date is dropped and its clock time, if any, moves to
    scheduled_time. Inert on an unscheduled card."""
    if not card.get("scheduled_day"):
        return
    dd = card.get("due_date") or ""
    if dd and card.get("recur_type") in YEARLY:
        card["recur_from"] = dd[:10]    # the real date, wherever the card is moved to
    if "T" in dd and not card.get("scheduled_time"):
        card["scheduled_time"] = dd.split("T")[1][:5]
    if dd:
        card["due_date"] = None


def unschedule_due(card: dict, day_iso: str) -> None:
    """The reverse, for a card leaving the week with a target day (beyond the
    window): the day becomes its due date again, keeping its clock time."""
    st = card.pop("scheduled_time", None)
    card["due_date"] = f"{day_iso}T{st}" if st else day_iso
    card["scheduled_day"] = None


def timed_start_min(c: dict) -> int | None:
    """Block-start minute for a card with a fixed event TIME (event_clock) minus
    its prep, so prep back-schedules to finish exactly at the event. None when
    the card has no clock time."""
    t = event_clock(c)
    if t is None:
        return None
    m = t.hour * 60 + t.minute
    if m < TL_START_MIN:        # after-midnight event sits past the 24h mark
        m += 24 * 60
    return max(TL_START_MIN, m - _prep_min(c))


def layout_day(cards: list[dict], anchor_min: int = AUTOSTACK_ANCHOR,
               today_iso: str | None = None, only_ids: set[str] | None = None) -> None:
    """Autostack today's eligible cards sequentially from anchor_min, in `order`.

    only_ids restricts which cards are (re)stacked; others keep their dir_start_min.
    This is the entry point the future cron autoscheduler will own.
    """
    today = today_iso or logical_today_iso()
    targets = [c for c in cards if is_dir_card(c, today) and (only_ids is None or c["id"] in only_ids)]
    targets.sort(key=lambda c: c.get("order", 0))

    timed, timeless = [], []
    for c in targets:
        pinned = timed_start_min(c)     # fixed event time -> back-scheduled slot
        if pinned is not None:
            c["dir_start_min"] = pinned
            timed.append(c)
        else:
            timeless.append(c)

    # Timeless cards stack forward from anchor_min, but must not land inside a
    # pinned timed card's window — `order` has no relationship to a timed
    # card's actual clock-time slot, so skip past any pinned interval a
    # timeless card's would-be slot overlaps.
    pinned_intervals = sorted(
        (c["dir_start_min"], c["dir_start_min"] + card_duration(c)) for c in timed
    )
    cur = anchor_min
    for c in timeless:
        dur = card_duration(c)
        moved = True
        while moved:
            moved = False
            for start, end in pinned_intervals:
                if cur < end and cur + dur > start:
                    cur = end
                    moved = True
        c["dir_start_min"] = cur
        cur += dur


def place_card_today(cards: list[dict], today_iso: str | None = None) -> int:
    """Intraday slot for one card: >= now (snapped up), stacked after the last pinned today card."""
    today = today_iso or logical_today_iso()
    snap_now = max(_snap_up(now_minutes()), TL_START_MIN)
    pinned = [c for c in cards if is_dir_card(c, today) and c.get("dir_start_min") is not None]
    if not pinned:
        return snap_now
    last_end = max(c["dir_start_min"] + card_duration(c) for c in pinned)
    return max(snap_now, last_end)


def schedule_to_day(card: dict, cards: list[dict], target_iso: str,
                    today_iso: str | None = None, dir_start_min: int | None = None,
                    clamp_to_window: bool = False) -> dict:
    """Canonical rd->hq scheduling. Mutates `card` in place; no I/O.

    `target_iso` is the day to aim for — a card's due day (auto) or an
    explicitly requested day (exec chat / manual drag). Single rule:
      - Beyond the 7-day window: by default keep/return to rd, set due_date
        only. With clamp_to_window=True (manual move into hq), clamp the
        target to the last window day instead so the card stays in hq.
      - In window: promote rd->hq, scheduled_day = target. An overdue target
        is clamped to today (the latest still-actionable day). dir_start_min
        is assigned only when the target is today.
    Returns an outcome dict ({"scheduled_day": ...} / {"due_date": ..., "note": ...}
    / {"error": ...}); callers persist and log.
    """
    from datetime import date
    try:
        target = date.fromisoformat((target_iso or "").split("T")[0])
    except ValueError:
        return {"error": f"Invalid date: {target_iso}"}
    today = date.fromisoformat(today_iso) if today_iso else _now_et().date()
    window_end = today + timedelta(days=SCHED_WINDOW_DAYS)
    if target > window_end:
        if clamp_to_window:
            target = window_end
        else:
            if card.get("column") != "rd":
                card["column"] = "rd"
            if not card.get("scheduled_time") and "T" in (card.get("due_date") or ""):
                card["scheduled_time"] = card["due_date"].split("T")[1][:5]
            unschedule_due(card, target.isoformat())
            card.pop("dir_start_min", None)
            return {"due_date": card["due_date"], "note": "beyond 7-day window, set as due date in backlog"}
    if target < today:
        target = today
    if card.get("column") == "rd":
        card["column"] = "hq"
    target_s = target.isoformat()
    card["scheduled_day"] = target_s
    adopt_due(card)
    card.pop("dir_start_min", None)
    if target == today:
        if dir_start_min is not None:
            card["dir_start_min"] = dir_start_min
        else:
            # A fixed event time pins the slot (prep back-scheduled before it);
            # otherwise stack after the day's already-placed cards.
            card["dir_start_min"] = timed_start_min(card) or place_card_today(cards, target_s)
    return {"scheduled_day": target_s}
