#!/usr/bin/env python3
"""wai-status: the public status page at https://wai-lau.net/status.

Lives in exec-fn's status-box/ since 2026-11-29 (owner decision: the status page is owned by this repo; it
started in the warrz repo). wai-status.service runs it straight from the /exec-fn checkout, so an edit
here is live on the next minute's run -- no install step. Docs: exec-fn ARCHITECTURE.md section 20j.

Owner request, 2026-11-27: a super simple, readable status page on wai-lau.net/status (like
githubstatus.com), which tv points to when it is down. Run every minute by wai-status.timer on the
droplet: checks each service, appends one line to the history, and writes a static page (no
JavaScript, nothing to log in to) plus status.json.

    wai-status.py [--render-only]

History: HIST, one line a minute, "epoch c1 c2 ..." with 1 (up) or 0 (down) per component in
COMPONENTS order; kept 90 days. An incident is a run of MIN_DOWN+ down minutes in a row; shorter
blips count as up everywhere in the history (bars, uptime, outage table), but not in the live state.
"""
import html
import json
import os
import ssl
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

OUT = os.environ.get("WAI_STATUS_OUT", "/var/www/status")
HIST = os.environ.get("WAI_STATUS_HIST", "/var/lib/wai-status/history.txt")
# Owner notes, one per service, written by the Exec app (api/routes_status_notes.py, owner-only).
NOTES = os.environ.get("WAI_STATUS_NOTES", "/exec-fn/api/data/status_notes.json")
NOTE_CLEAR = 30 * 60   # owner rule, 2026-11-30: notes clear once status has been green for 30 minutes
TZ = ZoneInfo("America/Toronto")
# Owner rule, 2026-12-07: downtime shorter than 5 minutes does not count. A run of fewer down
# minutes (one history row a minute) is treated as up in the day bars, the uptime figure and the
# outage history.
MIN_DOWN = 5
DAYS = 90
# (key, name, what it is, [(url, healthy(status, body)), ...]): a component is up when all its checks pass.
COMPONENTS = [   # owner rule, 2026-11-27: only 2 sections, tv.wai-lau.net and wai-lau.net
    ("tv", "tv.wai-lau.net", "Watching shows and movies, and asking for new ones",
     [("https://tv.wai-lau.net/System/Info/Public", lambda st, b: st == 200)]),
    ("web", "wai-lau.net", "The main site",
     [("https://wai-lau.net/", lambda st, b: 200 <= st < 500)]),
]


def check(url, ok):
    req = urllib.request.Request(url, headers={"User-Agent": "wai-status/1"})
    try:
        with urllib.request.urlopen(req, timeout=15, context=ssl.create_default_context()) as r:
            return 1 if ok(r.status, r.read(4096)) else 0
    except urllib.error.HTTPError as e:
        return 1 if ok(e.code, b"") else 0
    except Exception:
        return 0


def load():
    rows = []
    try:
        with open(HIST) as f:
            for ln in f:
                p = ln.split()
                if len(p) == 1 + len(COMPONENTS):
                    rows.append((int(p[0]), [int(x) for x in p[1:]]))
    except FileNotFoundError:
        pass
    return rows


def save(rows):
    os.makedirs(os.path.dirname(HIST), exist_ok=True)
    tmp = HIST + ".tmp"
    with open(tmp, "w") as f:
        for t, s in rows:
            f.write("%d %s\n" % (t, " ".join(map(str, s))))
    os.replace(tmp, HIST)


def smooth(rows):
    """`rows` with every down run shorter than MIN_DOWN rows flipped to up, per component. An ongoing
    short run is flipped too: it shows once it reaches MIN_DOWN minutes."""
    out = [(t, list(s)) for t, s in rows]
    for i in range(len(COMPONENTS)):
        run = []
        for j, (_, s) in enumerate(out + [(None, None)]):
            if s is not None and s[i] == 0:
                run.append(j)
                continue
            if len(run) < MIN_DOWN:
                for k in run:
                    out[k][1][i] = 1
            run = []
    return out


def incidents(rows, i, since):
    """Runs of MIN_DOWN+ down minutes for component i after `since`: [(start, end or None if ongoing)]."""
    out, start, n = [], None, 0
    for t, s in rows:
        if t < since:
            continue
        if s[i] == 0:
            if start is None:
                start, n = t, 0
            n += 1
        else:
            if start is not None and n >= MIN_DOWN:
                out.append((start, t))
            start = None
    if start is not None and n >= MIN_DOWN:
        out.append((start, None))
    return out


def hm(d, prefix=""):
    """Clock time with a lowercase am/pm attached, "12:01pm" (owner rule, 2026-11-30: am and pm are
    lowercase and joined to the time); `prefix` is a strftime date part to lead it."""
    return d.strftime(prefix + "%-I:%M") + d.strftime("%p").lower()


