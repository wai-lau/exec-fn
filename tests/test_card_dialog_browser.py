"""The card dialog keeps what was typed until the server has it (WebKit / playwright).

The board is made up (tests/fake_board.py): no `/api/*` call reaches the app.

    .venv/bin/pytest tests/test_card_dialog_browser.py -q
"""
import pytest

pytest.importorskip("playwright.sync_api")

from fake_board import card, day, open_board  # noqa: E402

pytestmark = pytest.mark.browser

TOAST = {"rd": "#rd-toast.show", "hq": "#hq-toast.show"}


@pytest.fixture
def open_dialog(browser, base_url, admin_headers):
    """Open /rd or /hq and the dialog of card `c1`."""
    pages = []

    def _open(name="rd", **fields):
        column = {"rd": {"column": "rd"}, "hq": {"column": "hq", "scheduled_day": day(1)}}[name]
        page, board = open_board(browser, base_url, admin_headers, name,
                                 [card("c1", **{**column, **fields}), card("c2")])
        pages.append(page)
        page.click('[data-id="c1"]')
        page.wait_for_selector("#cd-modal.open")
        return page, board

    yield _open
    for page in pages:
        page.context.close()


def _press(page, label):
    page.click(f".cd-actions >> text={label}")


@pytest.mark.parametrize("name, button, failure", [
    ("rd", "save", 500), ("rd", "done", "drop"), ("rd", "chat", 500),
    ("hq", "save", "drop"), ("hq", "exile", 500),
])
def test_failed_save_keeps_the_dialog_and_the_text(open_dialog, name, button, failure):
    page, board = open_dialog(name)
    board.fail["PATCH /api/rd"] = failure
    page.fill("#cd-notes", "typed and not saved yet")
    _press(page, button)
    page.wait_for_selector(TOAST[name], timeout=4000)
    assert "save failed" in page.text_content(TOAST[name])
    assert page.is_visible("#cd-modal.open")
    assert page.input_value("#cd-notes") == "typed and not saved yet"

    # The next save goes through, and a failed done or exile does not ride along.
    board.fail.clear()
    _press(page, "save")
    page.wait_for_selector("#cd-modal.open", state="hidden", timeout=4000)
    assert board.by_id("c1")["notes"] == "typed and not saved yet"
    assert board.by_id("c1")["column"] == name


def test_failed_note_edit_keeps_the_new_text(browser, base_url, admin_headers):
    page, board = open_board(browser, base_url, admin_headers, "rd", [card("c1")])
    try:
        board.todos = [{"id": "t1", "text": "old words", "done": False}]
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector(".exec-todo-text")
        board.fail["PATCH /api/todos/t1"] = 500
        page.click(".exec-todo-text")
        page.keyboard.type("new words")
        page.keyboard.press("Enter")
        page.wait_for_selector(TOAST["rd"], timeout=4000)
        assert "not saved" in page.text_content(TOAST["rd"])
        assert page.text_content(".exec-todo-text") == "new words"

        # Leaving the row again sends the same words once more.
        board.fail.clear()
        page.click(".exec-todo-text")
        page.keyboard.press("Enter")
        page.wait_for_function("() => document.querySelector('.exec-todo').dataset.text"
                               " === 'new words'", timeout=4000)
    finally:
        page.context.close()


@pytest.mark.parametrize("status", [None, 500])
def test_unreadable_date_does_not_erase_the_stored_one(open_dialog, status):
    """No answer (500) and "could not read it" (iso null) both stop the save."""
    page, board = open_dialog(due_date=day(40))
    board.fail["POST /api/parse_date"] = status
    page.fill("#cd-due", "whenever it suits")
    _press(page, "save")
    page.wait_for_selector(TOAST["rd"], timeout=4000)
    assert "date not understood" in page.text_content(TOAST["rd"])
    assert page.is_visible("#cd-modal.open")
    assert page.input_value("#cd-due") == "whenever it suits"
    assert board.patches() == []


@pytest.mark.parametrize("text, parsed, stored", [
    ("", None, None), ("a week on tuesday", "2031-05-06", "2031-05-06"),
])
def test_emptied_date_clears_and_a_read_one_is_saved(open_dialog, text, parsed, stored):
    page, board = open_dialog(due_date=day(40))
    board.parsed_date = parsed
    page.fill("#cd-due", text)
    _press(page, "save")
    page.wait_for_selector("#cd-modal.open", state="hidden", timeout=4000)
    assert board.by_id("c1")["due_date"] == stored


@pytest.mark.parametrize("button, column", [("done", "archives"), ("exile", "exile")])
def test_done_and_exile_save_what_was_typed(open_dialog, button, column):
    page, board = open_dialog(due_date=day(40))
    board.parsed_date = "2031-05-06"
    page.fill("#cd-notes", "closing words")
    page.fill("#cd-due", "a week on tuesday")
    _press(page, button)
    page.wait_for_selector("#cd-modal.open", state="hidden", timeout=4000)
    [patch] = [body["cards"][0] for body in board.patches()]
    assert patch["column"] == column
    assert patch["notes"] == "closing words"
    assert patch["due_date"] == "2031-05-06"
