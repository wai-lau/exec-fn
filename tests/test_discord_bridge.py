"""Exec on Discord (api/discord_bot.py): who it answers, and what a message looks like there."""
import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

discord = pytest.importorskip("discord")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
os.environ.setdefault("API_KEY", "test")
import discord_bot  # noqa: E402

OWNER = 7


class Chat(discord.DMChannel):
    """A direct message that keeps what is sent to it."""
    __slots__ = ("sent",)

    def __init__(self):
        self.sent = []

    async def send(self, text):
        self.sent.append(text)

    def typing(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class Room:
    """A server channel: the same, but not a direct message."""
    def __init__(self):
        self.sent = []
    send, typing = Chat.send, Chat.typing
    __aenter__, __aexit__ = Chat.__aenter__, Chat.__aexit__


@pytest.fixture
def asked(monkeypatch):
    """What reached Exec."""
    texts = []

    async def reply(text):
        texts.append(text)
        if text == "break":
            raise RuntimeError("no model")
        return "fine"
    monkeypatch.setattr(discord_bot, "exec_reply", reply)
    return texts


def _dm(channel, text="hi", author=OWNER, bot=False):
    message = SimpleNamespace(content=text, channel=channel,
                              author=SimpleNamespace(id=author, bot=bot))
    asyncio.run(discord_bot._handle_dm(OWNER, message))
    return channel.sent


def test_the_owner_gets_an_answer(asked):
    assert _dm(Chat()) == ["fine"] and asked == ["hi"]


def test_nobody_else_reaches_exec(asked):
    assert _dm(Chat(), author=8) == []
    assert _dm(Chat(), bot=True) == []
    assert _dm(Room()) == []
    assert asked == []


def test_a_failed_turn_says_so(asked):
    assert _dm(Chat(), "break") == ["[exec error: no model]"]


def test_a_long_answer_is_split_and_loses_nothing():
    chat, text = Chat(), "x" * 4000 + "end"
    asyncio.run(discord_bot._send_chunked(chat, text))
    assert [len(t) for t in chat.sent] == [2000, 2000, 3] and "".join(chat.sent) == text
    asyncio.run(discord_bot._send_chunked(chat, "Done yet?\n[card=card-1 | Got it]"))
    assert chat.sent[-1] == "Done yet?\n[Got it]"


@pytest.mark.parametrize("text, shown", [
    ("Done yet?\n[card=card-1 | Got it | Not yet]", "Done yet?\n[Got it | Not yet]"),
    ("Done yet?\n**[Got it | card=card-1]**", "Done yet?\n**[Got it]**"),
    ("Done yet?\n[card=card-1]", "Done yet?"),
    ("Done yet?\n[Got it | Not yet]", "Done yet?\n[Got it | Not yet]"),
    ("[card=card-1] is only words here", "[card=card-1] is only words here"),
    ("", ""),
])
def test_the_card_id_behind_the_buttons_is_not_shown(text, shown):
    assert discord_bot.strip_card_cell(text) == shown


def test_nudges_go_out_and_one_failed_message_does_not_stop_the_next():
    sent = []

    class Phone:
        async def send(self, text):
            if text == "lost":
                raise OSError("offline")
            sent.append(text)

    class Client:
        async def wait_until_ready(self):
            pass

        async def fetch_user(self, uid):
            assert uid == OWNER
            return Phone()

    async def run():
        queue = asyncio.Queue()
        for payload in ({"thinking": True}, {"comment": "lost"}, {"comment": "Stand up."}):
            queue.put_nowait(payload)
        drain = asyncio.create_task(discord_bot._drain_outbound(Client(), OWNER, queue))
        while not sent and not drain.done():
            await asyncio.sleep(0)
        drain.cancel()
    asyncio.run(asyncio.wait_for(run(), 5))
    assert sent == ["Stand up."]


@pytest.mark.parametrize("missing", ["DISCORD_BOT_TOKEN", "DISCORD_USER_ID"])
def test_without_its_settings_it_stays_off(monkeypatch, missing):
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "made-up")
    monkeypatch.setenv("DISCORD_USER_ID", str(OWNER))
    monkeypatch.delenv(missing)
    monkeypatch.setattr(discord, "Client", lambda **kw: pytest.fail("it tried to connect"))
    asyncio.run(discord_bot._run_discord_bot())
