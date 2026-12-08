"""What the prompts say about the person Exec works for.

The wording is personal, so it lives beside the calendar ids in the gcal-auth
volume, never in the repo (ARCHITECTURE.md section 5). Shape:
{"about": "<one sentence>", "about_short": "<one sentence>", "assistant": "<noun phrase>"}.
A missing or broken file, or a missing or blank key, reads as the neutral
default below, so every prompt still builds."""
import json
from pathlib import Path

OWNER_NOTE_PATH = Path("/root/.config/gcal/owner.json")

_DEFAULTS = {
    "about": "Wai uses this tool daily for executive function.",  # the chat prompt
    "about_short": "",                                            # the monitor prompt
    "assistant": "planning assistant",                            # the nudge prompts
}


def _owner_note() -> dict:
    try:
        note = json.loads(OWNER_NOTE_PATH.read_text())
    except (OSError, ValueError):
        return {}
    return note if isinstance(note, dict) else {}


def owner_text(key: str) -> str:
    """The private wording for `key`, or its neutral default."""
    value = _owner_note().get(key)
    return value if isinstance(value, str) and value.strip() else _DEFAULTS[key]


def identity_line(key: str) -> str:
    """Exec's opening identity line, ending with the owner sentence for `key`
    when there is one."""
    about = owner_text(key)
    line = "Your name is Exec. You are Wai's personal AI planning assistant."
    return f"{line} {about}\n" if about else f"{line}\n"
