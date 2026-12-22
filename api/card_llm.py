"""Card-creation LLM helper: parse a natural-language due date into ISO. Used by
`POST /api/parse_date` — kept out of chat.py because it's a one-shot card utility,
not part of the exec-chat conversation."""
from datetime import datetime

from helpers import ET


def parse_date_natural(text: str, size: str | None = None, estimated_minutes: int | None = None) -> str | None:
    import anthropic
    now = datetime.now(ET)
    today = now.strftime("%Y-%m-%d %H:%M")
    duration_hint = ""
    if estimated_minutes:
        duration_hint = f" The task takes ~{estimated_minutes} minutes."
    # The card dialog's save waits on this; the SDK's default read timeout is 10 minutes.
    client = anthropic.Anthropic(timeout=20)
    msg = client.messages.create(
        model="claude-haiku-4-5",
        max_tokens=64,
        system=(
            f"Now is {today} ET.{duration_hint} "
            "Parse the due date from user input. "
            "All dates MUST be in the future (after today). If a relative term like 'this weekend' or 'Monday' refers to a date already passed, use the NEXT occurrence. "
            "Reply with ONLY one ISO 8601 string: the due date/datetime. "
            "Use YYYY-MM-DD or YYYY-MM-DDTHH:MM format. Reply 'null' if not applicable."
        ),
        messages=[{"role": "user", "content": text}],
    )
    import re as _re
    _iso_pat = _re.compile(r'^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?$')

    def _valid(s: str) -> str | None:
        s = s.strip()
        return s if s and s != "null" and _iso_pat.match(s) else None

    try:
        lines = msg.content[0].text.strip().splitlines()
    except (IndexError, AttributeError):
        return None
    due = _valid(lines[0]) if lines else None
    return due
