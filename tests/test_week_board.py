"""The 7-day week view (hq.py): which day a card shows on, and what a drag between days saves.

Unit tests on a temp board with a fixed clock: no live app.
"""
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import helpers  # noqa: E402
import hq  # noqa: E402
import scheduler  # noqa: E402

TODAY, SOON = "2026-12-01", "2026-12-03"


@pytest.fixture
def board(tmp_path, monkeypatch):
    now = datetime.fromisoformat(f"{TODAY}T09:05")
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(helpers, "_ACTIVITY_LOG", tmp_path / "activity_log.json")
    monkeypatch.setattr(scheduler, "_now_et", lambda: now)
    monkeypatch.setattr(hq, "_logical_today", lambda: date.fromisoformat(TODAY))
    helpers._json_cache.clear()

    def put(*cards):
        helpers._save_rd({"columns": ["rd", "hq", "archives", "exile"], "cards": list(cards)})
    yield put
    helpers._json_cache.clear()


def _card(card_id="c1", **over) -> dict:
    return {"id": card_id, "title": card_id, "column": "hq", "estimated_time": 60, "prep_time": 0,
            "due_date": None, "scheduled_day": None, "order": 0, **over}


def _saved(card_id="c1") -> dict:
    return helpers._find_card(helpers._load_rd(), card_id)


def test_the_week_holds_every_hq_card_and_no_other(board):
    board(_card("b", scheduled_day=SOON, order=2), _card("a", scheduled_day=SOON, order=1),
          _card("today", scheduled_day=TODAY), _card("last", scheduled_day="2026-12-07"),
          _card("next week", scheduled_day="2026-12-08", order=5), _card("no day", order=4),
          _card("backlog", column="rd", scheduled_day=SOON),
          _card("done", column="archives", scheduled_day=SOON))
    week = hq.get_week_data()
    assert week["week_start"] == TODAY and list(week["days"])[-1] == "2026-12-07"
    shown = {d: [c["id"] for c in cards] for d, cards in week["days"].items() if cards}
    assert shown == {TODAY: ["today"], SOON: ["a", "b"], "2026-12-07": ["last"]}
    assert [c["id"] for c in week["unscheduled"]] == ["no day", "next week"]


def test_a_week_can_start_on_another_day(board):
    board(_card(scheduled_day="2026-12-08"))
    week = hq.get_week_data("2026-12-08")
    assert week["days"]["2026-12-08"][0]["id"] == "c1" and week["unscheduled"] == []


def test_a_drag_to_another_day_drops_the_slot_and_keeps_the_time(board):
    board(_card(scheduled_day=TODAY, scheduled_time="18:00", dir_start_min=1080))
    assert hq.bulk_update_scheduled_days([{"id": "c1", "scheduled_day": SOON}]) == \
        {"ok": True, "changed": 1}
    c = _saved()
    assert (c["scheduled_day"], c["scheduled_time"]) == (SOON, "18:00")
    assert "dir_start_min" not in c
    entry = hq.get_hq_log()[0]
    assert (entry["card_id"], entry["from_day"], entry["to_day"]) == ("c1", TODAY, SOON)


@pytest.mark.parametrize("time, start", [("18:00", 1080), (None, 660)])
def test_a_drag_to_today_places_the_card(board, time, start):
    """At its own time, else after the card that already ends at 11:00."""
    timed = {"scheduled_time": time} if time else {}
    board(_card(scheduled_day=SOON, **timed), _card("a", scheduled_day=TODAY, dir_start_min=600))
    hq.bulk_update_scheduled_days([{"id": "c1", "scheduled_day": TODAY}])
    assert _saved()["dir_start_min"] == start


def test_a_due_date_becomes_the_day_and_time_of_a_placed_card(board):
    board(_card(due_date=f"{SOON}T18:00", title=""))
    hq.bulk_update_scheduled_days([{"id": "c1", "scheduled_day": SOON}])
    c = _saved()
    assert (c["scheduled_day"], c["scheduled_time"], c["due_date"]) == (SOON, "18:00", None)
    assert hq.get_hq_log()[0]["title"] == "c1"      # a card with no title is logged by its id


@pytest.mark.parametrize("empty", [None, ""])
def test_a_card_taken_off_the_week_goes_to_the_top_of_the_backlog(board, empty):
    board(_card(scheduled_day=TODAY, scheduled_time="18:00", dir_start_min=1080, order=9),
          _card("r", column="rd", order=-3))
    hq.bulk_update_scheduled_days([{"id": "c1", "scheduled_day": empty}])
    c = _saved()
    assert (c["column"], c["scheduled_day"], c["due_date"], c["order"]) == ("rd", None, None, -4)
    assert "scheduled_time" not in c and "dir_start_min" not in c


def test_a_reorder_keeps_the_day_and_logs_nothing(board):
    board(_card(scheduled_day=TODAY, dir_start_min=720))
    result = hq.bulk_update_scheduled_days([
        {"id": "c1", "scheduled_day": TODAY, "order": 7}, {"id": "gone", "scheduled_day": SOON}])
    c = _saved()
    assert result["changed"] == 1       # the unknown card is skipped
    assert (c["order"], c["dir_start_min"], hq.get_hq_log()) == (7, 720, [])


@pytest.mark.parametrize("now, day", [
    ("2026-12-01T04:29", "2026-11-30"), ("2026-12-01T04:30", TODAY)])
def test_the_week_starts_a_new_day_at_half_past_four(monkeypatch, now, day):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(now)
    monkeypatch.setattr(hq, "datetime", Clock)
    assert hq._today_iso() == day


def test_one_odd_card_or_update_does_not_hide_the_rest(board):
    """Cards of other columns come first on disk, and a page can still hold a deleted card."""
    board(_card("done", column="archives", scheduled_day=TODAY), _card("c1", scheduled_day=TODAY))
    assert [c["id"] for c in hq.get_week_data()["days"][TODAY]] == ["c1"]
    result = hq.bulk_update_scheduled_days([
        {"id": "gone", "scheduled_day": SOON}, {"id": "done"}, {"id": "c1", "scheduled_day": SOON}])
    assert result["changed"] == 1 and _saved()["scheduled_day"] == SOON
