"""/mtg: a failed turn is an error event, never the answer: not typed, saved or sent back.

No network and no live app: the model client is a fake, and the browser test serves the page's
own files from web/."""
import asyncio
import json
import os
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

from mtg import agent, routes  # noqa: E402

ASK = [{"role": "user", "content": "does it stack?"}]


class _Overloaded(Exception):
    body = {"error": {"message": "Overloaded"}}

    def __str__(self):
        return "Error code: 529 - {'type': 'error', 'request_id': 'req_1'}"


class _Stream:
    def __init__(self, chunks, fail):
        self.chunks, self.fail = chunks, fail

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    @property
    def text_stream(self):
        async def gen():
            for c in self.chunks:
                yield c
            if self.fail:
                raise self.fail
        return gen()


@pytest.fixture
def model(monkeypatch):
    """Set how the two passes behave: model(research_fails=, chunks=, summary_fails=)."""
    def setup(research_fails=None, chunks=(), summary_fails=None):
        class _Messages:
            async def create(self, **kw):
                if research_fails:
                    raise research_fails
                block = types.SimpleNamespace(type="text", text="ok")
                return types.SimpleNamespace(content=[block])

            def stream(self, **kw):
                return _Stream(chunks, summary_fails)
        import anthropic
        monkeypatch.setattr(anthropic, "AsyncAnthropic",
                            lambda *a, **k: types.SimpleNamespace(messages=_Messages()))
    return setup


def _events(gen):
    async def collect():
        return [json.loads(x[6:]) async for x in gen]
    return asyncio.run(collect())


def test_a_failed_research_pass_is_an_error_event(model):
    model(research_fails=_Overloaded())
    assert _events(agent.stream_chat(ASK)) == [{"type": "error", "detail": "Overloaded"}]


def test_a_failed_summary_is_an_error_event(model):
    model(chunks=["Half "], summary_fails=_Overloaded())
    assert _events(agent.stream_chat(ASK)) == [
        {"type": "text", "delta": "Half "}, {"type": "error", "detail": "Overloaded"}]


@pytest.mark.parametrize("fail,saved", [(_Overloaded(), ""), (None, "Half an answer")])
def test_only_a_finished_answer_is_saved(model, tmp_path, monkeypatch, fail, saved):
    monkeypatch.setattr(routes, "_SESSIONS_DIR", tmp_path)
    model(chunks=["Half ", "an answer"], summary_fails=fail)
    _events(routes._stream_and_log("mtg_t", ASK))
    [entry] = json.loads((tmp_path / "mtg_t.json").read_text())["exchanges"]
    assert (entry["user"], entry["assistant"]) == ("does it stack?", saved)


@pytest.mark.browser
def test_the_page_shows_a_status_line_and_does_not_send_the_error_back(browser):
    sent = []

    def serve(route):
        path = route.request.url.split("mtg.test", 1)[1].split("?")[0]
        if path == "/":
            return route.fulfill(content_type="text/html",
                                 body=(ROOT / "api/templates/mtg.html").read_text())
        if path == "/api/mtg/chat":
            sent.append(json.loads(route.request.post_data)["messages"])
            if len(sent) == 3:
                return route.fulfill(status=429, json={"detail": "Try again in 5 minutes."})
            evts = [{"type": "text", "delta": "Yes."}, {"type": "done"}]
            if len(sent) == 1:
                evts = [{"type": "text", "delta": "Half an "},
                        {"type": "error", "detail": "Overloaded"}]
            return route.fulfill(content_type="text/event-stream",
                                 body="".join(f"data: {json.dumps(e)}\n\n" for e in evts))
        f = ROOT / "web" / path.lstrip("/")
        return route.fulfill(path=str(f)) if f.is_file() else route.fulfill(status=404)

    pg = browser.new_page()
    pg.route("**/*", serve)
    pg.goto("http://mtg.test/")

    def ask(text):
        pg.fill("#msg-input", text)
        pg.press("#msg-input", "Enter")
        pg.wait_for_function("() => !streaming")

    ask("does it stack?")
    assert pg.locator(".msg.sys").all_inner_texts() == ["[ no answer: Overloaded ]"]
    assert "Half" not in pg.inner_text("#terminal")
    ask("again")
    assert [m["content"] for m in sent[1]] == ["does it stack?", "again"]
    assert pg.locator(".msg.assistant").last.inner_text().strip() == "Yes."
    assert "Half" not in pg.inner_text("#terminal")
    ask("and once more")        # refused: the server's own words, not its JSON
    assert pg.locator(".msg.sys").last.inner_text() == "[ no answer: Try again in 5 minutes. ]"
    pg.close()
