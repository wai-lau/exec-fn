"""When Exec will nudge next, for GET /api/hq (`next_nudge`): read only, nothing is saved.

No second set of rules: the loop's own scan runs on a private copy of the board. When nothing
is left today, the 4:30 run is played on that copy for each day to come, and the scan runs
again, so the answer is what happens if the board stays as it is.
"""
import time
from datetime import datetime, timedelta

import helpers
import nudge_deadlines as nd
import nudge_loop as loop
from nudge import _eligible, _fmt_et, _parse_et
from scheduler import SCHED_WINDOW_DAYS, TL_START_MIN, logical_today_iso


def _card_time(card: dict, day: str, now: datetime) -> datetime | None:
    """When the loop sends this card's next nudge on `day`, None when it stays silent. A card
    that is due goes out at the next tick, or when its wait after a failure ends."""
    loop._scan_card(card, day, now)
    n = card.get("nudge") or {}
    if (not _eligible(card, day) or n.get("stage") == "resolved" or n.get("awaiting_reply")
            or not (n.get("graph") or {}).get("nodes")):
        return None
    at = _parse_et(n.get("next_nudge_at"))
    if at is None:
        return None
    wait = max(0, loop._nudge_retry_after.get(card["id"], 0) - time.monotonic())
    return max(at, now + timedelta(seconds=wait))


def _first_on(cards: list, day: str, now: datetime, ends: datetime) -> datetime | None:
    nd.assign_auto_deadlines(cards, day, now)
    times = []
    for c in cards:
        try:
            at = _card_time(c, day, now)
        except Exception:       # the loop skips (and reports) a malformed card too
            continue
        if at is not None and at < ends:    # the next 4:30 run re-times whatever is left
            times.append(at)
    return min(times, default=None)


def _next(now: datetime, today: str) -> datetime | None:
    from morning import settle_day
    cards = helpers._load_rd().get("cards", [])
    starts = datetime.fromisoformat(today) + timedelta(minutes=TL_START_MIN)
    at = _first_on(cards, today, now, starts + timedelta(days=1))
    for _ in range(SCHED_WINDOW_DAYS):
        if at is not None:
            break
        starts += timedelta(days=1)
        day = starts.date().isoformat()
        settle_day(cards, day)
        at = _first_on(cards, day, starts, starts + timedelta(days=1))
    return at


def next_nudge() -> str | None:
    """Naive Eastern ISO time of the next nudge, None when none is planned. Never raises:
    the week board loads through the same route."""
    try:
        at = _next(helpers._now_et(), logical_today_iso())
    except Exception as e:
        print(f"[nudge] next nudge unknown: {type(e).__name__}: {e}")
        return None
    return _fmt_et(at) if at else None
