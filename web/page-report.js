// Tells the server when this page breaks (owner decision, 2026-12-27). Added to the <head> of every
// page by asset_version.py, before any other script, so it sees the first error.
//
// It sends the page's first path word, the kind of error, and which of our files, line and version.
// It never sends the error's wording, the full link (a /noodle link holds its key), or anything on
// the screen. The server (page_errors.py) refuses whatever is not on its lists.
'use strict';

(function () {
  var MAX_SENT = 3;            // a page that breaks in a loop reports a few times, then stops
  var OPEN_MS = 45000;
  var REPLY_MS = 60000;
  var sent = {}, count = 0, leaving = false;

  function send(report) {
    var key = JSON.stringify(report);
    if (leaving || sent[key] || count >= MAX_SENT || !window.fetch) return;
    sent[key] = true;
    count += 1;
    report.page = '/' + location.pathname.split('/')[1];
    // no cookies and no Referer: the link of a poll must not go along
    fetch('/api/page-error', {
      method: 'POST', keepalive: true, credentials: 'omit', referrerPolicy: 'no-referrer',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(report),
    }).catch(function () {});
  }

  /** A script address of this site as {file, v}, or null (an extension, inline code, a blob).
   *  Safari leaves the ?v= out of the addresses in a stack, so the page's own tag gives it. */
  function ours(url) {
    var u, v;
    try { u = new URL(url, location.href); } catch { return null; }
    if (u.origin !== location.origin || !/\.(js|mjs)$/.test(u.pathname)) return null;
    v = version(u);
    for (var i = 0; !v && i < document.scripts.length; i += 1) {
      var tag = document.scripts[i].src;
      if (tag && new URL(tag).pathname === u.pathname) v = version(new URL(tag));
    }
    return v ? { file: u.pathname, v: v } : null;
  }

  function version(u) {
    var v = u.searchParams.get('v') || '';
    return /^[0-9a-f]{8,10}$/.test(v) ? v : '';
  }

  function script(kind, url, line) {
    var f = ours(url);
    if (f) send({ kind: kind, file: f.file, line: line || 0, v: f.v });
  }

  /** The first of our files in an error's stack. Every browser ends a frame in url:12:34. */
  function fromStack(err) {
    var m, re = /(https?:\/\/[^\s()@]+?):(\d+)(?::\d+)?(?=[\s)]|$)/g;
    var stack = String((err && err.stack) || '');
    while ((m = re.exec(stack))) if (ours(m[1])) return { url: m[1], line: +m[2] };
    return null;
  }

  function kindOf(err) {
    if (window.DOMException && err instanceof DOMException) return 'DOMException';
    var name = String((err && err.name) || '');
    var known = /^(Type|Reference|Syntax|Range|URI|Eval|Aggregate|Internal)Error$/.test(name);
    return known ? name : 'Error';
  }

  // A request cut off by a reload or a lost connection is not a fault of the page. The wording
  // is read here to leave those out, and goes no further.
  function network(err) {
    return kindOf(err) === 'TypeError'
      && /load failed|failed to fetch|networkerror|network connection/i.test(String(err.message));
  }

  window.addEventListener('error', function (e) {
    var at = fromStack(e.error);
    if (ours(e.filename)) script(kindOf(e.error), e.filename, e.lineno);
    else if (at) script(kindOf(e.error), at.url, at.line);
  });

  window.addEventListener('unhandledrejection', function (e) {
    var at = fromStack(e.reason);
    if (at && !network(e.reason)) script(kindOf(e.reason), at.url, at.line);
  });

  /** Report `kind` unless the returned function is called in time. A phone that slept through the
   *  wait, or a hidden tab, says nothing about the page. */
  function watch(kind, ms) {
    var began = Date.now();
    var timer = setTimeout(function () {
      if (!document.hidden && Date.now() - began < ms + 5000) send({ kind: kind });
    }, ms);
    return function () { clearTimeout(timer); };
  }

  window.addEventListener('load', watch('PageStuck', OPEN_MS));
  window.addEventListener('pagehide', function () { leaving = true; });
  window.addEventListener('pageshow', function () { leaving = false; });

  // The chats call this when they send a message, and what it returns at the reply's first word.
  window.pageReportReply = function (ms) { return watch('ReplyStuck', ms || REPLY_MS); };
})();
