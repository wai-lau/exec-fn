"""Regression tests for a card dropped on a /rd calendar day.

`card_schedule.drop_on_day` is what POST /api/rd/{id}/schedule runs. The
properties pinned here are the ones the drop gesture promises and that are
easy to break from either side (the pure scheduler or the persistence around
it):

  - the dropped day becomes the card's one date: a scheduled_day inside the
    7-day window (with NO due date -- scheduler.adopt_due), a due date beyond;
  - an existing clock time survives the move both ways -- a 7pm concert
    dragged to another day is still at 7pm (scheduled_time on a scheduled
    card, the due date's clock otherwise), which is what keeps
    scheduler.timed_start_min able to pin its block;
  - inside the 7-day window the card is promoted rd->hq with a scheduled_day;
    beyond it, it stays in the backlog carrying the date alone;
  - reminders and books get the date and nothing else -- neither belongs in a
    day's working set;
  - a card dragged out of archives/exile comes back to rd first, so the drop
    reads as "bring this back, on that day";
  - an active nudge loop refuses to be deferred without the consequences
    conversation, and says so instead of silently moving.

Pure unit tests -- no live app, no fastapi. helpers.DATA_DIR is monkeypatched
to a tmp dir, the same way test_rd_merge_patch.py does it.
"""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import helpers  # noqa: E402
import card_schedule  # noqa: E402
import nudge  # noqa: E402

TODAY = date.today()
NEAR = (TODAY + timedelta(days=2)).isoformat()
FAR = (TODAY + timedelta(days=30)).isoformat()


def _seed(data_dir: Path, cards: list) -> None:
    (data_dir / "rd.json").write_text(json.dumps(
        {"columns": ["rd", "hq", "archives", "exile"], "cards": cards}))


def _card(data_dir: Path, card_id: str) -> dict:
    cards = json.loads((data_dir / "rd.json").read_text())["cards"]
    return next(c for c in cards if c["id"] == card_id)


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(helpers, "_ACTIVITY_LOG", tmp_path / "activity_log.json")
    helpers._json_cache.clear()
    yield tmp_path
    helpers._json_cache.clear()


def _base(**over) -> dict:
    card = {"id": "c1", "title": "a task", "column": "rd", "category": "Self",
            "size": "idea", "estimated_time": 30, "prep_time": 0,
            "due_date": None, "scheduled_day": None}
    card.update(over)
    return card


def test_in_window_drop_promotes_to_hq(data_dir):
    _seed(data_dir, [_base()])
    result = card_schedule.drop_on_day("c1", NEAR)
    assert result == {"scheduled_day": NEAR}
    c = _card(data_dir, "c1")
    # a scheduled card loses its due date (scheduler.adopt_due, owner 2026-11-28)
    assert (c["column"], c["due_date"], c["scheduled_day"]) == ("hq", None, NEAR)


def test_beyond_window_drop_sets_the_due_date_only(data_dir):
    _seed(data_dir, [_base()])
    result = card_schedule.drop_on_day("c1", FAR)
    assert result["due_date"] == FAR and "note" in result
    c = _card(data_dir, "c1")
    assert (c["column"], c["due_date"], c["scheduled_day"]) == ("rd", FAR, None)


def test_clock_time_survives_an_in_window_drop(data_dir):
    _seed(data_dir, [_base(due_date=f"{FAR}T19:30")])
    card_schedule.drop_on_day("c1", NEAR)
    c = _card(data_dir, "c1")
    # the clock moves off the dropped due date onto the scheduled day
    assert (c["due_date"], c["scheduled_day"], c["scheduled_time"]) == (None, NEAR, "19:30")


def test_clock_time_survives_a_drop_back_beyond_the_window(data_dir):
    _seed(data_dir, [_base(column="hq", scheduled_day=NEAR, scheduled_time="19:30")])
    card_schedule.drop_on_day("c1", FAR)
    c = _card(data_dir, "c1")
    assert (c["due_date"], c["scheduled_day"], c.get("scheduled_time")) == (f"{FAR}T19:30", None, None)


def test_clock_time_survives_a_beyond_window_drop(data_dir):
    """schedule_to_day writes a bare date here -- the clock has to be restored."""
    _seed(data_dir, [_base(due_date=f"{NEAR}T19:30")])
    result = card_schedule.drop_on_day("c1", FAR)
    assert result["due_date"] == f"{FAR}T19:30"
    assert _card(data_dir, "c1")["due_date"] == f"{FAR}T19:30"


@pytest.mark.parametrize("flag", ["is_reminder", "is_book"])
def test_reminders_and_books_are_dated_but_never_scheduled(data_dir, flag):
    _seed(data_dir, [_base(**{flag: True})])
    result = card_schedule.drop_on_day("c1", NEAR)
    assert result == {"due_date": NEAR}
    c = _card(data_dir, "c1")
    assert (c["column"], c["due_date"], c["scheduled_day"]) == ("rd", NEAR, None)


@pytest.mark.parametrize("column", ["archives", "exile"])
def test_a_finished_card_comes_back_to_the_board(data_dir, column):
    _seed(data_dir, [_base(column=column)])
    card_schedule.drop_on_day("c1", NEAR)
    c = _card(data_dir, "c1")
    assert (c["column"], c["scheduled_day"]) == ("hq", NEAR)


