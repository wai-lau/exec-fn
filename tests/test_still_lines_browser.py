"""Nothing that spans the screen moves for ever on any page (owner rule, 2027-01-02: no moving
scanlines on any page). Small endless things, such as a blinking cursor, are fine.

    .venv/bin/pytest tests/test_still_lines_browser.py -q
"""
import hashlib
from pathlib import Path

import pytest

from conftest import API_KEY, guest_token

pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser

ROOT = Path(__file__).resolve().parent.parent
OPEN = ["/", "/login", "/guest", "/no-such-page", "/recruiter"]
GUEST = ["/tarot", "/yt-dlp", "/graph", "/mtg", "/printer", "/noodle", "/spire"]
OWNER = ["/rd", "/hq", "/hosaka", "/yt-dlp", "/UI", "/printer", "/noodle"]

# Every endless animation on something as wide as the screen, its ::before and ::after included.
_WIDE = """() => document.getAnimations()
  .filter((a) => a.effect && a.effect.getTiming().iterations === Infinity)
  .map((a) => a.effect.target)
  .filter((el) => el.getBoundingClientRect().width >= innerWidth * 0.9)
  .map((el) => el.tagName + '.' + el.className)"""


@pytest.fixture
def visit(browser, base_url):
    opened = []

    def go(path, name=None, value=None):
        ctx = browser.new_context(viewport={"width": 1280, "height": 720})
        opened.append(ctx)
        if name:
            ctx.add_cookies([{"name": name, "value": value, "url": base_url}])
        page = ctx.new_page()
        page.goto(base_url + path, wait_until="load")
        return page
    yield go
    for ctx in opened:
        ctx.close()


@pytest.mark.parametrize("path", OPEN)
def test_open_pages_stand_still(visit, path):
    page = visit(path)
    if path == "/recruiter":
        page.locator("#cv-theme").click()    # its dark look has the lines
    assert page.evaluate(_WIDE) == []


@pytest.mark.parametrize("path", GUEST)
def test_guest_pages_stand_still(visit, base_url, path):
    page = visit(path, "guest_session", guest_token(base_url))
    assert page.evaluate(_WIDE) == []


@pytest.mark.parametrize("path", OWNER)
def test_owner_pages_stand_still(visit, path):
    page = visit(path, "session", hashlib.sha256(f"session:{API_KEY}".encode()).hexdigest())
    assert page.evaluate(_WIDE) == []


def test_the_waiting_page_stands_still(visit):
    """web/errors/loading.html is served by nginx while the app restarts, so load it by hand."""
    page = visit("/login")
    page.set_content((ROOT / "web/errors/loading.html").read_text())
    assert page.evaluate(_WIDE) == []


def test_a_glow_rolling_down_would_be_seen(visit):
    page = visit("/login")
    page.add_style_tag(content="""
        @keyframes roll { to { transform: translateY(100vh); } }
        body::after { content: ""; position: fixed; inset: 0; animation: roll 7s infinite; }""")
    assert len(page.evaluate(_WIDE)) == 1
