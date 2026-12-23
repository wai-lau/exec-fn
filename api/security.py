"""Security telemetry page: renders the /security dashboard content from the
combined JSON written by scripts/security/refresh.py (host cron, reads /var/log).

Pure rendering — NO log/file access beyond the prepared JSON in data/. ONE long
public page (no tabs): an origin map of the automated bot/scanner traffic that
hits any public server, plus a few geo/type breakdowns. Every panel is framed as
bot/scanner noise so the big counts don't read as human users. No raw attacker
IPs / usernames / owner-identifying data (page is public). Inline SVG, no external
assets. The route wraps this in the standard shell (head+nav+chrome) via
_render_page."""
import json
import html
import math
import os
from pathlib import Path

DATA_PATH = Path(os.environ.get("SECURITY_JSON", "/app/data/security.json"))

# SVG chart DATA colours — Ono-Sendai green only (series differentiate by shade,
# not hue). SVG fill= attributes can't resolve var(), so these are concrete hsl.
G="hsl(135 100% 50%)"; GDIM="hsl(135 50% 42%)"; GRID="hsl(135 30% 16%)"

def _e(s): return html.escape(str(s))
def _f(n):
    try: return f"{int(n):,}"
    except (ValueError, TypeError): return str(n)

# ---------------------------------------------------------------- chart helpers
def hbar(data):
    """Rows of label, bar, number. HTML, not SVG: a drawing shrinks its text along with itself,
    and on a phone these labels came out 5 to 9px tall."""
    if not data: return ""
    mx=max(v for _,v in data) or 1
    return "".join(f'<div class="sr"><span class="sl">{_e(lab)}</span><span class="sb">'
        f'<i style="--w:{val/mx:.4f}"></i><span class="sv">{_f(val)}</span></span></div>'
        for lab,val in data)

def dotmap(geo, width=960, H=460, zoom=1.2):
    # equirectangular world; `zoom` crops the projection window centred on (0,0)
    # so empty ocean/poles fall away (zoom=1.2 → the requested 20% zoom-in). All
    # populated land sits inside lon ±150 / lat ±75, so nothing meaningful clips.
    pad=8; W=width-2*pad; Hh=H-2*pad
    lon_span=360/zoom; lat_span=180/zoom; lon0=-lon_span/2; lat_top=lat_span/2
    X=lambda lon: pad+(lon-lon0)/lon_span*W; Y=lambda lat: pad+(lat_top-lat)/lat_span*Hh
    out=[f'<rect x="{pad}" y="{pad}" width="{W}" height="{Hh}" fill="hsl(135 35% 6%)" rx="6"/>']
    for lon in range(-180,181,30):
        if lon<lon0 or lon>-lon0: continue
        x=X(lon); out.append(f'<line x1="{x:.1f}" y1="{pad}" x2="{x:.1f}" y2="{pad+Hh}" stroke="{GRID}" stroke-width="{1.4 if lon==0 else .6}"/><text x="{x:.1f}" y="{pad+Hh-3}" text-anchor="middle" class="sg">{lon}</text>')
    for lat in range(-60,91,30):
        if lat<-lat_top or lat>lat_top: continue
        y=Y(lat); out.append(f'<line x1="{pad}" y1="{y:.1f}" x2="{pad+W}" y2="{y:.1f}" stroke="{GRID}" stroke-width="{1.4 if lat==0 else .6}"/><text x="{pad+3}" y="{y-3:.1f}" class="sg">{lat}</text>')
    for o in sorted(geo,key=lambda o:o.get("total",0)):
        if o.get("lat") is None: continue
        x=X(o["lon"]); y=Y(o["lat"]); r=min(17,2+math.sqrt(o.get("total",1))*0.2)
        col=G if o.get("ssh",0)>=o.get("web",0) else GDIM
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{col}" fill-opacity="0.45" stroke="{col}" stroke-opacity="0.7" stroke-width="0.6"/>')
    return f'<svg viewBox="0 0 {width} {H}" class="sc" preserveAspectRatio="xMinYMin meet">{"".join(out)}</svg>'

# ---------------------------------------------------------------- building blocks
def _panel(t,sub,svg):
    subhtml = f'<div class="ssub">{_e(sub)}</div>' if sub else ""
    return f'<section class="spanel"><h3>{_e(t)}</h3>{subhtml}{svg}</section>'

