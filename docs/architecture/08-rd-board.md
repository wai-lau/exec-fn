## 8. `/rd` — the board and its month calendar

The board is `rd.json` in four columns (CLAUDE.md § *Terminology*). This section is the **month
calendar** between the books + date bars and the reminders bar (a middle column on desktop, §8j) —
`#rd-calendar`, built by `web/rd-calendar.js` (split from rd.js for the 500-line cap; same global
scope, loaded before it). Dot colour/size helpers (`dotColor`, `dotUnits`) are in
`web/card-style.js`.

### 8a. The grid

LEFT-HALF Sunday-first grid (stack, top to bottom since 2026-11-20: books bar, date bar, calendar, reminders bar, all left-half; the calendar starts at `--cal-top` = books + date, reminders at `--cal-top + --cal-h`, and `--bars-h` = every bar, so the board sits at `--bars-h + --cal-h`) of the CURRENT MONTH (the right half is the notes slot, 8i), no weekday row, 4-6 rows (exactly the weeks the month spans). Out-of-month cells are blank but keep their weekend class, **except the current week** (owner rule, 2026-11-28: always show the rest of the current week on the calendar, even when it falls in the next or previous month): from the Sunday of today's row through today+6 (the `.cw` window), spill-over days are real cells (number, pills, `data-day` drop target), and the grid gains a row when the window runs past its last one.

- **The last column's missing right rule is keyed off a `.cal-eow` class** the builder sets from the day, never `:nth-child(7n)` (nth-child counts every child of `#rd-calendar`; a new first child shifts it).
- Grid lines are 5px at `0.12` (per-cell right+bottom). `background-clip: padding-box` on `.cal-d` keeps a cell's wash off its own rules, so **`.cal-d.cw` must set `background-image`/`background-color`, NOT the `background` shorthand** (it resets every longhand and undoes the clip).
- `.cal-d` needs **`min-width: 0`** or a busy day widens its `1fr` column.

### 8b. Pills — one per card, length = duration, brightness = importance

Each day is the zero-padded day number over its pills, one per card landing on that day (`scheduled_day`, else the `due_date` date part). **Every card is shown, packed into the least room**: the row is a CSS grid of 4px cells with 2px gutters, a pill of length L spans L cells lying down or standing up, and `packCalDots` → `packPills` (rd-calendar.js) runs an exact search per day (fewest rows in the columns the cell allows, then fewest columns at that height; a 20k-node cap falls back to one more row) and sets each pill's `grid-area`. A busy day grows its row, the calendar and `--cal-h`. Measured 2026-11-18: phone calendar 278 → 213px, desktop 282 → 231px. A pill longer than the cell is wide must stand up even alone.

- **Books and EXILED cards are excluded; archived cards count, but never after today** (a card finished EARLY would dot a day nothing happened on; a recurring card would double-book the future, since archiving clones the next occurrence).
- **Archiving PRESERVES `scheduled_day`** (`apply_patch_schedule`, `rd_patch_schedule.py`): leaving
  hq clears it, except into archives, where the field is the only record of the day it happened.
  Inert elsewhere (`get_week_data` takes `column == "hq"`, the rollover takes `("rd", "hq")`, nudges
  need hq).
