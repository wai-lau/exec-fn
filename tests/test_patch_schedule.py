"""What saving a card from the board does to its place on the week.

`rd_patch_schedule.apply_patch_schedule` runs inside every PATCH /api/rd, on the merged board
against the copy on disk before it. Pinned here, one case per branch: moving a card between
columns, editing the date or the clock time of a placed card, and the plain drag that must change
nothing. The second half pins how scheduler lays out today's timeline.

Pure unit tests on a fixed clock: no live app, no files.
"""
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import scheduler  # noqa: E402
from rd_patch_schedule import apply_patch_schedule  # noqa: E402

TODAY, SOON, LAST, FAR = "2026-12-01", "2026-12-03", "2026-12-07", "2026-12-20"


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    def at(iso):
        now = datetime.fromisoformat(iso)
        monkeypatch.setattr(scheduler, "_now_et", lambda: now)
    at(f"{TODAY}T09:05")
    return at


def _card(**over) -> dict:
    return {"id": "c1", "title": "a task", "column": "rd", "estimated_time": 60, "prep_time": 0,
            "due_date": None, "scheduled_day": None, **over}


def _patch(old: dict, others=(), **edit) -> dict:
    """Save `old` with `edit` applied, the way the route does; returns the saved card."""
    new = {**old, **edit}
    apply_patch_schedule([new, *others], {c["id"]: c for c in (old, *others)})
    return new


# ── column moves ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("column", ["rd", "exile"])
def test_a_card_taken_off_the_week_loses_its_day_time_and_slot(column):
    old = _card(column="hq", scheduled_day=TODAY, scheduled_time="18:30", dir_start_min=1110)
    c = _patch(old, column=column)
    assert c["scheduled_day"] is None
    assert "scheduled_time" not in c and "dir_start_min" not in c


def test_a_finished_card_keeps_the_day_it_was_done():
    old = _card(column="hq", scheduled_day=TODAY, scheduled_time="18:30", dir_start_min=1110)
    c = _patch(old, column="archives")
    assert (c["scheduled_day"], c["scheduled_time"]) == (TODAY, "18:30")
    assert "dir_start_min" not in c


@pytest.mark.parametrize("column", ["archives", "exile"])
def test_a_card_brought_back_to_the_backlog_has_no_day(column):
    old = _card(column=column, scheduled_day="2026-11-20", scheduled_time="18:30")
    c = _patch(old, column="rd")
    assert c["scheduled_day"] is None and "scheduled_time" not in c
    assert _patch(old, column="rd", scheduled_day=SOON)["scheduled_day"] == SOON


@pytest.mark.parametrize("due, day", [
    (None, TODAY),          # no date: today
    (SOON, SOON),           # its own due day
    ("2026-11-20", TODAY),  # overdue: today is the latest day still possible
    (FAR, LAST),            # past the week: the last day of it, so the card stays in hq
])
def test_a_card_dragged_into_hq_lands_on_its_due_day(due, day):
    c = _patch(_card(due_date=due), column="hq")
    assert (c["column"], c["scheduled_day"], c["due_date"]) == ("hq", day, None)
    assert ("dir_start_min" in c) == (day == TODAY)


def test_a_finished_card_dragged_back_into_hq_is_placed_again():
    c = _patch(_card(column="archives", scheduled_day="2026-11-20"), column="hq")
    assert (c["column"], c["scheduled_day"]) == ("hq", TODAY)


@pytest.mark.parametrize("column, to, stage", [
    ("archives", "rd", "idle"), ("exile", "hq", "idle"), ("archives", "exile", "resolved"),
    ("hq", "archives", "resolved")])
def test_a_card_brought_back_can_be_nudged_again(column, to, stage):
    old = _card(column=column, nudge={"version": 1, "stage": "resolved", "active_node": "n2"})
    c = _patch(old, column=to)
    assert (c["nudge"]["stage"], c["nudge"]["active_node"]) == (stage, "n2")
    assert old["nudge"]["stage"] == "resolved"     # the copy it is compared with stays
    assert "nudge" not in _patch(_card(column=column), column=to)


# ── date and time edits on a placed card ─────────────────────────────────────

def test_an_edited_date_moves_the_placed_card_with_it():
    old = _card(column="hq", scheduled_day=SOON, scheduled_time="09:00")
    c = _patch(old, due_date="2026-12-05T20:15")
    assert (c["scheduled_day"], c["scheduled_time"], c["due_date"]) == \
        ("2026-12-05", "20:15", None)


