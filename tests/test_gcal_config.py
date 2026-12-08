"""Which calendars the import reads comes from a file in the gcal-auth volume.

The calendar ids and feed URLs are private, so they are not in the repo
(api/gcal.py `_calendar_config`). A missing or broken file must not stop the
import: it falls back to the signed-in account's own calendar and no feeds.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import gcal  # noqa: E402


def test_missing_file_reads_the_accounts_own_calendar(tmp_path, monkeypatch):
    monkeypatch.setattr(gcal, "GCAL_CALENDARS_PATH", tmp_path / "calendars.json")
    assert gcal.calendar_ids() == ["primary"]
    assert gcal.ics_feeds() == []
    assert gcal.primary_calendar_id() == "primary"


def test_file_names_the_calendars_and_feeds(tmp_path, monkeypatch):
    path = tmp_path / "calendars.json"
    path.write_text(json.dumps({
        "primary": "me@example.com",
        "calendars": ["me@example.com", "shared@example.com"],
        "ics_feeds": ["https://example.com/feed.ics"],
    }))
    monkeypatch.setattr(gcal, "GCAL_CALENDARS_PATH", path)
    assert gcal.calendar_ids() == ["me@example.com", "shared@example.com"]
    assert gcal.ics_feeds() == ["https://example.com/feed.ics"]
    assert gcal.primary_calendar_id() == "me@example.com"


def test_broken_file_falls_back(tmp_path, monkeypatch):
    path = tmp_path / "calendars.json"
    path.write_text("{not json")
    monkeypatch.setattr(gcal, "GCAL_CALENDARS_PATH", path)
    assert gcal.calendar_ids() == ["primary"]
    assert gcal.ics_feeds() == []

    path.write_text("[1, 2]")
    assert gcal.calendar_ids() == ["primary"]
    assert gcal.primary_calendar_id() == "primary"
