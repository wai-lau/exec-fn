"""The /hq board page: rebuilds and saves (WebKit / playwright).

The board is made up (tests/fake_board.py): no `/api/*` call reaches the app.

    .venv/bin/pytest tests/test_hq_board_browser.py -q
"""
import pytest

pytest.importorskip("playwright.sync_api")

from fake_board import COUNT_SORTABLES, card, day, open_board  # noqa: E402

pytestmark = pytest.mark.browser


@pytest.fixture
def hq(browser, base_url, admin_headers):
    """/hq with one card on today's timeline (t) and two tomorrow (a, b)."""
    page, board = open_board(browser, base_url, admin_headers, "hq", [
        card("t", "hq", scheduled_day=day(), dir_start_min=600, estimated_time=120),
        card("a", "hq", scheduled_day=day(1), order=0),
        card("b", "hq", scheduled_day=day(1), order=1),
    ], viewport={"width": 1280, "height": 900})
    yield page, board
    page.context.close()


def test_rebuilds_do_not_pile_up_sortables(hq):
    page, _ = hq
    assert page.evaluate(COUNT_SORTABLES) == 0
