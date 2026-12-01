"""/exec and /privacy: the public pages Google's OAuth verification reads.

The Google sign-in that gcal.py uses is an OAuth app named "EXEC". Taking it
out of Testing (where Google expires the refresh token every 7 days) and
through brand verification needs a homepage that names the app and says what
it is for, and a privacy policy at a DIFFERENT URL (2026-12-01: Google
rejected wai-lau.net itself as both). /exec is that homepage, /privacy the
policy. Public, no nav, no CRT fx: a reviewer's crawler must read them
without a login or JavaScript. The privacy copy must stay true to gcal.py:
change one, change the other.
"""
from fastapi.responses import HTMLResponse

from pages import _CHROME_LINK, _FONT_PRELOAD, _index_pages, _tmpl
from routers import public

_LEGAL_LINK = '<link rel="stylesheet" href="/legal.css?v=1">'


def _legal_page(title: str, template: str) -> str:
    _, bare = _index_pages()
    page = bare.replace("<title>wai-lau.net</title>", f"<title>{title}</title>", 1)
    page = page.replace("</head>", _FONT_PRELOAD + _CHROME_LINK + _LEGAL_LINK + "</head>", 1)
    page = page.replace("<body", '<body class="doc-page"', 1)
    return page.replace("</body>", _tmpl(template) + "</body>", 1)


@public.get("/exec", response_class=HTMLResponse)
async def exec_about_page():
    """EXEC's homepage for Google OAuth verification (name + purpose)."""
    return _legal_page("EXEC — personal planning app", "exec_about.html")


@public.get("/privacy", response_class=HTMLResponse)
async def privacy_page():
    """EXEC's privacy policy (Google user data: what, why, where, who)."""
    return _legal_page("EXEC privacy policy", "privacy.html")
