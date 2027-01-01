"""JSON API routes: card CRUD, scheduling, profile/context, gcal, monitor +
nudge control. HTML page routes live in routes_views.py."""
import html
import json
import asyncio
from datetime import date

from fastapi import Request, HTTPException
from fastapi.responses import (
    HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse,
)

from routers import public, protected
from card_llm import parse_date_natural
from gcal import gcal_start_auth, gcal_complete_auth
from helpers import (
    DATA_DIR, _load_json, _append_rd_log_batch, recurring_clone, get_rd_log,
)
from monitor import schedule_monitor, flush_monitor, _entry_is_significant
from monitor_sse import _monitor_subscribers, push_to_monitor
import nudge_llm as _nllm
import small_stores
from nudge_loop import _nudge_tick

_RD_COLUMNS = ["rd", "hq", "archives", "exile"]


@protected.get("/api/rd")
def api_rd(id: str | None = None):
    """The board file as it is on disk. Returning the parsed dict would send every
    card through FastAPI's encoder, about 100 ms for the same bytes.

    `?id=` answers with that card alone (none when it is gone), in the same shape:
    a card opened or edited on its own does not need the archives with it."""
    if id is not None:
        board = _load_json("rd")
        return JSONResponse({"columns": board.get("columns", _RD_COLUMNS),
                             "cards": [c for c in board.get("cards", []) if c.get("id") == id]})
    try:
        return Response((DATA_DIR / "rd.json").read_bytes(), media_type="application/json")
    except FileNotFoundError:
        return JSONResponse({"columns": _RD_COLUMNS, "cards": []})


@protected.post("/api/rd/{card_id}/schedule")
async def api_rd_schedule(card_id: str, request: Request):
    """Drop a card on a day in the /rd month calendar.

    The dropped day IS the due date. Inside the 7-day window the card also goes
    rd->hq and through the scheduler for its slot; beyond it, the due date alone
    lands and the card waits in the backlog (scheduler.schedule_to_day owns that
    split, card_schedule.drop_on_day the persistence around it).
    """
    import card_schedule
    try:
        body = await request.json()
    except Exception:
        body = {}
    day = (body.get("date") or "").split("T")[0]
    try:
        date.fromisoformat(day)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid date: {day}")
    result = await asyncio.to_thread(card_schedule.drop_on_day, card_id, day)
    if result.get("blocked"):      # active nudge loop -> consequences first
        raise HTTPException(status_code=409, detail=result["error"])
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    await push_to_monitor({"cards_changed": True})   # open /hq refetches
    return result


@protected.post("/api/rd/{card_id}/recalc")
async def api_rd_recalc(card_id: str, request: Request):
    """Rebuild a card's breakdown on demand (the dialog's 'recalculate' button),
    incorporating its latest notes."""
    import nudge as _nudge
    import nudge_deadlines as _nd
    from helpers import _load_rd, _save_rd, _find_card, _RD_LOCK
    try:
        body = await request.json()
    except Exception:
        body = {}
    with _RD_LOCK:
        rd = _load_rd()
        card = _find_card(rd, card_id)
        if not card:
            raise HTTPException(status_code=404)
        if card.get("is_reminder") or card.get("is_book"):
            raise HTTPException(status_code=400, detail="not decomposable")
        if body.get("notes") is not None:
            card["notes"] = body["notes"]
        prep, dur = body.get("prep"), body.get("duration")
        if prep is not None or dur is not None:
            p, d = max(0, int(prep or 0)), max(0, int(dur or 0))
            card["prep_time"] = p          # lead-up slice of the total estimate
            if p + d > 0:
                card["estimated_time"] = p + d
        if body.get("notes") is not None or prep is not None or dur is not None:
            _save_rd(rd)  # persist edits before decomposing from them
    result = await asyncio.to_thread(_nllm.decompose_sync, card)
    # Reload around the LLM call; locked so a parallel-thread writer can't
    # interleave inside this apply cycle.
    with _RD_LOCK:
        rd = _load_rd()
        card = _find_card(rd, card_id)
        if not card:
            raise HTTPException(status_code=404)
        n = _nudge.ensure_nudge(card)
        _nudge.set_plan(n, result, keep_places=False)
        n["triage_pending"] = False
        _nd.compute_deadlines(card)          # appends the event block
        g = n["graph"]
        if n["active_node"] not in {nd["id"] for nd in g["nodes"]}:
            n["active_node"] = _nudge._first_open(g["nodes"], g["edges"])
        _save_rd(rd)
    return {"ok": True, "nudge": card["nudge"]}


