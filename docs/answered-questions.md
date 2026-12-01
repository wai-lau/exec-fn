# Answered questions

Questions put to Wai through the open-questions page, newest first, once answered.

| When | Question | Wai's answer | Reading taken |
|---|---|---|---|
| 2026-12-01 | Is "Help improve Claude" (model training) off on your Claude account, as the new EXEC privacy policy at /privacy states? | Turned off. | /privacy stays as written: training off for both the API and the owner's Claude account. |
| 2026-11-29 | The CRT glass blur (0.5px): drop it, keep it, or try a horizontal-only version? (Horizontal-only measured slower: 6 fps vs 8 with the blur and 16 without, Chromium without a GPU.) | Drop it. | Built: the `.cyber-blur` layer and its `--blur-2xs` token are gone; the stack is bg, lines, punch, sweep (ARCHITECTURE.md section 10). |
| 2026-11-28 | When a scheduled card loses its due date, where do its clock time and its repeat date go? | The clock time moves onto the scheduled day; repeats step from the scheduled day. Also: "so hangout with aman should no longer be red, cause yea" and "there should be a pip on nov 30". | Built: `scheduler.adopt_due` + `scheduled_time` (ARCHITECTURE.md section 3b). Every live card migrated; Hangout with Aman moved to Nov 30. |
| 2026-11-28 | Should /rd and /hq switch to the lighter CRT effect on machines that draw it slowly? | Leave it; name the device and browser that felt slow, to be measured there. | No change shipped. Waiting on which device felt slow. |
