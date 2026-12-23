# Archaeology

Owner decisions, newest first, in plain words. (The exact answers are kept privately.)

| When | Decision | Question it settled |
|---|---|---|
| 2026-12-22 | Exec asks again: after an answer that does not finish the step, the same step comes back one window later (45 to 240 minutes), from the panel as from Discord. | Should Exec ask about a step again after an answer in the panel? |
| 2026-12-01 | EXEC's Google sign-in app is published (In production, unverified) and re-granted, so the calendar import works again and its token no longer expires weekly. Verification not submitted; /exec and /privacy are ready if it ever is. Docker build cache pruned (5.8 GB). | Google Calendar import had failed every morning since Nov 8 (the app was in Testing, so Google expired its token every 7 days): publish the app, verify it, or turn the import off? |
| 2026-12-01 | /privacy stays as written: training off for both the API and the owner's Claude account. | Is "Help improve Claude" (model training) off on your Claude account, as the new EXEC privacy policy at /privacy states? |
| 2026-11-29 | Built: the `.cyber-blur` layer and its `--blur-2xs` token are gone; the stack is bg, lines, punch, sweep (ARCHITECTURE.md section 10). | The CRT glass blur (0.5px): drop it, keep it, or try a horizontal-only version? (Horizontal-only measured slower: 6 fps vs 8 with the blur and 16 without, Chromium without a GPU.) |
| 2026-11-28 | Built: `scheduler.adopt_due` + `scheduled_time` (ARCHITECTURE.md section 3b). Every live card migrated. | When a scheduled card loses its due date, where do its clock time and its repeat date go? |
| 2026-11-28 | No change shipped. Waiting on which device felt slow. | Should /rd and /hq switch to the lighter CRT effect on machines that draw it slowly? |
