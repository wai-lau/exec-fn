"""A birthday, a repeat and a book keep their dates through the morning run (temp board,
fixed clock, no network)."""
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")

import chat_tools  # noqa: E402
import helpers  # noqa: E402
import morning  # noqa: E402
import nudge  # noqa: E402
import nudge_deadlines  # noqa: E402
import nudge_loop  # noqa: E402
import scheduler  # noqa: E402


@pytest.fixture
def board(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(helpers, "_ACTIVITY_LOG", tmp_path / "activity_log.json")
    helpers._json_cache.clear()
    nudge_loop._nudge_retry_after.clear()

    class Board:
        def at(self, iso):
            now = datetime.fromisoformat(iso)
            for mod in (helpers, nudge, nudge_deadlines, scheduler):
                monkeypatch.setattr(mod, "_now_et", lambda: now)

        def put(self, *cards):
            helpers._save_rd({"columns": ["rd", "hq", "archives", "exile"], "cards": list(cards)})

        def card(self, cid="c1"):
            return helpers._find_card(helpers._load_rd(), cid)

        def morning(self, day):
            self.at(f"{day}T04:30")
            rd = helpers._load_rd()
            morning.settle_day(rd["cards"], day)
            helpers._save_rd(rd)

    yield Board()
    helpers._json_cache.clear()


def card(**kw):
    return {"id": "c1", "title": "Made up", "column": "rd", "category": "Self", "order": 0, **kw}


def next_due(cid="c1"):
    [clone] = [c for c in helpers._load_rd()["cards"] if c["id"] != cid]
    return clone["due_date"]


@pytest.mark.parametrize("title, every, due, done_on, expected", [
    ("A birthday", "birthday", "2027-03-10", "2027-03-12", "2028-03-10"),
    ("Over new year", "birthday", "2027-12-31", "2028-01-02", "2028-12-31"),
    ("Leap day", "birthday", "2028-02-29", "2028-03-02", "2029-02-28"),
    ("A feast", "holiday", "2027-03-10", "2027-03-10", "2028-03-10"),
])
def test_a_birthday_done_late_keeps_its_date(board, title, every, due, done_on, expected):
    board.put(card(title=title, recur_type=every, due_date=due,
                   is_reminder=True))
    day = date.fromisoformat(due) - timedelta(days=2)
    while day.isoformat() <= done_on:
        board.morning(day.isoformat())
        day += timedelta(days=1)
    board.at(f"{done_on}T12:00")
    chat_tools._handle_tool("archive_card", {"id": "c1"})
    assert next_due() == expected


def test_a_books_due_date_survives_the_morning(board):
    board.put(card(title="Library book", is_book=True, due_date="2027-03-05"))
    for day in ("2027-03-01", "2027-03-02", "2027-03-07"):
        board.morning(day)
    c = board.card()
    assert "2027-03-05" in (c.get("due_date"), c.get("scheduled_day"))


def test_a_birthday_placed_before_its_date_was_kept_is_not_lost(board):
    """Cards placed by the older code have no recur_from: the roll records it."""
    board.put(card(title="B", recur_type="birthday", is_reminder=True, column="hq",
                   scheduled_day="2027-01-02"))
    for day in ("2027-01-03", "2027-01-04"):
        board.morning(day)
    board.at("2027-01-04T12:00")
    chat_tools._handle_tool("archive_card", {"id": "c1"})
    assert next_due() == "2028-01-02"


def test_a_corrected_birthday_replaces_the_old_date(board):
    board.put(card(title="B", recur_type="birthday", is_reminder=True, due_date="2027-03-02"))
    board.morning("2027-03-01")
    rd = helpers._load_rd()
    c = rd["cards"][0]
    c["due_date"] = "2027-03-05"                     # the card dialog
    scheduler.schedule_to_day(c, rd["cards"], c["due_date"], today_iso="2027-03-01")
    helpers._save_rd(rd)
    chat_tools._handle_tool("archive_card", {"id": "c1"})
    assert next_due() == "2028-03-05"


def test_other_repeats_step_from_the_scheduled_day(board):
    """Owner rule, 2026-11-28."""
    board.put(card(title="Bins", recur_type="week", column="hq", scheduled_day="2027-03-02"))
    board.morning("2027-03-04")
    board.at("2027-03-04T12:00")
    chat_tools._handle_tool("archive_card", {"id": "c1"})
    assert next_due() == "2027-03-11"


def test_re_archiving_does_not_make_the_next_one_twice(board):
    board.at("2027-03-01T12:00")
    board.put(card(title="Bins", recur_type="week", column="hq", scheduled_day="2027-03-01"))
    chat_tools._handle_tool("archive_card", {"id": "c1"})
    board.morning("2027-03-02")                  # the clone (03-08) is placed on its day
    rd = helpers._load_rd()
    helpers._find_card(rd, "c1")["column"] = "hq"    # an archive by mistake, taken back
    helpers._save_rd(rd)
    board.at("2027-03-02T12:00")
    chat_tools._handle_tool("archive_card", {"id": "c1"})
    assert len(helpers._load_rd()["cards"]) == 2
