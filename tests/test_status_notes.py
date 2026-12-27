"""The owner's note under a service on the public status page.

The page is written by a script on the host that reads the stored file as another user, so the
file's permissions are part of the contract. Unit tests on a temp folder; test_smoke.py checks
who may call the routes.
"""
import json
import os
import stat
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

import routes_status_notes as notes  # noqa: E402


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "status_notes.json"
    monkeypatch.setattr(notes, "NOTES", path)
    monkeypatch.setattr(notes.time, "time", lambda: 1000.9)
    return path


def _set(key, text):
    return notes.set_status_note({"key": key, "text": text})["notes"]


def test_a_note_is_stored_readable_by_the_host_script(store):
    old_umask = os.umask(0o077)
    try:
        assert _set("tv", "  back at six ") == {"tv": {"text": "back at six", "ts": 1000}}
    finally:
        os.umask(old_umask)
    assert json.loads(store.read_text()) == notes.get_status_notes()["notes"]
    assert stat.S_IMODE(store.stat().st_mode) == 0o644


def test_empty_text_clears_one_note_and_leaves_the_rest(store):
    _set("tv", "a")
    _set("web", "b")
    assert list(_set("tv", "  ")) == ["web"]
    assert list(_set("tv", "")) == ["web"]


@pytest.mark.parametrize("body, status", [
    ({}, 400), ({"key": "tv"}, 400), ({"key": "tv", "text": 5}, 400),
    ({"key": 5, "text": "a"}, 400),
    ({"key": "TV", "text": "a"}, 400), ({"key": "../x", "text": "a"}, 400),
    ({"key": "tv\n", "text": "a"}, 400), ({"key": "tv", "text": "a" * 501}, 413)])
def test_a_bad_request_is_refused_and_stores_nothing(store, body, status):
    with pytest.raises(HTTPException) as refused:
        notes.set_status_note(body)
    assert refused.value.status_code == status
    assert not store.exists()


def test_the_longest_note_fits(store):
    assert len(_set("tv", "a" * 500)["tv"]["text"]) == 500


@pytest.mark.parametrize("damaged", ["{half", "[]", ""])
def test_a_damaged_file_reads_as_no_notes(store, damaged):
    store.write_text(damaged)
    assert notes.get_status_notes() == {"notes": {}}
    assert list(_set("tv", "a")) == ["tv"]
