"""/yt-dlp in a browser (WebKit / playwright): from a pasted link to the saved file.

The page is the app's own; what its API answers is made up here, so nothing is downloaded.

    .venv/bin/pytest tests/test_ytdlp_browser.py -q
"""
import hashlib
import json

import pytest

from conftest import API_KEY, guest_token

pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser

JOB = {"job": "j" * 22, "state": "waiting", "error": "", "title": "", "percent": 0, "bytes": 0,
       "ext": "", "seconds": 0}
OPEN = {"ok": True, "message": "", "left": 5}


class Api:
    """What the site answers; `jobs` is given out one per look, the last one again and again."""

    def __init__(self, state=OPEN, jobs=(), start=(200, JOB)):
        self.state, self.jobs, self.start, self.asked = state, list(jobs), start, []
        self.gone = False

    def __call__(self, route):
        req, path = route.request, route.request.url.split("/api/yt-dlp")[1]
        if req.method == "POST":
            self.asked.append((path, req.post_data_json))
        if path == "/state":
            status, data = 200, self.state
        elif path == "/guests":
            self.state["guests"]["open"] = req.post_data_json["open"]
            status, data = 200, {}
        elif self.gone:
            status, data = 404, {"detail": {"error": "gone", "message": "Gone."}}
        elif req.method == "POST":
            status, data = self.start
        else:
            now = self.jobs.pop(0) if len(self.jobs) > 1 else self.jobs[0]
            status, data = 200, {**JOB, **now}
        route.fulfill(status=status, content_type="application/json", body=json.dumps(data))


@pytest.fixture
def visit(browser, base_url):
    pages = []

    def go(api, owner=False, width=390, height=844):
        name, value = "guest_session", guest_token(base_url)
        if owner:
            name, value = "session", hashlib.sha256(f"session:{API_KEY}".encode()).hexdigest()
        ctx = browser.new_context(viewport={"width": width, "height": height})
        ctx.add_cookies([{"name": name, "value": value, "url": base_url}])
        page = ctx.new_page()
        page.route("**/api/yt-dlp/**", api)
        page.goto(f"{base_url}/yt-dlp")
        pages.append(ctx)
        return page
    yield go
    for ctx in pages:
        ctx.close()


def said(page, text):
    page.wait_for_function(
        "t => document.getElementById('yt-say').textContent.includes(t)", arg=text, timeout=8000)


READY = {"state": "ready", "title": "A song", "percent": 100, "bytes": 2_500_000,
         "ext": "opus"}


def test_from_a_link_to_the_saved_file(visit, base_url):
    api = Api(jobs=[{"state": "downloading", "title": "A song", "percent": 40}, READY])
    page = visit(api)
    assert page.locator("#yt-save").is_hidden()
    page.fill("#yt-link", "youtu.be/abcDEF_-123")      # no https://, as a phone may share it
    page.keyboard.press("Enter")
    said(page, "40%")
    assert page.locator("#yt-get").is_disabled()
    said(page, "Ready: 2.5 MB, opus")
    assert api.asked == [("/jobs", {"link": "youtu.be/abcDEF_-123", "form": "best"})]
    with page.expect_download() as got:
        page.click("#yt-save")
    # the browser fetches it past the made-up API; its name is test_ytdlp_routes.py's
    assert got.value.url == f"{base_url}/api/yt-dlp/jobs/{JOB['job']}/file"
    assert page.locator("#yt-get").is_enabled()


def test_a_file_that_is_gone_is_not_saved(visit):
    api = Api(jobs=[READY])
    page = visit(api)
    page.fill("#yt-link", "https://youtu.be/abcDEF_-123")
    page.click("#yt-get")
    said(page, "Ready")
    saved = []
    page.on("download", lambda d: saved.append(d.url))
    api.gone = True
    page.click("#yt-save")
    said(page, "Gone.")
    assert page.locator("#yt-save").is_hidden() and saved == []


def test_a_reload_finds_the_download_again(visit):
    page = visit(Api(jobs=[READY]))
    page.fill("#yt-link", "https://youtu.be/abcDEF_-123")
    page.click("#yt-get")
    said(page, "Ready")
    page.reload()
    said(page, "Ready")
    assert page.locator("#yt-save").is_visible()


