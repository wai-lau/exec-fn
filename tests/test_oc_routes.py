"""/oc (opencode on Wai's desktop): admin-only tier + the event filter.

opencode runs with Wai's desktop shell behind it, so the tier is the whole of
the access story, as for /cc (test_cc_admin_only.py). Routes are enumerated
from routes_oc.py, never hand-listed. POSTs are fired with an empty body only:
both handlers 400 on that before touching the desktop.
"""
import re
import sys
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1] / "api"
sys.path.insert(0, str(API))
import oc_client  # noqa: E402

_DECORATOR = re.compile(
    r"^@(?P<tier>\w+)\.(?P<method>get|post|put|patch|delete)\(\s*[\"'](?P<path>/[^\"']*)[\"']",
    re.M,
)
OC_ROUTES = [(m["tier"], m["method"].upper(), m["path"])
             for m in _DECORATOR.finditer((API / "routes_oc.py").read_text())]


def _refused(resp) -> bool:
    if resp.status_code in (401, 403):
        return True
    return resp.status_code in (302, 303, 307) and "/login" in resp.headers.get("location", "")


def test_scan_found_the_oc_routes():
    paths = {p for _, _, p in OC_ROUTES}
    assert {"/oc", "/api/oc/chat", "/api/oc/history", "/api/oc/abort"} <= paths


def test_every_oc_route_is_admin_only():
    wrong = [r for r in OC_ROUTES if r[0] != "protected"]
    assert not wrong, f"/oc routes off the protected router: {wrong}"


@pytest.mark.parametrize("method,path", [(m, p) for _, m, p in OC_ROUTES])
def test_oc_refused_anonymous_and_guest(client, guest_cookie, method, path):
    for headers in ({}, guest_cookie):
        if method == "GET":
            r = client.get(path + ("?session=x" if path.endswith("history") else ""),
                           headers=headers, timeout=15.0)
        else:
            r = client.post(path, json={}, headers=headers, timeout=15.0)
        assert _refused(r), f"{method} {path} answered {'a guest' if headers else 'anon'}"


def test_admin_empty_prompt_is_rejected(client, admin_headers):
    assert client.post("/api/oc/chat", json={}, headers=admin_headers).status_code == 400


def test_admin_bad_session_id_never_reaches_a_path(client, admin_headers):
    r = client.get("/api/oc/history?session=../etc", headers=admin_headers)
    assert r.status_code == 400


def test_valid_id():
    assert oc_client.valid_id("ses_abc123XYZ")
    for bad in ("", "../x", "a/b", "x" * 81, "a b"):
        assert not oc_client.valid_id(bad)


def _msg(mid, role, sid="ses_1"):
    return {"type": "message.updated", "properties": {"info": {"id": mid, "role": role,
                                                                "sessionID": sid}}}


def _part(mid, pid, text=None, sid="ses_1", **extra):
    part = {"id": pid, "messageID": mid, "sessionID": sid, "type": "text", "text": text}
    part.update(extra)
    return {"type": "message.part.updated", "properties": {"part": part}}


def test_filter_streams_only_new_suffix_of_assistant_text():
    f = oc_client._EventFilter("ses_1")
    assert f.feed(_msg("m2", "assistant")) == []
    assert f.feed(_part("m2", "p1", "Hel")) == [{"type": "text", "delta": "Hel"}]
    assert f.feed(_part("m2", "p1", "Hello")) == [{"type": "text", "delta": "lo"}]
    assert f.feed(_part("m2", "p1", "Hello")) == []


def test_filter_never_echoes_the_user_prompt_even_if_part_comes_first():
    f = oc_client._EventFilter("ses_1")
    assert f.feed(_part("m1", "p0", "my prompt")) == []  # role unknown yet: held
    assert f.feed(_msg("m1", "user")) == []               # user: dropped
    assert f.feed(_part("m2", "p1", "answer")) == []
    assert f.feed(_msg("m2", "assistant")) == [{"type": "text", "delta": "answer"}]


def _delta(mid, pid, delta, sid="ses_1"):
    return {"type": "message.part.delta", "properties": {
        "sessionID": sid, "messageID": mid, "partID": pid, "field": "text", "delta": delta}}


