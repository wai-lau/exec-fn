
from datetime import date

from card_schedule import _RESCHED_GUARD_MSG, apply_schedule, nudge_resched_blocked
from helpers import (
    _load_rd, _save_rd, _find_card, _RD_LOCK,
    _append_rd_log, _DEFAULT_MINUTES, _now_et,
    recurring_clone,
)
from small_stores import apply_context_update

# Every tool below holds _RD_LOCK around its whole load-modify-save cycle:
# these run on real OS threads (asyncio.to_thread in chat_passes), parallel to
# the nudge-loop scans and sync-def routes, so an unlocked cycle can silently
# lose the other thread's write. LLM calls stay OUTSIDE the lock.


def _tool_create_card(input_: dict) -> dict:
    import time as _time

    with _RD_LOCK:
        rd = _load_rd()
        cards = rd.get("cards", [])
        column = input_.get("column", "rd")
        min_order = min((c.get("order", 0) for c in cards if c.get("column") == column), default=0)

        is_reminder = input_.get("is_reminder", False)
        size = None if is_reminder else input_.get("size", "idea")
        # estimated_time is the TOTAL (prep + work); prep_time is the lead-up slice of it.
        estimated_time = None if is_reminder else (input_.get("estimated_time") or _DEFAULT_MINUTES)
        prep_time = None if is_reminder else max(0, int(input_.get("prep_time") or 0))

        new_card = {
            "id": f"card-{int(_time.time() * 1000)}",
            "title": input_.get("title", ""),
            "category": input_.get("category", "Self"),
            "size": size,
            "column": column,
            "order": min_order - 1,
            "due_date": input_.get("due_date") or None,
            "estimated_time": estimated_time,
            "prep_time": prep_time,
        }
        if is_reminder:
            new_card["is_reminder"] = True
        if input_.get("is_book"):
            new_card["is_book"] = True
        if input_.get("no_rollover"):
            new_card["no_rollover"] = True
        if input_.get("notes"):
            new_card["notes"] = input_["notes"]

        cards.append(new_card)
        rd["cards"] = cards
        _save_rd(rd)
    _append_rd_log("created", new_card["title"], source="Exec", column=column)

    result = {"ok": True, "id": new_card["id"], "title": new_card["title"]}
    if input_.get("due_date") and not is_reminder:
        sched = apply_schedule(new_card["id"], input_["due_date"], input_.get("dir_start_min"))
        result.update(sched)
    return result



def _tool_exile_card(input_: dict) -> dict:
    with _RD_LOCK:
        rd = _load_rd()
        card = _find_card(rd, input_.get("id", ""))
        if not card:
            return {"error": f"Card not found: {input_.get('id')}"}
        from_col = card.get("column")
        card["column"] = "exile"
        card["scheduled_day"] = None
        card.pop("scheduled_time", None)
        n = card.get("nudge")
        if n and n.get("stage") == "consequences":
            n["consequences"]["decision"] = "delete"
        _save_rd(rd)
    _append_rd_log("moved", card["title"], source="Exec", from_col=from_col, to_col="exile",
                   id=card["id"], category=card.get("category"))
    return {"ok": True, "id": card["id"], "title": card["title"], "column": "exile"}


def _tool_archive_card(input_: dict) -> dict:
    """Mark a card done — the chat-side twin of the card dialog's archive button.

    Three things the board's own archive does, done here too: `scheduled_day` is
    PRESERVED (it is the only record of the day the work happened, and /rd's
    calendar counts archived cards on past days), an active nudge loop is put to
    rest, and a recurring card revives its next occurrence (helpers.recurring_clone,
    shared with PATCH /api/rd so both paths clone identically).
    """
    clone = None
    with _RD_LOCK:
        rd = _load_rd()
        card = _find_card(rd, input_.get("id", ""))
        if not card:
            return {"error": f"Card not found: {input_.get('id')}"}
        from_col = card.get("column")
        if from_col == "archives":
            return {"ok": True, "id": card["id"], "title": card["title"],
                    "column": "archives", "note": "was already archived"}
        card["column"] = "archives"
        n = card.get("nudge")
        if n:
            n["stage"] = "resolved"
            n["awaiting_reply"] = False
            n["next_nudge_at"] = None
        clone = recurring_clone(card, rd.get("cards", []))
        if clone:
            rd["cards"].append(clone)
        _save_rd(rd)
    _append_rd_log("moved", card["title"], source="Exec", from_col=from_col,
                   to_col="archives", id=card["id"], category=card.get("category"))
    result = {"ok": True, "id": card["id"], "title": card["title"], "column": "archives"}
    if clone:
        _append_rd_log("revived", card["title"], source="Exec", id=card["id"],
                       next_due=clone["due_date"])
        result["next_occurrence"] = clone["due_date"]
    return result


def _apply_reminder_flag(card: dict, input_: dict, changed: list) -> None:
    card["is_reminder"] = input_["is_reminder"]
    if input_["is_reminder"]:
        card["size"] = None
        card["estimated_time"] = None
        card["prep_time"] = None
    changed.append("is_reminder")


