"""The 404 page (api/not_found.py): the same one for every missing address and every visitor."""
import html
import re

import pytest

BROWSER = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
SAYS = "This is not the page you are looking for, I mean, it could be, but I doubt it."


def test_a_browser_gets_the_page(client):
    r = client.get("/no-such-page", headers=BROWSER)
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("text/html")
    assert r.headers["cache-control"] == "no-cache"
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", r.text.split("<main")[1])).split())
    assert SAYS in text
    assert '<a href="/">' in r.text
    assert "exec-nav" not in r.text and "<form" not in r.text


@pytest.mark.parametrize("path", [
    "/a/b/c", "/no-such-file.js", "/rd/nope", "/tarot/nope", "/noodle/no-such-poll"])
def test_every_missing_address_looks_the_same(client, admin_headers, path):
    page = client.get("/no-such-page", headers=BROWSER).text
    for headers in (BROWSER, admin_headers):
        r = client.get(path, headers=headers)
        assert (r.status_code, r.text) == (404, page)


def test_the_game_folder_has_it_too(client):
    r = client.get("/nightfall-game/nope.html", headers=BROWSER)    # its own caching and ?v= rules
    assert r.status_code == 404 and SAYS in r.text


def test_a_missing_file_behind_the_sign_in_is_told_to_the_owner_only(client, admin_headers):
    there, gone = (client.get(f"/data/{f}", headers=BROWSER) for f in ("rd.json", "nope.json"))
    assert there.status_code == gone.status_code == 302
    assert there.text == gone.text
    assert SAYS in client.get("/data/nope.json", headers=admin_headers).text


@pytest.mark.parametrize("method, path, accept", [
    ("GET", "/api/nope", "text/html"), ("GET", "/no-such-page", "*/*"),
    ("GET", "/no-such-page", "application/json"), ("GET", "/no-such.png", "image/avif,*/*")])
def test_scripts_and_api_calls_keep_the_json(client, method, path, accept):
    r = client.request(method, path, headers={"Accept": accept})
    assert (r.status_code, r.json()) == (404, {"detail": "Not Found"})