@pytest.mark.parametrize("stage", ["resolved", "awaiting"])
@pytest.mark.parametrize("move", [card_schedule.drop_on_day, card_schedule.apply_schedule])
@pytest.mark.parametrize("column", ["archives", "exile"])
def test_a_card_brought_back_is_nudged_again(data_dir, column, move, stage):
    """Archived by Exec or by the morning it was `resolved`, which no scan ever looks at again;
    archived from its dialog while waiting for an answer, it refused a later day."""
    plan = {"nodes": [{"id": "n1", "label": "shoes", "done": True}, {"id": "n2", "label": "go"}],
            "edges": [{"from": "n1", "to": "n2"}]}
    _seed(data_dir, [_base(column=column, scheduled_day=TODAY.isoformat(), nudge={
        **nudge.default_nudge_state(), "stage": stage, "awaiting_reply": True, "graph": plan,
        "active_node": "n2", "next_nudge_at": "2026-01-01T10:00", "last_nudge_text": "Shoes?",
        "consequences": {"asked_at": "x", "answer": "a fee", "decision": "delete"}})])
    assert "error" not in move("c1", NEAR)
    c = _card(data_dir, "c1")
    assert (c["column"], c["scheduled_day"]) == ("hq", NEAR)
    assert c["nudge"] == {**nudge.default_nudge_state(), "graph": plan, "active_node": "n2"}


def test_an_active_nudge_refuses_a_later_day(data_dir):
    _seed(data_dir, [_base(column="hq", scheduled_day=TODAY.isoformat(),
                           nudge={"stage": "nudging", "consequences": {}})])
    result = card_schedule.drop_on_day("c1", NEAR)
    assert result["blocked"] is True and "consequences" in result["error"]
    c = _card(data_dir, "c1")
    assert (c["scheduled_day"], c["due_date"]) == (TODAY.isoformat(), None)


def test_an_active_nudge_still_allows_an_earlier_day(data_dir):
    later = (TODAY + timedelta(days=4)).isoformat()
    _seed(data_dir, [_base(column="hq", scheduled_day=later,
                           nudge={"stage": "nudging", "consequences": {}})])
    result = card_schedule.drop_on_day("c1", NEAR)
    assert result == {"scheduled_day": NEAR}


def test_unknown_card_is_an_error_not_a_write(data_dir):
    _seed(data_dir, [_base()])
    assert "error" in card_schedule.drop_on_day("nope", NEAR)
    assert _card(data_dir, "c1")["due_date"] is None


@pytest.mark.parametrize("flag", ["is_reminder", "is_book"])
@pytest.mark.parametrize("column", ["archives", "exile"])
def test_a_finished_reminder_or_book_comes_back_too(data_dir, column, flag):
    """It used to take the new date and stay in archives, where no page shows a date ahead."""
    done = (TODAY - timedelta(days=3)).isoformat()
    _seed(data_dir, [_base(column=column, scheduled_day=done, scheduled_time="19:30",
                           **{flag: True})])
    assert card_schedule.drop_on_day("c1", NEAR) == {"due_date": f"{NEAR}T19:30"}
    c = _card(data_dir, "c1")
    assert (c["column"], c["scheduled_day"], c["due_date"]) == ("rd", None, f"{NEAR}T19:30")
    assert "scheduled_time" not in c


def test_a_reminder_already_on_a_day_moves_with_its_time(data_dir):
    _seed(data_dir, [_base(is_reminder=True, scheduled_day=TODAY.isoformat(),
                           due_date=f"{TODAY.isoformat()}T08:00")])
    assert card_schedule.drop_on_day("c1", FAR) == {"scheduled_day": FAR}
    c = _card(data_dir, "c1")
    assert (c["scheduled_day"], c["scheduled_time"], c["due_date"]) == (FAR, "08:00", None)


@pytest.mark.parametrize("move, source", [
    (card_schedule.drop_on_day, "rd"), (card_schedule.apply_schedule, "Exec")])
@pytest.mark.parametrize("day, entry", [
    (NEAR, {"action": "scheduled", "day": NEAR}),
    (FAR, {"action": "updated", "fields": ["due_date"]})])
def test_a_move_is_logged_as_what_it_did(data_dir, move, source, day, entry):
    _seed(data_dir, [_base()])
    move("c1", day)
    [logged] = helpers.get_rd_log()
    logged.pop("ts")
    assert logged == {"title": "a task", "source": source, **entry}


@pytest.mark.parametrize("card_id, day", [("nope", NEAR), ("c1", "someday")])
def test_exec_scheduling_nothing_it_can_place_writes_nothing(data_dir, card_id, day):
    _seed(data_dir, [_base()])
    before = (data_dir / "rd.json").read_bytes()
    assert "error" in card_schedule.apply_schedule(card_id, day)
    assert "error" in card_schedule.drop_on_day(card_id, day)
    assert (data_dir / "rd.json").read_bytes() == before and helpers.get_rd_log() == []


@pytest.mark.parametrize("nudge, day, blocked", [
    ({"stage": "nudging"}, TODAY.isoformat(), False),       # the same day is no delay
    ({"stage": "nudging"}, NEAR, True), ({"stage": "awaiting"}, None, True),
    ({"stage": "consequences", "consequences": {"answer": "a fee"}}, NEAR, False),
    ({"stage": "idle"}, NEAR, False), (None, NEAR, False)])
def test_only_putting_off_a_nudged_card_needs_the_talk(nudge, day, blocked):
    card = _base(scheduled_day=TODAY.isoformat(), nudge=nudge)
    assert card_schedule.nudge_resched_blocked(card, day) is blocked
    card["column"] = "archives"      # a finished card has no running loop to put off
    assert card_schedule.nudge_resched_blocked(card, day) is False
