"""Look up a just-turned Major BEFORE the model's turn, not during it.

The prompt has the reader call `lookup_card_meaning` for every Major it reads,
so every Major card turn was two model rounds: a line of prose, the tool call,
then a second round (a fresh time-to-first-token) for the reading itself. With
the voice starting on the first sentence (tarot-stream.js), that second round
was a gap in the middle of the reader's speech.

When the newest message is the page's `[turned **Pos**: Name, orientation]`
marker for a Major, the server makes that same call itself and appends it to
the conversation exactly as the model would have made it -- an assistant
`tool_use`, then its `tool_result` -- so the model's one round starts from the
chapter. Nothing about the prompt changes: as far as the model can tell, it
already called the tool.
"""
import json
import re

from tarot.cards import CARDS
from tarot.lookup import lookup_card_meaning

_TURNED = re.compile(r"^\[turned \*\*[^*]+\*\*: (?P<name>.+), (?:upright|reversed)\]$")
_MAJOR_BY_NAME = {c["name"].lower(): c["id"] for c in CARDS if c["arcana"] == "major"}


def turned_major(messages: list) -> str | None:
    """The card_id of the Major the querent just turned, or None."""
    if not messages:
        return None
    last = messages[-1]
    content = last.get("content") if isinstance(last, dict) else None
    if last.get("role") != "user" or not isinstance(content, str):
        return None
    m = _TURNED.match(content.strip())
    return _MAJOR_BY_NAME.get(m["name"].strip().lower()) if m else None


def with_lookup(messages: list, card_id: str) -> tuple[list, str]:
    """`messages` plus the lookup as a finished tool round, and the SSE event
    the page shows for it (the same `tool_call` agent.stream_chat sends)."""
    result = lookup_card_meaning(card_id)
    tool_id = f"toolu_prefetch_{card_id}"
    out = list(messages) + [
        {"role": "assistant", "content": [
            {"type": "tool_use", "id": tool_id, "name": "lookup_card_meaning",
             "input": {"card_id": card_id}}]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tool_id, "content": json.dumps(result)}]},
    ]
    evt = json.dumps({"type": "tool_call", "name": "lookup_card_meaning",
                      "count": result.get("count", 0), "input": {"card_id": card_id}})
    return out, f"data: {evt}\n\n"
