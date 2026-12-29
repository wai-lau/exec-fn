"""When Exec will nudge next, for GET /api/hq (`next_nudge`): read only, nothing is saved.

Today's answer runs the loop's own scan on a private copy of the board. A later day's answer
is given only when it is firm: the 4:30 run on that copy leaves the card where it is, and no
card whose time is still open could be nudged before it.
"""
import time
from datetime import datetime, timedelta

import helpers
import nudge_deadlines as nd
import nudge_loop as loop
from nudge import _eligible, _fmt_et, _parse_et, decomposable, ensure_nudge
from scheduler import AUTOSTACK_ANCHOR, TL_START_MIN, logical_today_iso, timed_start_min


def _day_start(day_iso: str) -> datetime:
    return datetime.fromisoformat(day_iso[:10]) + timedelta(minutes=TL_START_MIN)


def _today_time(card: dict, today: str, now: datetime) -> datetime | None:
    """When the loop sends this card's next nudge today, None when it stays silent. A card
    that is due goes out at the next tick, or when its wait after a failure ends."""
    loop._scan_card(card, today, now)
    n = card.get("nudge") or {}
    if (not _eligible(card, today) or n.get("stage") == "resolved" or n.get("awaiting_reply")
            or not (n.get("graph") or {}).get("nodes")):
        return None
    at = _parse_et(n.get("next_nudge_at"))
    if at is None:
        return None
    wait = max(0, loop._nudge_retry_after.get(card["id"], 0) - time.monotonic())
    return max(at, now + timedelta(seconds=wait))


def _later_time(card: dict) -> tuple[datetime | None, bool]:
    """(the earliest moment this card can be nudged on its later day, whether it has a fixed
    slot and a plan). A card with no slot stacks from 10:00 at the earliest; one with no plan
    yet could come at any time that day."""
    start = _day_start(card["scheduled_day"])
    n = ensure_nudge(card)
    if n.get("stage") == "resolved":
        return None, False
    if not n["graph"]["nodes"]:
        return start, False
    if card.get("dir_start_min") is None:
        card["dir_start_min"] = timed_start_min(card)
    fixed = card["dir_start_min"] is not None
    if not fixed:
        card["dir_start_min"] = AUTOSTACK_ANCHOR
    nd.compute_deadlines(card)
    anchor = nd.active_anchor(card)
    return (max(anchor, start) if anchor else None), fixed


def _first_firm(cards: list, today: str) -> datetime | None:
    """The first nudge after today, None when a card with an open time could come first."""
    from morning import _archive_passed_no_rollover, _roll_and_schedule
    tomorrow = (datetime.fromisoformat(today) + timedelta(days=1)).date().isoformat()
    # Only a card already on its later day is firm: one the morning run moves may be done by then.
    settled = {c["id"] for c in cards if (c.get("scheduled_day") or "") >= tomorrow}
    _archive_passed_no_rollover(cards, tomorrow)
    for card_id in _roll_and_schedule(cards, tomorrow):
        helpers._find_card({"cards": cards}, card_id).pop("dir_start_min", None)   # restacked
    firm, open_times = [], []
    for c in cards:
        if not decomposable(c) or (c.get("scheduled_day") or "") < tomorrow:
            continue
        try:
            at, fixed = _later_time(c)
        except Exception:       # the loop skips (and reports) a malformed card too
            continue
        if at is not None:
            (firm if fixed and c["id"] in settled else open_times).append(at)
    if not firm or (open_times and min(open_times) < min(firm)):
        return None
    return min(firm)


def _next(now: datetime, today: str) -> datetime | None:
    cards = helpers._load_rd().get("cards", [])
    nd.assign_auto_deadlines(cards, today, now)
    ends = _day_start(today) + timedelta(days=1)
    times = []
    for c in cards:
        try:
            at = _today_time(c, today, now)
        except Exception:       # as above
            continue
        if at is not None and at < ends:    # the 4:30 run re-times whatever is left
            times.append(at)
    return min(times) if times else _first_firm(cards, today)


def next_nudge() -> str | None:
    """Naive Eastern ISO time of the next nudge, None when none is certain. Never raises:
    the week board loads through the same route."""
    try:
        at = _next(helpers._now_et(), logical_today_iso())
    except Exception as e:
        print(f"[nudge] next nudge unknown: {type(e).__name__}: {e}")
        return None
    return _fmt_et(at) if at else None