def _apply_size_time(card: dict, input_: dict, changed: list) -> None:
    if "size" in input_:
        card["size"] = input_["size"]
        changed.append("size")
    if "estimated_time" in input_:
        card["estimated_time"] = input_["estimated_time"]
        changed.append("estimated_time")
    if "prep_time" in input_:
        card["prep_time"] = max(0, int(input_["prep_time"] or 0))
        changed.append("prep_time")
    # importance (size) is a manual rating now — no longer derived from time


def _dropped_note_lines(card: dict, input_: dict) -> list:
    """Lines of the card's notes that an update_card call would silently erase: sending
    only the new entry as `notes` did that."""
    if "notes" not in input_ or input_.get("replace_notes"):
        return []
    new = input_["notes"] or ""
    return [ln.strip() for ln in (card.get("notes") or "").splitlines()
            if ln.strip() and ln.strip() not in new]


def _tool_update_card(input_: dict) -> dict:
    with _RD_LOCK:
        rd = _load_rd()
        card = _find_card(rd, input_.get("id", ""))
        if not card:
            return {"error": f"Card not found: {input_.get('id')}"}
        lost = _dropped_note_lines(card, input_)
        if lost:
            return {"error": "Nothing changed: these notes would lose lines. Send the current text "
                             "plus the new entry, or replace_notes=true if Wai asked to rewrite "
                             "them.", "missing": lost, "current_notes": card["notes"]}
        changed = []
        if "is_reminder" in input_:
            _apply_reminder_flag(card, input_, changed)
        if "is_book" in input_:
            card["is_book"] = bool(input_["is_book"])
            changed.append("is_book")
        for field in ("title", "category", "notes"):
            if field in input_:
                card[field] = input_[field]
                changed.append(field)
        if not card.get("is_reminder"):
            _apply_size_time(card, input_, changed)
        if ("notes" in changed or "title" in changed) and (card.get("nudge") or {}).get("graph", {}).get("nodes"):
            card["nudge"]["triage_pending"] = True
        _save_rd(rd)
    extra = {"fields": changed}
    if "notes" in input_:
        extra["notes"] = input_["notes"]
    _append_rd_log("updated", card["title"], source="Exec", **extra)
    return {"ok": True, "id": card["id"], "title": card["title"]}


def _tool_delete_card(input_: dict) -> dict:
    with _RD_LOCK:
        rd = _load_rd()
        card = _find_card(rd, input_.get("id", ""))
        if not card:
            return {"error": f"Card not found: {input_.get('id')}"}
        title = card.get("title", input_.get("id"))
        rd["cards"] = [c for c in rd.get("cards", []) if c["id"] != input_.get("id")]
        _save_rd(rd)
    _append_rd_log("deleted", title, source="Exec")
    return {"ok": True, "deleted": input_.get("id")}


def _tool_update_context(input_: dict) -> dict:
    return apply_context_update(
        action=input_.get("action", ""),
        note=input_.get("note", ""),
        match=input_.get("match", ""),
    )



def _tool_schedule_card(input_: dict) -> dict:
    card_id = input_.get("id", "")
    requested = input_.get("scheduled_day") or None
    with _RD_LOCK:
        rd = _load_rd()
        card = _find_card(rd, card_id)
        if not card:
            return {"error": f"Card not found: {card_id}"}
        if nudge_resched_blocked(card, requested):
            return {"error": _RESCHED_GUARD_MSG}
        if not requested:
            card["scheduled_day"] = None
            card.pop("scheduled_time", None)
            card.pop("dir_start_min", None)
            _save_rd(rd)
            _append_rd_log("scheduled", card["title"], source="Exec", day=None)
            return {"ok": True, "id": card_id, "title": card.get("title", ""), "scheduled_day": None}
        result = apply_schedule(card_id, requested, input_.get("dir_start_min"))
    return {"ok": True, "id": card_id, **result}


def _tool_record_consequences(input_: dict) -> dict:
    import nudge as _nudge
    with _RD_LOCK:
        rd = _load_rd()
        card = _find_card(rd, input_.get("id", ""))
        if not card:
            return {"error": f"Card not found: {input_.get('id')}"}
        answer = (input_.get("consequence") or "").strip()
        if not answer:
            return {"error": "consequence required — Wai's answer to 'what happens if this doesn't get done?'"}
        n = _nudge.ensure_nudge(card)
        n["consequences"]["answer"] = answer
        n["consequences"]["asked_at"] = _nudge._fmt_et(_now_et())
        n["stage"] = "consequences"
        n["awaiting_reply"] = False
        n["window_deadline"] = None
        n["next_nudge_at"] = None
        _save_rd(rd)
    _append_rd_log("consequences", card["title"], source="Exec")
    return {
        "ok": True, "id": card["id"], "title": card["title"],
        "note": (
            "Recorded. Now apply gentle pushback acknowledging the real cost, then "
            "offer exactly: try a smaller step now, reschedule "
            "(reschedule_after_consequences), or drop it (exile_card)."
        ),
    }


