"""The long-term notes on /debug: one is edited or deleted on its own, and a failed save shows.

    .venv/bin/pytest tests/test_debug_notes_browser.py -q
"""
import json

import pytest

pytest.importorskip("playwright.sync_api")

pytestmark = pytest.mark.browser

NOTES = [{"date": "2026-01-01", "note": "Likes tea"}, {"date": "2026-01-02", "note": "Has a cat"}]


@pytest.fixture
def debug(browser, base_url, admin_headers):
    """/debug over a made-up server: (page, sent bodies, the server's state)."""
    ctx = browser.new_context(extra_http_headers=admin_headers)
    page, sent, server = ctx.new_page(), [], {"notes": list(NOTES), "status": 200}

    def answer(route):
        if route.request.method == "GET":
            body = {"notes": server["notes"]} if "context" in route.request.url else {}
            return route.fulfill(json=body)
        sent.append(json.loads(route.request.post_data))
        return route.fulfill(status=server["status"], json={"notes": server["notes"]})
    page.route("**/api/**", answer)
    page.goto(base_url + "/debug", wait_until="domcontentloaded")
    page.wait_for_selector(".dbg-note")
    yield page, sent, server
    ctx.close()


def _open(page, text):
    page.locator(".dbg-note", has_text=text).locator(".dbg-note-x").click()


def test_only_the_changed_note_is_sent_and_the_answer_is_drawn(debug):
    page, sent, server = debug
    _open(page, "Likes tea")
    server["notes"] = [{**NOTES[0], "note": "Likes coffee"}, NOTES[1],
                       {"date": "2026-01-03", "note": "Walks at noon"}]
    page.fill(".dbg-note-edit", " Likes coffee ")
    page.keyboard.press("Enter")
    page.wait_for_selector("text=Walks at noon")     # noted since the page loaded
    assert sent == [{"was": NOTES[0], "note": "Likes coffee"}]
    assert page.locator(".dbg-note-text").all_inner_texts() == [
        "Walks at noon", "Has a cat", "Likes coffee"]
    _open(page, "Has a cat")
    server["notes"] = [NOTES[0]]
    page.click(".dbg-note-del")
    page.wait_for_function("document.querySelectorAll('.dbg-note').length === 1")
    assert sent[1] == {"was": NOTES[1], "note": None}


@pytest.mark.parametrize("status, says", [(409, "reload the page"), (500, "not saved")])
def test_a_failed_save_keeps_the_typed_text_and_says_so(debug, status, says):
    page, _sent, server = debug
    server["status"] = status
    _open(page, "Likes tea")
    page.fill(".dbg-note-edit", "Likes coffee")
    page.click(".dbg-note-save")
    page.wait_for_selector(f".dbg-note-save[title*='{says}']")
    assert page.input_value(".dbg-note-edit") == "Likes coffee"
