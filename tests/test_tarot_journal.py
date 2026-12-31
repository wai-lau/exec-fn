"""The owner's reading journal (tarot/routes.py): every turn replaces the
reading's copy by id, Reset closes it, and /api/tarot/resume hands back the
newest open one -- to the owner only. Runs the route functions directly on a
temp file: the real tarot_readings.json is never touched."""
import asyncio
import json
import os
import sys
import types
from pathlib import Path

import pytest

for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

from tarot import routes  # noqa: E402


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "tarot_readings.json"
    monkeypatch.setattr(routes, "_READINGS_PATH", path)
    return path


def _req(owner: bool):
    cookies = {"session": routes.SESSION_TOKEN} if owner else {}
    return types.SimpleNamespace(cookies=cookies)


def _save(owner=True, **body):
    return asyncio.run(routes.api_tarot_save(routes.SaveBody(**body), _req(owner)))


def _resume(owner=True):
    return asyncio.run(routes.api_tarot_resume(_req(owner)))["reading"]


def _msgs(n):
    return [{"role": "user", "content": f"m{i}"} for i in range(n)]


def test_each_turn_replaces_the_same_reading(store):
    _save(id="r-a", messages=_msgs(1))
    _save(id="r-a", messages=_msgs(3))
    saved = json.loads(store.read_text())
    assert len(saved) == 1 and len(saved[0]["messages"]) == 3


def test_resume_returns_the_newest_open_reading(store):
    _save(id="r-a", messages=_msgs(1))
    _save(id="r-b", messages=_msgs(2))
    assert _resume()["id"] == "r-b"
    _save(id="r-b", closed=True, messages=_msgs(2))   # Reset
    assert _resume()["id"] == "r-a"


def test_old_readings_without_an_id_are_never_resumed(store):
    store.write_text(json.dumps([{"messages": _msgs(2)}]))
    assert _resume() is None


def test_guests_neither_save_nor_resume(store):
    assert _save(owner=False, id="r-a", messages=_msgs(1))["saved"] is False
    assert not store.exists()
    _save(id="r-a", messages=_msgs(1))
    assert _resume(owner=False) is None


def test_reading_id_shape_is_checked():
    with pytest.raises(ValueError):
        routes.SaveBody(id="../../etc", messages=_msgs(1))


def test_a_damaged_journal_is_set_aside_not_saved_over(store):
    store.write_text('[{"messages": [')
    _save(id="r-a", messages=_msgs(1))
    assert [r["id"] for r in json.loads(store.read_text())] == ["r-a"]
    [kept] = store.parent.glob("tarot_readings.json.unreadable-*")
    assert kept.read_text() == '[{"messages": ['
