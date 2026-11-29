"""A scheduled card has no due date (owner, 2026-11-28: "due date is only for
things that are not scheduled / as soon as something is scheduled, it loses a
due date, and gains a scheduled date").

scheduler.adopt_due drops the due date the moment a card gets a scheduled_day
and moves its clock time to scheduled_time. Pinned here: the clock still pins
the timeline block and the nudge deadline, a repeating card still steps to its
next occurrence (from the scheduled day, keeping the time), and leaving the
week beyond the window turns the day back into a due date.

Pure unit tests, no live app.
"""
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import helpers  # noqa: E402
import scheduler  # noqa: E402

TODAY = date.today()
TODAY_S = TODAY.isoformat()


def _card(**over) -> dict:
    c = {"id": "c1", "title": "a task", "column": "rd", "estimated_time": 60,
         "prep_time": 30, "due_date": None, "scheduled_day": None}
    c.update(over)
    return c


def test_scheduling_moves_the_clock_off_the_due_date():
    day = (TODAY + timedelta(days=2)).isoformat()
    c = _card(due_date=f"{day}T18:30")
    assert scheduler.schedule_to_day(c, [c], day, today_iso=TODAY_S) == {"scheduled_day": day}
    assert (c["column"], c["due_date"], c["scheduled_day"], c["scheduled_time"]) == \
        ("hq", None, day, "18:30")


def test_clock_on_the_scheduled_day_pins_todays_block():
    c = _card(due_date=f"{TODAY_S}T18:30")
    scheduler.schedule_to_day(c, [c], TODAY_S, today_iso=TODAY_S)
    assert c["dir_start_min"] == 18 * 60   # 18:30 event minus 30 min prep


def test_event_clock_reads_scheduled_time():
    c = _card(scheduled_day=TODAY_S, scheduled_time="09:15")
    assert scheduler.event_clock(c) == datetime.fromisoformat(f"{TODAY_S}T09:15")
    assert scheduler.event_clock(_card(due_date=f"{TODAY_S}T07:00")).hour == 7
    assert scheduler.event_clock(_card(scheduled_day=TODAY_S)) is None


def test_beyond_window_turns_the_day_back_into_a_due_date():
    far = (TODAY + timedelta(days=30)).isoformat()
    c = _card(column="hq", scheduled_day=TODAY_S, scheduled_time="20:00")
    scheduler.schedule_to_day(c, [c], far, today_iso=TODAY_S)
    assert (c["column"], c["due_date"], c["scheduled_day"], c.get("scheduled_time")) == \
        ("rd", f"{far}T20:00", None, None)


def test_adopt_due_drops_a_date_only_due_date():
    c = _card(due_date="2026-11-30", scheduled_day="2026-11-30")
    scheduler.adopt_due(c)
    assert (c["due_date"], c.get("scheduled_time")) == (None, None)


def test_adopt_due_is_inert_on_an_unscheduled_card():
    c = _card(due_date="2026-11-30T10:00")
    scheduler.adopt_due(c)
    assert c["due_date"] == "2026-11-30T10:00"


def test_repeating_card_steps_from_its_scheduled_day_with_its_time():
    c = _card(column="archives", recur_type="week", scheduled_day=TODAY_S, scheduled_time="19:00")
    clone = helpers.recurring_clone(c, [c])
    nxt = (TODAY + timedelta(days=7)).isoformat()
    assert (clone["due_date"], clone["scheduled_day"], clone.get("scheduled_time")) == \
        (f"{nxt}T19:00", None, None)
