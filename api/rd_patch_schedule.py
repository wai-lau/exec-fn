"""Scheduling side-effects of PATCH /api/rd, split out of routes_api.py.

apply_patch_schedule mutates the merged full-board card list in place, diffed
against the pre-patch disk snapshot: column moves into / out of hq, a placed
card following an edited date, a today card re-pinned when its event time or
prep changed, and finally adopt_due over every live card (a scheduled card has
no due date, ARCHITECTURE.md section 3b).
"""


def _due_day(c) -> str:
    return (c.get("due_date") or "").split("T")[0]


def _patch_column_move(c, old, new_cards):
    """A card PATCHed into a different column."""
    from nudge import bring_back
    from scheduler import schedule_to_day, logical_today_iso
    if old.get("column") in ("archives", "exile") and c.get("column") in ("rd", "hq"):
        bring_back(c)
    if old.get("column") == "hq" and c.get("column") != "hq":
        # Leaving hq drops the card off the week -- EXCEPT into archives,
        # where the move means "done" and scheduled_day is the only
        # record of the day it actually happened. Clearing it there sent
        # the calendar back to due_date, so a card finished early (or
        # rescheduled, then completed) drew on the wrong day or, once
        # due_date was in the future, on no day at all. Inert elsewhere:
        # get_week_data takes column == "hq", the morning rollover takes
        # ("rd", "hq"), and nudges need decomposable() -> hq.
        if c.get("column") != "archives":
            c["scheduled_day"] = None
            c.pop("scheduled_time", None)   # off the week: no date at all
        c.pop("dir_start_min", None)
    elif (old.get("column") in ("archives", "exile") and c.get("column") == "rd"
            and c.get("scheduled_day") == old.get("scheduled_day")):
        # Back to the backlog: the day it was done is not a plan (owner rule,
        # 2026-12-27). A day the same edit gives it stays.
        c["scheduled_day"] = None
        c.pop("scheduled_time", None)
    elif c.get("column") == "hq" and old.get("column") != "hq":
        # manual drag into hq: schedule on the card's due day (latest
        # actionable), today if no due_date; clamp so it stays in hq
        today_iso = logical_today_iso()
        target = _due_day(c) or today_iso
        schedule_to_day(c, new_cards, target, today_iso=today_iso, clamp_to_window=True)


def _patch_date_edit(c, new_cards):
    """Due DAY edited (card dialog) on a card already placed on a day: the
    placement follows the new date, the way a calendar drop moves both. Left
    alone, scheduled_day kept the old day and the /rd calendar (scheduled_day
    first) drew the pill there, not on the date the card face shows
    (2026-11-28, one card: due 11/30, pill on 12/03). The dialog
    sends a scheduled card's date as due_date; adopt_due then drops it again."""
    from scheduler import schedule_to_day, logical_today_iso, adopt_due
    if c.get("is_reminder") or c.get("is_book"):
        c["scheduled_day"] = _due_day(c)
        adopt_due(c)
    else:
        c.pop("scheduled_time", None)   # the edited due date carries the time
        schedule_to_day(c, new_cards, _due_day(c), today_iso=logical_today_iso())


def _clock_edited(c, old) -> bool:
    return ((old.get("due_date") or "") != (c.get("due_date") or "")
            or (old.get("scheduled_time") or "") != (c.get("scheduled_time") or "")
            or (old.get("prep_time") or 0) != (c.get("prep_time") or 0))


def apply_patch_schedule(new_cards, old_cards):
    """Mutate new_cards in place for scheduling side-effects of a PATCH: handle
    hq<->rd column moves, move a placed card to an edited date, and re-pin a
    today card's timeline block when its event TIME was edited."""
    from scheduler import logical_today_iso, timed_start_min, adopt_due
    for c in new_cards:
        old = old_cards.get(c.get("id"))
        if not old:
            continue
        if old.get("column") != c.get("column"):
            _patch_column_move(c, old, new_cards)
        elif (c.get("column") in ("rd", "hq") and c.get("scheduled_day")
                and _due_day(c) and _due_day(c) != _due_day(old)):
            _patch_date_edit(c, new_cards)
        elif (c.get("column") == "hq" and c.get("scheduled_day") == logical_today_iso()
                and _clock_edited(c, old)):
            # Event TIME or PREP edited (e.g. in the card dialog) on a card already
            # placed today: re-pin its block to event_time - prep so the today
            # timeline repositions it (prep back-schedules to finish at the event).
            # A plain drag (no due/prep change) and timeless edits are left alone.
            pinned = timed_start_min(c)
            if pinned is not None:
                c["dir_start_min"] = pinned
    # Whatever path got here: a live card on a day has no due date.
    for c in new_cards:
        if c.get("column") in ("rd", "hq"):
            adopt_due(c)
