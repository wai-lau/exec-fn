"""A non-ASCII credential is a wrong credential (401), never a crash (500)."""
import os
import sys
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

import auth  # noqa: E402

ODD = "\u00e9".encode()  # raw bytes: httpx refuses a non-ASCII str header


@pytest.fixture
def gate(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "GUEST_STORE", tmp_path / "guests.json")
    monkeypatch.setattr(auth, "_guest_cache", {"mtime": None, "tokens": {}})
    app = FastAPI()
    app.get("/owner", dependencies=[Depends(auth.require_auth)])(lambda: "in")
    app.get("/guest", dependencies=[Depends(auth.require_guest_auth)])(lambda: "in")
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("path", ["/owner", "/guest"])
@pytest.mark.parametrize("headers", [
    {"cookie": b"session=" + ODD}, {"authorization": b"Bearer " + ODD}])
def test_odd_cookie_or_bearer_is_401(gate, path, headers):
    assert gate.get(path, headers=headers).status_code == 401


def test_right_credentials_still_open_both(gate):
    for headers in ({"cookie": f"session={auth.SESSION_TOKEN}"},
                    {"authorization": f"Bearer {auth.API_KEY}"}):
        assert gate.get("/owner", headers=headers).status_code == 200
        assert gate.get("/guest", headers=headers).status_code == 200


def test_odd_exemption_header_is_not_exempt():
    scope = {"type": "http", "headers": [(b"x-ratelimit-exempt", ODD)]}
    assert auth.rate_exempt(Request(scope)) is False


def test_same_secret_takes_anything_a_form_can_hold():
    assert auth.same_secret("k\u00e9y", "k\u00e9y") and not auth.same_secret("key", "k\u00e9y")
    for other in (None, "", "\ud800", object()):  # missing, blank, half a pair, an upload
        assert not auth.same_secret(other, "key")


def test_no_other_module_compares_request_text_itself():
    """Only auth.py calls compare_digest; gcal compares its own OAuth state in a try."""
    api = Path(auth.__file__).parent
    users = {p.name for p in api.rglob("*.py") if "compare_digest(" in p.read_text()}
    assert users <= {"auth.py", "gcal.py"}