def test_an_edited_date_without_a_time_drops_the_old_time():
    old = _card(column="hq", scheduled_day=SOON, scheduled_time="09:00")
    c = _patch(old, due_date="2026-12-05")
    assert c["scheduled_day"] == "2026-12-05"
    assert "scheduled_time" not in c


def test_an_edited_date_past_the_week_returns_the_card_to_the_backlog():
    old = _card(column="hq", scheduled_day=SOON, dir_start_min=600)
    c = _patch(old, due_date=f"{FAR}T20:15")
    assert (c["column"], c["scheduled_day"], c["due_date"]) == ("rd", None, f"{FAR}T20:15")
    assert "dir_start_min" not in c


@pytest.mark.parametrize("flag", ["is_reminder", "is_book"])
def test_a_reminder_or_book_moves_but_is_never_put_in_hq(flag):
    old = _card(scheduled_day=SOON, **{flag: True})
    c = _patch(old, due_date=f"{FAR}T08:00")
    assert (c["column"], c["scheduled_day"], c["scheduled_time"], c["due_date"]) == \
        ("rd", FAR, "08:00", None)


@pytest.mark.parametrize("edit, start", [
    ({"scheduled_time": "19:00"}, 19 * 60 - 30),
    ({"prep_time": 45}, 18 * 60 - 45),
    ({"due_date": f"{TODAY}T20:00", "scheduled_time": None}, 20 * 60 - 30),
])
def test_editing_todays_time_or_prep_moves_the_block(edit, start):
    old = _card(column="hq", scheduled_day=TODAY, scheduled_time="18:00", prep_time=30,
                dir_start_min=17 * 60 + 30)
    # The dialog sends a date edit as due_date; the day on disk is the same day.
    if "due_date" in edit:
        old["due_date"] = f"{TODAY}T18:00"
    assert _patch(old, **edit)["dir_start_min"] == start


@pytest.mark.parametrize("edit", [{"dir_start_min": 900}, {"title": "renamed"}, {"order": 4}])
def test_a_drag_on_the_timeline_or_a_rename_keeps_the_slot(edit):
    old = _card(column="hq", scheduled_day=TODAY, scheduled_time="18:00", dir_start_min=720)
    c = _patch(old, **edit)
    assert c["dir_start_min"] == edit.get("dir_start_min", 720)
    assert c["scheduled_time"] == "18:00"


def test_an_edited_time_on_another_day_waits_for_that_day():
    old = _card(column="hq", scheduled_day=SOON, scheduled_time="18:00")
    assert "dir_start_min" not in _patch(old, scheduled_time="19:00")


def test_prep_edited_on_a_card_with_no_time_keeps_the_slot():
    old = _card(column="hq", scheduled_day=TODAY, dir_start_min=720)
    assert _patch(old, prep_time=20)["dir_start_min"] == 720


@pytest.mark.parametrize("card, edit", [
    # finished: its date is a record, correcting it schedules nothing
    ({"column": "archives", "scheduled_day": TODAY, "due_date": TODAY}, {"due_date": SOON}),
    # in the backlog with no day yet: the date is only a due date
    ({"due_date": SOON}, {"due_date": "2026-12-05"}),
])
def test_an_edited_date_schedules_only_a_placed_card(card, edit):
    old = _card(**card)
    c = _patch(old, **edit)
    assert (c["column"], c["scheduled_day"], c["due_date"]) == \
        (old["column"], old["scheduled_day"], edit["due_date"])


def test_prep_never_set_and_prep_of_zero_are_the_same():
    old = _card(column="hq", scheduled_day=TODAY, scheduled_time="18:00", dir_start_min=720,
                prep_time=None)
    assert _patch(old, prep_time=0)["dir_start_min"] == 720     # not an edit: her slot stays


def test_a_new_card_is_left_as_sent_except_for_a_second_date():
    new = _card(id="new", column="hq", scheduled_day=SOON, due_date=f"{SOON}T10:00")
    done = _card(id="done", column="archives", scheduled_day=SOON, due_date=SOON)
    apply_patch_schedule([new, done], {})
    assert (new["scheduled_day"], new["due_date"], new["scheduled_time"]) == (SOON, None, "10:00")
    assert done["due_date"] == SOON     # finished cards keep the dates they had


def test_a_new_card_in_the_same_save_does_not_stop_the_others():
    old = _card(due_date=SOON)
    moved = {**old, "column": "hq"}
    apply_patch_schedule([_card(id="new"), moved], {"c1": old})
    assert moved["scheduled_day"] == SOON


