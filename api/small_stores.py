"""Edits of the small JSON files several threads write: the long-term notes about Wai
(profile.json: Exec's tool, /debug, the morning run) and the scratch list (exec_todos.json: /rd,
the morning run). The board has its own lock (helpers._RD_LOCK)."""
import json
import threading
import time
from contextlib import contextmanager
from datetime import date

import helpers

_LOCK = threading.RLock()


@contextmanager
def editing(name: str, empty: dict):
    """The data of `<name>.json`, to change in place: written back, if it changed, when the block
    ends without an error. No second edit starts meanwhile, so none is lost; never hold it across
    a model or network call. A damaged file raises and stays as it is."""
    with _LOCK:
        path = helpers.DATA_DIR / f"{name}.json"
        data = json.loads(path.read_text()) if path.exists() else empty
        before = json.dumps(data)
        yield data
        if json.dumps(data) != before:
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, indent=2))
            tmp.replace(path)
            helpers._json_cache.pop(name, None)   # two writes can share one mtime (_save_rd)


# ── long-term notes ────────────────────────────────────────────────────────────
def _the_one_note(notes: list, match: str) -> tuple[list, str | None]:
    """(the notes `match` names, error). It must name ONE note: a short word sits inside many
    ("tea" in "team"), and all of them used to go. A note's whole text always names it."""
    want = match.strip().lower()
    hits = [n for n in notes if want in n["note"].lower()]
    hits = [n for n in hits if n["note"].strip().lower() == want] or hits
    texts = list(dict.fromkeys(n["note"] for n in hits))
    if not hits:
        return [], f"no note matched: {match!r}"
    if len(texts) > 1:
        shown = "; ".join(texts[:5]) + ("; ..." if len(texts) > 5 else "")
        return [], (f"{len(texts)} notes contain {match!r}, so nothing was changed. "
                    f"Give more of the one you mean: {shown}")
    return hits, None


def apply_context_update(action: str, note: str = "", match: str = "") -> dict:
    """Exec's update_context tool: add a note, or remove or replace one."""
    note, today = note.strip(), date.today().isoformat()
    with editing("profile", {"notes": []}) as ctx:
        notes = ctx.setdefault("notes", [])
        if action == "add":
            if not note:
                return {"error": "note required for add"}
            if note.lower() not in {n["note"].strip().lower() for n in notes}:
                notes.append({"date": today, "note": note})
        elif action in ("remove", "replace"):
            if not match.strip():
                return {"error": "match required for remove/replace"}
            if action == "replace" and not note:
                return {"error": "note required for replace"}
            hits, error = _the_one_note(notes, match)
            if error:
                return {"error": error}
            ctx["notes"] = notes = [n for n in notes if n not in hits]
            if action == "replace":
                notes.append({"date": today, "note": note})
        else:
            return {"error": f"unknown action: {action}"}
        return {"ok": True, "action": action, "notes_count": len(notes)}


def edit_note(was: dict, note: str | None) -> list | None:
    """/debug: put `note` in place of the note `was`, or delete it (None). Returns the notes as
    they are now, or None when `was` is no longer among them."""
    with editing("profile", {"notes": []}) as ctx:
        notes = ctx.setdefault("notes", [])
        if was not in notes:
            return None
        at = notes.index(was)
        notes[at:at + 1] = [] if note is None else [{**was, "note": note}]
        return notes


def replace_seen_notes(seen: list, notes: list) -> None:
    """The morning run: write `notes` in place of the `seen` ones the model was asked about.

    It answers for seconds, and Exec can add a note meanwhile: that one is kept, after the
    others. When the seen notes themselves changed, nothing is written and the next morning
    asks again."""
    with editing("profile", {}) as profile:
        now = profile.get("notes", [])
        if now[:len(seen)] == seen:
            profile["notes"] = notes + now[len(seen):]


# ── scratch list on /rd ────────────────────────────────────────────────────────
def add_todo(text: str) -> dict:
    with editing("exec_todos", {"items": []}) as data:
        items = data.setdefault("items", [])
        stamp = int(time.time() * 1000)
        while any(t.get("id") == f"todo-{stamp}" for t in items):
            stamp += 1
        items.append({"id": f"todo-{stamp}", "text": text})
        return items[-1]


def edit_todo(todo_id: str, text: str | None = None, done: bool | None = None) -> dict | None:
    """Change the text and/or the checkbox; None when there is no such item."""
    with editing("exec_todos", {"items": []}) as data:
        item = next((t for t in data.get("items", []) if t.get("id") == todo_id), None)
        if item is None:
            return None
        if text is not None:
            item["text"] = text
        if done:
            item["done"] = True
        elif done is not None:
            item.pop("done", None)
        return item


def drop_todos(gone) -> None:
    """Remove every item `gone(item)` is true for."""
    with editing("exec_todos", {"items": []}) as data:
        data["items"] = [t for t in data.get("items", []) if not gone(t)]
