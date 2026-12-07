"""The reader's turn on the server (tarot/agent.py): a failed turn is an ERROR
event, never reader text, and a round that fails before saying anything is
retried. No network: anthropic.AsyncAnthropic is replaced by a fake whose
streams follow a script."""
import asyncio
import json
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

from tarot import agent  # noqa: E402


class _Final:
    def __init__(self, text):
        self.content = [types.SimpleNamespace(type="text", text=text)]


class _Stream:
    """One round: yields `chunks`, then raises `fail` if given."""

    def __init__(self, chunks, fail=None):
        self.chunks, self.fail = chunks, fail

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    @property
    def text_stream(self):
        async def gen():
            for c in self.chunks:
                yield c
            if self.fail:
                raise self.fail
        return gen()

    async def get_final_message(self):
        return _Final("".join(self.chunks))


def _fake_client(monkeypatch, rounds):
    calls = []

    class _Messages:
        def stream(self, **kw):
            calls.append(kw)
            return rounds[len(calls) - 1]

    class _Client:
        def __init__(self, *a, **k):
            self.messages = _Messages()

    import anthropic
    monkeypatch.setattr(anthropic, "AsyncAnthropic", _Client)
    monkeypatch.setattr(agent, "_RETRY_BACKOFF_S", (0, 0))
    return calls


def _events(gen):
    async def collect():
        return [json.loads(x[6:]) async for x in gen]
    return asyncio.run(collect())


def test_overload_before_any_text_is_retried(monkeypatch):
    calls = _fake_client(monkeypatch, [
        _Stream([], RuntimeError("Overloaded")),
        _Stream(["The cards ", "stir."]),
    ])
    ev = _events(agent.stream_chat([{"role": "user", "content": "hi"}], "sys"))
    assert len(calls) == 2
    assert [e["delta"] for e in ev if e["type"] == "text"] == ["The cards ", "stir."]
    assert ev[-1] == {"type": "done"}


def test_error_after_text_is_an_error_event_not_prose(monkeypatch):
    calls = _fake_client(monkeypatch, [_Stream(["Half a "], RuntimeError("Overloaded"))])
    ev = _events(agent.stream_chat([{"role": "user", "content": "hi"}], "sys"))
    assert len(calls) == 1                       # text was shown: no retry
    assert ev[-1] == {"type": "error", "detail": "Overloaded"}
    assert not any("error" in e.get("delta", "") for e in ev)


def test_gives_up_after_three_attempts(monkeypatch):
    calls = _fake_client(monkeypatch, [_Stream([], RuntimeError("Overloaded"))] * 3)
    ev = _events(agent.stream_chat([{"role": "user", "content": "hi"}], "sys"))
    assert len(calls) == 3
    assert ev == [{"type": "error", "detail": "Overloaded"}]


@pytest.mark.parametrize("body,expect", [
    ({"error": {"message": "Overloaded"}}, "Overloaded"),
    (None, "boom"),
])
def test_short_error(body, expect):
    e = RuntimeError("boom")
    e.body = body
    assert agent._short_error(e) == expect
