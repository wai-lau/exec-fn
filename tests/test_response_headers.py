"""Which FastAPI extras stay off (api/main.py)."""
import pytest


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_the_api_schema_is_not_public(client, path):
    assert client.get(path).status_code == 404
