"""Masks noodle slugs and draft tokens out of uvicorn's access log (the docker
log). A poll's link IS its key -- the slug opens its sealed file, `?t=` mints
its poll -- so a request line must never carry them into a log (security
audit 2026-10-14; nginx masks its own log the same way:
/etc/nginx/conf.d/noodle-log-mask.conf). It also leaves out the lines nobody reads, so errors
and reloads stay in the size-capped docker log for longer."""
import logging
import re

_SLUG = re.compile(r"(/(?:api/)?noodle(?:-tc)?/)[A-Za-z0-9_-]{22}")
_TOKEN = re.compile(r"([?&]t=)[^&\s]*")


def mask(path: str) -> str:
    return _TOKEN.sub(r"\1<token>", _SLUG.sub(r"\1<slug>", path))


class NoodleMask(logging.Filter):
    """uvicorn.access records carry (client, method, path, http_version, status)
    as args; the path is rewritten, everything else left alone."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            record.args = (*args[:2], mask(args[2]), *args[3:])
        return True


class QuietAccess(logging.Filter):
    """Drops the lines of requests that went as expected: success, redirect, and 401 (the checks
    that a private page is closed). They are mostly monitoring, and nginx logs them too. Other
    4xx and every 5xx stay, and so does a record this does not recognise."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        status = args[4] if isinstance(args, tuple) and len(args) >= 5 else None
        return not (isinstance(status, int) and (status < 400 or status == 401))


def install() -> None:
    log = logging.getLogger("uvicorn.access")
    log.addFilter(NoodleMask())
    log.addFilter(QuietAccess())
