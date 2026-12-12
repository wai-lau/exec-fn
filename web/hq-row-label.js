// ── /hq day-row labels: drop parts that don't fit (same global scope as hq-board.js) ──
// A row label reads "TUE DEC 16" in vertical text. When a row is too short to
// hold it comfortably, drop the month first, then the day number; the weekday
// always stays. Measured, not guessed from a breakpoint: row height depends on
// the viewport, the nav and the reminder lines.
const _LABEL_COMFORT = 1.15;  // need 15% slack beyond the text's own length

function _labelOverflows(label) {
  const cs = getComputedStyle(label);
  const avail = label.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
  const gap = parseFloat(cs.rowGap) || 0;
  const kids = [...label.children].filter(k => k.getBoundingClientRect().height > 0);
  const need = kids.reduce((s, k) => s + k.getBoundingClientRect().height, 0)
             + gap * Math.max(0, kids.length - 1);
  return need * _LABEL_COMFORT > avail;
}

// One level for every row: the rows share one height, and a column where some
// labels show the month and others don't reads as a bug.
function fitRowLabels() {
  const labels = [...document.querySelectorAll('.hq-row-label')];
  const set = (...cls) => labels.forEach(l => {
    l.classList.remove('no-month', 'no-daynum');
    l.classList.add(...cls);
  });
  set();
  if (!labels.some(_labelOverflows)) return;
  set('no-month');
  if (labels.some(_labelOverflows)) set('no-month', 'no-daynum');
}

let _fitLabelsRaf = 0;
window.addEventListener('resize', () => {
  cancelAnimationFrame(_fitLabelsRaf);
  _fitLabelsRaf = requestAnimationFrame(fitRowLabels);
});
