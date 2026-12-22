"""chat.json: atomic writes, a damaged file, and a nudge that cannot be stored."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import chat_store  # noqa: E402
import helpers  # noqa: E402
import nudge  # noqa: E402
import nudge_deadlines  # noqa: E402
import nudge_loop  # noqa: E402

DAMAGED = '{"messages": [{"role": "monitor", "cont'


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(chat_store, "DATA_DIR", tmp_path)
    helpers._json_cache.clear()
    yield tmp_path
    helpers._json_cache.clear()


def _stored(data_dir) -> list:
    return [m["content"] for m in json.loads((data_dir / "chat.json").read_text())["messages"]]


def test_damaged_chat_is_set_aside_and_reads_as_empty(data_dir):
    (data_dir / "chat.json").write_text(DAMAGED)
    assert chat_store.get_chat() == {"messages": [], "stage": "planning"}
    [aside] = data_dir.glob("chat.json.unreadable-*")
    assert aside.read_text() == DAMAGED


@pytest.mark.parametrize("write", [
    lambda: chat_store.append_monitor_comment("hi"),
    lambda: chat_store._save_chat([{"role": "user", "content": "hi"}], "planning"),
])
def test_both_writers_get_past_a_damaged_chat(data_dir, write):
    (data_dir / "chat.json").write_text(DAMAGED)
    write()
    assert _stored(data_dir) == ["hi"]


@pytest.mark.parametrize("write", [
    lambda: chat_store.append_monitor_comment("second"),
    lambda: chat_store._save_chat([{"role": "user", "content": "second"}], "planning"),
])
def test_a_write_that_dies_leaves_the_old_chat(data_dir, monkeypatch, write):
    chat_store.append_monitor_comment("first")
    real = Path.write_text

    def dies_midway(self, text, *a, **kw):
        real(self, text[:20])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", dies_midway)
    with pytest.raises(OSError):
        write()
    monkeypatch.undo()
    assert _stored(data_dir) == ["first"]


def test_nudge_reaches_the_page_when_it_cannot_be_stored(data_dir, monkeypatch):
    state = {**nudge.default_nudge_state(), "active_node": "n1", "graph": {
        "nodes": [{"id": "n1", "label": "a", "done": False}], "edges": []}}
    card = {"id": "c1", "title": "t", "column": "hq", "nudge": state}
    (data_dir / "rd.json").write_text(json.dumps({"columns": [], "cards": [card]}))
    pushed = []

    async def push(payload):
        pushed.append(payload)

    def unwritable(*_a, **_kw):
        raise OSError("disk full")

    monkeypatch.setattr(nudge_loop, "push_to_monitor", push)
    monkeypatch.setattr(nudge_loop, "append_monitor_comment", unwritable)
    monkeypatch.setattr(nudge, "_eligible", lambda *_a: True)
    monkeypatch.setattr(nudge_deadlines, "compute_deadlines", lambda _c: False)
    monkeypatch.setattr(nudge_loop._nllm, "nudge_text_sync", lambda _c: "Done yet?")
    assert asyncio.run(nudge_loop._fire_nudge("c1")) is True
    assert {"comment": "Done yet?", "card_id": "c1"} in pushed
