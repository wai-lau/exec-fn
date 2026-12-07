"""A just-turned Major is looked up before the model's turn (tarot/prefetch.py),
as a finished tool round the model reads exactly as if it had made the call."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

from tarot import prefetch  # noqa: E402


def _turned(text):
    return [{"role": "assistant", "content": "Turn it."}, {"role": "user", "content": text}]


def test_a_turned_major_is_found():
    assert prefetch.turned_major(_turned("[turned **Obstacle**: The High Priestess, upright]")) \
        == "the_high_priestess"
    assert prefetch.turned_major(_turned("[turned **Past**: Wheel of Fortune, reversed]")) \
        == "wheel_of_fortune"


def test_minors_and_other_messages_are_not():
    assert prefetch.turned_major(_turned("[turned **Past**: Seven of Cups, reversed]")) is None
    assert prefetch.turned_major(_turned("the high priestess")) is None
    assert prefetch.turned_major([]) is None


def test_the_lookup_is_a_finished_tool_round():
    msgs = _turned("[turned **Present**: The Tower, upright]")
    out, evt = prefetch.with_lookup(msgs, "the_tower")
    use, result = out[-2], out[-1]
    assert use["role"] == "assistant" and use["content"][0]["type"] == "tool_use"
    assert use["content"][0]["input"] == {"card_id": "the_tower"}
    assert result["role"] == "user"
    assert result["content"][0]["tool_use_id"] == use["content"][0]["id"]
    assert json.loads(result["content"][0]["content"]).get("count", 0) > 0
    assert json.loads(evt[6:])["name"] == "lookup_card_meaning"
    assert out[:2] == msgs
