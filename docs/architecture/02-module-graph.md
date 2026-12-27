## 2. Module graph

Intra-project imports only (stdlib / fastapi / anthropic omitted), checked
2026-12-26 against an `ast` walk of `api/**/*.py`; rerun a walk after structural
changes. Solid arrow = top-level import; **dashed = late (in-function) import**,
the usual way a cycle is avoided (`chat`, `nudge`, `scheduler` all reach each
other this way).

![Module graph](../arch/02-module-graph.svg)

- **`main.py` is the composition root.** `routers.py` builds the three auth tiers
  (`public` / `protected` / `guest_protected`) and mounts `routes_chat`,
  `routes_nightfall`, `tarot.routes`, `mtg.routes` and the noodle app's routers;
  every other `routes_*` module imports `routers` for its tier and is imported by
  `main` (except the unlinked `routes_emet`, which imports `routers` but nothing
  imports it). Undrawn: `main` also imports `routes_aspira` from the spire app,
  `routes_nightfall` (for `GameFiles`), `security_headers`, `asset_version`,
  `log_masking` and `page_errors` (which takes `phone_push`, `rate_limit` and `asset_version`);
  `routes_views` also imports `security`.
- **App submodules** (`apps/spire/api`, `apps/noodle/api`) sit outside `api/`;
  `app_paths` puts them on `sys.path`. Not drawn (§1e); `noodle` imports no other
  app module.
- **Shared base, not drawn** (edges would bury the graph): `helpers.py` has 30
  inbound edges (28 top-level, late ones from `gcal` and `nudge_loop`) and imports
  no project module; `auth.py` 10 (`page_errors`, `routers`, `routes_views`, `routes_nightfall`,
  `routes_exec`, `routes_graph`, `routes_printer`, `routes_tts`, `tarot.routes`,
  `rate_limit`); `rate_limit.py` 3 (`page_errors`, `tarot.routes`, `mtg.routes`);
  `pages.py` 7 (`routes_views`, `routes_graph`, `routes_printer`, `routes_tts`,
  `routes_zombo`, `routes_legal`, the unlinked `routes_emet`);
  `app_paths.py` 5. Counts are for `api/` alone; the spire app adds its own.
- **Collapsed subsystems:** `tarot/*` (13 modules: `routes -> agent -> tools -> lookup -> cards`,
  plus `prompt`, `spreads`, `state_echo`, `openings`, `openings_gen`, `openings_loop`, `prefetch`,
  `voice_synth`) and `mtg/*` (5: `routes -> agent -> prompt/tools -> lookup`; `mtg.agent` also takes
  its error event from `tarot.agent`, undrawn). `LEAF` = six route modules (`routes_graph`,
  `routes_printer`, `routes_tts`, `routes_zombo`, `routes_legal`,
  `routes_status_notes`) and their own leaves (`graph_*`, `printer_*`, `tts_routing`,
  `gpu_mode_client`); the six route modules import `routers` and are imported by
  `main`. `tarot/*` also imports `tts_routing` and `gpu_mode_client` (the `TAROT --> LEAF` edge).
- `chat` is NOT imported by `routes_chat` (it goes through `chat_passes`).
- `scheduler` is reached from `card_schedule`, `morning`, `chat`, `nudge`,
  `nudge_deadlines`, `nudge_loop` and `rd_patch_schedule` (which `routes_api`
  imports late for `PATCH /api/rd`) only by late import (`hq` imports it at top
  level); the runtime path is in §3.
- `morning` reaches `gcal`, `recalibration` and `cron_health` by `__import__` inside its steps
  (dashed).

History: [ARCHAEOLOGY.md §2](../archaeology/02-module-graph.md#2-module-graph).

---

