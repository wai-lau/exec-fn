"""The next date of a repeating card, and the notes Exec keeps about its owner.

Pure functions in helpers.py. test_archive_card.py covers the card that comes back.
"""
import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import helpers  # noqa: E402

TODAY = date(2026, 12, 1)


@pytest.mark.parametrize("due, every, following", [
    ("2026-12-01", "week", "2026-12-08"),
    ("2026-12-01", "bi-week", "2026-12-15"),
    ("2026-12-05", "month", "2027-01-05"),              # over the new year
    ("2027-01-31", "month", "2027-02-28"),              # a day the next month lacks
    ("2026-12-25", "holiday", "2027-12-25"),
    ("2026-12-03T18:00", "birthday", "2027-12-03"),
    ("2028-02-29", "birthday", "2029-02-28"),
    ("2026-12-10", "week", "2026-12-17"),               # finished early: one step from its date
    ("2026-11-10", "week", "2026-12-08"),               # finished late: the next one still ahead
    ("2026-11-24", "week", "2026-12-08"),               # never today
    ("2020-06-15", "birthday", "2027-06-15"),
    ("", "week", "2026-12-08"), (None, "month", "2027-01-01"), ("soon", "week", "2026-12-08"),
    ("2026-12-01", "sometimes", None),
])
def test_the_next_date(due, every, following):
    assert helpers._next_recurrence(due, every, today=TODAY) == following


def test_the_next_card_keeps_its_time_and_starts_clean():
    done = {"id": "c1", "title": "Gym", "recur_type": "week", "column": "archives", "order": 5,
            "scheduled_day": "2099-12-01", "scheduled_time": "18:30", "due_date": None,
            "dir_start_min": 1110, "completed_late": True, "nudge": {"stage": "resolved"}}
    board = [done, {"id": "a", "column": "rd", "order": -2},
             {"id": "b", "column": "hq", "order": -9}]
    new = helpers.recurring_clone(done, board)
    assert new.pop("id") not in {"c1", "a", "b"}
    assert new == {"title": "Gym", "recur_type": "week", "column": "rd", "order": -3,
                   "scheduled_day": None, "due_date": "2099-12-08T18:30"}
    timed = {**done, "scheduled_day": None, "scheduled_time": None, "due_date": "2099-12-01T07:15"}
    assert helpers.recurring_clone(timed, [timed])["due_date"] == "2099-12-08T07:15"
    assert helpers.recurring_clone({**done, "recur_type": None}, board) is None
    assert done["scheduled_day"] == "2099-12-01"        # the finished card is not touched


@pytest.mark.parametrize("text, value", [
    ('{"a": 1}', {"a": 1}), ('```json\n[1, 2]\n```', [1, 2]),
    ('Here you go: {"a": {"b": 2}} Hope that helps {', {"a": {"b": 2}}),
    ('[note] then {"a": 1}', {"a": 1})])
def test_an_answer_is_found_in_the_text_around_it(text, value):
    assert helpers._parse_json(text) == value


def test_an_answer_without_one_is_an_error():
    with pytest.raises(ValueError):
        helpers._parse_json("I would rather not {")


@pytest.fixture
def notes(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({"name": "x", "notes": [{"date": "2026-01-01", "note": "Likes tea"},
                                                       {"date": "2026-01-02", "note": "No car"}]}))

    def read():
        data = json.loads(path.read_text())
        assert data["name"] == "x"      # the rest of the profile is kept
        return [n["note"] for n in data["notes"]]
    return read


@pytest.mark.parametrize("args, after", [
    (("add", " Has a cat "), ["Likes tea", "No car", "Has a cat"]),
    (("add", "likes TEA"), ["Likes tea", "No car"]),
    (("remove", "", "TEA"), ["No car"]),
    (("replace", "Likes coffee", "tea"), ["No car", "Likes coffee"])])
def test_a_note_is_changed(notes, args, after):
    assert helpers._apply_context_update(*args) == \
        {"ok": True, "action": args[0], "notes_count": len(after)}
    assert notes() == after


@pytest.mark.parametrize("args", [
    ("add", " "), ("remove", "", ""), ("remove", "", " "), ("remove", "", "dog"),
    ("replace", "", "tea"), ("forget", "x", "tea")])
def test_an_incomplete_change_is_refused_and_loses_nothing(notes, args):
    assert "error" in helpers._apply_context_update(*args)
    assert notes() == ["Likes tea", "No car"]


def test_the_first_note_makes_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    helpers._apply_context_update("add", "Likes tea")
    assert json.loads((tmp_path / "profile.json").read_text())["notes"][0]["note"] == "Likes tea"
