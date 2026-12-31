"""The next date of a repeating card, and the notes Exec keeps about its owner.

Pure functions in helpers.py. test_archive_card.py covers the card that comes back.
"""
import json
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import helpers  # noqa: E402
import small_stores  # noqa: E402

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


def _follow(card, times):
    """Finish a card again and again; the day each next one is due."""
    days = []
    for _ in range(times):
        card = {**helpers.recurring_clone(card, []), "column": "archives"}
        days.append(card["due_date"])
    return days


@pytest.mark.parametrize("due, every, days", [
    ("2099-01-31", "month", ["2099-02-28", "2099-03-31", "2099-04-30", "2099-05-31"]),
    ("2099-01-29T09:00", "month", ["2099-02-28T09:00", "2099-03-29T09:00", "2099-04-29T09:00"]),
    ("2099-12-30", "month", ["2100-01-30", "2100-02-28", "2100-03-30"]),
    ("2099-02-28", "month", ["2099-03-28", "2099-04-28"]),      # the 28th is its own day
    ("2096-02-29", "birthday", ["2097-02-28", "2098-02-28", "2099-02-28", "2100-02-28"]),
])
def test_a_short_month_does_not_move_the_card_for_good(due, every, days):
    card = {"id": "c", "title": "Rent", "recur_type": every, "due_date": due}
    assert _follow(card, len(days)) == days


def test_a_birthday_on_the_29th_comes_back_in_a_leap_year():
    card = {"id": "c", "title": "x", "recur_type": "birthday", "due_date": "2103-02-28",
            "recur_day": 29}
    assert _follow(card, 1) == ["2104-02-29"]


def test_a_card_moved_to_another_day_repeats_on_that_one():
    waiting = {"id": "c", "title": "Rent", "recur_type": "month", "recur_day": 31}
    assert _follow({**waiting, "due_date": "2099-02-20"}, 2) == ["2099-03-20", "2099-04-20"]
    clone = helpers.recurring_clone({**waiting, "due_date": "2099-02-28"}, [])
    assert "recur_day" not in clone         # back on its own day: nothing left to remember


@pytest.mark.skipif(not shutil.which("node"), reason="no node here")
def test_the_calendar_draws_the_next_dates_the_server_will_make():
    source = Path(__file__).resolve().parent.parent / "web" / "rd-calendar.js"
    cards = [{"id": str(i), "title": "Rent", "recur_type": "month", "due_date": due,
              "recur_day": kept}
             for i, (due, kept) in enumerate([("2099-01-31", None), ("2099-02-28", 31),
                                              ("2099-02-28", None), ("2099-04-30", 31)])]
    script = """
      const vm = require('vm'), src = require('fs').readFileSync(process.argv[1], 'utf8');
      const cards = JSON.parse(process.argv[2]), box = {document: {}, window: {}};
      vm.createContext(box);
      const cut = name => src.match(new RegExp('^function ' + name + '[^]*?^}', 'm'))[0];
      vm.runInContext(cut('_recurDay') + cut('_advanceRecur'), box);
      console.log(JSON.stringify(cards.map(c => {
        const [y, m, d] = c.due_date.split('-').map(Number), own = box._recurDay(c, y, m - 1, d);
        let cur = new Date(y, m - 1, d); const out = [];
        for (let i = 0; i < 3; i++) {
          cur = box._advanceRecur(cur, c.recur_type, own);
          out.push(cur.toLocaleDateString('en-CA'));
        }
        return out;
      })));"""
    run = subprocess.run(["node", "-e", script, str(source), json.dumps(cards)],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == [_follow(c, 3) for c in cards]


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


def test_the_next_card_takes_a_free_id_and_the_top_of_the_backlog(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp(1_790_000_000.5, tz)
    monkeypatch.setattr(helpers, "datetime", Clock)
    done = {"id": "c1", "title": "Gym", "recur_type": "week", "column": "archives",
            "due_date": "2099-12-01"}
    new = helpers.recurring_clone(done, [done])
    assert (new["id"], new["order"]) == ("card-1790000000500", -1)
    board = [done, {"id": "card-1790000000500", "column": "rd"}]    # made in the same millisecond
    new = helpers.recurring_clone(done, board)
    assert (new["id"], new["order"]) == ("card-1790000000501", -1)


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
    assert small_stores.apply_context_update(*args) == \
        {"ok": True, "action": args[0], "notes_count": len(after)}
    assert notes() == after


@pytest.mark.parametrize("args", [
    ("add", " "), ("remove", "", ""), ("remove", "", " "), ("remove", "", "dog"),
    ("replace", "", "tea"), ("forget", "x", "tea")])
def test_an_incomplete_change_is_refused_and_loses_nothing(notes, args):
    assert "error" in small_stores.apply_context_update(*args)
    assert notes() == ["Likes tea", "No car"]


def test_the_first_note_makes_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    small_stores.apply_context_update("add", "Likes tea")
    assert json.loads((tmp_path / "profile.json").read_text())["notes"][0]["note"] == "Likes tea"


def test_a_card_with_no_readable_date_repeats_from_today(monkeypatch):
    monkeypatch.setattr(helpers, "_now_et", lambda: datetime(2026, 12, 1, 9))
    for due in (None, "", "someday"):
        new = helpers.recurring_clone({"id": "c", "title": "tea", "recur_type": "week",
                                       "due_date": due}, [])
        assert new["due_date"][:10] == "2026-12-08"
    assert helpers.recurring_clone({"id": "c", "title": "tea", "recur_type": "never"}, []) is None


def test_an_old_fixed_event_still_does_not_roll_over():
    cards = [{"is_event": True}, {"is_event": 0}, {"is_event": True, "no_rollover": False}, {}]
    assert helpers._migrate_cards({"cards": cards})["cards"] == [
        {"no_rollover": True}, {"no_rollover": False}, {"no_rollover": False}, {}]


@pytest.mark.parametrize("now, since", [
    ("2026-12-02T04:29", "2026-12-01T09:30"), ("2026-12-02T04:30", "2026-12-02T09:30"),
    ("2026-07-02T12:00", "2026-07-02T08:30")])      # summer time is an hour nearer
def test_the_day_starts_at_half_past_four_in_new_york(monkeypatch, now, since):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(now).replace(tzinfo=helpers.ET).astimezone(tz)
    monkeypatch.setattr(helpers, "datetime", Clock)
    start = datetime.fromisoformat(since)
    assert helpers._rollover_cutoff() == start
    assert helpers._day_window()[0] == start - timedelta(days=1)
