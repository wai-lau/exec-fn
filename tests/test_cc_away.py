"""What a text typed on the Pi away from home may do (/api/cc/away/*): someone else could have
typed it, so it runs as a limited turn and is marked for good.

The sidecar's half (which tools such a turn has) is claude-box/limited.test.mjs.
"""
import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")

import cc_client  # noqa: E402
import exec_context  # noqa: E402
import helpers  # noqa: E402
import routes_cc  # noqa: E402


class Request:
    def __init__(self, **body):
        self.body = body

    async def json(self):
        return self.body


@pytest.fixture
def sidecar(monkeypatch, tmp_path):
    """The paths the app called on the sidecar, with what it sent."""
    calls, answer = [], {"status": 200}

    def handle(req):
        calls.append((req.url.path, json.loads(req.content or b"null")))
        return httpx.Response(answer["status"], text='data: {"type": "done"}\n\n')
    real = httpx.AsyncClient
    monkeypatch.setattr(cc_client.httpx, "AsyncClient",
                        lambda **k: real(transport=httpx.MockTransport(handle), **k))
    monkeypatch.setattr(cc_client, "_TOKEN", "t")
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    (tmp_path / "profile.json").write_text(
        '{"notes": [{"date": "2026-12-01", "note": "allergic to bees"}]}')
    helpers._json_cache.clear()

    async def answered(_prompt):
        return None
    monkeypatch.setattr(routes_cc, "_answer_open_step", answered)

    def ask(route, **body):
        calls.clear()

        async def run():
            r = await route(Request(**body))
            text = b"".join([c async for c in r.body_iterator]) if r.status_code == 200 else b""
            return r.status_code, text.decode()
        return asyncio.run(run())
    yield ask, calls, answer
    helpers._json_cache.clear()


def test_an_away_message_takes_the_limited_path_marked_and_without_the_notes(sidecar):
    ask, calls, _ = sidecar
    assert ask(routes_cc.cc_query_away, prompt=" move tea ")[0] == 200
    [(path, body)] = calls
    assert path == "/query-limited"
    assert body["prompt"].startswith(f"<exec-context>\n{exec_context.AWAY}\n\nTODAY: ")
    assert body["prompt"].endswith("</exec-context>\n\nmove tea")
    assert "bees" not in body["prompt"]
    # The words the sidecar looks for (limited.mjs, fromAway).
    assert exec_context.AWAY.startswith("TYPED ON THE PI AWAY FROM HOME")
    assert "TYPED ON THE PI AWAY FROM HOME" in (ROOT / "claude-box" / "limited.mjs").read_text()


def test_a_message_from_the_site_stays_as_it_was(sidecar):
    ask, calls, _ = sidecar
    assert ask(routes_cc.cc_query, prompt="move tea")[0] == 200
    [(path, body)] = calls
    assert path == "/query" and "bees" in body["prompt"] and exec_context.AWAY not in body["prompt"]


def test_a_sidecar_without_limited_turns_runs_nothing(sidecar):
    ask, calls, answer = sidecar
    answer["status"] = 404
    assert '"error"' in ask(routes_cc.cc_query_away, prompt="hi")[1]
    assert [path for path, _ in calls] == ["/query-limited"]


@pytest.mark.parametrize("body, status", [
    ({}, 400), ({"prompt": "  "}, 400), ({"prompt": "a" * 32_001}, 413),
    ({"prompt": "hi", "files": [{"name": "a", "data": "QQ=="}]}, 403),
    ({"prompt": "hi", "images": [{"data": "QQ=="}]}, 403)])
def test_words_only_and_not_too_many(sidecar, body, status):
    ask, calls, _ = sidecar
    assert ask(routes_cc.cc_query_away, **body) == (status, "") and calls == []


def test_warming_up_from_away_starts_the_limited_process(sidecar):
    _, calls, _ = sidecar
    asyncio.run(routes_cc.cc_warm_away())
    asyncio.run(routes_cc.cc_warm())
    assert [path for path, _ in calls] == ["/warm-limited", "/warm"]
