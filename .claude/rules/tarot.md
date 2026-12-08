---
paths:
  - "api/tarot/**"
  - "web/tarot*"
  - "web/tarot/**"
  - "api/templates/tarot*"
---

# Tarot reading

Loads when a tarot file is touched. Routes: `docs/reference/api-endpoints.md`.

## Tarot reading flow

Server has no per-session state. The client (`tarot.html`) drives the reading via
`localStorage`-stored `messages`, `spread`, `significator`, plus bracketed `[event marker]`
user-messages emitted on UI actions (open, choose Significator, draw, turn a card).

Phases (enforced by `tarot/prompt.py` system prompt):
1. **Phase 1** — Significator interview. Bot asks ≥5 single-question turns (one open question, ≤30
   words, ends in `?`), silently maps answers to a court card via private rank/suit cheatsheet, then
   on the exit turn declares the card, calls `set_significator`, and asks Phase 2's opening
   question.
2. **Phase 2** — Query dialogue. Up to 4 clarifying exchanges, then names the heart of the query +
   chosen frame and calls `deal_spread`.
3. **Phase 3** — Spread drawn face-down. Bot invites the first position turn.
4. **Phase 4** — One card per `[turned ...]` event. Calls `lookup_card_meaning` for Majors; reads
   Minors from system prompt's suit + numerology. Ends by naming the next position.
5. **Phase 5** — Synthesis once all three cards revealed. Two-paragraph max.

Frontend sends `[opened /tarot; ...; time=HH:MM <band>]` markers; the time band drives the opening
atmospheric image (Gibson register).

Privacy: server only sees revealed cards. Face-down identities live in the browser; the request body
carries face-down *positions* only, never `card_id`s.

## Tarot tools


- `lookup_card_meaning`: Load Pollack chapter for a Major Arcana card. Returns `{error}` on Minor —
  Minors must be read from suit + numerology in the system prompt.
- `set_significator`: Reader-side selection of the querent's court card after Phase 1 interview.
  Frontend fills the Significator slot when this returns. Rejects non-court ids.
- `deal_spread`: End of Phase 2 — deals the Three-Card spread face-down. Requires `frame ∈
  {past_present_future, situation_obstacle_advice}`. Frontend calls `/api/tarot/draw` after this
  fires.
