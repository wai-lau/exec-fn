// ?kbdebug: a live readout of the keyboard geometry, for chasing iOS gaps
// above the soft keyboard from a phone screenshot (2026-12-11, /mtg). Inert
// without the query flag. Numbers are CSS px.
(function () {
  if (!new URLSearchParams(location.search).has('kbdebug')) return;
  const box = document.createElement('div');
  box.className = 'kb-debug';
  document.body.appendChild(box);
  const de = document.documentElement;
  const vv = window.visualViewport;
  function rect(sel) {
    const el = document.querySelector(sel);
    if (!el) return '-';
    const r = el.getBoundingClientRect();
    return `${Math.round(r.top)}..${Math.round(r.bottom)}`;
  }
  function show() {
    const cs = getComputedStyle(de);
    box.textContent = [
      `inner ${innerWidth}x${innerHeight} client ${de.clientHeight}`,
      `vv h ${vv ? Math.round(vv.height) : '-'} top ${vv ? Math.round(vv.offsetTop) : '-'}`,
      `scrollY ${Math.round(scrollY)} body ${document.body.scrollHeight}`,
      `--kb ${cs.getPropertyValue('--kb')} anchor ${cs.getPropertyValue('--kb-anchor')}`,
      `kb-open ${de.classList.contains('kb-open')} standalone ${!!navigator.standalone}`,
      `input-bar ${rect('#input-bar')} terminal ${rect('#terminal')}`,
      `crt ${rect('.cyber-bg')}`,
    ].join('\n');
  }
  if (vv) { vv.addEventListener('resize', show); vv.addEventListener('scroll', show); }
  addEventListener('scroll', show);
  setInterval(show, 500);
  show();
})();
