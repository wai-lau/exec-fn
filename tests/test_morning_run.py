"""build_morning() end to end on a temp data folder: repeat runs and failing steps.

No network: every model, calendar and host-log step is stubbed.
"""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")

import cron_health  # noqa: E402
import gcal  # noqa: E402
import helpers  # noqa: E402
import morning  # noqa: E402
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
