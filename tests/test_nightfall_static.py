"""The /nightfall-game mount serves the game's own files and nothing else in its checkout."""
import pytest

PRIVATE = [
    ".git/HEAD", ".git/config", "static/../.git/HEAD", "static/%2e%2e/.git/HEAD",
    "save1.json", "gamesave_save1.json", "CLAUDE.md", "package.json", "scripts/pre-commit",
    "node_modules/.package-lock.json", "graphify-out/graph.json",
]
SERVED = ["hack.png", "manifest.json", "static/css/bundle.css", "static/js/bundle.js",
          "audio/move.mp3"]


@pytest.mark.parametrize("path", PRIVATE)
def test_checkout_files_are_not_served(client, path):
    assert client.get(f"/nightfall-game/{path}").status_code == 404


@pytest.mark.parametrize("path", SERVED)
def test_game_files_are_served(client, path):
    assert client.get(f"/nightfall-game/{path}").status_code == 200
