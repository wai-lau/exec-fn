"""The reload after the morning run waits for anything typed and not saved (WebKit).

The board is made up (tests/fake_board.py); the test answers /api/nightly itself.

    .venv/bin/pytest tests/test_nightly_reload_browser.py -q
"""
import json

import pytest

pytest.importorskip("playwright.sync_api")

from fake_board import card, open_board  # noqa: E402

pytestmark = pytest.mark.browser

HIDDEN = """on => { Object.defineProperty(document, "hidden", {value: on, configurable: true});
                    document.dispatchEvent(new Event("visibilitychange")); }"""


@pytest.fixture
def rd(browser, base_url, admin_headers):
    """(page, board, morning): /rd open; morning() is the run finishing and the page asking."""
    page, board = open_board(browser, base_url, admin_headers, "rd", [card("c1")])
    stamp = {"at": "one"}
    page.route("**/api/nightly", lambda route: route.fulfill(
        status=200, content_type="application/json", body=json.dumps(stamp)))
    page.reload(wait_until="networkidle")
    page.evaluate("() => { window.sameLoad = true; }")

    def morning():
        stamp["at"] = "two"
        page.evaluate(HIDDEN, False)
        page.wait_for_timeout(500)

    yield page, board, morning
    page.context.close()


def _reloaded(page):
    return not page.evaluate("() => !!window.sameLoad")


def test_an_idle_page_reloads(rd):
    page, _, morning = rd
    morning()
    assert _reloaded(page)


def test_a_card_being_edited_is_saved_first(rd):
    page, board, morning = rd
    page.click('[data-id="c1"]')
    page.wait_for_selector("#cd-modal.open")
    page.fill("#cd-notes", "typed before 4:30")
    morning()
    page.hover(".cd-actions >> text=save")
    page.mouse.down()                       # takes the focus out of the field
    page.wait_for_timeout(300)
    assert not _reloaded(page)
    page.mouse.up()
    page.wait_for_selector("#cd-modal.open", state="hidden", timeout=4000)
    assert board.by_id("c1")["notes"] == "typed before 4:30"
    morning()
    assert _reloaded(page)


@pytest.mark.parametrize("draft", ["note", "message"])
def test_a_draft_survives_in_a_page_that_is_not_in_front(rd, draft):
    page, _, morning = rd
    if draft == "note":
        page.fill("#exec-todo-input", "half a note")
    else:
        page.evaluate("() => { document.getElementById('exec-minput').textContent = 'half'; }")
    page.evaluate("() => document.activeElement.blur()")
    morning()
    assert not _reloaded(page)
    page.evaluate("""() => { document.getElementById('exec-todo-input').value = '';
                             document.getElementById('exec-minput').textContent = ''; }""")
    morning()
    assert _reloaded(page)