def _minutes_late(card) -> int:
    """How many minutes past its deadline a card was completed (clamped >= 0,
    capped at 4x the estimate so a card archived days later can't skew learning)."""
    import nudge_deadlines as _nd
    from helpers import _now_et
    try:
        dl = _nd.card_deadline(card)
    except Exception:
        return 0
    late = (_now_et() - dl).total_seconds() / 60
    est = card.get("estimated_time") or 90
    return max(0, min(round(late), est * 4))


def _advanced_entries(c, old, source):
    """A sub-step toggled done on the timeline (card-graph tap) PATCHes the whole
    card, mutating only a nested nudge node — the card-level diff misses it. Emit
    the same "advanced" signal the advance_chunk chat tool logs (one per node that
    went done false->true) so the monitor comments on it."""
    if not old:
        return []
    new_nodes = (c.get("nudge") or {}).get("graph", {}).get("nodes", [])
    if not new_nodes:
        return []
    old_done = {n.get("id"): n.get("done")
                for n in ((old.get("nudge") or {}).get("graph", {}).get("nodes", []))}
    remaining = sum(1 for n in new_nodes if not n.get("done"))
    # carry id + node_id so the monitor can re-check at fire time that the step is
    # still done (a done-then-undone within the debounce must not earn a comment)
    return [{"action": "advanced", "title": c.get("title", c.get("id")),
             "source": source, "step": n.get("label", ""), "remaining": remaining,
             "id": c.get("id"), "node_id": n.get("id")}
            for n in new_nodes if n.get("done") and not old_done.get(n.get("id"))]


def _log_entries_for_patch(new_cards, old_cards, source):
    entries = []
    for c in new_cards:
        old = old_cards.get(c.get("id"))
        if old is None:
            entries.append({"action": "created", "title": c.get("title", c.get("id")), "source": source, "id": c.get("id"), "column": c.get("column"), "is_reminder": c.get("is_reminder", False)})
        elif old.get("column") != c.get("column"):
            mv = {"action": "moved", "title": c.get("title", c.get("id")), "source": source, "id": c.get("id"), "from_col": old["column"], "to_col": c["column"], "is_reminder": c.get("is_reminder", False)}
            if c.get("column") == "archives":
                mv["category"] = c.get("category")  # recalibration keys factors by category
                if c.get("completed_late"):
                    mv["late"] = True
                    mv["estimated_time"] = c.get("estimated_time")
                    mv["minutes_late"] = _minutes_late(c)
            entries.append(mv)
        elif (old.get("notes") != c.get("notes") or old.get("title") != c.get("title")
              or old.get("current_page") != c.get("current_page")):
            entry = {"action": "updated", "title": c.get("title", c.get("id")), "source": source, "id": c.get("id"), "size": c.get("size", ""), "is_book": c.get("is_book", False)}
            if c.get("is_book") and c.get("current_page") is not None:
                entry["current_page"] = c.get("current_page")
                entry["total_pages"] = c.get("total_pages")
            entries.append(entry)
        # done-toggle is independent of the elif chain (a same-patch column change
        # must not mask a sub-step completion)
        entries.extend(_advanced_entries(c, old, source))
    new_ids = {c["id"] for c in new_cards}
    for cid, old in old_cards.items():
        if cid not in new_ids:
            entries.append({"action": "deleted", "title": old.get("title", cid), "source": source, "id": cid})
    return entries


def _recompute_node_deadlines(cards: list) -> None:
    """Refresh per-node deadlines so a due-time edit updates the plan immediately,
    not only on the next nudge tick. Live cards only: on a finished card this dropped
    the plan's event block and re-dated its steps, at every save of any other card."""
    import nudge_deadlines as _nd
    for c in cards:
        if (c.get("column") in ("rd", "hq")
                and (c.get("nudge") or {}).get("graph", {}).get("nodes")):
            _nd.compute_deadlines(c)


def _done_by_step(card: dict | None) -> dict:
    nodes = ((card or {}).get("nudge") or {}).get("graph", {}).get("nodes", [])
    return {n.get("id"): bool(n.get("done")) for n in nodes}


