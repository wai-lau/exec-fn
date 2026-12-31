## 10. The CRT effect stack (`_CRT_FX`)

**Who gets it.** `_render_page` (unless `crt=False`: `/spire`), the landing, `/graph`, and both login screens (`/login` reads the raw static shell, `/guest` the bare one; neither picks the stack up from anywhere else). `_CRT_FX` (`pages.py`) is four divs plus `web/crt-zoom.js`. Layers are `position:fixed`, `pointer-events:none`, at `--z-modal`, so they sit over a form without taking a click. Defined in `web/crt.css` (split out of `chrome.css` 2026-11-10; `_CHROME_LINK` links both, chrome first).

**Paint order = DOM order, and it is load-bearing:**

```mermaid
%%{init: {"htmlLabels": false, "flowchart": {"htmlLabels": false},
  "themeCSS": ".edgeLabel rect {opacity: 1}"}}%%
flowchart LR
  bg["cyber-bg<br/>phosphor tint<br/>static"] -->
    lines["cyber-lines<br/>scanlines, hard-light<br/>static"]
  lines --> crt["cyber-crt<br/>brightness/contrast<br/>cached"]
  crt --> scan["cyber-scan<br/>sweep, 7s<br/>ANIMATED, last"]
```

| Layer | What it is |
|---|---|
| `.cyber-bg` | phosphor tint: hard 1px stripes in the gaps between the black lines (2px period) @ 0.45, plus a centre glow @ 0.06. Static. |
| `.cyber-lines` | **static black scanlines**: `--bg-hsl` @ 0.45, `hard-light`, a hard 1-unit line every 2 units. Notes below. |
| `.cyber-crt` | **phosphor punch** — `backdrop-filter: blur(0.3px) brightness(0.875) contrast(1.4)` over the static composite, under the sweep. |
| `.cyber-scan` | sweep beam, 480px tall, same whitened hue @ 0.06, plain alpha, `cyber-sweep` 7s linear. The **ONE animated layer**, painted LAST. |

**The tint's hue** is `--cat-social` dialled TOWARDS WHITE (`calc()` on its channels: saturation
−40, lightness +25), so it adds no new colour literal.

The three colour layers (bg, lines, scan) sit at `opacity: .85` (owner rule, 2026-12-02: a slightly
less intense stack). Dim them with `opacity`, for the reason in 10c.

