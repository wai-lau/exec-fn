"""What a page shows WHILE it loads: nothing may jump once its script, font or data arrives.

Each case holds one of those back and looks at the page as it is until then (measured 2026-12-29:
/rd's board fell by a third of the screen, the nav bar began as one lone icon).

    .venv/bin/pytest tests/test_page_load_browser.py -q
"""
import re

import pytest

pytest.importorskip("playwright.sync_api")

from fake_board import FakeBoard, card  # noqa: E402

pytestmark = pytest.mark.browser

_BOX = """s => { const r = document.querySelector(s).getBoundingClientRect();
  return [r.left, r.top, r.width, r.height].map(Math.round); }"""


@pytest.fixture
def open_page(request, browser, base_url, admin_headers):
    wide, tall, touch = getattr(request, "param", (390, 844, True))
    ctx = browser.new_context(extra_http_headers=admin_headers, has_touch=touch,
                              viewport={"width": wide, "height": tall})

    def go(path, hold=None, board=None):
        page = ctx.new_page()
        # /nightfall posts the saves it was given straight back; a look must not write
        page.route("**/api/gamesave/*", lambda r: r.abort())
        if board is not None:
            FakeBoard(page, board)
        if hold:
            page.route(re.compile(hold), lambda r: r.abort())
        page.goto(f"{base_url}{path}", wait_until="load")
        return page
    yield go
    ctx.close()


def test_the_nav_bar_has_its_height_before_its_font(open_page):
    with_font = open_page("/debug").evaluate(_BOX, ".exec-nav")
    assert open_page("/debug", hold=r"/fonts/").evaluate(_BOX, ".exec-nav") == with_font


@pytest.mark.parametrize("path", ["/debug", "/nightfall"])
@pytest.mark.parametrize("open_page", [(390, 844, True), (390, 844, False), (844, 390, True),
                                       (1096, 481, False)], indirect=True)
def test_a_page_keeps_the_bar_free_before_the_script_measures_it(open_page, path):
    page = open_page(path)
    bar = page.evaluate(_BOX, ".exec-nav")[3]
    page.evaluate("document.documentElement.style.removeProperty('--nav-h')")
    assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--nav-h')"
                         ) == f"{bar}px"


def test_a_bar_still_arriving_is_not_shown(open_page):
    page = open_page("/debug")
    shown = "getComputedStyle(document.querySelector('.exec-nav')).visibility"
    assert page.evaluate(shown) == "visible"
    page.evaluate("document.querySelector('.exec-nav + script').remove()")
    page.evaluate("while (document.querySelector('.exec-nav').nextSibling)"
                  " document.querySelector('.exec-nav').nextSibling.remove()")
    assert page.evaluate(shown) == "hidden"


def test_lines_wrap_the_same_before_the_font(open_page):
    """The stand-in font has Iosevka's letter width; the text's height must not change."""
    tall = "document.querySelector('main').getBoundingClientRect().height"
    before = open_page("/privacy", hold=r"/fonts/").evaluate(tall)
    assert abs(before - open_page("/privacy").evaluate(tall)) < 4


def test_the_month_stands_and_the_board_waits_until_the_cards_are_in(open_page):
    held = open_page("/rd", hold=r"/api/rd(\?|$)")
    ready = open_page("/rd", board=[])
    ready.wait_for_selector("#board .col")
    assert held.evaluate(_BOX, "#rd-calendar") == ready.evaluate(_BOX, "#rd-calendar")
    assert held.locator("#rd-calendar .cal-d").count() >= 28


_BOOKS = [card(f"b{i}", is_book=True, current_page=5, total_pages=50) for i in range(3)]


@pytest.mark.parametrize("open_page", [(390, 844, True), (1096, 481, False)], indirect=True)
def test_the_books_have_their_room_before_the_cards_are_in(open_page):
    """From the second visit on: the first one leaves the bar's height for it."""
    ready = open_page("/rd", board=_BOOKS)
    ready.wait_for_selector("#books-bar .book-item")
    held = open_page("/rd", hold=r"/api/rd(\?|$)")
    for part in ("#books-bar", "#rd-date", "#rd-calendar", "#rd-calendar .today"):
        assert held.evaluate(_BOX, part) == ready.evaluate(_BOX, part), part
    early = open_page("/rd", hold=r"/(rd|rd-split|rd-calendar)\.js")
    assert early.evaluate(_BOX, "#rd-date") == ready.evaluate(_BOX, "#rd-date")


def test_the_books_room_goes_when_the_last_book_does(open_page):
    open_page("/rd", board=_BOOKS).wait_for_selector("#books-bar .book-item")
    page = open_page("/rd", board=[card("a")])
    page.wait_for_selector("#board .card")
    assert page.evaluate(_BOX, "#books-bar")[3] == 0
    assert page.evaluate(_BOX, "#rd-date")[1] == 0


def test_cards_and_bars_keep_their_height_when_the_font_lands(open_page):
    cards = [card("a", due_date="2030-01-02"), card("r", is_reminder=True), *_BOOKS]
    tall = []
    for hold in (r"/fonts/", None):
        page = open_page("/rd", hold=hold, board=cards)
        page.wait_for_selector("#board .card")
        page.evaluate("document.fonts.ready.then(() => 1)")
        tall.append([page.evaluate(_BOX, part)[3]
                     for part in ("#board .card", ".rem-item", "#books-bar")])
    assert tall[0] == tall[1]


def test_hosaka_stands_before_its_font_and_the_mode_strip(open_page):
    """With the home computer on: its "offline" line takes room of its own."""
    parts = ("#tts-cb", "#tts-temperature", "#tts-text")
    page = open_page("/hosaka", hold=r"/api/hosaka/health")
    page.evaluate("document.getElementById('tts-status').textContent = ''")
    page.evaluate("document.getElementById('gpu-mode').hidden = false")
    ready = [page.evaluate(_BOX, part) for part in parts]
    held = open_page("/hosaka", hold=r"/fonts/|/(gpu-mode|tts)\.js")
    for part, there in zip(parts, ready):
        assert abs(held.evaluate(_BOX, part)[1] - there[1]) <= 3, part


def test_the_note_field_never_shows_as_a_bare_input(open_page):
    page = open_page("/rd", hold=r"/exec-bubble\.css", board=[])
    page.wait_for_selector("#exec-todo-input")
    assert page.evaluate("""(() => { const s = getComputedStyle(
        document.getElementById('exec-todo-input'));
        return [s.backgroundColor, s.borderTopWidth]; })()""") == ["rgba(0, 0, 0, 0)", "0px"]


def test_the_exec_button_starts_in_its_corner(open_page):
    page = open_page("/debug", hold=r"/exec-link\.js")
    left, top, width, height = page.evaluate(_BOX, "#exec-bubble")
    nav_top = page.evaluate(_BOX, ".exec-nav")[1]
    assert (left + width, top + height) == (390 - 14, nav_top - 10)
