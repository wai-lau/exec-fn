"""Who the game-save routes take a caller for: the owner's saves open to the owner only."""
import json
import os
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")

import auth  # noqa: E402
import routes_nightfall  # noqa: E402


@pytest.fixture
def call(tmp_path, monkeypatch):
    monkeypatch.setattr(routes_nightfall, "DATA_DIR", tmp_path)
    (tmp_path / "gamesave_save1.json").write_text('{"credits": 999}')
    app = FastAPI()
    app.include_router(routes_nightfall.game_router)

    def send(method, slot="save1", **kw):
        # a new client each time, so no cookie is carried over
        return TestClient(app).request(method, f"/api/gamesave/{slot}".rstrip("/"), **kw)
    return send


@pytest.mark.parametrize("header", ["Bearer wrong", "Bearer ", f"Basic {auth.API_KEY}",
                                    auth.API_KEY])
def test_a_wrong_key_is_a_guest_and_never_sees_the_owners_save(call, tmp_path, header):
    headers = {"authorization": header}
    assert call("GET", headers=headers).json() == {"save": None}
    assert call("POST", json={"save": '{"credits": 1}'}, headers=headers).status_code == 200
    assert (tmp_path / "gamesave_save1.json").read_text() == '{"credits": 999}'


def test_the_owners_key_reads_and_writes_the_owners_save(call, tmp_path):
    headers = {"authorization": f"Bearer {auth.API_KEY}"}
    r = call("GET", headers=headers)
    assert json.loads(r.json()["save"]) == {"credits": 999} and "set-cookie" not in r.headers
    assert call("POST", json={"save": '{"credits": 5}'}, headers=headers).json() == {"ok": True}
    assert (tmp_path / "gamesave_save1.json").read_text() == '{"credits": 5}'


def test_a_new_guest_gets_a_long_lived_private_cookie_that_finds_the_save_again(call):
    r = call("POST", json={"save": '{"credits": 7}'})
    cookie = r.headers["set-cookie"]
    for part in ("HttpOnly", "Secure", "SameSite=lax", f"Max-Age={400 * 86400}"):
        assert part in cookie
    back = call("GET", headers={"cookie": cookie.split(";")[0]})
    assert back.json() == {"save": '{"credits": 7}'} and "set-cookie" not in back.headers


@pytest.mark.parametrize("save", ["", "{", "not json"])
def test_a_save_that_is_not_json_never_replaces_a_good_one(call, tmp_path, save):
    r = call("POST", json={"save": save}, headers={"authorization": f"Bearer {auth.API_KEY}"})
    assert r.status_code == 400
    assert (tmp_path / "gamesave_save1.json").read_text() == '{"credits": 999}'


def test_a_guest_who_only_reads_gets_the_cookie_too(call):
    for slot in ("save1", ""):
        assert "nf_save=" in call("GET", slot).headers["set-cookie"]