- Colour = the card's category hue (`dotColor()`) at full opacity, except **Interfacing and Hobby**, two adjacent warms a 4px dot cannot separate: `_DOT_COLOR` gives Interfacing `--orange-hsl @1` and Hobby `--orange-glow-hsl @0.8` (split by VALUE as well as hue; both already in the palette baseline). The CARDS keep Coral.
- **A pill is as LONG as the card takes** (owner rule, 2026-11-21: pip size depends on task duration, in 4 steps: task, process, project, titan): `dotUnits()` on `estimated_time` — task under 15 min 1 · process 15-60 min 2 · project over 1h 3 · titan over 5h 4; no estimate = task. A **reminder is always 1**. A multi-unit pill is a stadium via `--radius-pill` (`--radius-round`'s 50% would draw an ellipse). Pills never shrink (a pill fills exactly its cells).
- **A pill is as BRIGHT as the card is important** (same day, owner rule: important cards are brighter and more visible): `dotImportance()` → `data-imp`, drawn as element `opacity` in rd.css (wisp 0.45 · idea 0.6 · plan 0.8 · commitment 1), not colour alpha, so the category hue stays and no (colour, alpha) pair is added. Reminder = wisp; unknown size = idea.
- **A recurring card is projected forward two months** (`_RECUR_HORIZON_MONTHS`, `_advanceRecur`
  mirroring `helpers._advance_recurrence` incl. the month-end clamp and the day it goes back to,
  `recur_day`). Only one occurrence is live (archiving clones the next). Archived cards are never
  projected.

### 8c. Three date markers, one weight

Every date sits at alpha `0.8` so only the HUE carries meaning: green weekday, **cyan weekend** (`.cal-d.we .cal-n`), **pink Québec statutory holiday** (`.cal-d.hol .cal-n`, source-ordered after the weekend rule so a holiday on a weekend wins).

Every cell OUTSIDE the 7 days from today (`.cal-d:not(.cw)`, blank out-of-month cells included)
washes green as TWO stacked `0.12` `linear-gradient`s (~0.23 composite); the live week stays dark,
the open window in a lit month (flipped 2026-11-19; it used to be the week that was lit). Green's
scale jumps 0.12→0.45, which was a solid block, so the stack buys a middle step with both alphas
on-scale. **Today is always gold**: marigold date (`.cal-d.today .cal-n`, after the weekend +
holiday rules so it wins) and **one marigold 1px outline runs around the whole live week** (owner
rule, 2026-12-02; it was a box around today alone). Each `.cw` cell draws its part as a `::after`
overlay centred in the 5px gutter, NOT a border (a border override would replace that cell's 5px
rules). Only today and today + 6 (`.cw-l` / `.cw-r`) draw a side, so a week that wraps past Saturday
stays open at the grid's edge.

### 8d. Holidays are computed, not tabulated

`web/qc-holidays.js` — a computus for Easter, nth-weekday for Labour Day/Thanksgiving, "Monday strictly before May 25" for the Patriotes — answers for any year. It carries the eight that bind a Québec-regulated worker (LNT s. 60 + the Fête nationale's statute) and EXCLUDES Family Day, the August Civic Holiday, Boxing Day, Remembrance Day and Sep 30 (federal only). Victoria Day's Monday IS marked (Journée nationale des patriotes). **Good Friday is the Easter entry** (the employer may choose Good Friday or Easter Monday). Pinned in `tests/test_qc_holidays.py`.

### 8d-ii. A drag saves only what it moved

`save()` (`rd.js`) sends a card only when its place changed: `{id, order}` for one that moved inside
its column, `{id, column, order}` for one that changed column, nothing when nothing moved. An open
`/rd` can be hours old, so a column it did not change is never sent; sent, it would put back a card
archived or scheduled elsewhere. The board also reloads when it comes back in front after 30 s, as
`/hq` does (20b), since `PATCH /api/rd` and `PATCH /api/hq` push nothing to other open boards. The
card's face (dates, markup) is `web/rd-card.js`, loaded before `rd.js`. Pinned by
`tests/test_rd_board_browser.py`.

**A reload never interrupts.** `load()` waits while a card is held or a write is on its way
(`dragging`, `holdReload`) and then runs once; every write that starts from a drag goes through
`holdReload`. A rebuild keeps each column's scroll and the search box: its text, filter and caret.

A save that fails puts the old column and order back on the card objects, not on the page, so the
next save sends the move again even when the reload after the failure failed too (offline).

### 8e. Drag a card onto a day to schedule it

`wireCalendarDrops`: every in-month cell carries a `data-day` and is a Sortable list in the
board's own `rd` group. The dropped day becomes the card's date (an existing clock time survives;
inside the window it is a `scheduled_day` + `scheduled_time` with no due date, §3b): `POST
/api/rd/{card_id}/schedule {date}` → `card_schedule.drop_on_day`; inside the 7-day window the card
also goes rd→hq via `schedule_to_day`; beyond it only the due date lands and the card waits in r&d
(a toast says so). Reminders + books are dated but never scheduled; a card dragged out of
archives/exile returns to rd first, reminders and books too (until 2026-12-28 those took the date
and stayed there). 409 when an active nudge loop would be deferred (consequences first), 400 bad
date, 404 unknown card. Pushes `{cards_changed}` so an open /hq refetches.

![Calendar drop sequence](../arch/08-calendar-drop.svg)

- Sortable inserts the dragged card into the hovered cell; a full card would grow the calendar mid-drag, so `#rd-calendar .cal-d > .card` is `display:none` and the cell answers with a `:has(> .card)` green `0.45` wash: **the lit cell IS the feedback**.
- The POST fires only AFTER the board's `save()` resolves (`rd.js` chains `flushCalDrop`), so the
  reload after it shows both writes.
- The reminders bar is excluded from the drop group (`put:` accepts only `#col-*`): its `onRemove` reads any exit as "no longer a reminder".

### 8f. Paging months

**Drag (mouse) or swipe (touch) sideways to page months** (`wireCalendarSwipe`; one month per gesture past a 45px threshold; drag right = previous). `calOffset` is never persisted, so a load ALWAYS opens on the present month. today/this-week classes key off the REAL today. The month-number watermark behind the grid was removed 2026-11-19 (Wai's call), so a paged month carries no month label.

**Gesture rules** (same as the landing wheel and `exec-zoom.js`): `user-select: none` (a drag off a text selection fires native `dragstart`, which swallows the pointer stream), `touch-action: none`, pointermove/up on **window** with NO `setPointerCapture` (stepping rebuilds the children mid-gesture). A month with a different row count changes `--cal-h`, and `.rd-board`'s top inset follows. Cells are otherwise inert.

### 8g. Bar heights are observed, not measured once

`--cal-h` rides in `.rd-board`'s top inset with `--bars-h` (= `--books-bar-h` + `--rem-bar-h` + `--date-h`); a **`ResizeObserver`** keeps them live (`rd.js`; `rd-date.js` for its own bar), because no resize event fires when the bit webfont reflows the chips (same idiom as `--nav-h`). `/rd`'s `.card.plain` opaque `color-mix` fill stays (matching `/hq`) so nothing behind the board bleeds through a card.

**Each bar shows exactly 3 chips and scrolls for the rest**: `_capBar` (`rd-split.js`) sets
`max-height` to the 4th chip's top edge, measured, because a fixed height clipped a 4th chip
part-way. **The date bar** (`#rd-date`, `web/rd-date.js`) sits under the books, right over the
calendar: today in English, bold, centred, equal padding on a one-unit line box (ink measured
11/10 device px above/below at 3x). It takes the longest of three formats that fits (`Thursday,
November 19` → `Thu, November 19` → `Thu, Nov 19`) and turns over at midnight.

### 8h. The `+N` overflow needs a host, and the bar can be empty

The reminders bar shows what is within a 30-day window (plus any `pinned_reminder`); the rest is counted into a `position:absolute` `+N` button that opens the full list. **A bar's `+N` must never be parented to content that may not exist**: when nothing is visible, `buildReminders()` (like `buildBooks()`) creates an empty chip to host it. The two halves of the partition must agree: `showRemOverflow()` must keep `buildReminders()`'s `!c.pinned_reminder` term.

History: [ARCHAEOLOGY.md §8](../archaeology/08-rd-board.md).

---

### 8i. The notes slot beside the calendar

`#rd-notes` (fixed, `top: 0`, `left: 50%`, `height: calc(var(--bars-h) + var(--cal-h))`, so it
runs from the top of the page to the reminders' bottom edge) holds the scratch todo list — its
only home since 2026-11-20 (the Exec panel has none on any page). `exec-todos.js` builds into the
slot at `DOMContentLoaded` and does nothing on a page without one. The add row leads (`order:
-1`), so the list is NEWEST FIRST: a new note lands under the add row and pushes the rest down.
Display order only; `exec_todos.json` keeps insertion order. The list scrolls once it is taller
than the calendar. Its styles are `exec-todos.css`, linked by the page: in `exec-bubble.css`,
injected later, the add row was first drawn as a bare white input. The slot's overrides are two-id
selectors in `rd.css`.

An edit that fails to save keeps the new text on the row and says so in the toast.

### 8j. Desktop and sideways phone: three columns, splitters, fitted calendar

At 1000px and wider, or on its side at 640px and wider, the top of the page is three columns:
books over reminders, date over calendar, notes (owner rule, 2026-12-27: the calendar in a middle
column of its own, to flatten the top; the notes keep their font size). Before that the calendar
sat between the books and the reminders, so the top was as tall as all four together. The cards
had 55px on a 1096×481 window and none at all on a sideways phone (814×430); now they get 289px
and 253px, the strip behind the nav included. An upright phone or tablet keeps the two halves of
`rd.css`. The query is written twice, in `rd-split.css` and as `RD_DESK` in `rd-split.js`.

On a sideways phone (500px high or less) the day cells also give up most of their padding, so the
dates stay about 13px, and the cards sit two to a row where a column has room for two of 140px.

`web/rd-split.js` + `rd-split.css`. Three handles: `.rd-split-v1` sets `--rd-x1` (where the
calendar starts, 25%), `.rd-split-v` sets `--rd-x2` (where it ends, 60%), `.rd-split-h` sets the
height of the whole band. Kept as fractions of the window in `localStorage` `rd.split3`;
double-click a handle to reset it (owner rule, 2026-11-21: the panes are size adjustable and their
contents auto fit). Smallest sizes: 200px left, 260px calendar, 240px notes (in proportion below
1000px), 160px board above the nav, 30px per calendar row.

**`rdFitBand` publishes `--rd-band-h`**, which the board, the notes and the handles read. Without
a height set by hand it is the tallest column's own, but at most 40% of the window, so only a
short window squeezes it. It takes `html.rd-filled` off to measure and puts it back: under that
class the calendar's rows share the height and the reminders take what the books leave, with their
chips stretched so a whole number fits. A `.cw` cell must keep `overflow: visible`, or the gold
outline of the week is cut off.

**`rdFitCalendar` replaces the `packCalDots` call in `buildCalendar`**: pill cell `--cal-dot-fit`
= cell width / 26 (4-10px), pack, then the date size = min(width × 0.4, what the row leaves after
its padding and the tallest pill block). It grows past `rd.css`'s size only in a band set by hand.
Upright phone: no handles, no vars, the script clears its inline sizes. Tests:
`tests/test_rd_columns_browser.py`.
