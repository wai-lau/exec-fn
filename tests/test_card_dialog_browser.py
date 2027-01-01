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


def _breakdown(active, **done):
    steps = [{"id": n, "label": f"step {n}", "est_min": 10, "done": done.get(n, False),
              "created_at": f"2026-01-01T00:00:0{i}"} for i, n in enumerate(("n1", "n2"))]
    return {"stage": "nudging", "active_node": active,
            "graph": {"nodes": steps, "edges": [{"from": "n1", "to": "n2"}]}}


def test_saving_notes_keeps_a_nudge_that_moved_on_meanwhile(open_dialog):
    page, board = open_dialog(nudge=_breakdown("n1"))
    moved_on = _breakdown("n2", n1=True)
    board.by_id("c1")["nudge"] = moved_on      # the nudge loop, while the dialog is open
    page.click(".cg-est >> nth=0")             # looking at a step is not editing it
    page.fill("#cd-notes", "only a note")
    _press(page, "save")
    page.wait_for_selector("#cd-modal.open", state="hidden", timeout=4000)
    assert board.by_id("c1")["notes"] == "only a note"
    assert board.by_id("c1")["nudge"] == moved_on


def test_an_edited_step_is_saved_even_after_a_failed_try(open_dialog):
    page, board = open_dialog(nudge=_breakdown("n1"))
    board.fail["PATCH /api/rd"] = 500
    page.click('.cg-node[data-id="n1"] .cg-label')
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type("renamed step")
    _press(page, "save")
    page.wait_for_selector(TOAST["rd"], timeout=4000)
    board.fail.clear()
    _press(page, "save")
    page.wait_for_selector("#cd-modal.open", state="hidden", timeout=4000)
    assert board.by_id("c1")["nudge"]["graph"]["nodes"][0]["label"] == "renamed step"


def test_an_impossible_date_is_not_saved(open_dialog):
    page, board = open_dialog(due_date=day(40))
    page.fill("#cd-due", "13/45")
    _press(page, "save")
    page.wait_for_selector(TOAST["rd"], timeout=4000)
    assert board.patches() == []


def test_a_card_that_does_not_open_says_so(open_dialog):
    page, board = open_dialog()
    page.evaluate("() => cdClose()")
    board.fail["GET /api/rd"] = "drop"
    page.click('[data-id="c1"]')
    page.wait_for_selector(TOAST["rd"], timeout=4000)
    assert "could not open the card" in page.text_content(TOAST["rd"])


def test_a_failed_breakdown_says_so(open_dialog):
    page, board = open_dialog()
    board.fail["POST /api/rd/c1/recalc"] = 500
    page.click("#cd-breakdown")
    page.wait_for_selector(TOAST["rd"], timeout=4000)
    assert "breakdown failed" in page.text_content(TOAST["rd"])
    assert page.is_enabled("#cd-breakdown")


def test_a_save_keeps_what_changed_elsewhere_while_the_dialog_was_open(open_dialog):
    """Exec adds a note and another device finishes the card; here only the title changes."""
    page, board = open_dialog(notes="old note", category="Self")
    board.by_id("c1").update(notes="old note\nadded by Exec", column="archives", size="boulder")
    page.fill("#cd-title", "new title")
    _press(page, "save")
    page.wait_for_selector("#cd-modal.open", state="hidden", timeout=4000)
    now = board.by_id("c1")
    assert (now["title"], now["notes"]) == ("new title", "old note\nadded by Exec")
    assert (now["column"], now["size"]) == ("archives", "boulder")


def test_closing_an_untouched_dialog_writes_nothing(open_dialog):
    page, board = open_dialog(category="from the calendar", notes=" spaced ", estimated_time=95)
    page.click("#cd-modal", position={"x": 2, "y": 2})      # a tap beside the card saves
    page.wait_for_selector("#cd-modal.open", state="hidden", timeout=4000)
    assert board.patches() == []


def test_every_edited_field_is_sent(open_dialog):
    page, board = open_dialog()
    page.fill("#cd-title", "T")
    page.fill("#cd-notes", "N")
    page.fill("#cd-prep", "30m")
    page.fill("#cd-dur", "1h")
    page.select_option("#cd-size", "plan")
    page.select_option("#cd-cat", "Hobby")
    for box in ("norollover", "book", "recurring"):
        page.check(f"#cd-{box}")
    page.select_option("#cd-recur", "month")
    page.fill("#cd-current-page", "7")
    page.fill("#cd-total-pages", "90")
    _press(page, "save")
    page.wait_for_selector("#cd-modal.open", state="hidden", timeout=4000)
    [patch] = [body["cards"][0] for body in board.patches()]
    assert patch == {"id": "c1", "title": "T", "notes": "N", "prep_time": 30,
                     "estimated_time": 90, "size": "plan", "category": "Hobby",
                     "no_rollover": True, "is_book": True, "recur_type": "month",
                     "current_page": 7, "total_pages": 90}


def test_a_deleted_card_says_so_and_keeps_the_text(open_dialog):
    page, board = open_dialog()
    board.fail["PATCH /api/rd"] = 410
    page.fill("#cd-notes", "typed")
    _press(page, "save")
    page.wait_for_selector(TOAST["rd"], timeout=4000)
    assert "deleted" in page.text_content(TOAST["rd"])
    assert page.input_value("#cd-notes") == "typed"
