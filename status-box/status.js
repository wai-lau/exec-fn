// wai-lau.net/status: show "Last check" in the viewer's own time zone (Wai, 2026-11-27: "Use user time
// zone instead of utc"). The page carries the UTC moment; without script it stays in UTC.
(function () {
  var e = document.getElementById("last-check"); if (!e) return;
  var d = new Date(e.getAttribute("datetime")); if (isNaN(d)) return;
  e.textContent = d.toLocaleString(undefined, {month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short"});
})();