def test_filter_streams_text_deltas_and_skips_reasoning_deltas():
    # opencode 1.19 streams text as message.part.delta (no part type on it); the part's
    # type comes from its earlier message.part.updated. Reasoning deltas also say "text".
    f = oc_client._EventFilter("ses_1")
    f.feed(_msg("m2", "assistant"))
    assert f.feed(_part("m2", "r1", "", type="reasoning")) == []
    assert f.feed(_delta("m2", "r1", "thinking")) == []
    assert f.feed(_part("m2", "p1", "")) == []
    assert f.feed(_delta("m2", "p1", "Hi")) == [{"type": "text", "delta": "Hi"}]
    assert f.feed(_delta("m2", "p1", ".")) == [{"type": "text", "delta": "."}]
    assert f.feed(_part("m2", "p1", "Hi.")) == []  # the final update repeats nothing
    assert f.feed(_delta("m2", "p1", "x", sid="ses_2")) == []


def test_filter_delta_for_unknown_part_waits_for_its_full_update():
    f = oc_client._EventFilter("ses_1")
    assert f.feed(_delta("m2", "p1", "Hi")) == []  # role and part type not known yet
    f.feed(_msg("m2", "assistant"))
    assert f.feed(_part("m2", "p1", "Hi.")) == [{"type": "text", "delta": "Hi."}]


def test_filter_ignores_other_sessions():
    f = oc_client._EventFilter("ses_1")
    f.feed(_msg("m9", "assistant", sid="ses_2"))
    assert f.feed(_part("m9", "p", "x", sid="ses_2")) == []


def test_filter_emits_one_line_per_finished_tool():
    f = oc_client._EventFilter("ses_1")
    f.feed(_msg("m2", "assistant"))
    running = _part("m2", "t1", type="tool", tool="bash",
                    state={"status": "running", "input": {"command": "ls"}})
    done = _part("m2", "t1", type="tool", tool="bash",
                 state={"status": "completed", "input": {"command": "ls"}})
    assert f.feed(running) == []
    assert f.feed(done) == [{"type": "tool", "name": "bash", "summary": "ls"}]
    assert f.feed(done) == []


def test_to_history_keeps_text_and_tools_drops_reasoning():
    msgs = [
        {"info": {"role": "user"}, "parts": [{"type": "text", "text": "hi"}]},
        {"info": {"role": "assistant"}, "parts": [
            {"type": "reasoning", "text": "hmm"},
            {"type": "tool", "tool": "read", "state": {"input": {"filePath": "/a"}}},
            {"type": "text", "text": "done"}]},
    ]
    assert oc_client.to_history(msgs) == [
        {"role": "user", "text": "hi", "tools": []},
        {"role": "assistant", "text": "done", "tools": [{"name": "read", "summary": "/a"}]},
    ]


def test_password_file_is_read_per_request(tmp_path, monkeypatch):
    monkeypatch.delenv("OC_PASSWORD", raising=False)
    f = tmp_path / "oc_password"
    monkeypatch.setattr(oc_client, "_OC_PASSWORD_FILE", f)
    assert oc_client._headers() == {}
    f.write_text("s3cret\n")
    assert oc_client._headers()["Authorization"].startswith("Basic ")


def test_attached_reads_and_rejects_bad_ids(client, admin_headers):
    # Read-only + a rejected write: a real attach would move Wai's live session.
    r = client.get("/api/oc/attached", headers=admin_headers)
    assert r.status_code == 200 and "id" in r.json()
    bad = client.post("/api/oc/attached", json={"session_id": "../x"}, headers=admin_headers)
    assert bad.status_code == 400


def test_busy_reads_session_status(monkeypatch):
    import asyncio

    import httpx

    status = {"ses_busy": {"type": "busy"}, "ses_idle": {"type": "idle"}}

    def handler(req):
        assert req.url.path == "/session/status"
        return httpx.Response(200, json=status)

    real = httpx.AsyncClient
    monkeypatch.setattr(oc_client, "_client", lambda read=10.0: real(
        base_url="http://oc", transport=httpx.MockTransport(handler)))
    run = asyncio.run
    assert run(oc_client.busy("ses_busy")) is True
    assert run(oc_client.busy("ses_idle")) is False
    assert run(oc_client.busy("ses_absent")) is False