def live_notes(rows, now):
    """{key: {text, ts}} for the notes still showing. A note goes once its service has been up for
    every check in the NOTE_CLEAR after it was posted (so one posted while green lasts 30 min)."""
    try:
        with open(NOTES) as f:
            notes = json.load(f)
    except (OSError, ValueError):
        return {}
    out = {}
    for i, (key, *_rest) in enumerate(COMPONENTS):
        n = notes.get(key) if isinstance(notes, dict) else None
        if not isinstance(n, dict) or not isinstance(n.get("text"), str) or not isinstance(n.get("ts"), int):
            continue
        since = max(n["ts"], now - NOTE_CLEAR)
        window = [s[i] for t, s in rows if t >= since]
        if n["ts"] <= now - NOTE_CLEAR and window and all(window):
            continue
        out[key] = n
    return out


def note_html(note):
    """The note under a service: its text and when it was posted (status.js shows that in local time)."""
    if not note:
        return ""
    t = datetime.fromtimestamp(note["ts"], ZoneInfo("UTC"))
    return ('<p class="st-note">%s <time datetime="%s">%s UTC</time></p>'
            % (html.escape(note["text"]), t.strftime("%Y-%m-%dT%H:%M:%SZ"), hm(t, "%b %-d, ")))


def fmt_dur(sec):
    m = int(sec // 60)
    if m < 60:
        return "%d min" % max(1, m)
    h, m = divmod(m, 60)
    return "%d h %d min" % (h, m) if h < 48 else "%d days" % (h // 24)


def dur_class(down_sec):
    """Downtime coloured by its length, for both the day bars and the outage table (owner rule,
    2026-11-29, replacing an older three-band scale): under 15 min Marigold, else Coral; green is
    kept for no downtime at all. Bold stays its own rule (only outages over 30 min)."""
    return "d-mid" if down_sec < 15 * 60 else "d-long"


def fmt_t(t):
    return hm(datetime.fromtimestamp(t, TZ), "%b %-d, ")


def banner_for(rows, cur):
    """(text, css class) for the top line."""
    down = [c[1] for c, s in zip(COMPONENTS, cur) if s == 0]
    if not rows:
        return "Checking...", "unknown"
    if not down:
        return "All systems OK", "ok"   # owner rule, 2026-11-29: say OK, not operational
    if len(down) == len(COMPONENTS):
        return "Major outage", "down"
    return "Some things are down: " + ", ".join(down), "partial"


def day_totals(rows, days):
    """Per component, per day: [up minutes, checked minutes] (one history row per minute)."""
    agg = [{d: [0, 0] for d in days} for _ in COMPONENTS]
    for t, s in rows:
        d = datetime.fromtimestamp(t, TZ).date()
        for i, v in enumerate(s):
            a = agg[i].get(d)
            if a:
                a[0] += v
                a[1] += 1
    return agg


def bar_html(d, up, checked):
    """One day's bar: clean days "ok", days with downtime coloured by how long (dur_class)."""
    if not checked:
        return '<i class="none" title="%s: no data"></i>' % d.strftime("%b %-d")
    dn = checked - up
    tip = "%s: up %.1f%%" % (d.strftime("%b %-d"), 100 * up / checked) + (", down %s" % fmt_dur(dn * 60) if dn else "")
    return '<i class="%s" title="%s"></i>' % ("ok" if not dn else dur_class(dn * 60), html.escape(tip))


def component_html(comp, totals, days, state_now, note=None):
    """A service row on the card. The state leads the name in brackets, "[OK] tv.wai-lau.net"
    (owner rule, 2026-11-29: the state goes left of the name, in brackets); the owner's note, if
    any, sits under the description. Returns (html, json)."""
    key, name, what, _ = comp
    up = sum(a[0] for a in totals.values())
    n = sum(a[1] for a in totals.values())
    pct = (100.0 * up / n) if n else None
    label, cls = {1: ("OK", "ok"), 0: ("Down", "down")}.get(state_now, ("Checking", "unknown"))
    out = (
        '<section class="st-comp" data-key="%s"><div class="st-row"><div><h3><b class="st-state %s">[%s]</b> '
        '<a href="https://%s/">%s</a></h3><p>%s</p>%s</div></div><div class="st-bars">%s</div>'
        '<div class="st-axis"><span>%d days ago</span><span>%s uptime</span><span>today</span></div></section>'
        % (key, cls, label, html.escape(name), html.escape(name), html.escape(what), note_html(note),
           "".join(bar_html(d, *totals[d]) for d in days), DAYS, ("%.2f%%" % pct) if pct is not None else "no"))
    return out, {"key": key, "name": name, "up": state_now == 1, "uptime_90d": round(pct, 3) if pct is not None else None,
                 "note": note}


def outage_line(a, b, now):
    """One outage: coloured by its length (dur_class); bold only when over 30 min (owner rule,
    2026-11-29: long outages are bold too, outages of 30 min or less are not)."""
    dur = (now if b is None else b) - a
    at = hm(datetime.fromtimestamp(a, TZ))
    # An ongoing one reads "down since 12:01 PM", with no running duration (owner rule, 2026-11-30).
    txt = ("down since %s" % at) if b is None else ("%s for %s" % (at, fmt_dur(dur)))
    return '<div class="%s%s">%s</div>' % (dur_class(dur), " st-long" if dur > 30 * 60 else "", txt)


def outages_html(rows, now):
    """Outages of the past 7 days as a table: one row per day (newest first), one column per service
    (owner rule, 2026-11-29: one row per day, one column per service),
    under the "outage history" header. A service with none that day says "none" in green."""
    by_day = {}
    for i in range(len(COMPONENTS)):
        for a, b in incidents(rows, i, now - 7 * 86400):
            by_day.setdefault(datetime.fromtimestamp(a, TZ).date(), [[] for _ in COMPONENTS])[i].append((a, b))
    if not by_day:
        return '<p class="st-none">none</p>'
    cells = ['<div class="st-oh">%s</div>' % html.escape(c[1]) for c in COMPONENTS]
    for d in sorted(by_day, reverse=True):
        cells.append('<div class="st-day">%s</div>' % d.strftime("%b %-d"))
        for runs in by_day[d]:
            lines = "".join(outage_line(a, b, now) for a, b in sorted(runs, reverse=True))
            cells.append('<div class="st-cell">%s</div>' % (lines or '<div class="st-none">none</div>'))
    return '<div class="st-out" style="grid-template-columns:repeat(%d,1fr)">%s</div>' % (len(COMPONENTS), "".join(cells))


def checked_html(rows):
    """Footer: only the last check (owner rule, 2026-11-27: just show "Last check: Nov 27, 12:57 PM"), as a UTC
    moment that status.js rewrites into the viewer's own time zone."""
    if not rows:
        return "not yet"
    t = datetime.fromtimestamp(rows[-1][0], ZoneInfo("UTC"))
    return '<time id="last-check" datetime="%s">%s UTC</time>' % (t.strftime("%Y-%m-%dT%H:%M:%SZ"), hm(t, "%b %-d, "))


# The card holds only the banner + services + bars; the title above and the outage history below are
# transparent, card-width containers (owner rule, 2026-11-29). Styling is the Exec site's own
# chrome.css (DRY, owner rule 2026-11-27) plus status.css for layout, both served from the /exec-fn
# checkout by nginx.
PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<noscript><meta http-equiv="refresh" content="60"></noscript>
<title>wai-lau.net · status</title>
<link rel="icon" type="image/svg+xml" href="/exec-skull.svg">
<link rel="stylesheet" href="/status/chrome.css">
<link rel="stylesheet" href="/status/status.css"></head><body class="doc-page">
<div class="cyber-bg"></div><div class="cyber-lines"></div><div class="cyber-crt"></div><div class="cyber-scan"></div>
<header class="doc-card st-clear st-top"><h2 class="doc-h2">wai-lau.net status</h2></header>
<main class="doc-card st-main">
<div class="st-banner {cls}">{banner}</div>
{comps}
</main>
<section class="doc-card st-clear st-bottom">
<h2 class="doc-h2">outage history</h2>{outages}
<p class="st-foot">Last check: {checked}</p>
<script src="/status/status.js"></script>
</section></body></html>"""


def render(rows):
    now = time.time()
    today = datetime.fromtimestamp(now, TZ).date()
    cur = rows[-1][1] if rows else [None] * len(COMPONENTS)
    banner, cls = banner_for(rows, cur)
    days = [today - timedelta(days=d) for d in range(DAYS - 1, -1, -1)]
    agg = day_totals(smooth(rows), days)   # live state (cur, banner) stays raw
    notes = live_notes(rows, now)
    comps = [component_html(c, agg[i], days, cur[i], notes.get(c[0])) for i, c in enumerate(COMPONENTS)]
    json_comps = [j for _, j in comps]
    page = PAGE.format(cls=cls, banner=html.escape(banner), comps="".join(h for h, _ in comps),
                       outages=outages_html(rows, now), checked=checked_html(rows))
    os.makedirs(OUT, exist_ok=True)
    for name, data in (("index.html", page), ("status.json", json.dumps(
            {"status": cls, "summary": banner, "checked": rows[-1][0] if rows else None, "components": json_comps}))):
        tmp = os.path.join(OUT, "." + name + ".tmp")
        with open(tmp, "w") as f:
            f.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, os.path.join(OUT, name))


def main(argv):
    rows = load()
    if "--render-only" not in argv:
        rows.append((int(time.time()), [int(all(check(url, ok) for url, ok in checks)) for _, _, _, checks in COMPONENTS]))
        cut = time.time() - DAYS * 86400
        rows = [r for r in rows if r[0] >= cut]
        save(rows)
    render(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
