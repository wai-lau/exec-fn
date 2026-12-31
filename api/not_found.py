"""The 404 page a browser gets for an address that does not exist (ARCHITECTURE.md section 20o).

The same page for everyone and for every address: it never says what was asked for or why it is
missing. A page behind a sign-in answers 401 before any 404 (main.unauthorized_handler), so
nothing here tells a visitor whether one exists. Scripts, styles and API calls keep their JSON."""
from fastapi import HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse

from pages import _CHROME_LINK, _CRT_FX, _FONT_PRELOAD, _index_pages, _tmpl


def _page() -> str:
    _, bare = _index_pages()
    link = '<link rel="stylesheet" href="/not-found.css?v=1">'
    return (bare
            .replace("<title>wai-lau.net</title>", "<title>404 - wai-lau.net</title>", 1)
            .replace("</head>", _FONT_PRELOAD + _CHROME_LINK + link + "</head>", 1)
            .replace("</body>", _CRT_FX + _tmpl("not_found.html") + "</body>", 1))


async def not_found_handler(request: Request, exc: HTTPException):
    opened = (request.method in ("GET", "HEAD") and "text/html" in request.headers.get("accept", "")
              and not request.url.path.startswith("/api/"))
    if opened:
        return HTMLResponse(_page(), status_code=404)
    return await http_exception_handler(request, exc)