def test_prep_added_where_there_was_none_moves_the_block():
    old = _card(column="hq", scheduled_day=TODAY, scheduled_time="18:00", dir_start_min=1080)
    assert _patch(old, prep_time=20)["dir_start_min"] == 1060
    assert _patch({**old, "prep_time": 20}, prep_time=None)["dir_start_min"] == 1080


# ── today's timeline (scheduler) ─────────────────────────────────────────────

@pytest.mark.parametrize("now, day, minutes", [
    ("2026-12-01T04:29", "2026-11-30", 24 * 60 + 269),
    ("2026-12-01T04:30", "2026-12-01", 270),
    ("2026-12-01T23:59", "2026-12-01", 1439),
])
def test_the_day_turns_over_at_half_past_four(clock, now, day, minutes):
    clock(now)
    assert (scheduler.logical_today_iso(), scheduler.now_minutes()) == (day, minutes)


def _today(card_id, **over):
    return _card(id=card_id, column="hq", scheduled_day=TODAY, **over)


def test_a_placed_card_goes_after_the_last_one_and_never_in_the_past():
    a = _today("a", dir_start_min=600, estimated_time=50)       # ends 10:50, rounded to 11:00
    other_day = _card(id="b", column="hq", scheduled_day=SOON, dir_start_min=1200)
    book = _today("c", dir_start_min=1200, is_book=True)
    done = _card(id="d", column="archives", scheduled_day=TODAY, dir_start_min=1200)
    reminder = _today("e", dir_start_min=1200, is_reminder=True)
    assert scheduler.place_card_today([a, other_day, book, done, reminder]) == 660
    assert scheduler.place_card_today([other_day, book], TODAY) == 9 * 60 + 15   # 9:05, next slot
    a["dir_start_min"] = 480                                    # finished before now
    assert scheduler.place_card_today([a], TODAY) == 9 * 60 + 15


def test_morning_layout_stacks_in_order_around_timed_cards():
    cards = [_today("late", order=3, estimated_time=30), _today("first", order=1),
             _today("second", order=2),
             _today("event", order=9, scheduled_time="11:30", prep_time=15)]
    scheduler.layout_day(cards, today_iso=TODAY)
    start = {c["id"]: c["dir_start_min"] for c in cards}
    # first 10:00-11:00; second would run into the 11:15-12:15 event, so it follows it.
    assert start == {"first": 600, "event": 675, "second": 735, "late": 795}


def test_morning_layout_leaves_cards_it_was_not_asked_for():
    a, b = _today("a", dir_start_min=700), _today("b")
    other_day = _card(id="c", column="hq", scheduled_day=SOON)
    scheduler.layout_day([a, b, other_day], only_ids={"b", "c"})
    assert "dir_start_min" not in other_day
    assert (a["dir_start_min"], b["dir_start_min"]) == (700, 600)


def test_an_event_after_midnight_sits_at_the_end_of_the_day():
    assert scheduler.timed_start_min(_today("a", scheduled_time="01:00")) == 25 * 60
    assert scheduler.timed_start_min(_today("a", scheduled_time="05:00", prep_time=90)) == 270


@pytest.mark.parametrize("day, column", [(LAST, "hq"), ("2026-12-08", "rd")])
def test_the_week_is_seven_days_counting_today(day, column):
    c = _card(due_date=f"{day}T10:00")
    scheduler.schedule_to_day(c, [c], day, today_iso=TODAY)
    assert (c["column"], c["due_date"]) == (column, None if column == "hq" else f"{day}T10:00")


def test_a_card_moved_off_today_loses_its_slot():
    c = _today("a", dir_start_min=600)
    scheduler.schedule_to_day(c, [c], SOON, today_iso=TODAY)
    assert "dir_start_min" not in c


@pytest.mark.parametrize("estimate, minutes", [(None, 90), (5, 15), (50, 60), (60, 60)])
def test_a_block_is_whole_quarter_hours(estimate, minutes):
    assert scheduler.card_duration({"estimated_time": estimate}) == minutes


@pytest.mark.parametrize("bad", ["", None, "someday", "2026-13-40"])
def test_an_unreadable_day_is_an_error_and_changes_nothing(bad):
    c = _card()
    before = dict(c)
    assert "error" in scheduler.schedule_to_day(c, [c], bad, today_iso=TODAY)
    assert c == before


def test_a_given_slot_wins_over_the_automatic_one():
    c = _card(scheduled_time="18:00")
    scheduler.schedule_to_day(c, [c], TODAY, today_iso=TODAY, dir_start_min=800)
    assert c["dir_start_min"] == 800
