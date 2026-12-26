"""/mtg still loads, sends and shows a reply (it shares its chat files with other pages)."""
import json

import pytest

pytest.importorskip("playwright.sync_api")

pytestmark = pytest.mark.browser


@pytest.fixture
def mtg(browser, base_url, admin_headers):
    contexts = []

    def _open(query=""):
        ctx = browser.new_context(extra_http_headers=admin_headers)
        contexts.append(ctx)
        pg = ctx.new_page()
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        frames = [{"type": "text", "delta": "Trample carries "},
                  {"type": "text", "delta": "the extra damage over."}, {"type": "done"}]
        pg.route("**/api/mtg/chat*", lambda r: r.fulfill(
            status=200, content_type="text/event-stream",
            body="".join(f"data: {json.dumps(f)}\n\n" for f in frames)))
        pg.goto(f"{base_url}/mtg{query}", wait_until="load")
        return pg

    yield _open
    for ctx in contexts:
        ctx.close()


def test_a_question_gets_its_reply_on_the_page(mtg):
    pg = mtg()
    pg.click("#msg-input")
    pg.keyboard.type("what does trample do")
    pg.keyboard.press("Enter")
    pg.wait_for_function(
        "() => document.getElementById('terminal').textContent.includes('extra damage over.')",
        timeout=10_000)
    assert not pg.errors
    assert pg.locator(".kb-debug").count() == 0       # only with ?kbdebug


def test_kbdebug_shows_the_keyboard_numbers(mtg):
    pg = mtg("?kbdebug")
    assert "input-bar" in pg.locator(".kb-debug").inner_text()
    assert not pg.errors
