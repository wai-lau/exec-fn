// Size the CRT scanline unit (--crt-u, chrome.css) in WHOLE device pixels, and
// keep that size constant across browser (ctrl/cmd +/-) zoom.
//
// The scanlines are hard 1-unit lines (crt.css), and a hard edge that falls
// between device pixels aliases into moiré bands. So one unit is always an
// integer number of device pixels: round(load-time devicePixelRatio), at least
// 1 -- 1 on a 1x screen, 3 on an iPhone, 1 at a fractional 125%/150% Windows
// scale. --crt-scale = that / current DPR, in CSS px.
//
// Browser zoom changes window.devicePixelRatio, so the same formula re-run on
// resize holds the on-screen size. Pinch / visual-viewport zoom does NOT change
// it, so that case is not compensated (the lines scale and may alias).
//
// We do NOT write --crt-scale when it comes out 1 (every integer-DPR screen at
// load -- the CSS default): writing it anyway would invalidate the full-viewport
// gradient + backdrop-filter stack and force a visible top-down repaint.
(function () {
  'use strict';
  var de = document.documentElement;
  var devPx = Math.max(1, Math.round(window.devicePixelRatio || 1));
  var last = '1.0000';
  function update() {
    var cur = window.devicePixelRatio || 1;
    var v = (devPx / cur).toFixed(4);
    if (v !== last) {
      last = v;
      de.style.setProperty('--crt-scale', v);
    }
  }
  update();
  window.addEventListener('resize', update);
})();
