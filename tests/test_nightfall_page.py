"""The /nightfall page is put together from the game's own checkout on every request, and only the
game's files are served from it. A made-up checkout stands in, so this runs without the game."""
import json
import os
import re
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

import routes_nightfall  # noqa: E402

FILES = {
    "index.html": '<html><head><link href="./static/css/bundle.css"></head><body><div></div>'
                  '<script src="./static/js/a.js"></script><script src="./static/js/b.js"></script>'
                  "</body></html>",
    "wai-head.js": "HEAD_JS", "wai-body.html": "<p>BODY</p>",
    "wai-save-sync.js": "load(__SCRIPTS__)", "static/js/a.js": "a", "static/js/b.js": "b",
    "static/css/bundle.css": "css", "hack.png": "png", "audio/move.mp3": "mp3",
    ".git/config": "secret", "save1.json": "secret", "staticky/x.js": "secret",
}


@pytest.fixture
def game(tmp_path, monkeypatch):
    for name, text in FILES.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        os.utime(path, (1000, 1000))
    monkeypatch.setattr(routes_nightfall, "_NF_DIR", tmp_path)
    return tmp_path


def test_the_scripts_wait_for_the_save_and_load_in_order(game):
    """The save must be in place before the game reads it, so the page loads the scripts itself."""
    html = routes_nightfall.build_nightfall_html()
    assert '<script src="./static/js/' not in html
    order = json.loads(re.search(r"load\((\[.*?\])\)", html)[1])
    assert order == [f"/nightfall-game/static/js/{n}.js?v=1000" for n in "ab"]
    assert "./static/css/bundle.css?v=1000" in html
    assert html.index("<head>") < html.index('<base href="/nightfall-game/">') \
        < html.index("HEAD_JS") < html.index("<body>") < html.index("<p>BODY</p>") \
        < html.index("load(") < html.index("</body>")


def test_a_changed_script_gets_a_new_address(game):
    os.utime(game / "static/js/b.js", (2000, 2000))
    html = routes_nightfall.build_nightfall_html()
    assert "a.js?v=1000" in html and "b.js?v=2000" in html


def test_only_the_games_files_are_served(game):
    app = FastAPI()
    app.mount("/g", routes_nightfall.GameFiles(directory=game))
    client = TestClient(app)
    for path in ("static/js/a.js", "hack.png", "audio/move.mp3"):
        assert client.get(f"/g/{path}").status_code == 200, path
    for path in (".git/config", "save1.json", "index.html", "staticky/x.js", "static/../save1.json",
                 "static/%2e%2e/.git/config", ""):
        assert client.get(f"/g/{path}").status_code == 404, path
