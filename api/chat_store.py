"""Exec-chat persistence — the chat.json store, split out of chat.py.

chat.json is ONE chronological stream (conversation + monitor lines) sorted by a
server-side `ts`. This module owns reading it (`get_chat`), writing conversation
turns (`_save_chat`), appending monitor comments (`append_monitor_comment`), and
flattening the stored history into an API-safe message list
(`sanitize_history_for_api`). Kept separate from chat.py's prompt/tool builders
so neither file crosses the 500-line cap.
"""

import json
import threading
from datetime import datetime, timezone

from helpers import DATA_DIR, _read_json_or_set_aside

# Held around every read or rewrite of chat.json: the event loop, the Discord
# bridge's worker threads and the sync routes all reach it.
_CHAT_LOCK = threading.RLock()


def _read_chat() -> dict:
    """chat.json, or an empty chat when it is missing or damaged (set aside)."""
    with _CHAT_LOCK:
        chat = _read_json_or_set_aside(DATA_DIR / "chat.json", {})
    return {"messages": [], "stage": "planning", **chat}


def _write_chat(chat: dict) -> None:
    """Atomic replace: a crash mid-write must not leave a truncated chat.json."""
    p = DATA_DIR / "chat.json"
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(chat, indent=2))
    tmp.replace(p)


def assistant_content_blocks(final) -> list:
    """An API message's text + tool_use blocks in storable dict form. Shared by
    both Exec send paths (web SSE + Discord) so a follow-up turn's tool_use is
    kept, not flattened away — dropping it made Exec announce an action it never
    performed."""
    return [
        {"type": "text", "text": b.text} if b.type == "text"
        else {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input}
        for b in final.content if b.type in ("text", "tool_use")
    ]


def _msg_text_key(m: dict) -> tuple | None:
    """Canonical (role, text) identity for ts-matching a stored/incoming
    message, or None if it carries no matchable text. A tool_use/tool_result
    block set has no text and is never round-tripped by the frontend (it only
    ever echoes back a flattened {role, content:<string>} per turn), so those
    always come back None and inherit their turn's ts (see `_save_chat`)."""
    content = m.get("content")
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        text = "".join(
            b.get("text", "") for b in content
            if isinstance(b, dict) and b.get("type") == "text"
        )
    else:
        return None
    return (m.get("role"), text) if text else None


def sanitize_history_for_api(messages: list) -> list:
    """Flatten a stored/round-tripped conversation to a text-only, role-alternating
    message list safe to send to the Anthropic API.

    Prior-turn `tool_use`/`tool_result` blocks carry no value for the next turn
    (the effect is already on the board and stated in the follow-up text), and the
    chronological ts-merge in `_save_chat` can split a tool_use from its
    tool_result — an orphaned tool_use makes the API 400 ("tool_use ids were found
    without tool_result blocks immediately after"). So strip every tool block,
    keep the text, drop monitor/empty entries, and merge consecutive same-role
    messages (dropping a tool_result can leave two users adjacent). Callers append
    the fresh, correctly-paired tool round AFTER this — only history is flattened.
    """
    cleaned: list = []
    for m in messages:
        role = m.get("role")
        if role not in ("user", "assistant"):
            continue
        content = m.get("content")
        if isinstance(content, list):
            text = "\n".join(
                b.get("text", "") for b in content
                if isinstance(b, dict) and b.get("type") == "text" and b.get("text")
            )
        else:
            text = content or ""
        if not text.strip():
            continue
        if cleaned and cleaned[-1]["role"] == role:
            cleaned[-1]["content"] += "\n\n" + text
        else:
            cleaned.append({"role": role, "content": text})
    return cleaned


def _save_chat(messages: list, stage: str):
    with _CHAT_LOCK:
        _write_chat(_merged_chat(_read_chat()["messages"], messages, stage))


def _merged_chat(existing_msgs: list, messages: list, stage: str) -> dict:
    now = datetime.now(timezone.utc).isoformat()

    # Stamp each conversation message with a `ts`, matched by (role, text)
    # rather than list position. Position-based matching is unsafe: the
    # frontend only ever tracks ONE flattened {role, content:<string>} entry
    # per turn, while a turn that fires a tool call saves 3-4 structured
    # entries here (assistant tool_use, user tool_result, assistant
    # follow-up) — so the two lists' lengths diverge the moment a tool runs,
    # and index i silently stops meaning "the same message" on both sides (a
    # later, genuinely new message then inherits a stale ts left over from an
    # earlier turn's extra entries). A text-content match survives the
    # frontend's string-vs-block-list round-trip and recovers the true ts.
    existing_convo = [m for m in existing_msgs if m.get("role") != "monitor"]
    ts_queue: dict[tuple, list] = {}
    for m in existing_convo:
        key = _msg_text_key(m)
        if key:
            ts_queue.setdefault(key, []).append(m.get("ts"))

    # A tool_use/tool_result-only message has no text key → it must INHERIT the
    # preceding message's ts (it belongs to that same turn), never a fresh `now`.
    # Otherwise the chronological sort below floats it away from its partner and
    # orphans the tool_use, which the Anthropic API rejects on the next re-send.
    stamped = []
    prev_ts = None
    for m in messages:
        key = _msg_text_key(m)
        bucket = ts_queue.get(key) if key else None
        if bucket:
            ts = bucket.pop(0)
        elif key is None and prev_ts is not None:
            ts = prev_ts
        else:
            ts = now
        stamped.append({**m, "ts": ts})
        prev_ts = ts

    # Preserve monitor comments (each keeps its own ts); dedup any that somehow
    # rode in on the incoming conversation.
    incoming_monitor_contents = {
        m.get("content") for m in messages if m.get("role") == "monitor"
    }
    monitor_msgs = [
        m for m in existing_msgs
        if m.get("role") == "monitor" and m.get("content") not in incoming_monitor_contents
    ]
    for m in monitor_msgs:
        m.setdefault("ts", now)

    # Merge conversation + monitor into one chronological stream. Stable sort
    # keeps a turn's assistant/tool_result/follow-up (same ts) in order.
    merged = sorted(stamped + monitor_msgs, key=lambda m: m.get("ts") or "")
    return {
        "messages": merged,
        "stage": stage,
        "updated_at": now,
    }


def append_monitor_comment(comment: str, card_id: str | None = None):
    """Append a monitor/nudge line.

    A NUDGE is about one card, so it carries that card's id; a monitor comment
    reads the whole board and carries none. The id is what lets the panel offer
    the card's own done/exile actions under the nudge — without it the buttons
    would have nothing to act on. Monitor messages are preserved whole by
    _save_chat and dropped entirely by sanitize_history_for_api, so the extra
    key never reaches the API.
    """
    now = datetime.now(timezone.utc).isoformat()
    msg = {"role": "monitor", "content": comment, "ts": now}
    if card_id:
        msg["card_id"] = card_id
    with _CHAT_LOCK:
        data = _read_chat()
        data["messages"].append(msg)
        # Keep the stored stream chronological so the frontend renders it merged.
        data["messages"].sort(key=lambda m: m.get("ts") or "")
        data["updated_at"] = now
        _write_chat(data)


def get_chat() -> dict:
    return _read_chat()
