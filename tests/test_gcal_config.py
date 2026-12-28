"""Which calendars the import reads comes from a file in the gcal-auth volume.

The calendar ids are private, so they are not in the repo
(api/gcal.py `_calendar_config`). A missing or broken file must not stop the
import: it falls back to the signed-in account's own calendar.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import gcal  # noqa: E402


def test_missing_file_reads_the_accounts_own_calendar(tmp_path, monkeypatch):
    monkeypatch.setattr(gcal, "GCAL_CALENDARS_PATH", tmp_path / "calendars.json")
    assert gcal.calendar_ids() == ["primary"]


def test_file_names_the_calendars(tmp_path, monkeypatch):
    path = tmp_path / "calendars.json"
    path.write_text(json.dumps({
        "calendars": ["me@example.com", "shared@example.com"],
    }))
    monkeypatch.setattr(gcal, "GCAL_CALENDARS_PATH", path)
    assert gcal.calendar_ids() == ["me@example.com", "shared@example.com"]


def test_broken_file_falls_back(tmp_path, monkeypatch):
    path = tmp_path / "calendars.json"
    path.write_text("{not json")
    monkeypatch.setattr(gcal, "GCAL_CALENDARS_PATH", path)
    assert gcal.calendar_ids() == ["primary"]

    path.write_text("[1, 2]")
    assert gcal.calendar_ids() == ["primary"]
