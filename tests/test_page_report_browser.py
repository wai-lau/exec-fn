"""web/page-report.js in a real browser (WebKit): a page that breaks says so, in safe words only.

The reports are caught on their way out, so nothing reaches the server; test_page_errors.py covers
what it does with one. Skips when playwright, WebKit or the app is missing.
"""
import json

import pytest

pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser

BROKEN = "/* one */\n\nfunction oops() { return window.nothing.here; }\noops();\n"
REJECTS = "\nPromise.resolve().then(function () { throw new RangeError('my secret text'); });\n"


def _script(source):
    return lambda route: route.fulfill(body=source, content_type="application/javascript")


@pytest.fixture
def visit(browser, base_url):
    """Open `path` with some scripts replaced; returns the page and the reports it sent."""
    contexts = []

    def go(path, scripts=None, clock=False, **kw):
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, **kw)
        contexts.append(ctx)
        page, sent = ctx.new_page(), []

        def report(route):
            sent.append((json.loads(route.request.post_data), route.request.headers))
            route.fulfill(status=204)
        page.route("**/api/page-error", report)
        for name, source in (scripts or {}).items():
            page.route(f"**{name}?*", _script(source))
        if clock:
            page.clock.install()
        page.goto(f"{base_url}{path}", wait_until="load")
        return page, sent
    yield go
    for ctx in contexts:
        ctx.close()


def _wait(page, sent, n):
    for _ in range(100):
        if len(sent) >= n:
            break
        page.wait_for_timeout(50)
    page.wait_for_timeout(200)
    assert len(sent) == n, sent


def test_a_script_that_throws_is_reported_by_name_line_and_version(visit):
    page, sent = visit("/?from=mail#key=hidden", {"/crt-zoom.js": BROKEN})
    _wait(page, sent, 1)
    body, headers = sent[0]
    src = page.locator('script[src^="/crt-zoom.js"]').first.get_attribute("src")
    assert body == {"kind": "TypeError", "file": "/crt-zoom.js", "line": 3, "page": "/",
                    "v": src.split("?v=")[1]}
    assert "referer" not in headers and "cookie" not in headers


def test_a_lost_promise_is_reported_without_its_words(visit):
    page, sent = visit("/", {"/crt-zoom.js": REJECTS})
    _wait(page, sent, 1)
    src = page.locator('script[src^="/crt-zoom.js"]').first.get_attribute("src")
    assert sent[0][0] == {"kind": "RangeError", "file": "/crt-zoom.js", "line": 2, "page": "/",
                          "v": src.split("?v=")[1]}
    assert "secret" not in json.dumps(sent)


def test_what_is_not_the_pages_fault_stays_quiet(visit):
    page, sent = visit("/", {"/crt-zoom.js": """
      fetch('http://127.0.0.1:9/').then(function () {});          // no connection
      var other = document.createElement('script');               // not one of our files
      other.textContent = 'setTimeout(function () { undefinedName(); }, 0)';
      document.head.appendChild(other);
    """})
    page.evaluate("setTimeout(() => { throw new Error('typed in the console'); }, 0)")
    _wait(page, sent, 0)


def test_a_page_that_keeps_breaking_reports_three_times(visit):
    loop = "\n".join("setTimeout(function () { undefinedName(); }, 0);" for _ in range(9))
    page, sent = visit("/", {"/crt-zoom.js": loop})
    _wait(page, sent, 3)
    assert [b["line"] for b, _ in sent] == [1, 2, 3]


def test_a_reply_that_never_starts_is_reported_and_one_that_starts_is_not(visit):
    page, sent = visit("/", clock=True)
    page.evaluate("window.began = pageReportReply(); window.other = pageReportReply(); other()")
    page.clock.run_for(59_000)
    assert sent == []
    page.clock.run_for(2_000)
    _wait_clock(page, sent)
    assert [b for b, _ in sent] == [{"kind": "ReplyStuck", "page": "/"}]


def _wait_clock(page, sent):
    for _ in range(40):
        if sent:
            return
        page.evaluate("1")      # lets the caught request arrive; the page's clock stands still


def test_a_poll_page_reports_under_its_strict_policy_and_keeps_its_link(visit, noodle_slug):
    page, sent = visit(f"/noodle/{noodle_slug}#key=hidden", {}, bypass_csp=False)
    first = page.locator("head script").first
    assert first.get_attribute("src").startswith("/page-report.js?v=")
    assert first.get_attribute("integrity").startswith("sha384-")
    page.evaluate("void pageReportReply(50)")
    _wait(page, sent, 1)
    assert sent[0][0] == {"kind": "ReplyStuck", "page": "/noodle"}
    assert noodle_slug not in json.dumps(sent) and "hidden" not in json.dumps(sent)


@pytest.mark.parametrize("path", ["/", "/recruiter", "/privacy", "/guest"])
def test_a_healthy_page_reports_nothing(visit, path):
    page, sent = visit(path)
    assert page.locator("head script").first.get_attribute("src").startswith("/page-report.js?v=")
    page.wait_for_timeout(600)
    assert sent == []
