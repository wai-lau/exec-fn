// After the 4:30 morning run every open page reloads (owner, 2026-11-01): the
// run resets the Exec thread and re-lays the day, but a tab left open overnight
// kept yesterday's transcript and board in its DOM. The page notes the last
// run's stamp at load (/api/nightly, the server's clock, so no skew), then
// re-asks whenever it comes back into view and every 5 min; a new stamp ->
// reload. Never over something typed: it waits while a field has focus, and as
// long as a card dialog is open or a message or note is written and not sent.
(function () {
  var seen;
  var pending = false;

  function typing() {
    var t = document.activeElement;
    return !!t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || ''));
  }

  // Words or files that only this page holds. Tapping "save" takes the focus out
  // of the card dialog before the tap lands, so focus alone is not enough, and a
  // hidden tab keeps its draft too. The /rd search box is no draft.
  function unsaved() {
    if (document.querySelector('.cd-ov.open')) return true;
    if (typeof execPending !== 'undefined' && execPending.length) return true;
    return [...document.querySelectorAll('[contenteditable="true"], textarea, input[type=text]')]
      .some(function (el) {
        if (el.id === 'rd-search' || el.closest('.cd-ov')) return false;
        return el.isContentEditable ? !!el.textContent.trim() : el.value !== el.defaultValue;
      });
  }

  function reload() {
    if (unsaved() || (!document.hidden && typing())) { pending = true; return; }
    location.reload();
  }

  function check() {
    if (pending) { reload(); return; }
    fetch('/api/nightly', { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) return;
        if (seen === undefined) seen = d.at;
        else if (d.at !== seen) reload();
      })
      .catch(function (e) { console.debug('nightly-reload', e); });  // offline: ask next time
  }

  check();
  setInterval(check, 5 * 60 * 1000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) check(); });
  document.addEventListener('focusout', function () { if (pending) setTimeout(reload, 0); });
})();