def test_a_failed_download_says_why_and_leaves_no_file(visit):
    page = visit(Api(jobs=[{"state": "failed", "error": "long", "message": "Too long."}]))
    page.fill("#yt-link", "https://youtu.be/abcDEF_-123")
    page.click("#yt-get")
    said(page, "Too long.")
    assert page.locator("#yt-save").is_hidden() and page.locator("#yt-job").is_hidden()
    assert page.locator("#yt-get").is_enabled()


def test_a_refused_link_says_why(visit):
    page = visit(Api(start=(400, {"detail": {"error": "link", "message": "Not a video."}})))
    page.fill("#yt-link", "hello")
    page.click("#yt-get")
    said(page, "Not a video.")
    assert page.locator("#yt-get").is_enabled()


def test_when_home_is_away_the_page_says_so_and_the_button_is_off(visit):
    page = visit(Api(state={"ok": False, "message": "Can't be reached.", "left": 5}))
    said(page, "Can't be reached.")
    assert page.locator("#yt-get").is_disabled()


def test_the_owner_has_the_switch_and_a_guest_has_not(visit):
    state = {"ok": True, "message": "", "guests": {"open": True, "today": 3, "refused": False}}
    api = Api(state=state)
    page = visit(api, owner=True)
    page.click("text=guests off")
    page.wait_for_function("document.querySelector('#yt-guests .active').dataset.open === ''")
    assert api.asked == [("/guests", {"open": False})]
    assert visit(Api()).locator("#yt-guests").count() == 0


@pytest.mark.parametrize("width, height", [(360, 640), (844, 390), (1096, 481)])
def test_everything_fits_above_the_nav(visit, width, height):
    page = visit(Api(jobs=[{**READY, "title": "A long title " * 8}]), width=width, height=height)
    page.fill("#yt-link", "https://youtu.be/abcDEF_-123")
    page.click("#yt-get")
    said(page, "Ready")
    box = page.evaluate("""() => {
      const save = document.getElementById('yt-save'); save.scrollIntoView();
      return { save: save.getBoundingClientRect().bottom,
               nav: document.querySelector('.exec-nav').getBoundingClientRect().top,
               wide: document.documentElement.scrollWidth - innerWidth }; }""")
    assert box["save"] <= box["nav"] and box["wide"] <= 0


def _top(page, sel):
    return page.locator(sel).bounding_box()["y"]


@pytest.mark.parametrize("width,height", [(390, 844), (1280, 720), (1096, 481)])
@pytest.mark.parametrize("owner", [False, True])
def test_the_fields_stand_in_the_middle_and_stay_there(visit, width, height, owner):
    page = visit(Api(jobs=[READY]), owner=owner, width=width, height=height)
    ask = page.locator(".yt-ask").bounding_box()
    nav = page.evaluate("document.querySelector('.exec-nav').getBoundingClientRect().top")
    assert abs(ask["y"] + ask["height"] / 2 - nav / 2) < 8
    before = _top(page, "#yt-link")
    page.locator("#yt-link").fill("https://youtu.be/dQw4w9WgXcQ")
    page.locator("#yt-get").click()
    page.locator("#yt-save").wait_for()
    assert _top(page, "#yt-link") == before


def test_with_too_little_room_it_starts_at_the_top_and_scrolls(visit):
    long = {**READY, "title": "A very long title " * 20}
    page = visit(Api(jobs=[long]), width=390, height=420)
    page.locator("#yt-link").fill("https://youtu.be/dQw4w9WgXcQ")
    page.locator("#yt-get").click()
    page.locator("#yt-save").wait_for()
    page.evaluate("document.querySelector('.yt').scrollTop = 0")
    assert _top(page, ".yt-ask") >= 0
    page.evaluate("document.querySelector('.yt').scrollTop = 9999")
    nav = page.evaluate("document.querySelector('.exec-nav').getBoundingClientRect().top")
    box = page.locator("#yt-save").bounding_box()
    assert box["y"] + box["height"] <= nav
