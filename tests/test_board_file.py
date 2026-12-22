"""rd.json as a file: compact on disk, never read stale, served as it is by GET /api/rd."""
import json
import os
import sys
from pathlib import Path

import fastapi.routing
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth/routers

import auth  # noqa: E402
import helpers  # noqa: E402
import routes_api  # noqa: E402

BOARD = {"columns": ["rd"], "cards": [{"id": "c1", "title": "café", "column": "rd"}]}


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(routes_api, "DATA_DIR", tmp_path)
    helpers._json_cache.clear()
    yield tmp_path
    helpers._json_cache.clear()


@pytest.fixture
def board(monkeypatch):
    def no_encoder(*_a, **_kw):
        raise AssertionError("the board went through FastAPI's encoder")

    monkeypatch.setattr(fastapi.routing, "jsonable_encoder", no_encoder)
    app = FastAPI()
    app.include_router(routes_api.protected)
    client = TestClient(app)
    return lambda path="/api/rd", **headers: client.get(path, headers=headers)


def _owner() -> dict:
    return {"Authorization": f"Bearer {auth.API_KEY}"}


def test_board_is_served_without_the_encoder(data_dir, board):
    helpers._save_rd(BOARD)
    r = board(**_owner())
    assert r.status_code == 200 and r.json() == BOARD
    assert r.headers["content-type"] == "application/json"


def test_missing_board_is_served_empty(data_dir, board):
    assert board(**_owner()).json() == {"columns": ["rd", "hq", "archives", "exile"], "cards": []}


def test_one_card_comes_alone(data_dir, board):
    helpers._save_rd({"columns": ["rd"], "cards": BOARD["cards"] + [{"id": "c2"}]})
    assert board("/api/rd?id=c1", **_owner()).json() == BOARD
    assert board("/api/rd?id=gone", **_owner()).json() == {"columns": ["rd"], "cards": []}
    assert board("/api/rd?id=c1").status_code == 401


def test_board_still_needs_the_owner(data_dir, board):
    helpers._save_rd(BOARD)
    assert board().status_code == 401


def test_saved_board_is_compact(data_dir):
    helpers._save_rd(BOARD)
    text = (data_dir / "rd.json").read_text()
    assert json.loads(text) == BOARD
    assert "\n" not in text and '": ' not in text


@pytest.mark.parametrize("load", [helpers._load_rd, lambda: helpers._load_json("rd")])
def test_two_saves_in_the_same_millisecond_are_both_seen(data_dir, load):
    path = data_dir / "rd.json"
    for title in ("one", "two"):
        helpers._save_rd({"cards": [{"id": "c1", "title": title}]})
        os.utime(path, ns=(10**18, 10**18))
        assert load()["cards"][0]["title"] == title
