"""build_morning() end to end on a temp data folder: repeat runs and failing steps.

No network: every model, calendar and host-log step is stubbed.
"""
import gzip
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")

import cron_health  # noqa: E402
import gcal  # noqa: E402
import helpers  # noqa: E402
import morning  # noqa: E402
import nudge  # noqa: E402
import recalibration  # noqa: E402


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    log = tmp_path / "activity_log.json"
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(helpers, "_ACTIVITY_LOG", log)
    monkeypatch.setattr(morning, "DATA_DIR", tmp_path)
    monkeypatch.setattr(morning, "_RD_LOG", log)
    monkeypatch.setattr(morning, "_morning_retrospective", lambda *_a: None)
    monkeypatch.setattr(morning, "_purge_stale_notes", lambda *_a: None)
    monkeypatch.setattr(morning, "_dedupe_context", lambda notes: notes)
    monkeypatch.setattr(recalibration, "recalibrate", lambda *_a: None)
    monkeypatch.setattr(gcal, "import_gcal_cards", lambda **_kw: {})
    monkeypatch.setattr(cron_health, "overnight_failures", lambda *_a: [])
    (tmp_path / "rd.json").write_text(json.dumps({"columns": [], "cards": []}))
    (tmp_path / "profile.json").write_text(json.dumps(
        {"notes": [{"date": "2026-01-01", "note": "a"}, {"date": "2026-01-02", "note": "b"}]}))
    helpers._json_cache.clear()
    yield tmp_path
    helpers._json_cache.clear()


def _archived(data_dir) -> list:
    [path] = data_dir.glob("activity_log_[0-9]*.json")
    return [e["title"] for e in json.loads(path.read_text())]


def test_failed_dedupe_is_reported_and_the_run_finishes(data_dir, monkeypatch):
    def overloaded(_notes):
        raise RuntimeError("529 overloaded")

    monkeypatch.setattr(morning, "_dedupe_context", overloaded)
    result = morning.build_morning()
    assert result["generated_at"]
    assert result["errors"] == {"dedupe_notes": "529 overloaded"}
    assert len(json.loads((data_dir / "profile.json").read_text())["notes"]) == 2


def test_second_run_the_same_day_appends_to_the_archive(data_dir):
    log = data_dir / "activity_log.json"
    log.write_text(json.dumps([{"title": "one"}, {"title": "two"}]))
    morning.build_morning()
    assert _archived(data_dir) == ["one", "two"]
    log.write_text(json.dumps([{"title": "three"}]))
    morning.build_morning()
    assert _archived(data_dir) == ["one", "two", "three"]
    assert json.loads(log.read_text()) == []


def test_damaged_log_does_not_stop_the_run(data_dir):
    log = data_dir / "activity_log.json"
    log.write_text('[{"title": "one"}, {"titl')
    result = morning.build_morning()
    assert "errors" not in result
    assert json.loads(log.read_text()) == []
    assert len(list(data_dir.glob("activity_log.json.unreadable-*"))) == 1


def _backups(data_dir) -> dict:
    return {p.name: json.loads(gzip.decompress(p.read_bytes()))
            for p in (data_dir / "backups").iterdir()}


def test_backup_keeps_the_first_copy_of_the_day_and_a_month_of_them(data_dir, monkeypatch):
    monkeypatch.setattr(morning, "_now_et", lambda: datetime(2026, 12, 22, 4, 30))
    folder = data_dir / "backups"
    folder.mkdir()
    for day in ("2026-11-21", "2026-11-22"):   # 31 and 30 days old
        (folder / f"{day}__rd.json.gz").write_bytes(gzip.compress(b"{}"))
    morning.build_morning()
    first = _backups(data_dir)
    assert sorted(first) == ["2026-11-22__rd.json.gz", "2026-12-22__profile.json.gz",
                             "2026-12-22__rd.json.gz"]
    assert first["2026-12-22__rd.json.gz"] == {"columns": [], "cards": []}
    (data_dir / "rd.json").write_text('{"cards": [], "changed": true}')
    morning.build_morning()
    assert _backups(data_dir) == first


def test_failed_backup_is_reported_and_deletes_nothing(data_dir, monkeypatch):
    folder = data_dir / "backups"
    folder.mkdir()
    old = folder / "2020-01-01__rd.json.gz"
    old.write_bytes(b"x")

    def full(_data):
        raise OSError("disk full")

    monkeypatch.setattr(morning.gzip, "compress", full)
    result = morning.build_morning()
    assert result["errors"] == {"backup": "disk full"}
    assert old.exists()


def test_run_leaves_no_heartbeat_file(data_dir):
    morning.build_morning()
    assert list(data_dir.glob("moltbook-heartbeat*")) == []


