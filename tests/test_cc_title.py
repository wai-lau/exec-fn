"""The short title above a /cc conversation: when a new one is made, and what stays when it fails.

Making a title costs two model calls, so it happens every few messages, not on every load. The
sidecar that writes it is faked.
"""
import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import cc_client  # noqa: E402
import cc_title  # noqa: E402


@pytest.fixture
def writer(tmp_path, monkeypatch):
    """A sidecar that answers `writer.title` (an exception is raised) and keeps what it got."""
    monkeypatch.setattr(cc_title, "_CACHE", tmp_path / "cc_titles.json")

    class Writer:
        title, asked, cache = "first title", [], tmp_path / "cc_titles.json"
    w = Writer()
    w.asked = []

    async def generate(payload):
        w.asked.append(payload)
        if isinstance(w.title, Exception):
            raise w.title
        return {"title": w.title}
    monkeypatch.setattr(cc_client, "generate_title", generate)
    return w


def _messages(n):
    return [{"role": "user", "text": f"message {i}"} for i in range(n)]


def _title(messages, session="s1"):
    return asyncio.run(cc_title.rolling_title(session, messages))


def test_a_title_is_kept_for_four_messages_then_made_again(writer):
    assert _title(_messages(2)) == "first title"
    writer.title = "second title"
    assert _title(_messages(5)) == "first title"
    assert len(writer.asked) == 1
    assert _title(_messages(6)) == "second title"
    assert cc_title.cached_title("s1") == "second title"


@pytest.mark.parametrize("answer", [None, "", "   ", RuntimeError("busy")])
def test_a_failed_title_keeps_the_last_good_one(writer, answer):
    _title(_messages(2))
    writer.title = answer
    assert _title(_messages(9)) == "first title"
    assert _title(_messages(9), session="new") is None
    writer.title = "third title"
    assert _title(_messages(9)) == "third title"    # and tries again next time


def test_the_writer_gets_the_latest_messages_cut_short(writer):
    _title([*_messages(20), {"role": "assistant", "text": "x" * 1000}, {"text": "  "}, {}])
    sent = writer.asked[0]
    assert len(sent) == 12
    assert sent[0] == {"role": "user", "text": "message 9"}
    assert sent[-1] == {"role": "assistant", "text": "x" * 400}


def test_nothing_to_name_costs_nothing(writer):
    assert _title([]) is None and _title(_messages(3), session="") is None
    assert _title([{"role": "user", "text": " "}]) is None
    assert writer.asked == []


def test_a_long_title_is_cut_and_a_damaged_store_is_replaced(writer):
    writer.cache.write_text("{half")
    writer.title = "t" * 90
    assert _title(_messages(2)) == "t" * 60
    assert json.loads(writer.cache.read_text()) == {"s1": {"title": "t" * 60, "at": 2}}


def test_listing_conversations_never_writes_a_title(writer):
    assert cc_title.cached_title("s1") is None and cc_title.cached_title("") is None
    assert writer.asked == []
