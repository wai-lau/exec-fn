"""The /rd board page: what a drag saves and when the board reloads (WebKit / playwright).

The board is made up (tests/fake_board.py): no `/api/*` call reaches the app.

    .venv/bin/pytest tests/test_rd_board_browser.py -q
"""
import pytest

pytest.importorskip("playwright.sync_api")

from fake_board import COUNT_SORTABLES, card, day, open_board  # noqa: E402

pytestmark = pytest.mark.browser

# Move the first r&d card to the end of a column, the way a drop leaves the DOM,
# then save as the drag's onEnd does.
_DRAG_FIRST_TO = """col => {
  document.getElementById("col-" + col).append(document.querySelector("#col-rd .card"));
  return save();
}"""


@pytest.fixture
def rd(browser, base_url, admin_headers):
    """/rd with three r&d cards (a, b, c) and one hq card (h)."""
    page, board = open_board(browser, base_url, admin_headers, "rd", [
        card("a", order=0), card("b", order=1), card("c", order=2),
        card("h", "hq", scheduled_day=day(1)),
    ])
    yield page, board
    page.context.close()


def test_a_drag_leaves_cards_moved_elsewhere_alone(rd):
    """c and h were archived on another device after this page loaded. A reorder
    here renumbers c, but must not send either one's old column."""
    page, board = rd
    board.by_id("c")["column"] = board.by_id("h")["column"] = "archives"
    page.evaluate(_DRAG_FIRST_TO, "rd")
    assert board.by_id("c")["column"] == "archives"
    assert board.by_id("h")["column"] == "archives"
    assert board.patches() == [{"cards": [
        {"id": "b", "order": 0}, {"id": "c", "order": 1}, {"id": "a", "order": 2}]}]


def test_a_card_that_changed_column_sends_it(rd):
    page, board = rd
    page.evaluate(_DRAG_FIRST_TO, "hq")
    assert {"id": "a", "column": "hq", "order": 1} in board.patches()[0]["cards"]
    assert board.by_id("a")["column"] == "hq"


def test_nothing_moved_sends_nothing(rd):
    page, board = rd
    page.evaluate("() => save()")
    assert board.sent == []


def test_board_reloads_when_it_comes_back_in_front(rd):
    page, board = rd
    board.by_id("a")["title"] = "renamed elsewhere"
    page.evaluate("""() => {
      const real = Date.now;
      const show = state => {
        Object.defineProperty(document, "visibilityState", {value: state, configurable: true});
        document.dispatchEvent(new Event("visibilitychange"));
      };
      show("hidden");
      Date.now = () => real() + 31000;
      show("visible");
      Date.now = real;
    }""")
    page.wait_for_selector("#col-rd >> text=renamed elsewhere", timeout=4000)


def test_rebuilds_do_not_pile_up_sortables(rd):
    page, _ = rd
    assert page.evaluate(COUNT_SORTABLES) == 0
