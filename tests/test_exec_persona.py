"""Exec's turns of phrase (owner rule, 2027-01-02): one list behind chat, nudges and comments, and
each prompt gets one of them by chance; the single calls also see what Exec last said."""
import asyncio
import sys
import types
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
import chat  # noqa: E402
import exec_persona as persona  # noqa: E402
import monitor  # noqa: E402
import nudge_llm  # noqa: E402


@pytest.fixture
def asked(monkeypatch):
    """What the model is sent, with nothing sent."""
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        return types.SimpleNamespace(content=[types.SimpleNamespace(text="ok", type="text")])

    async def acreate(**kwargs):
        return create(**kwargs)

    def client(make):
        return lambda *a, **k: types.SimpleNamespace(messages=types.SimpleNamespace(create=make))
    monkeypatch.setattr(nudge_llm.anthropic, "Anthropic", client(create))
    monkeypatch.setattr(monitor.anthropic, "AsyncAnthropic", client(acreate))
    monkeypatch.setattr(nudge_llm, "_profile_text", lambda: "None.")
    monkeypatch.setattr(monitor, "_build_context", lambda: ("None.",) * 4)
    monkeypatch.setattr(monitor, "_recent_entries", lambda ts: [
        {"action": "moved", "to_col": "archives", "title": "Lamp", "ts": "2027-01-01T20:00:00"}])
    monkeypatch.setattr(persona, "_last_pick", "")
    monkeypatch.setattr(persona, "_too_nice_now", lambda: False)
    monkeypatch.setattr(persona, "_load_json", lambda name, default=None: {"messages": [
        {"role": "monitor", "content": "Too old."},
        {"role": "monitor", "content": "Packed yet?\n\n[Yes | Not yet]"},
        {"role": "user", "content": "Her own words."},
        {"role": "assistant", "content": "Oh. Good."},
        {"role": "assistant", "content": [{"type": "tool_use"}]},
        {"role": "monitor", "content": "The lamp is fixed."}]})
    return calls


def nudge(redecompose_count=0):
    nudge_llm.nudge_text_sync({"id": "c", "title": "Jam", "nudge": {
        "version": 1, "redecompose_count": redecompose_count, "active_node": "a",
        "graph": {"nodes": [{"id": "a", "label": "Tune the guitar"}]}}})


def comment():
    asyncio.run(monitor.generate_encouragement(0))


def sent(call):
    return call["messages"][-1]["content"]


def test_chat_nudges_and_comments_share_the_list(asked):
    nudge()
    comment()
    for prompt in (chat._CHAT_STATIC_PREFIX, asked[0]["system"], asked[1]["system"]):
        assert all(f"- {habit}\n" in prompt for habit in persona.HABITS)


@pytest.mark.parametrize("call", [nudge, comment])
def test_a_single_call_sees_what_exec_last_said(asked, call):
    call()
    text = sent(asked[0])
    said = text[text.index("WHAT YOU LAST SAID"):]
    assert "- Packed yet? [Yes | Not yet]\n- Oh. Good.\n- The lamp is fixed." in said
    assert "Too old." not in text and "Her own words." not in text


@pytest.mark.parametrize("call, chance, allowed", [
    (nudge, 0.1, persona._SHORT_HABITS), (comment, 0.1, persona.HABITS),
    (nudge, 0.7, persona.GAME_THINGS), (comment, 0.7, persona.GAME_THINGS)])
def test_chance_gives_one_never_twice_running(asked, monkeypatch, call, chance, allowed):
    monkeypatch.setattr(persona.random, "random", lambda: chance)
    for _ in range(40):
        call()
    given = [picked(c) for c in asked]
    assert set(given) <= set(allowed) and len(set(given)) > 2
    assert all(a != b for a, b in zip(given, given[1:]))


def picked(call):
    block = sent(call).split("TURN OF PHRASE: for this message")[1]
    return block.split("\n- ")[1].removeprefix("From the games: ")


def test_some_get_none_and_a_stuck_wai_never_gets_one(asked, monkeypatch):
    monkeypatch.setattr(persona.random, "random", lambda: 0.9)
    nudge()
    for chance in (0.1, 0.7):
        monkeypatch.setattr(persona.random, "random", lambda c=chance: c)
        nudge(redecompose_count=2)
    for call in asked:
        assert sent(call).count("TURN OF PHRASE: none this time") == 1
        assert "From the games" not in sent(call)


def test_the_first_message_ever_has_nothing_to_look_back_on(monkeypatch):
    monkeypatch.setattr(persona, "_load_json", lambda name, default=None: default)
    assert persona.said_lately() == ""


def test_the_chat_prefix_stays_the_same_every_time():
    """It is cached by its bytes, so chance belongs in the part after it."""
    assert "TURN OF PHRASE:" not in chat._CHAT_STATIC_PREFIX
    static, turn = chat._build_chat_system_prompt()
    assert static["text"] == chat._CHAT_STATIC_PREFIX
    assert turn["text"].count("TURN OF PHRASE:") == 1 and "cache_control" not in turn


# ── Caroline ─────────────────────────────────────────────────────────────────
@pytest.fixture
def days(monkeypatch, tmp_path):
    """A calendar to move, and a die that always falls right."""
    w = types.SimpleNamespace(now=datetime(2027, 1, 2, 9), roll=0.0)
    monkeypatch.setattr(persona.helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(persona, "_now_et", lambda: w.now)
    monkeypatch.setattr(persona.random, "random", lambda: w.roll)
    persona.helpers._json_cache.clear()
    yield w
    persona.helpers._json_cache.clear()


def test_too_nice_comes_by_chance_and_not_again_for_days(days):
    days.roll = 0.5
    assert persona.pick_habit() != persona.TOO_NICE
    days.roll = 0.0
    assert persona.pick_habit() == persona.TOO_NICE
    for later in (0, 1, 5):
        days.now = datetime(2027, 1, 2 + later, 23)
        persona.helpers._json_cache.clear()     # as after a restart
        assert persona.pick_habit() != persona.TOO_NICE
    days.now = datetime(2027, 1, 8, 9)
    assert persona.pick_habit() == persona.TOO_NICE


def test_a_nudge_or_a_stuck_wai_never_gets_it(days, tmp_path):
    assert persona.TOO_NICE not in (persona.pick_habit(short=True), persona.pick_habit(plain=True))
    assert not (tmp_path / "exec_caroline.json").exists()       # and it is not used up


def test_a_day_that_cannot_be_kept_is_no_day_for_it(days, monkeypatch, tmp_path):
    monkeypatch.setattr(persona.helpers, "DATA_DIR", tmp_path / "gone")
    assert persona.pick_habit() != persona.TOO_NICE


def test_every_prompt_keeps_the_caroline_rule():
    assert "say 'Caroline deleted.' immediately after" in chat._CHAT_STATIC_PREFIX
    assert persona.TOO_NICE not in chat._CHAT_STATIC_PREFIX
