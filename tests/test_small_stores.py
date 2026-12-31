"""The long-term notes (profile.json) and the /rd scratch list (exec_todos.json): an edit changes
the one entry it names, and no edit undoes another. Nothing can rebuild either file.
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

from fastapi import HTTPException  # noqa: E402

import helpers  # noqa: E402
import routes_api  # noqa: E402
import small_stores  # noqa: E402

TEA, TEAM, CAT = ({"date": "2026-01-01", "note": n}
                  for n in ("Likes tea", "The team meets on Monday", "Has a cat"))


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(helpers, "_json_cache", {})
    (tmp_path / "profile.json").write_text(json.dumps({"name": "x", "notes": [TEA, TEAM, CAT]}))
    return tmp_path


def _notes(data):
    profile = json.loads((data / "profile.json").read_text())
    assert profile["name"] == "x"      # the rest of the profile is kept
    return profile["notes"]


@pytest.mark.parametrize("action, note", [("remove", ""), ("replace", "Likes coffee")])
def test_a_word_in_several_notes_changes_none_and_names_them(data, action, note):
    error = small_stores.apply_context_update(action, note, "tea")["error"]
    assert TEA["note"] in error and TEAM["note"] in error and CAT["note"] not in error
    assert _notes(data) == [TEA, TEAM, CAT]


def test_a_note_inside_another_is_named_by_its_whole_text(data):
    small_stores.apply_context_update("add", "Likes tea in the morning")
    assert small_stores.apply_context_update("remove", match=" likes TEA ")["ok"]
    assert [n["note"] for n in _notes(data)] == [
        TEAM["note"], CAT["note"], "Likes tea in the morning"]


def test_an_edit_from_an_old_page_keeps_what_was_noted_since(data):
    small_stores.apply_context_update("add", "Walks at noon")
    now = routes_api.api_context_edit({"was": TEAM, "note": " The team meets on Friday "})["notes"]
    assert now == _notes(data)
    assert [n["note"] for n in now] == [
        TEA["note"], "The team meets on Friday", CAT["note"], "Walks at noon"]
    assert now[1]["date"] == TEAM["date"]
    routes_api.api_context_edit({"was": CAT, "note": None})
    assert CAT not in _notes(data) and len(_notes(data)) == 3


@pytest.mark.parametrize("body, status", [
    ({"was": {**TEA, "note": "Likes juice"}, "note": "x"}, 409), ({"was": TEA, "note": " "}, 400),
    ({"was": TEA}, 400), ({"note": "x"}, 400), ({"notes": []}, 400),
    ({"was": TEA, "note": 3}, 400)])
def test_an_edit_that_names_no_note_or_no_text_is_refused(data, body, status):
    with pytest.raises(HTTPException) as refused:
        routes_api.api_context_edit(body)
    assert refused.value.status_code == status
    assert _notes(data) == [TEA, TEAM, CAT]


def test_edits_at_the_same_time_all_land(data, monkeypatch):
    real = json.loads
    # a slow read: without the lock the others would start from the same list
    monkeypatch.setattr(small_stores.json, "loads", lambda t: (real(t), time.sleep(0.002))[0])
    gone = small_stores.add_todo("gone")["id"]

    def one(i):
        small_stores.apply_context_update("add", f"fact {i}")
        item = routes_api.api_todos_add({"text": f"todo {i}"})
        if i == 5:
            routes_api.api_todos_delete(gone)
        return routes_api.api_todos_edit(item["id"], {"done": i % 2 == 0})["id"]
    with ThreadPoolExecutor(8) as pool:
        ids = set(pool.map(one, range(40)))
    items = routes_api.api_todos()["items"]
    assert len(ids) == 40 and {t["id"] for t in items} == ids
    assert {t["text"] for t in items if t.get("done")} == {f"todo {i}" for i in range(0, 40, 2)}
    assert len(_notes(data)) == 43


def test_a_damaged_file_is_left_as_it_is(data):
    (data / "exec_todos.json").write_text('{"items": [{"id"')
    with pytest.raises(ValueError):
        small_stores.add_todo("x")
    assert (data / "exec_todos.json").read_text() == '{"items": [{"id"'


def test_an_edit_that_fails_halfway_writes_nothing(data):
    with pytest.raises(RuntimeError), small_stores.editing("profile", {}) as profile:
        profile["notes"].clear()
        raise RuntimeError
    assert _notes(data) == [TEA, TEAM, CAT]
