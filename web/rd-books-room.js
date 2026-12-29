'use strict';
// /rd's books bar sits over the date and the month, and is empty until the cards
// are in. It starts at the height it had last time (kept by keepBooksH, rd.js), so
// they are drawn at their place; only a change in the number of books moves them.
// Loaded right after the bar, before anything under it can be drawn.
(function holdBooksRoom() {
  let h = 0;
  try { h = parseFloat(localStorage.getItem('rd.booksH')) || 0; } catch (e) { /* private mode */ }
  if (h <= 0 || h > window.innerHeight / 3) return;
  document.getElementById('books-bar').style.minHeight = h + 'px';
  document.body.classList.add('has-books');
  document.documentElement.style.setProperty('--books-bar-h', h + 'px');
})();
