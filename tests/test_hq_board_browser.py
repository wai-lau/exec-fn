"""The /hq board page: rebuilds and saves (WebKit / playwright).

The board is made up (tests/fake_board.py): no `/api/*` call reaches the app.

    .venv/bin/pytest tests/test_hq_board_browser.py -q
"""
from datetime import datetime

import pytest

pytest.importorskip("playwright.sync_api")

from fake_board import COUNT_SORTABLES, card, day, open_board  # noqa: E402

pytestmark = pytest.mark.browser


@pytest.fixture
def hq(browser, base_url, admin_headers):
    """/hq with one card on today's timeline (t) and two tomorrow (a, b)."""
    now = datetime.now().hour * 60          # the timeline opens on the current hour
    start = min(now + 1440 if now < 270 else now, 1590)
    page, board = open_board(browser, base_url, admin_headers, "hq", [
        card("t", "hq", scheduled_day=day(), dir_start_min=start, estimated_time=120),
        card("a", "hq", scheduled_day=day(1), order=0),
        card("b", "hq", scheduled_day=day(1), order=1),
    ], viewport={"width": 1280, "height": 900})
    yield page, board
    page.context.close()


def test_rebuilds_do_not_pile_up_sortables(hq):
    page, _ = hq
    assert page.evaluate(COUNT_SORTABLES) == 0


def _wait_for_held(page, board):
    while not board.held:
        page.wait_for_timeout(20)


def test_a_card_dropped_on_another_day_stays_there_after_a_slow_save(hq):
    page, board = hq
    board.hold.add("PATCH /api/hq")
    block = page.locator('.dir-block[data-id="t"]').bounding_box()
    row = page.locator(f"#hq-list-{day(1)}").bounding_box()
    page.mouse.move(block["x"] + 20, block["y"] + 10)
    page.mouse.down()
    page.mouse.move(row["x"] + row["width"] / 2, row["y"] + row["height"] / 2, steps=5)
    page.mouse.up()
    _wait_for_held(page, board)
    page.wait_for_timeout(900)
    board.release()
    page.wait_for_selector(f'#hq-list-{day(1)} [data-id="t"]', timeout=4000)
    assert page.locator('.dir-block[data-id="t"]').count() == 0


def test_an_unscheduled_card_stays_off_after_a_slow_save(hq):
    page, board = hq
    board.hold.add("PATCH /api/hq")
    page.evaluate("""() => Sortable.get(document.getElementById("hq-unschedule"))
        .options.onAdd({item: document.querySelector('.hq-card[data-id="a"]')})""")
    _wait_for_held(page, board)
    page.wait_for_timeout(900)
    board.release()
    page.wait_for_timeout(600)
    assert board.by_id("a")["scheduled_day"] is None
    assert page.locator('[data-id="a"]').count() == 0
    assert page.locator('[data-id="b"]').count() == 1


@pytest.mark.parametrize("failure", [500, "drop"])
def test_a_failed_reload_keeps_the_board(hq, failure):
    page, board = hq
    board.fail["GET /api/hq"] = failure
    page.evaluate("() => load(weekStart).catch(() => {})")
    page.wait_for_selector("#hq-toast.show", timeout=4000)
    assert "could not load" in page.text_content("#hq-toast")
    assert page.locator(".hq-card:visible").count() == 2


def test_a_reload_waits_for_the_held_card(hq):
    page, board = hq
    board.by_id("b")["title"] = "renamed elsewhere"
    board.hold.add("GET /api/hq")
    page.evaluate("() => { load(weekStart); }")
    _wait_for_held(page, board)
    page.evaluate(f"""() => {{
        window.list = document.getElementById("hq-list-{day(1)}");
        window.held = list.querySelector(".hq-card");
        Sortable.get(list).options.onStart();
    }}""")
    board.release()
    page.wait_for_timeout(600)
    assert page.evaluate("() => window.held.isConnected")
    page.evaluate("() => Sortable.get(list).options.onEnd({item: held, from: list, to: list})")
    page.wait_for_selector(".hq-card >> text=renamed elsewhere", timeout=4000)


def test_the_timeline_still_fits_the_window_after_a_rebuild(hq):
    page, _ = hq
    page.evaluate("() => { buildBoard(); }")
    page.wait_for_timeout(200)
    page.set_viewport_size({"width": 1280, "height": 600})
    page.wait_for_function("""() => {
        const h = document.getElementById("hq-tl-wrap").clientHeight;
        return Math.abs(TL_PX * TL_VIEW_MIN - h) < 2;
    }""", timeout=4000)


def test_a_card_due_later_moves_to_today_without_a_warning(hq):
    page, _ = hq
    page.evaluate(f"""() => {{
        const item = document.querySelector('.hq-card[data-id="a"]');
        item.dataset.due = "{day(3)}";
        const list = document.getElementById("hq-list-{day(1)}");
        Sortable.get(list).options.onEnd(
            {{item, from: list, to: document.getElementById("hq-tl-wrap")}});
    }}""")
    page.wait_for_timeout(300)
    assert page.locator("#hq-toast.show").count() == 0


@pytest.mark.parametrize("leave", ["pagehide", "visibilitychange"])
def test_a_drop_is_saved_when_the_page_is_left_at_once(hq, leave):
    page, board = hq
    page.evaluate("""leave => {
        queueUpdate("a", "2031-05-06", 3);
        Object.defineProperty(document, "hidden", {value: true, configurable: true});
        (leave === "pagehide" ? window : document).dispatchEvent(new Event(leave));
        clearTimeout(saveTimer);          // what a closed or frozen page does to it
    }""", leave)
    page.wait_for_timeout(300)
    assert board.by_id("a")["scheduled_day"] == "2031-05-06"
    assert len(board.patches("/api/hq")) == 1


def test_a_timeline_drag_sends_only_what_it_moved(hq):
    """A note written between the read and the write stays."""
    page, board = hq
    page.evaluate("""async () => { await saveEstimatedTime("t", 45);
                                   await saveStartTime("t", 600); }""")
    for body in board.patches():
        assert set(body["cards"][0]) <= {"id", "estimated_time", "dir_start_min",
                                         "scheduled_time", "due_date"}
    assert board.by_id("t")["estimated_time"] == 45
    assert board.by_id("t")["dir_start_min"] == 600
