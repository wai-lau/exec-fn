"""What CacheControlMiddleware (api/main.py) stamps, and which FastAPI extras stay off."""
import pytest


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_the_api_schema_is_not_public(client, path):
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("path", ["/no-such-file.js", "/no-such-file.js?v=abc"])
def test_a_missing_asset_is_never_cacheable(client, path):
    r = client.get(path)
    assert r.status_code == 404
    assert "cache-control" not in r.headers


@pytest.mark.parametrize("path, expected", [
    ("/chrome.css?v=abc", "public, max-age=31536000, immutable"),
    ("/chrome.css", "public, max-age=86400"),
    ("/manifest.webmanifest?v=abc", "public, max-age=31536000, immutable"),
])
def test_served_assets_are_cached_hard(client, path, expected):
    r = client.get(path)
    assert r.status_code == 200
    assert r.headers["cache-control"] == expected