**`.cyber-lines` notes.** The ONE blend layer left. Plain alpha should give the same pixels on pure
black, but on a real GPU screen the glows banded into steps without it (tried and reverted
2026-12-14, archaeology §10): keep the blend. Each line is exactly 1px (owner rule, 2026-11-28; was
a soft triangle ramp, kept then because a hard stop aliased into moiré). Moiré-safe now because one
unit is a whole number of device pixels (10b). After bg so it re-blacks the line rows the tint lit.
**No separate blur pane.** The blur is 0.3px inside the punch's own filter chain (back since
2026-12-02), so it rides the same cached backdrop. A `.cyber-blur` pane (`backdrop-filter:
blur(0.5px)`) sat between lines and punch until 2026-11-28; the owner dropped it. Measured headless,
Chromium without a GPU at 1440x900: 8 fps with it, 16 fps without; a horizontal-only SVG blur was 6
fps (an SVG filter misses the browser's fast blur path). At 0.5px the look barely changed.

Hue and opacity are different knobs: dropping a stripe's alpha makes scanlines fainter, not less green.

### 10a. The invariant

> A `backdrop-filter` / `mix-blend-mode` layer is a full-viewport readback with **no partial invalidation**. Cheap ONLY when nothing under it animates (the compositor caches the texture); ruinous when it sits OVER an animated layer (re-fires every frame, forever).

So the punch caches (its backdrop is bg+lines+static content) and the sweep stays ABOVE them. `.cyber-scan` stays plain-alpha (a blend mode on the animated layer is the same trap). Never animate anything beneath the punch. `prefers-reduced-motion` stops the animations.

### 10a-bis. The landing page burns instead

On `/` something under the punch moves whenever the wheel turns. From 2026-12-17 the pane was hidden
during a spin, which kept it smooth but paled the page from a mean grey of 30 to 45 of 255. Since
2026-12-30 `landing.css` turns `.cyber-crt` into one grey layer with `mix-blend-mode: color-burn`,
at rest and turning alike, so nothing switches. At rest it is at most 5 of 255 from the pane
(mean 0.25; Chrome with a GPU, 1600x900 and 430x932). The 0.3px blur is gone there.

Median ms per frame during a spin, on machines without a GPU:

| Layer | Chromium 1600x900 | Firefox 1600x900 | WebKit 430x932 |
|---|---|---|---|
| none (hidden during a spin, until 2026-12-30) | 33 | 17 to 33 | 16 |
| colour-burn | 33 | 17 | 16 |
| the pane without its blur | 67 | 100 | 19 |
| the pane | 67 to 83 | 100 | 25 to 29 |

With a GPU (Chrome, up to 7680x4320) all four ran at 60 frames a second. A screenshot in
Playwright's Firefox or WebKit leaves a backdrop-filter out but draws the burn: compare pages with
the pane in Chromium. `tests/test_landing_browser.py` holds the grey at rest, turning and stopped.

### 10b. Zoom-lock

Scanline geometry is `calc(N * var(--crt-u))`, `--crt-u = 1px * var(--crt-scale)`. `web/crt-zoom.js`
(loaded via `_CRT_FX`) sets `--crt-scale = max(1, round(baseDPR)) / currentDPR`, so one unit is
always a WHOLE number of device pixels (1 at 1x, 3 on an iPhone, 1 at a fractional 125%/150% scale)
and holds that on-screen size across browser zoom. Written on load only when it is not 1 (a
fractional-DPR screen); pinch-zoom does not change DPR, so it is uncompensated. The `.cyber-bg`
stripe is the same: a hard 1-unit green row in the second unit of every two.

### 10b-bis. CRT lite (measured, per machine)

**The cached-composite argument holds only on a GPU.** With software compositing the backdrop pane re-runs on the CPU every frame anything moves, and the sweep moves every frame. Without the pane + sweep (then two panes) the landing goes from ~5fps to 60fps on a throttled software renderer; the blend layer and the wheel's blur were measured and are NOT the cost.

`web/crt-lite.js` (loaded on `/` only, via `_LANDING_SCRIPT`) times up to `SAMPLES` 30 frames or
`WINDOW_MS` 1.2s, starting 500ms after `load`; a median over `SLOW_MS` 25ms adds `html.crt-lite`,
and crt.css hides `.cyber-crt`, `.cyber-scan` (static scanlines + tint stay; on `/` the burn layer
stays too, 10a-bis). The verdict is kept in localStorage `crt.lite` (a timestamp) for 7 days.
Headless WebKit/Chromium on the droplet are software-composited and go lite — clear
`localStorage['crt.lite']` and pre-empt the check when the full stack is under test.

### 10c. Dimming on the dense pages

`/rd`, `/hq` and `/mtg` keep all four layers ON TOP at `--z-modal`, **dimmed to 0.65** via
the shared `web/crt-dim.css` (linked from `rd.html`, `hq.html`, `mtg.html`):
`.cyber-bg`/`.cyber-lines`/`.cyber-scan` at `opacity: .65`; punch `blur(0.3px) brightness(0.9)
contrast(1.3)`. The rule replaces the whole filter chain, so it must repeat the blur. `/tarot` stays
at full strength — its CRT is the mood.

**Dim with `opacity`, never by rewriting gradient alphas** — a scaled alpha lands off the palette snap scale and the lint rejects it. Paint order is untouched, so the backdrop pane still caches; a card DRAG is the one thing that dirties it per frame.

`.exec-nav` sits at `--z-top`, above the fx; the `/graph` nav override (`graph-overlay.css`) matches it.

History: [ARCHAEOLOGY.md §10](../archaeology/10-crt-effects.md).
