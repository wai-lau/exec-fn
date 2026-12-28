"""The guest save folder has a ceiling: new guests are refused there, nobody else is."""
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

import auth  # noqa: E402
import gamesave_store as store  # noqa: E402
import routes_nightfall  # noqa: E402

OWNER = {"authorization": f"Bearer {auth.API_KEY}"}
SAVE = {"save": '{"credits": 1}'}


@pytest.fixture
def post(tmp_path, monkeypatch):
    monkeypatch.setattr(routes_nightfall, "DATA_DIR", tmp_path)
    monkeypatch.setattr(routes_nightfall, "_writes_since_sweep", 0)
    monkeypatch.setattr(store, "MAX_GUEST_FILES", 3, raising=False)
    app = FastAPI()
    app.include_router(routes_nightfall.game_router)

    def send(guest=None, slot="save1", headers=None):
        headers = headers or ({"cookie": f"nf_save={guest}"} if guest else {})
        # a new client each time: it keeps no cookie, like a script that never sends one back
        return TestClient(app).post(f"/api/gamesave/{slot}", json=SAVE, headers=headers)
    return send


def _files(tmp_path):
    return len(list((tmp_path / store.GUEST_DIR_NAME).iterdir()))


def test_requests_without_a_cookie_stop_at_the_cap(post, tmp_path):
    assert [post().status_code for _ in range(5)] == [200, 200, 200, 507, 507]
    assert _files(tmp_path) == 3
    r = post()
    assert r.json() == {"detail": "no room for new guest saves right now"}
    assert "set-cookie" not in r.headers


def test_a_full_folder_does_not_stop_existing_guests_or_the_owner(post, tmp_path):
    first = "guest-aaaaaaaaaaaaaaaa"
    assert post(first).status_code == 200
    for _ in range(4):
        post()
    assert post(first).status_code == 200                 # over their own save
    assert post(first, slot="save2").status_code == 200   # and into their next slot
    assert post(headers=OWNER).status_code == 200
    assert (tmp_path / "gamesave_save1.json").exists()
    assert post("guest-bbbbbbbbbbbbbbbb").status_code == 507


def test_refusals_still_lead_to_a_sweep_of_old_saves(post, tmp_path, monkeypatch):
    monkeypatch.setattr(routes_nightfall, "_SWEEP_EVERY", 4)
    for _ in range(3):
        post()
    old = time.time() - 200 * 86400
    for p in (tmp_path / store.GUEST_DIR_NAME).iterdir():
        os.utime(p, (old, old))
    assert post().status_code == 507   # the fourth call sweeps
    assert post().status_code == 200


def test_there_is_room_for_three_thousand_guest_saves():
    assert store.MAX_GUEST_FILES == 3000    # before the fixture lowers it
