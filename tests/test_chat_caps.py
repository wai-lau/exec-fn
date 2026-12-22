"""How much text one guest request can send to the paid model, through both chat routes."""
import os
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

import auth  # noqa: E402
from mtg import routes as mtg  # noqa: E402
from tarot import routes as tarot  # noqa: E402

BIG = "x" * 1_000_000


@pytest.fixture(params=["/api/mtg/chat", "/api/tarot/chat"])
def chat(request, tmp_path, monkeypatch):
    """Post a body to the route; returns (status, the messages the model would have got)."""
    got = []

    async def fake_model(messages, *_system):
        got.extend(messages)
        yield 'data: {"type": "done"}\n\n'
    monkeypatch.setattr(mtg, "stream_chat", fake_model)
    monkeypatch.setattr(tarot, "stream_chat", fake_model)
    monkeypatch.setattr(mtg, "_SESSIONS_DIR", tmp_path / "sessions")
    app = FastAPI()
    app.include_router(mtg.router)
    app.include_router(tarot.router)

    def post(messages, **body):
        got.clear()
        headers = {"x-ratelimit-exempt": auth.RATE_EXEMPT_TOKEN}
        r = TestClient(app).post(request.param, headers=headers,
                                 json={"messages": messages, **body})
        return r.status_code, list(got)
    return post


def _chars(messages):
    return sum(len(m["content"]) if isinstance(m["content"], str)
               else sum(len(b["text"]) for b in m["content"]) for m in messages)


@pytest.mark.parametrize("content", [
    BIG,
    [{"type": "text", "text": BIG}],
    [{"type": "text", "text": "x" * 3000}] * 300,  # many blocks, each under the cap
], ids=["string", "one block", "many blocks"])
def test_one_message_is_clamped(chat, content):
    status, sent = chat([{"role": "user", "content": content}])
    assert status == 200 and _chars(sent) == 4000


def test_only_the_newest_messages_are_sent(chat):
    msgs = [{"role": "user", "content": f"m{i}"} for i in range(500)]
    _, sent = chat(msgs)
    assert [m["content"] for m in sent] == [f"m{i}" for i in range(440, 500)]


def test_a_long_alternating_chat_starts_with_the_user(chat):
    msgs = [{"role": "assistant" if i % 2 else "user", "content": f"m{i}"} for i in range(61)]
    _, sent = chat(msgs)
    assert sent[0] == {"role": "user", "content": "m2"} and sent[-1] == msgs[-1]


def test_blocks_the_chats_do_not_use_are_dropped(chat):
    image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": BIG}}
    _, sent = chat([
        {"role": "user", "content": [image]},
        {"role": "user", "content": [image, {"type": "text", "text": "hi", "extra": BIG}]},
        {"role": "user", "content": {"not": "content"}},
    ])
    assert sent == [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]


def test_an_ordinary_history_is_untouched(chat):
    msgs = [{"role": "user", "content": "one"}, {"role": "assistant", "content": "two"},
            {"role": "user", "content": "three"}]
    assert chat(msgs) == (200, msgs)


def _post(router, path, body):
    app = FastAPI()
    app.include_router(router)
    return TestClient(app).post(path, json=body).status_code


@pytest.mark.parametrize("spread", [
    {"revealed": [{"position": "past", "card_id": "major_00", "name": BIG}]},
    {"revealed": [{"position": BIG, "card_id": "major_00"}]},
    {"revealed": [{"position": "past", "card_id": "major_00"}] * 1000},
    {"face_down_positions": [BIG]},
    {"face_down_positions": ["past"] * 1000},
    {"significator": {"card_id": BIG}},
    {"significator": {"card_id": "cups_king", "name": BIG}},
])
def test_oversized_spread_fields_are_refused(spread, monkeypatch):
    async def no_model(*_a):
        yield 'data: {"type": "done"}\n\n'
    monkeypatch.setattr(tarot, "stream_chat", no_model)
    body = {"messages": [{"role": "user", "content": "hi"}], "spread": {"type": "three", **spread}}
    assert _post(tarot.router, "/api/tarot/chat", body) == 422


def test_an_oversized_session_id_is_refused(tmp_path, monkeypatch):
    async def no_model(*_a):
        yield 'data: {"type": "done"}\n\n'
    monkeypatch.setattr(mtg, "stream_chat", no_model)
    monkeypatch.setattr(mtg, "_SESSIONS_DIR", tmp_path)
    assert _post(mtg.router, "/api/mtg/chat", {"messages": [], "session_id": "a" * 65}) == 422
