"""/api/ui/usage is public and reads every template and script, so it must not hold the loop."""
import os
import sys
import threading
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

import routes_views  # noqa: E402


def test_the_scan_runs_off_the_event_loop(tmp_path, monkeypatch):
    (tmp_path / "a.css").write_text(".x { color: var(--pink); }")
    seen = {}

    def dirs():
        seen["scan"] = threading.get_ident()
        return [tmp_path]
    monkeypatch.setattr(routes_views.app_paths, "web_dirs", dirs)
    monkeypatch.setattr(routes_views.app_paths, "template_dirs", lambda: [])
    monkeypatch.setattr(routes_views.app_paths, "py_dirs", lambda: [])
    app = FastAPI()
    app.get("/usage")(routes_views.ui_usage)

    @app.get("/loop")
    async def loop():
        seen["loop"] = threading.get_ident()

    with TestClient(app) as client:  # one loop for both requests
        client.get("/loop")
        assert client.get("/usage").json()["counts"] == {"pink": 1}
    assert seen["scan"] != seen["loop"]