def _tool_reschedule_after_consequences(input_: dict) -> dict:
    import nudge as _nudge
    with _RD_LOCK:
        rd = _load_rd()
        card = _find_card(rd, input_.get("id", ""))
        if not card:
            return {"error": f"Card not found: {input_.get('id')}"}
        n = _nudge.ensure_nudge(card)
        if not (n.get("consequences") or {}).get("answer"):
            return {"error": (
                "Consequences not recorded — ask Wai what happens if this doesn't get "
                "done and call record_consequences first."
            )}
        new_date = (input_.get("new_date") or "").strip()
        if not new_date:
            return {"error": "new_date required (ISO date)."}
        try:        # before the reset below is saved: a bad date must leave the loop running
            date.fromisoformat(new_date.split("T")[0])
        except ValueError:
            return {"error": f"Invalid date: {new_date}"}
        n["consequences"]["decision"] = "reschedule"
        # Reset loop timing for the new day; keep graph + metrics (cumulative).
        n["stage"] = "idle"
        n["awaiting_reply"] = False
        n["first_nudge_at"] = None
        n["next_nudge_at"] = None
        n["window_deadline"] = None
        _save_rd(rd)
        result = apply_schedule(card["id"], new_date)
    if "error" in result:
        return result
    return {"ok": True, "id": card["id"], "title": card["title"], **result}



def _tool_decompose_task(input_: dict) -> dict:
    import nudge as _nudge
    import nudge_llm as _nllm
    import nudge_deadlines as _nd
    card = _find_card(_load_rd(), input_.get("id", ""))
    if not card:
        return {"error": f"Card not found: {input_.get('id')}"}
    if card.get("is_reminder") or card.get("is_book"):
        return {"error": "Reminders and books can't be decomposed."}
    # LLM call outside the lock — holding it for seconds would stall every
    # other rd.json writer. Reload after, like nudge_loop._fire_nudge.
    result = _nllm.decompose_sync(card, feedback=input_.get("feedback", ""))
    with _RD_LOCK:
        rd = _load_rd()
        card = _find_card(rd, input_.get("id", ""))
        if not card:
            return {"error": f"Card not found: {input_.get('id')}"}
        n = _nudge.ensure_nudge(card)
        _nudge.set_plan(n, result, keep_places=False)
        _nd.compute_deadlines(card)          # appends the event block
        g = n["graph"]
        if n["active_node"] not in {nd["id"] for nd in g["nodes"]}:
            n["active_node"] = _nudge._first_open(g["nodes"], g["edges"])
        _save_rd(rd)
    _append_rd_log("decomposed", card["title"], source="Exec",
                   nodes=len(g["nodes"]))
    return {
        "ok": True, "id": card["id"], "title": card["title"],
        "first_chunk": _nudge.active_label(card),
        "node_count": len(result["nodes"]),
    }


def _tool_advance_chunk(input_: dict) -> dict:
    import nudge as _nudge
    with _RD_LOCK:
        rd = _load_rd()
        card = _find_card(rd, input_.get("id", ""))
        if not card:
            return {"error": f"Card not found: {input_.get('id')}"}
        n = _nudge.ensure_nudge(card)
        nodes = n["graph"]["nodes"]
        if not nodes:
            return {"error": "No breakdown on this card — call decompose_task first."}
        target = input_.get("node_id") or n.get("active_node")
        node = next((nd for nd in nodes if nd["id"] == target), None)
        if not node:
            return {"error": f"Step not found: {target}"}
        node["done"] = True
        nxt = _nudge.move_to_next_step(card, _now_et())
        _save_rd(rd)
    if nxt is None:
        _append_rd_log("advanced", card["title"], source="Exec",
                       step=node["label"], remaining=0)
        return {"ok": True, "id": card["id"], "completed_step": node["label"],
                "all_steps_done": True,
                "note": "All steps done. Ask whether the task itself is finished; "
                        "call archive_card only once Wai says so — never on your own."}
    remaining = sum(1 for nd in nodes if not nd.get("done"))
    _append_rd_log("advanced", card["title"], source="Exec",
                   step=node["label"], remaining=remaining)
    return {"ok": True, "id": card["id"], "completed_step": node["label"],
            "next_chunk": _nudge.active_label(card), "remaining_steps": remaining}


_TOOL_HANDLERS = {
    "create_card":                   _tool_create_card,
    "archive_card":                  _tool_archive_card,
    "exile_card":                    _tool_exile_card,
    "update_card":                   _tool_update_card,
    "schedule_card":                 _tool_schedule_card,
    "update_context":                _tool_update_context,
    "decompose_task":                _tool_decompose_task,
    "advance_chunk":                 _tool_advance_chunk,
    "record_consequences":           _tool_record_consequences,
    "reschedule_after_consequences": _tool_reschedule_after_consequences,
}


def _handle_tool(name: str, input_: dict) -> dict:
    handler = _TOOL_HANDLERS.get(name)
    if not handler:
        return {"error": f"Unknown tool: {name}"}
    return handler(input_)
