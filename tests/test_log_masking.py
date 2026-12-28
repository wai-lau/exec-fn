"""noodle slugs and draft tokens never reach uvicorn's access log
(api/log_masking.py): a poll's link IS its key."""
import logging
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
import log_masking  # noqa: E402

SLUG = "AbCdEfGhIjKl-_OpQrStUv"


def test_slugs_and_tokens_are_masked_and_nothing_else():
    m = log_masking.mask
    assert m(f"/noodle/{SLUG}?t=abc.def") == "/noodle/<slug>?t=<token>"
    assert m(f"/api/noodle/{SLUG}/vote") == "/api/noodle/<slug>/vote"
    assert m(f"/noodle-tc/{SLUG}?t=abc.def") == "/noodle-tc/<slug>?t=<token>"   # the second front end
    assert m(f"/noodle/{SLUG}?x=1&t=tok&y=2") == "/noodle/<slug>?x=1&t=<token>&y=2"
    for keep in ("/noodle", "/noodle-tc", "/api/noodle-polls/new", "/rd", "/api/noodle-polls/created"):
        assert m(keep) == keep


def test_the_filter_rewrites_uvicorns_access_record():
    rec = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                            ("1.2.3.4:5", "GET", f"/noodle/{SLUG}?t=secret", "1.1", 200), None)
    assert log_masking.NoodleMask().filter(rec)
    assert SLUG not in rec.getMessage() and "secret" not in rec.getMessage()
    assert "/noodle/<slug>?t=<token>" in rec.getMessage()


def test_only_requests_that_went_wrong_are_logged(caplog):
    log = logging.getLogger("uvicorn.access")
    before = log.filters[:]
    log_masking.install()
    try:
        with caplog.at_level(logging.INFO, logger="uvicorn.access"):
            for status in (200, 206, 304, 307, 401, 403, 404, 429, 500, 502):
                log.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", "/rd", "1.1", status)
            log.info("a line of another shape")
    finally:
        log.filters[:] = before
    kept = [r.getMessage().rsplit(" ", 1)[-1] for r in caplog.records]
    assert kept == ["403", "404", "429", "500", "502", "shape"]


def test_the_installed_log_hides_links_in_the_lines_it_keeps(caplog):
    log = logging.getLogger("uvicorn.access")
    before = log.filters[:]
    log_masking.install()
    try:
        with caplog.at_level(logging.INFO, logger="uvicorn.access"):
            link = f"/noodle/{SLUG}?t=secret"
            for status in (400, 404):
                log.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", link, "1.1", status)
            log.info("%s %s %s", "1.2.3.4:5", "GET", link)
    finally:
        log.filters[:] = before
    kept = [r.getMessage() for r in caplog.records]
    assert len(kept) == 3
    assert all("/noodle/<slug>?t=<token>" in line for line in kept)


def test_every_service_has_a_log_cap():
    compose = (Path(__file__).resolve().parent.parent / "docker-compose.yml").read_text()
    services = compose.split("services:\n", 1)[1].split("\nvolumes:\n")[0]
    blocks = re.split(r"^  (?=[\w-]+:$)", services, flags=re.M)[1:]
    assert len(blocks) >= 2
    for block in blocks:
        assert 'max-size: "10m"' in block and 'max-file: "3"' in block, block.split(":")[0]