def _follow_step_taps(new_cards: list, old_cards: dict) -> None:
    """A step tapped done (or un-done) on the timeline arrives as a bare `done` flag:
    move the nudge loop on, as the advance_chunk chat tool does. Without this the loop
    asked about the step just finished and then went silent for the day."""
    import nudge as _nudge
    from helpers import _now_et
    for c in new_cards:
        if not _nudge.decomposable(c):
            continue
        was, now = _done_by_step(old_cards.get(c.get("id"))), _done_by_step(c)
        if any(was[i] != now[i] for i in was.keys() & now.keys()):
            _nudge.move_to_next_step(c, _now_et())


def _flag_triage(new_cards: list, old_cards: dict) -> None:
    """Mark a card for plan re-triage when its title/notes changed — the next tick
    decides whether the breakdown needs to follow the new info."""
    for c in new_cards:
        old = old_cards.get(c.get("id"))
        if not old or not (c.get("nudge") or {}).get("graph", {}).get("nodes"):
            continue
        if old.get("notes") != c.get("notes") or old.get("title") != c.get("title"):
            c["nudge"]["triage_pending"] = True


def _known_or_whole(sent: list, old_cards: dict) -> list:
    """The sent cards minus edits to a card that no longer exists: a page opened
    before Exec deleted it sends just the edited fields, and merged in they would
    come back as a card with no title or column. 410 when that leaves nothing."""
    kept = [c for c in sent if c.get("id") in old_cards or (c.get("title") and c.get("column"))]
    if sent and not kept:
        raise HTTPException(status_code=410, detail="that card was deleted")
    return kept


@protected.patch("/api/rd")
async def api_rd_patch(request: Request, source: str = "rd"):
    from helpers import _load_rd, _save_rd, _merge_cards, _RD_LOCK
    from rd_patch_schedule import apply_patch_schedule
    body = await request.json()
    # Whole read-modify-write cycle under _RD_LOCK: this runs on the event loop
    # while nudge scans + chat tools run on real OS threads — unlocked, either
    # side's save could silently drop the other's changes.
    with _RD_LOCK:
        data = _load_rd()
        disk_cards = data.get("cards", [])
        old_cards = {c["id"]: c for c in disk_cards}
        # Merge-patch contract: clients send only the card(s) they touched, with
        # only the fields they own — shallow-merge those onto disk by id so an
        # omitted field (esp. the nudge loop's server-owned `nudge` subtree) is
        # preserved rather than clobbered by a stale/partial client snapshot.
        # The existing schedule/log/revival side-effects below all run on this
        # MERGED full-board list exactly as they used to run on a client-sent
        # whole array, diffing it against the same `old_cards` disk snapshot.
        sent = _known_or_whole(body.get("cards", []), old_cards)
        new_cards = _merge_cards(disk_cards, sent)

        # Apply side-effects that mutate new_cards in place (scheduled_day logic)
        apply_patch_schedule(new_cards, old_cards)

        log_entries = _log_entries_for_patch(new_cards, old_cards, source)

        # Recurring revival — the clone rules live in helpers.recurring_clone so
        # the Exec archive_card tool revives identically. Dedupe sees the PRE-patch
        # cards too (an occurrence being archived still carries its old due_date).
        revived = []
        for c in new_cards:
            old = old_cards.get(c.get("id"))
            if old and old.get("column") != "archives" and c.get("column") == "archives":
                clone = recurring_clone(c, new_cards + list(old_cards.values()) + revived)
                if clone:
                    revived.append(clone)
                    log_entries.append({"action": "revived", "title": c.get("title", c["id"]), "source": source, "id": c["id"], "next_due": clone["due_date"]})

        _recompute_node_deadlines(new_cards)
        _follow_step_taps(new_cards, old_cards)
        _flag_triage(new_cards, old_cards)
        data["cards"] = new_cards + revived
        _save_rd(data)
    _append_rd_log_batch(log_entries)
    if any(_entry_is_significant(e) for e in log_entries):
        schedule_monitor()
    return {"ok": True}


@protected.get("/api/rd/log")
def api_rd_log():
    return get_rd_log(limit=20)


@protected.get("/api/monitor/stream")
async def monitor_stream():
    q: asyncio.Queue = asyncio.Queue()
    _monitor_subscribers.append(q)

    async def gen():
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=25)
                    yield f"data: {json.dumps(msg if isinstance(msg, dict) else {'comment': msg})}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            try:
                _monitor_subscribers.remove(q)
            except ValueError:
                pass

    return StreamingResponse(gen(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })


@protected.post("/api/nudge/tick")
async def api_nudge_tick():
    """Manual one-shot tick of the nudge loop (the in-process loop runs this
    automatically every NUDGE_POLL_SEC)."""
    return await _nudge_tick()


@protected.post("/api/monitor/flush")
async def monitor_flush():
    """Fire monitor immediately if significant activity exists since last comment."""
    return await flush_monitor()


@protected.get("/api/hq")
def api_hq_get(start: str = ""):
    from hq import get_week_data
    from nudge_next import next_nudge
    return {**get_week_data(start or None), "next_nudge": next_nudge()}


@protected.patch("/api/hq")
async def api_hq_patch(request: Request):
    body = await request.json()
    from hq import bulk_update_scheduled_days
    return bulk_update_scheduled_days(body.get("updates", []))


@protected.get("/api/hq/log")
def api_hq_log():
    from hq import get_hq_log
    return get_hq_log(limit=100)


@protected.get("/api/profile")
def api_profile():
    return _load_json("profile", {"notes": []})


@protected.get("/api/context")
def api_context():
    return _load_json("profile", {"notes": []})


@protected.patch("/api/context")
def api_context_edit(body: dict):
    """Body `{was: {date, note}, note}`: change one note (/debug); a null `note` deletes it.
    One note, not the list: a page opened earlier would put back an old list and drop what
    Exec noted since."""
    was, note = body.get("was"), body.get("note")
    if not isinstance(was, dict) or "note" not in body or not (
            note is None or (isinstance(note, str) and note.strip())):
        raise HTTPException(status_code=400, detail="need {was, note}")
    notes = small_stores.edit_note(was, note.strip() if note else None)
    if notes is None:
        raise HTTPException(status_code=409, detail="that note has changed or is gone")
    return {"notes": notes}


# The scratch todo list on /rd: a lightweight list apart from the rd.json cards
# (exec_todos.json). The checkbox sets `done` (PATCH); the item stays, struck
# through, until the 4:30 morning run drops it (morning._purge_done_todos).
@protected.get("/api/todos")
def api_todos():
    return _load_json("exec_todos", {"items": []})


@protected.post("/api/todos")
def api_todos_add(body: dict):
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="empty todo")
    return small_stores.add_todo(text)


@protected.patch("/api/todos/{todo_id}")
def api_todos_edit(todo_id: str, body: dict):
    """Body `{text?, done?}`: edit the text and/or check it off (or back on)."""
    if "text" not in body and "done" not in body:
        raise HTTPException(status_code=400, detail="nothing to change")
    text = (body.get("text") or "").strip() if "text" in body else None
    if text is not None and not text:
        raise HTTPException(status_code=400, detail="empty todo")
    done = bool(body["done"]) if "done" in body else None
    item = small_stores.edit_todo(todo_id, text, done)
    if item is None:
        raise HTTPException(status_code=404, detail="todo not found")
    return item


@protected.delete("/api/todos/{todo_id}")
def api_todos_delete(todo_id: str):
    small_stores.drop_todos(lambda t: t.get("id") == todo_id)
    return {"ok": True}


@protected.get("/api/gcal/auth")
def api_gcal_auth():
    try:
        auth_url = gcal_start_auth()
        return RedirectResponse(auth_url)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@protected.post("/api/gcal/import_cards")
def api_gcal_import_cards():
    try:
        from gcal import import_gcal_cards
        return import_gcal_cards()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@public.get("/api/gcal/callback")
def api_gcal_callback(code: str = "", state: str = "", error: str = ""):
    if error:
        return HTMLResponse(f"<pre>GCal auth error: {html.escape(error)}</pre>", status_code=400)
    try:
        gcal_complete_auth(code, state)
        return HTMLResponse("<pre>Google Calendar connected. You can close this tab.</pre>")
    except Exception as e:
        return HTMLResponse(f"<pre>Auth failed: {html.escape(str(e))}</pre>", status_code=500)


@protected.post("/api/parse_date")
async def api_parse_date(request: Request):
    data = await request.json()
    text = (data.get("text") or "").strip()
    if not text:
        return {"iso": None}
    size = data.get("size")
    estimated_minutes = data.get("estimated_minutes")
    # a blocking client: on the event loop it would freeze every page and stream
    iso = await asyncio.to_thread(
        parse_date_natural, text, size=size, estimated_minutes=estimated_minutes)
    return {"iso": iso}
