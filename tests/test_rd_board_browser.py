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


_CHANGED = "() => window.dispatchEvent(new Event('exec:cards-changed'))"
_COLUMN = "Sortable.get(document.getElementById('col-rd')).options"


def test_live_update_keeps_the_search(rd):
    page, board = rd
    page.click("#rd-search")
    page.keyboard.type("card a")
    board.by_id("a")["title"] = "card a, renamed"
    page.evaluate(_CHANGED)
    page.wait_for_selector("#col-rd >> text=card a, renamed", timeout=4000)
    page.keyboard.type(",")      # still focused, caret still at the end
    assert page.input_value("#rd-search") == "card a,"
    assert page.locator("#board .card:visible").count() == 1


@pytest.mark.parametrize("asked", ["while held", "just before"])
def test_live_update_waits_for_the_held_card(rd, asked):
    """`just before`: the reload was already fetching when the card was picked up."""
    page, board = rd
    board.by_id("b")["title"] = "renamed elsewhere"
    if asked == "just before":
        board.hold.add("GET /api/rd")
        page.evaluate(_CHANGED)
        while not board.held:
            page.wait_for_timeout(20)
    page.evaluate(f"() => {{ window.held = document.querySelector('#col-rd .card');"
                  f" {_COLUMN}.onStart(); }}")
    if asked == "just before":
        board.release()
    else:
        page.evaluate(_CHANGED)
    page.wait_for_timeout(600)
    assert page.evaluate("() => window.held.isConnected")
    page.evaluate(f"() => {_COLUMN}.onEnd()")
    page.wait_for_selector("#col-rd >> text=renamed elsewhere", timeout=4000)


def test_a_move_that_failed_to_save_goes_with_the_next_save(rd):
    """Offline: the save and the reload after it both fail, so the card stays on
    screen in its new column while the server still has the old one."""
    page, board = rd
    board.fail = {"PATCH /api/rd": "drop", "GET /api/rd": "drop"}
    page.evaluate(_DRAG_FIRST_TO, "hq")
    page.wait_for_selector("#rd-toast.show", timeout=4000)
    assert board.by_id("a")["column"] == "rd"
    assert page.locator('#col-hq [data-id="a"]').count() == 1

    board.fail = {}
    page.evaluate("() => save()")
    assert board.by_id("a")["column"] == "hq"