_CSS = """
<style>
/* /security on the shared document theme: chrome uses the chrome.css .doc-card
   classes; the map's DATA colours are Ono-Sendai green shades (G/GDIM,
   set inline — SVG fill= can't resolve var()). .secwrap adds the
   .doc-card class (see render_security) and just widens it for the dashboard. */
body{background:hsl(var(--bg-hsl))}
.secwrap{width:min(1080px,94vw)}
.sg2{display:grid;grid-template-columns:1fr 1fr;gap:var(--space-6)}@media(max-width:740px){.sg2{grid-template-columns:1fr}}
/* no per-panel card — the whole page is already one .doc-card; panels are just
   labelled sections with vertical rhythm (no nested card-on-card). */
.spanel{margin:var(--space-6) 0}
/* origin map bleeds to the card edges (cancels .doc-card's 52px/clamp h-padding),
   scaling it up full-width; the h3 title stays inset with the rest. */
.spanel-map .sc{width:calc(100% + 2 * clamp(28px, 6vw, 60px));margin-left:calc(-1 * clamp(28px, 6vw, 60px))}
.spanel h3{margin:0;font-size:var(--fs-sm);color:hsl(var(--green-hsl));text-transform:uppercase;letter-spacing:var(--tracking-mega)}.spanel .ssub{color:hsl(var(--green-hsl) / 0.45);font-size:var(--fs-sm);margin:var(--space-0-5) 0 var(--space-3)}
.sc{width:100%;height:auto;display:block}
.sr{display:grid;grid-template-columns:2fr 3fr;gap:0 var(--space-2);align-items:center;
  margin:var(--space-1-5) 0;font-size:var(--fs-2xs);line-height:var(--lh-snug)}
.sl{color:hsl(var(--green-hsl) / 0.8);text-align:right;overflow-wrap:anywhere}
.sb{display:flex;align-items:center;gap:var(--space-1-5)}
.sb i{flex:none;width:max(2px,(100% - 80px) * var(--w));height:18px;
  border-radius:var(--radius-2);background:hsl(var(--green-hsl) / 0.8)}
.sv,.skey{color:hsl(var(--green-hsl) / 0.8)}
.skey{display:flex;align-items:center;gap:var(--space-1-5);
  margin:var(--space-1-5) 0;font-size:var(--fs-2xs)}
.skey i{width:12px;height:12px;border-radius:50%}
.skey i:last-of-type{margin-left:var(--space-3)}
.sg{fill:hsl(var(--green-hsl) / 0.12);font-size:9px}
/* a phone: the label on its own line above the bar; the map's degree numbers would be 4px */
@media(max-width:740px){
  .sr{grid-template-columns:1fr}
  .sl{text-align:left}
  .sb i{height:12px}
  .sg{display:none}
}
.snote{color:hsl(var(--green-hsl) / 0.45);padding:30px;text-align:center}
</style>
"""

# the map's colour key; outside the drawing for the same reason as hbar's labels
_KEY = (f'<p class="skey"><i style="background:{G}"></i>SSH login bots'
        f'<i style="background:{GDIM}"></i>web scanners</p>')

def load_security_data():
    try:
        return json.loads(DATA_PATH.read_text())
    except (OSError, ValueError):
        return {}

def render_security(data):
    W = data.get("web") if data else None
    Gd = data.get("geo") if data else None
    if not data or not Gd or not Gd.get("geo"):
        body = '<p class="snote">Telemetry not generated yet — the host cron refreshes it daily at 5:10.</p>'
        return f'<div class="secwrap doc-card">{_CSS}{body}</div>'
    parts = []
    # 1. origin map — the hero, first thing, zoomed in; no subtitle line.
    parts.append('<section class="spanel spanel-map"><h3>Origin of automated traffic</h3>'
        f'{_KEY}{dotmap(Gd["geo"])}</section>')
    # NOTE: deliberately NO user-agent "human vs bot" split — the `kind` field
    # classifies by UA string, which bots spoof (browser-UA "human" bucket is
    # mostly automated), so it reads as tens of thousands of humans and inverts
    # the whole point. The datacenter-ASN + all-404 charts below carry the
    # "it's all bots" story honestly.
    # 2 + 3. geo breakdown of the bot traffic.
    countries=[(f'{Gd["cc_map"].get(c,"")} · {c}',v) for c,v in Gd["country"]]
    asn=[(a[:34],v) for a,v in Gd["asn"]]
    parts.append(f'<div class="sg2">{_panel("Scanner traffic by country","",hbar(countries))}'
        f'{_panel("Networks hosting the bots","",hbar(asn))}</div>')
    # 5. the paths the scanners probe — all 404s, none of these exist here.
    if W and W.get("top_404"):
        parts.append(_panel("Common endpoints", "",
            hbar([(p,c) for p,c in W["top_404"]])))
    return f'<div class="secwrap doc-card">{_CSS}{"".join(parts)}</div>'
