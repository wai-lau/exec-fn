"""The stored Exec chat: its order over time, and what of it goes back to the model.

Discord and `/api/chat` send the whole history on every turn, so one leftover tool call in it
makes the API refuse the turn."""
import json
import os
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _name in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_name, "test")

import chat_store  # noqa: E402
import helpers  # noqa: E402
import nudge  # noqa: E402
import routes_chat  # noqa: E402

CALL = {"type": "tool_use", "id": "t1", "name": "add_card", "input": {"title": "tea"}}
RESULT = {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}
EARLY, NOON, LATE = (f"2026-01-01T{hour}:00:00+00:00" for hour in ("08", "12", "20"))


def _text(text):
    return {"type": "text", "text": text}


def _said(role, content, **more):
    return {"role": role, "content": content, **more}


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    for module in (helpers, chat_store, routes_chat):
        monkeypatch.setattr(module, "DATA_DIR", tmp_path)
    helpers._json_cache.clear()
    yield tmp_path
    helpers._json_cache.clear()


def _store(data_dir, *messages):
    (data_dir / "chat.json").write_text(json.dumps({"messages": messages}))


# What goes back to the model

def test_the_model_gets_words_only_and_the_two_sides_take_turns():
    history = [
        _said("user", "add tea", ts=EARLY),
        _said("monitor", "tea is due", ts=EARLY, card_id="c1"),
        _said("assistant", [_text("on it"), CALL, {"type": "other", "text": "x"}], ts=EARLY),
        _said("user", [RESULT], ts=EARLY),
        _said("assistant", [_text("added"), _text("tea")], ts=EARLY),
        _said("user", "  "),
        _said("user", None),
        _said("user", "thanks"),
        _said("user", "and milk"),
    ]
    before = json.dumps(history)
    assert chat_store.sanitize_history_for_api(history) == [
        _said("user", "add tea"),
        _said("assistant", "on it\n\nadded\ntea"),
        _said("user", "thanks\n\nand milk"),
    ]
    assert json.dumps(history) == before


# What is stored, in which order

def test_a_message_keeps_its_time_when_the_page_sends_it_back_as_plain_words(data_dir):
    """The page keeps one line per turn where the store may hold four, so place says nothing."""
    _store(data_dir,
           _said("user", "add tea", ts=EARLY),
           _said("assistant", [CALL], ts=EARLY),
           _said("user", [RESULT], ts=EARLY),
           _said("assistant", [_text("added")], ts=NOON))
    chat_store._save_chat(
        [_said("user", "add tea"), _said("assistant", "added"), _said("user", "thanks")],
        "planning")
    first, second, third = chat_store.get_chat()["messages"]
    assert (first["ts"], second["ts"]) == (EARLY, NOON)
    assert third["ts"] > LATE


def test_the_same_words_said_twice_keep_both_times(data_dir):
    _store(data_dir, _said("user", "ok", ts=EARLY), _said("assistant", "ok", ts=NOON),
           _said("user", "ok", ts=LATE))
    chat_store._save_chat(
        [_said("user", "ok"), _said("assistant", "ok"), _said("user", "ok")], "planning")
    assert [m["ts"] for m in chat_store.get_chat()["messages"]] == [EARLY, NOON, LATE]
    chat_store._save_chat([_said("assistant", "ok")], "planning")       # told apart by who said it
    assert [m["ts"] for m in chat_store.get_chat()["messages"]] == [NOON]


def test_a_tool_call_stays_next_to_its_result(data_dir):
    """A nudge that came later must not land between the two."""
    _store(data_dir, _said("user", "add tea", ts=EARLY), _said("monitor", "tea is due", ts=NOON))
    chat_store._save_chat(
        [_said("user", "add tea"), _said("assistant", [CALL]), _said("user", [RESULT]),
         _said("assistant", [_text("added")])], "planning")
    assert [m["content"] for m in chat_store.get_chat()["messages"]] == [
        "add tea", [CALL], [RESULT], "tea is due", [_text("added")]]


def test_nudges_survive_a_turn_once_and_keep_their_card(data_dir):
    _store(data_dir, _said("user", "hi", ts=LATE), _said("monitor", "tea is due", ts=EARLY),
           _said("monitor", "milk is due", ts=NOON, card_id="c1"))
    chat_store._save_chat([_said("monitor", "tea is due"), _said("user", "hi")], "review")
    chat = chat_store.get_chat()
    assert chat["stage"] == "review"
    assert sorted(m["content"] for m in chat["messages"]) == ["hi", "milk is due", "tea is due"]
    assert chat["messages"][0] == _said("monitor", "milk is due", ts=NOON, card_id="c1")


def test_a_nudge_is_stored_in_its_place_in_time_with_its_card(data_dir):
    _store(data_dir, _said("user", "from tomorrow", ts="2999-01-01"), _said("user", "hi", ts=EARLY))
    chat_store.append_monitor_comment("milk is due", card_id="c1")
    chat_store.append_monitor_comment("quiet day")
    old, nudged, comment, future = chat_store.get_chat()["messages"]
    assert (old["content"], future["content"]) == ("hi", "from tomorrow")
    assert nudged == _said("monitor", "milk is due", ts=nudged["ts"], card_id="c1")
    assert comment["content"] == "quiet day" and "card_id" not in comment


# The route

@pytest.fixture
def site(data_dir, monkeypatch):
    """The model is a stand-in: `site.asked` is the history it was given."""
    async def run_turn(_client, history, stage):
        site.asked.append((history, stage, len(replied)))
        yield {"type": "text", "delta": "add"}
        yield {"type": "text", "delta": "ed"}
        yield {"type": "final", "messages": [*history, _said("assistant", [_text("added")])]}

    replied = []
    monkeypatch.setattr(routes_chat, "run_turn", run_turn)
    monkeypatch.setattr(routes_chat.anthropic, "AsyncAnthropic", lambda: None)
    monkeypatch.setattr(nudge, "clear_awaiting_focused", lambda: replied.append(1))
    app = FastAPI()
    app.include_router(routes_chat.router)
    site = TestClient(app)
    site.asked = []
    return site


def test_a_turn_is_streamed_and_then_stored(site):
    sent = [_said("user", "add tea", ts=EARLY), _said("assistant", [CALL]), _said("user", "now")]
    reply = site.post("/api/chat", json={"messages": sent, "stage": "review"})
    frames = [json.loads(line.removeprefix("data: ")) for line in reply.text.split("\n\n") if line]
    assert frames == [{"type": "text", "delta": "add"}, {"type": "text", "delta": "ed"},
                      {"type": "done", "next_stage": "review"}]
    # The open nudge counts as answered before the model reads the board.
    assert site.asked == [([_said("user", "add tea\n\nnow")], "review", 1)]
    chat = site.get("/api/chat").json()
    assert [m["content"] for m in chat["messages"]] == ["add tea\n\nnow", [_text("added")]]


def test_clearing_the_chat_empties_it_and_can_be_done_twice(site, data_dir):
    _store(data_dir, _said("user", "hi", ts=EARLY))
    for _ in range(2):
        assert site.delete("/api/chat").json() == {"ok": True}
        assert site.get("/api/chat").json()["messages"] == []