def test_every_step_of_the_night_runs_and_the_board_is_saved(data_dir, monkeypatch):
    ran = {}
    monkeypatch.setattr(morning, "_morning_retrospective",
                        lambda log, path: ran.update(retro=(log, path)))
    monkeypatch.setattr(morning, "_purge_stale_notes", lambda path: ran.update(stale=path))
    monkeypatch.setattr(recalibration, "recalibrate", lambda log: ran.update(recalibrate=log))
    monkeypatch.setattr(gcal, "import_gcal_cards", lambda **kw: ran.update(gcal=kw) or {})
    monkeypatch.setattr(cron_health, "overnight_failures", lambda day: ran.update(cron=day) or [])
    log = [{"title": "one"}]
    (data_dir / "activity_log.json").write_text(json.dumps(log))
    (data_dir / "exec_todos.json").write_text(json.dumps(
        {"items": [{"text": "old", "done": True}, {"text": "open", "done": False}]}))
    today = helpers._now_et().date()
    yesterday = (today - timedelta(days=1)).isoformat()
    (data_dir / "rd.json").write_text(json.dumps({"columns": [], "cards": [
        {"id": "a", "title": "A", "column": "hq", "size": "small", "estimated_time": 30,
         "scheduled_day": yesterday, "due_date": yesterday}]}))
    assert "errors" not in morning.build_morning()
    profile = data_dir / "profile.json"
    assert ran == {"retro": (log, profile), "stale": profile, "recalibrate": log,
                   "gcal": {"days_ahead": 14}, "cron": today - timedelta(days=1)}
    todos = json.loads((data_dir / "exec_todos.json").read_text())["items"]
    assert todos == [{"text": "open", "done": False}]
    [card] = json.loads((data_dir / "rd.json").read_text())["cards"]
    assert card["scheduled_day"] == today.isoformat()
    assert isinstance(card["dir_start_min"], int), "a card carried over gets a place on the day"


def test_merged_notes_are_kept(data_dir, monkeypatch):
    monkeypatch.setattr(morning, "_dedupe_context", lambda notes: notes[:1])
    morning.build_morning()
    notes = json.loads((data_dir / "profile.json").read_text())["notes"]
    assert [n["note"] for n in notes] == ["a"]


def test_an_old_context_file_never_replaces_the_profile(data_dir):
    old, profile = data_dir / "context.json", data_dir / "profile.json"
    old.write_text(json.dumps({"notes": [{"date": "2025-01-01", "note": "old"}]}))
    before = json.loads(profile.read_text())
    morning.build_morning()
    assert json.loads(profile.read_text()) == before and old.exists()
    profile.unlink()
    morning.build_morning()
    assert json.loads(profile.read_text())["notes"][0]["note"] == "old" and not old.exists()


def test_a_month_of_cron_output_is_kept(data_dir):
    folder = data_dir / "cron"
    folder.mkdir()
    for days in (0, 29, 32, 90):
        (folder / f"{date.today() - timedelta(days=days)}__job.log").write_text("x")
    (folder / "notes.log").write_text("x")
    morning.build_morning()
    kept = {p.name for p in folder.iterdir()}
    assert kept == {"notes.log", *(f"{date.today() - timedelta(days=d)}__job.log" for d in (0, 29))}


def test_only_what_was_carried_over_or_has_no_place_is_laid_out_again(data_dir):
    today = helpers._now_et().date()
    day, before, after = ((today + timedelta(days=d)).isoformat() for d in (0, -1, 1))

    def card(card_id, column="hq", **fields):
        return {"id": card_id, "title": card_id, "column": column, "size": "small",
                "estimated_time": 30, **fields}
    asked = {**nudge.default_nudge_state(), "stage": "nudging", "awaiting_reply": True,
             "last_nudge_text": "how is it going?"}
    (data_dir / "rd.json").write_text(json.dumps({"columns": [], "cards": [
        card("placed", scheduled_day=day, dir_start_min=1200),
        card("unplaced", scheduled_day=day),
        card("carried", scheduled_day=before, dir_start_min=1230, nudge=asked),
        card("tomorrow", scheduled_day=after, dir_start_min=900),
        card("done", "archives", scheduled_day=before, dir_start_min=800)]}))
    morning.build_morning()
    cards = {c["id"]: c for c in json.loads((data_dir / "rd.json").read_text())["cards"]}
    assert cards["placed"]["dir_start_min"] == 1200
    assert isinstance(cards["unplaced"]["dir_start_min"], int)
    assert cards["carried"]["scheduled_day"] == day and cards["carried"]["dir_start_min"] != 1230
    assert cards["tomorrow"]["scheduled_day"] == after and cards["tomorrow"]["dir_start_min"] == 900
    assert cards["done"]["scheduled_day"] == before and cards["done"]["dir_start_min"] == 800
    assert cards["carried"]["nudge"]["awaiting_reply"] is False
    assert cards["carried"]["nudge"]["last_nudge_text"] == ""


def test_a_calendar_that_could_not_be_read_is_reported(data_dir, monkeypatch):
    """The other calendars still come in, so without this line nobody would know."""
    monkeypatch.setattr(gcal, "import_gcal_cards", lambda **_kw: {
        "imported": 1, "unread": ["calendar 2 (HttpError)"]})
    assert morning.build_morning()["errors"] == {
        "gcal_import": "could not read calendar 2 (HttpError); the other calendars came in"}