def _turn_log(tmp_path, monkeypatch, frames, take=None):
    """Drive routes_oc._logged_turn over fake frames; return the log line."""
    import asyncio
    import os
    for k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
        os.environ.setdefault(k, "test")  # read at import by auth/routers
    import routes_oc
    log = tmp_path / "oc_turns.log"
    monkeypatch.setattr(routes_oc, "_TURN_LOG", log)

    async def gen():
        for f in frames:
            yield f

    async def drive():
        g = routes_oc._logged_turn("ses_1", gen())
        got = 0
        async for _ in g:
            got += 1
            if take is not None and got == take:
                await g.aclose()  # what Starlette does when the phone drops
                break

    asyncio.run(drive())
    return log.read_text()


def test_turn_log_records_a_finished_turn(tmp_path, monkeypatch):
    line = _turn_log(tmp_path, monkeypatch, [b"data: a\n\n", b"data: b\n\n"])
    assert "session=ses_1" in line and "frames=2" in line and "end=done" in line


def test_turn_log_records_a_dropped_client(tmp_path, monkeypatch):
    line = _turn_log(tmp_path, monkeypatch, [b"x", b"y", b"z"], take=1)
    assert "frames=1" in line and "end=client gone" in line


def test_turn_log_records_an_error_frame(tmp_path, monkeypatch):
    line = _turn_log(tmp_path, monkeypatch, [b'data: {"type": "error", "detail": "x"}\n\n'])
    assert "end=error" in line


def test_filter_seed_rejoins_a_running_turn_without_repeats():
    # A page rejoining mid-turn: history already shows finished parts, and the
    # running text part's earlier deltas are gone (opencode stores "" until it ends).
    f = oc_client._EventFilter("ses_1")
    f.seed([
        {"info": {"id": "m1", "role": "user"}, "parts": [{"id": "u1", "type": "text",
                                                         "text": "prompt"}]},
        {"info": {"id": "m2", "role": "assistant"}, "parts": [
            {"id": "t1", "type": "tool", "tool": "bash", "state": {"status": "completed"}},
            {"id": "p1", "type": "text", "text": "", "time": {"start": 1}}]},
    ])
    assert f.feed(_part("m2", "t1", type="tool", tool="bash",
                        state={"status": "completed"})) == []   # history has it
    assert f.feed(_delta("m2", "p1", "world")) == [{"type": "text", "delta": "world"}]
    assert f.feed(_part("m2", "p1", "Hello world")) == []       # no " world" repeat
    assert f.feed(_part("m2", "p9", "next")) == [{"type": "text", "delta": "next"}]


def test_compaction_is_noted_once_and_never_shown_as_a_reply():
    f = oc_client._EventFilter("ses_1")
    note = [{"type": "note", "text": "compacting the session (it got long)"}]
    assert f.feed(_part("m3", "c1", type="compaction")) == note
    assert f.feed(_part("m3", "c1", type="compaction")) == []
    summary = {"type": "message.updated", "properties": {"info": {
        "id": "m4", "role": "assistant", "sessionID": "ses_1", "summary": True}}}
    f.feed(summary)
    assert f.feed(_part("m4", "p1", "the summary")) == []
    assert f.feed(_delta("m4", "p1", "more")) == []


def test_history_and_compacting_skip_compaction_turns():
    msgs = [
        {"info": {"id": "m1", "role": "user", "summary": {"diffs": []}},  # real shape
         "parts": [{"type": "text", "text": "hi"}]},
        {"info": {"id": "m2", "role": "assistant"}, "parts": [{"type": "text", "text": "yo"}]},
        {"info": {"id": "m3", "role": "user"}, "parts": [{"type": "compaction", "auto": True}]},
        {"info": {"id": "m4", "role": "assistant", "mode": "compaction", "time": {"created": 1}},
         "parts": [{"type": "text", "text": "summary"}]},
    ]
    assert [(m["role"], m["text"]) for m in oc_client.to_history(msgs)] == [
        ("user", "hi"), ("assistant", "yo")]
    assert oc_client.compacting(msgs) is True
    msgs[-1]["info"]["time"]["completed"] = 2
    assert oc_client.compacting(msgs) is False
    assert oc_client.compacting(msgs[:2]) is False
