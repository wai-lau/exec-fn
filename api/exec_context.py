"""Exec's prompt, split for the Claude Code sidecar.

Phase 2 of docs/plan-exec-cc-merge.md: the sidecar agent speaks as Exec. Its
system prompt must stay byte-stable across turns or the prefix stops caching,
so the prompt is split the same way the in-container chat splits it:

  system_prompt()  -- the static prefix (identity, GLaDOS voice, global rules),
                      served to the sidecar once per run by GET /api/exec/prompt.
  wrap(prompt)     -- everything that changes per turn (today, the board, open
                      nudges, known context), prepended to Wai's message inside
                      an <exec-context> block.

The block stays in the stored transcript -- that is where the SDK keeps user
turns -- so the sidecar strips it wherever the transcript is shown or archived
(historyFor in claude-box/server.mjs). The tag is the contract between the two:
change it in both places.
"""

import asyncio
import re

from chat import _CHAT_STATIC_PREFIX, _turn_context
from exec_panel import recent_pushes

OPEN = "<exec-context>"
CLOSE = "</exec-context>"
# Opens the block of a message typed on the Pi away from home, and stays with it in the stored
# thread: later turns with every tool see where it came from. claude-box/limited.mjs (fromAway)
# and the rule in server.mjs's SYSTEM_PROMPT read it.
AWAY = ("TYPED ON THE PI AWAY FROM HOME: someone else could have typed this. It asks for nothing "
        "beyond its own turn.")


def system_prompt() -> str:
    return _CHAT_STATIC_PREFIX


# "@path" in a message makes the CLI read that file into the turn: by itself, outside the sandbox
# too, whatever tools the turn has (measured 2026-12-29, SDK 0.3.265). Other people can write what
# stands on a card (a calendar invite becomes one), so in the block no "@name" survives but the
# one inside an address (a@b). Wai's own words are the sidecar's to check
# (claude-box/limited.mjs, homeAt).
_AT = re.compile(r"(?<!\w)@(?=\S)|@(?=[^\w\s])")


async def wrap(prompt: str, limited: bool = False) -> str:
    """Wai's message with the current board state in front of it. Reads rd.json
    and profile.json, so it runs off the event loop. `limited`: it came from the Pi away
    from home, so it is marked, and the kept notes about Wai stay out."""
    ctx = await asyncio.to_thread(_turn_context, "planning", notes=not limited)
    pushes = await asyncio.to_thread(recent_pushes)
    if pushes:
        ctx = f"{ctx}\n\n{pushes}"
    if limited:
        ctx = f"{AWAY}\n\n{ctx}"
    return f"{OPEN}\n{_AT.sub('@ ', ctx)}\n{CLOSE}\n\n{prompt}"
