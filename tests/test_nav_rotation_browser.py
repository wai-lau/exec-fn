"""The bottom nav when a phone is turned on its side (WebKit / playwright).

The nav hides under a soft keyboard, told by the visible height dropping. Turning the phone
drops it by far more, which once hid the nav on every page until the next turn.

    .venv/bin/pytest tests/test_nav_rotation_browser.py -q
"""
import pytest

pytest.importorskip("playwright.sync_api")

from fake_board import FakeBoard  # noqa: E402

pytestmark = pytest.mark.browser

_PHONE = """
  Object.defineProperty(navigator, 'maxTouchPoints', { get: () => 5 });
  Object.defineProperty(navigator, 'standalone', { get: () => true });"""
_NAV = """() => {
  const nav = document.querySelector('.exec-nav');
  const tops = [...nav.querySelectorAll('a')].map(a => Math.round(a.getBoundingClientRect().top));
  return { shown: getComputedStyle(nav).visibility === 'visible', rows: new Set(tops).size };
}"""


@pytest.fixture
def phone(browser, base_url, admin_headers):
    ctx = browser.new_context(extra_http_headers=admin_headers, has_touch=True,
                              viewport={"width": 430, "height": 932})
    page = ctx.new_page()
    page.add_init_script(_PHONE)
    FakeBoard(page, [])
    page.goto(f"{base_url}/rd", wait_until="domcontentloaded")
    page.wait_for_selector("#board .col")
    yield page
    ctx.close()


def _size(page, width, height):
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_timeout(300)
    return page.evaluate(_NAV)


def test_a_turned_phone_keeps_its_nav_on_one_row(phone):
    assert phone.evaluate(_NAV) == {"shown": True, "rows": 2}
    assert _size(phone, 932, 430) == {"shown": True, "rows": 1}
    assert _size(phone, 430, 932) == {"shown": True, "rows": 2}


def test_the_keyboard_still_hides_it_either_way_up(phone):
    phone.locator("#exec-todo-input").focus()
    assert not _size(phone, 430, 560)["shown"]
    assert not _size(phone, 932, 200)["shown"]  # turned while typing
    phone.evaluate("document.activeElement.blur()")
    assert _size(phone, 932, 430)["shown"]
    phone.locator("#exec-todo-input").focus()
    assert not _size(phone, 932, 200)["shown"]
