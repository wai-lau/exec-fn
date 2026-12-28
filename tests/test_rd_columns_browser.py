"""The top of /rd: three columns, or two halves on an upright phone (WebKit / playwright).

The board is made up (tests/fake_board.py): no `/api/*` call reaches the app.

    .venv/bin/pytest tests/test_rd_columns_browser.py -q
"""
import pytest

pytest.importorskip("playwright.sync_api")

from fake_board import card, day, open_board  # noqa: E402

pytestmark = pytest.mark.browser

_BOXES = """() => Object.fromEntries(
  ["books-bar", "reminders-bar", "rd-date", "rd-calendar", "rd-notes", "board"].map(id => {
    const r = document.getElementById(id).getBoundingClientRect();
    return [id, { left: r.left, top: r.top, right: r.right, bottom: r.bottom }];
  }))"""


def _cards():
    return ([card("a"), card("h", "hq", scheduled_day=day(1))]
            + [card(f"b{i}", is_book=True, current_page=9, total_pages=90) for i in range(4)]
            + [card(f"m{i}", is_reminder=True, due_date=day(6 + i)) for i in range(8)])


@pytest.fixture
def open_rd(browser, base_url, admin_headers):
    pages = []

    def _open(width, height):
        page, _ = open_board(browser, base_url, admin_headers, "rd", _cards(),
                             viewport={"width": width, "height": height})
        pages.append(page)
        # `fonts.ready` can answer before a late webfont was even asked for: ask for the bars' own
        page.evaluate("""() => Promise.all(['books-bar', 'rd-calendar'].map(id =>
          document.fonts.load(getComputedStyle(document.getElementById(id)).font)))""")
        seen = None
        for _ in range(20):  # the bars change height when their webfont lands
            page.wait_for_timeout(300)
            last, seen = seen, page.evaluate(_BOXES)
            if seen == last:
                break
        return page
    yield _open
    for page in pages:
        page.context.close()


def _redrawn(page):
    """The fit runs in the next animation frame, late in a slow headless browser."""
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")


def _near(a, b):
    return abs(a - b) <= 1


@pytest.mark.parametrize("width,height", [(1096, 481), (1440, 900), (1000, 700),
                                          (814, 430), (667, 375)])
def test_the_calendar_is_a_middle_column(open_rd, width, height):
    b = open_rd(width, height).evaluate(_BOXES)
    assert b["rd-date"]["top"] == 0 and b["rd-notes"]["top"] == 0 and b["books-bar"]["top"] == 0
    assert _near(b["books-bar"]["right"], b["rd-calendar"]["left"])
    assert _near(b["rd-calendar"]["right"], b["rd-notes"]["left"])
    for column in ("reminders-bar", "rd-calendar", "rd-notes"):  # all end at the board
        assert _near(b[column]["bottom"], b["board"]["top"]), column


def test_a_short_window_leaves_the_cards_the_most(open_rd):
    page = open_rd(1096, 481)
    assert page.evaluate(_BOXES)["board"]["top"] <= 0.45 * 481
    clipped = page.evaluate("""() => [...document.querySelectorAll('#rd-calendar .cal-d:not(.cw)')]
      .filter(d => d.scrollHeight > d.clientHeight + 1).length""")
    assert clipped == 0
    # this week's gold outline runs outside its cells: none of them may cut it off
    assert page.evaluate("""() => [...document.querySelectorAll('#rd-calendar .cal-d.cw')]
      .every(d => getComputedStyle(d).overflow === 'visible')""")


def test_the_reminders_show_whole_chips(open_rd):
    left = open_rd(1096, 481).evaluate("""() => {
      const bar = document.getElementById('reminders-bar');
      return bar.clientHeight % bar.firstElementChild.getBoundingClientRect().height;
    }""")
    assert left <= 0.5 or left >= 20  # a rounding crumb, not part of a chip


def test_the_handles_move_the_lines_and_reset(open_rd):
    page = open_rd(1440, 900)
    before = page.evaluate(_BOXES)

    def drag(selector, dx, dy):
        r = page.locator(selector).bounding_box()
        x, y = r["x"] + min(r["width"] / 2, 700), r["y"] + min(r["height"] / 2, 100)
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + dx, y + dy, steps=4)
        page.mouse.up()
        _redrawn(page)

    drag(".rd-split-v1", 60, 0)
    drag(".rd-split-v:not(.rd-split-v1)", 80, 0)
    drag(".rd-split-h", 0, 90)
    moved = page.evaluate(_BOXES)
    assert abs(moved["rd-calendar"]["left"] - before["rd-calendar"]["left"] - 60) <= 4
    assert abs(moved["rd-calendar"]["right"] - before["rd-calendar"]["right"] - 80) <= 4
    assert abs(moved["board"]["top"] - before["board"]["top"] - 90) <= 6
    for handle in (".rd-split-v1", ".rd-split-v:not(.rd-split-v1)", ".rd-split-h"):
        page.locator(handle).dispatch_event("dblclick")
    _redrawn(page)
    assert page.evaluate(_BOXES) == before


def test_a_sideways_phone_leaves_room_for_cards(open_rd):
    page = open_rd(814, 430)
    cells = page.locator("#rd-calendar .cal-d").count()
    sixth_week = 30 if cells > 35 else 0  # some dates show six weeks; each row is 30 px
    assert page.evaluate(_BOXES)["board"]["top"] <= 0.45 * 430 + sixth_week
    tiny = page.evaluate("""() => [...document.querySelectorAll('#rd-calendar .cal-n')]
      .filter(n => parseFloat(getComputedStyle(n).fontSize) < 11).length""")
    assert tiny == 0  # the dates stay readable
    assert page.evaluate("""() => getComputedStyle(document.getElementById('col-rd'))
      .gridTemplateColumns.split(' ').length""") == 2


@pytest.mark.parametrize("width,height", [(430, 932), (768, 1024)])
def test_an_upright_phone_or_tablet_keeps_its_two_halves(open_rd, width, height):
    b = open_rd(width, height).evaluate(_BOXES)
    assert _near(b["rd-calendar"]["top"], b["rd-date"]["bottom"])
    assert _near(b["rd-date"]["top"], b["books-bar"]["bottom"])
    assert _near(b["reminders-bar"]["top"], b["rd-calendar"]["bottom"])
    assert b["rd-calendar"]["right"] == b["rd-notes"]["left"] == width / 2
    assert _near(b["board"]["top"], b["reminders-bar"]["bottom"])
