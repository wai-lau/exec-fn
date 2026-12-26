/* The querent's cursor on /tarot: a filled box, one character wide, in place of
 * the browser's thin line (owner rule, 2026-12-26).
 *
 * The box is an element of ours laid over the composer, because Safari has no
 * CSS for the caret's shape. It holds a dark copy of the letter it covers, so
 * that letter stays readable. The browser's own line is hidden (tarot.css) and
 * comes back, through the `line-caret` class, whenever the box cannot stand in
 * for it: a range is selected (iOS tints the selection handles with
 * caret-color, so a transparent one would hide them) or no place was measured.
 *
 * The blink is a timer, not a CSS animation: the page lies under the CRT pane,
 * which repaints in full on every frame of an animation beneath it (crt.css).
 *
 * Same global scope as its callers; loaded before tarot-chat.js.
 */
'use strict';

const _CURSOR_BLINK_MS = 530;

/** The text or line break next to a caret position, looking one way.
 *  Returns {text, at} (a character), {br} (a line break), or null. */
function cursorNeighbour(input, node, offset, forward) {
  const inText = node.nodeType === Node.TEXT_NODE;
  if (inText && (forward ? offset < node.length : offset > 0)) {
    return { text: node, at: forward ? offset : offset - 1 };
  }
  // An element position sits between two children: start from the child on the
  // side being looked at, or step out of the element when there is none.
  let n = inText ? null : node.childNodes[forward ? offset : offset - 1];
  let from = node;
  while (true) {
    while (!n) {
      if (from === input) return null;
      n = forward ? from.nextSibling : from.previousSibling;
      from = from.parentNode;
      // Leaving a block, or entering the next one, is a new line.
      if (from !== input && from.nodeName === 'DIV' && !n) return null;
    }
    if (n.nodeName === 'BR') return { br: n };
    if (n.nodeName === 'DIV') return null;
    if (n.nodeType === Node.TEXT_NODE && n.length) {
      return { text: n, at: forward ? 0 : n.length - 1 };
    }
    from = n;
    n = forward ? n.firstChild : n.lastChild;
  }
}

/* One whole character: a flag, or a letter or emoji with everything joined to it. */
const _CURSOR_CHAR = /^(?:[\u{1F1E6}-\u{1F1FF}]{2}|.(?:\p{M}|\p{Emoji_Modifier}|\u200d.)*)/su;

/** The character at an offset. An emoji is two or more code units, and looking
 *  back from its end lands on the last of them. */
function cursorChar(data, at) {
  const code = data.charCodeAt(at);
  const start = at > 0 && code >= 0xdc00 && code <= 0xdfff ? at - 1 : at;
  return { start: start, char: data.slice(start).match(_CURSOR_CHAR)[0] };
}

function cursorCharRect(hit) {
  const c = cursorChar(hit.text.data, hit.at);
  const range = document.createRange();
  range.setStart(hit.text, c.start);
  range.setEnd(hit.text, c.start + c.char.length);
  const rects = range.getClientRects();
  const r = rects[rects.length - 1];
  return r && r.height ? { rect: r, char: c.char } : null;
}

/** Where the box goes: {left, top, height, width, char}. Width 0 is one empty
 *  cell; `line` is the height of an empty line, for the box to sit in the middle of. */
function cursorSpot(input, sel) {
  const node = sel.anchorNode, offset = sel.anchorOffset;
  const next = cursorNeighbour(input, node, offset, true);
  const over = next && next.text ? cursorCharRect(next) : null;
  // A space swallowed by a line wrap has no width: that is the end of a line.
  if (over && over.rect.width) {
    const r = over.rect;
    return { left: r.left, top: r.top, height: r.height, width: r.width, char: over.char };
  }
  const prev = cursorNeighbour(input, node, offset, false);
  const before = prev && prev.text ? cursorCharRect(prev) : null;
  if (before) {
    const r = before.rect;
    return { left: r.right, top: r.top, height: r.height, width: 0, char: '' };
  }
  // An empty line, or an empty box: no letter to measure.
  const block = node.nodeType === Node.TEXT_NODE ? node.parentNode : node;
  const line = next && next.br ? next.br : block;
  const r = line.getBoundingClientRect();
  const lh = line.nodeName === 'BR' ? r.height : parseFloat(getComputedStyle(input).lineHeight);
  return { left: r.left, top: r.top, height: 0, line: lh, width: 0, char: '' };
}

function boxCursor(input, box) {
  let timer = null;

  function hide() {
    clearInterval(timer);
    timer = null;
    box.hidden = true;
  }

  function show() {
    // Solid while typing or moving, as a browser's own caret is.
    clearInterval(timer);
    box.style.visibility = '';
    box.hidden = false;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    timer = setInterval(() => {
      box.style.visibility = box.style.visibility ? '' : 'hidden';
    }, _CURSOR_BLINK_MS);
  }

  function render() {
    const sel = window.getSelection();
    const inside = document.activeElement === input
      && sel && sel.rangeCount && input.contains(sel.anchorNode);
    const spot = inside && sel.isCollapsed ? cursorSpot(input, sel) : null;
    input.classList.toggle('line-caret', !!inside && !spot);
    if (!spot) { hide(); return; }
    // An empty cell is a space in the composer's own font, so it is as big as a letter.
    box.textContent = spot.char || '\u00a0';
    if (!spot.height) {
      const cell = document.createRange();
      cell.selectNodeContents(box);
      box.hidden = false;
      spot.height = cell.getBoundingClientRect().height || spot.line;
      spot.top += (spot.line - spot.height) / 2;
    }
    // A long message scrolls inside the composer: no box over its edges.
    const view = input.getBoundingClientRect();
    const middle = spot.top + spot.height / 2;
    if (middle < view.top || middle > view.bottom) { hide(); return; }
    const base = box.parentNode.getBoundingClientRect();
    box.style.left = `${spot.left - base.left}px`;
    box.style.top = `${spot.top - base.top}px`;
    box.style.height = box.style.lineHeight = `${spot.height}px`;
    box.style.width = spot.width ? `${spot.width}px` : '';
    show();
  }

  input.addEventListener('scroll', render);
  new ResizeObserver(render).observe(input);
  if (document.fonts) document.fonts.ready.then(render);
  return { render: render, hide: hide };
}
