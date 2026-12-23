## 17. Memory is the scarce resource on this box

1967MB RAM + **5GB swap** (`/swapfile` 1G, prio -2, draining; `/swapfile3` 4G, `pri=10`; both in `/etc/fstab`). Swap is 2x RAM because spikes are whole processes: a WebKit launch is 200-400MB, every CLI subprocess (chat turn, title call) ~300MB, against ~650MB available at rest. `vm.swappiness` is left at the default 60. Retire the 1G file with `sudo swapoff /swapfile && sudo rm /swapfile` once near 0 — a swapoff must fit every live page, so do it while the 4G file has room.

### 17a. What the pressure actually is

Not the test suite (`conftest.py` launches ONE WebKit per pytest session) and not the containers. It is the **baseline**: interactive `claude` sessions (~400MB each) and tmux dominate; the app + sidecar are small beside them. (Per-process figures drift; measure with `free -m` / `ps`.)

### 17b. The OOM killer picks by badness score, not culprit

An uncapped spike shoots `dbus-daemon` or uvicorn's python rather than the cause; a capped one just fails. So:

- **Browser suites** run under `systemd-run --user --scope -p MemoryMax=...`: `run_capped` in
  `scripts/pre-commit` (a bare run where `systemd-run` is unavailable), so an over-budget
  browser fails the commit instead of taking out the site. The cap is 700M on a box under
  8 GB (the droplet) and 2G above that; `BROWSER_MEM_MAX` overrides it.
- **graphify rebuild** capped at 600MB (`GRAPHIFY_REBUILD_MEMORY_LIMIT_MB=600`, exported in `scripts/graphify-daily.sh` and the deploy user's `~/.zshenv`); the layout bake under `MemoryMax=700M` too.
- **Ad-hoc WebKit/playwright runs**: wrap in `systemd-run --user --scope -p MemoryMax=...`; check strays with `pgrep -f '[M]iniBrowser'`.
- **A graphify rebuild that looks expensive: check `graphify-out` ownership first** (root-owned output made every run redo full work and die at the write).
- Check pressure: `free -m` (watch **Swap used**), `sudo dmesg -T | grep -i oom`.

### 17c. Every cron job writes where both sides can see it

`data/cron/YYYY-MM-DD__<job>.log` for the in-container jobs (`morning`, `tarotvoice`); on the host,
`/var/log/exec-fn/` for the two host-root jobs (`security`, `ccprobe`) and its deploy-user subdirs
`graphify/` and `boardcopy/` for those two, mounted read-only at `/app/host-logs`
(`helpers.cron_log_dirs`). Both are shown on `/debug` via `GET /api/debug/cron`. **Every log must
be one the container can read: a log nobody can see is how a nightly fails quietly for weeks.**

![Nightly job timeline](../arch/17-cron-timeline.svg)

| Time (ET) | Job | Where it runs |
|-----------|-----|---------------|
| 04:30 | `morning_cron.sh` -> `POST /api/morning` | in-container, baked from `api/exec-fn.cron` into `/etc/cron.d/exec-fn` |
| 04:45 | `scripts/board-offsite-copy.sh` (as the deploy user) | host `/etc/cron.d/exec-fn-boardcopy` |
| 05:00 | `scripts/graphify-daily.sh` (as the deploy user) | host `/etc/cron.d/exec-fn-graphify` |
| 05:10 | `run-security.sh` → copy of `api/scripts/security/refresh.py` (root; flock) | host `/etc/cron.d/exec-fn-security` |
| 05:20 | copy of `scripts/cc-probe-daily.sh` (root) | host `/etc/cron.d/exec-fn-ccprobe` |
| 05:45 | `tarot/openings_loop.py` (`RUN_AT = (5, 45)`) | **not cron** — in-process loop; its `__tarotvoice.log` is the stamp |

- **One file per JOB, not per day** — the writers are different uids (container root, host root, the host's deploy user); whoever created a shared daily file would lock the others out.
- **Root runs nothing and writes nothing a container can change** (2026-12-09 audit fix): the
  root-run api container could write `api/` then and can still write `api/data`, so
  `scripts/host-jobs/install.sh` (run by
  `deploy.sh`) writes root-owned copies of the two root jobs into `/usr/local/lib/exec-fn` from git
  objects (temp file, then rename) and installs the cron files. Their logs are root's, in
  `/var/log/exec-fn` (30 days); the cc probe's stamp is `/var/lib/exec-fn/ccprobe-sdk-stamp`. The
  one root write into `api/data` is `security.json`, replaced by rename. graphify runs as the
  deploy user, who has passwordless sudo, so its log is kept out of `data/cron` too: its own
  deploy-user subdir `/var/log/exec-fn/graphify`, which install.sh makes.
- A crontab line that builds a log path must escape the date `$(date +\%F)` — **a bare `%` is a
  newline to crontab**; the scripts here `mkdir` and stamp their own `LOG` instead.
- `morning_cron.sh` tees to that file and `/var/log/exec-fn.log` and reports **`${PIPESTATUS[0]}`, not `$?`** (through a pipe `$?` is `tee`'s status).
- `morning._prune_cron_logs` keeps 30 days (string compare on the filename).

### 17d. The nightly graphify rebuilds its own output

`scripts/graphify-daily.sh` (as the deploy user, 05:00): rebuild (`_rebuild_code(force=True)`, 1800s
alarm, RLIMIT_AS 600MB), then the **/graph layout bake** (`scripts/graph-layout.py` under
`systemd-run --user --scope -p MemoryMax=700M`; cron has no session bus so the script exports
`XDG_RUNTIME_DIR`; a bake failure is non-fatal). Sits between 04:30 morning and 05:10 security so
they never contend. Guarded by `flock` on `/tmp/graphify-daily.lock` (graphify has its own too);
logs to `/var/log/exec-fn/graphify/…__graphify.log` (keeps 30 days; no container can write there,
because this user has passwordless sudo).

- **graphify-out is gitignored** (`/graphify-out/`): generated, served from disk, never committed or pushed. Before each rebuild the script copies `graph.html` to `graphify-out/.graph.html.prev`; if the rebuild writes no fresh `graph.html` the script logs FAILED, restores that copy (stale graph beats a 404), skips the bake and **exits 1**; it also logs viz headroom and warns within 10% of the ceiling.
- **graphify backs up the old graph** into `graphify-out/YYYY-MM-DD/` before each
  overwrite and never removes one. After a rebuild that wrote a fresh graph the script removes
  those dated more than 30 days ago, judged by the folder name; nothing reads them.
- **graphify REFUSES to emit `graph.html` past a node ceiling (default 5000) and only logs a skip, exit 0** — so `/graph` 404s behind a "healthy" nightly. `GRAPHIFY_VIZ_NODE_LIMIT=12000` is exported in the script (raised from 8000 on 2026-12-01 after 8061 nodes left `/graph` stale four nights while the "within 10%" warning sat unread in the log since 11-20); **it must stay above the repo's node count**. The RLIMIT is the real guard: too big should die of `MemoryError` and log, not be skipped silently.
- **`.graphifyignore` must skip the trees `_GRAPH_DROP_PREFIXES` drops at serve time** (`api/data/`, `api/tarot/book/`, `nightfall-incident/nightfall-src/`; `web/vendor/` is covered by `**/vendor/`) — graphify does not read `.gitignore`, and runtime data (e.g. `spire-perflog/`) inflates the node count. Keep both lists in step.
- The per-commit path is off via `GRAPHIFY_SKIP_HOOK=1` in the deploy user's `~/.zshenv`, **not** by deleting `.git/hooks/post-commit` (untracked; `session-context.sh` reinstalls it). **Never a stash** (bind-mount outages).

History: [ARCHAEOLOGY.md §17](../archaeology/17-memory.md#17-memory-is-the-scarce-resource-on-this-box).

### 17e. The `--reload` poller

`uvicorn --reload` silently falls back to polling `StatReload` without `watchfiles`. Two fixes, both live:

1. **`tmpfs: /app/nightfall/nightfall-src`** in `docker-compose.yml` — an empty tmpfs masking the game's source tree inside the `./nightfall-incident` bind (Docker mounts shallowest-first, so it lands on top; host copy untouched, webpack still builds against it). Under the old StatReload poller its absence cost 44% of a core; under inotify it still keeps the watched-directory count down.
2. **`watchfiles`** in `api/requirements.in` (locked `watchfiles==1.2.0`) -> inotify backend, ~0% idle; it is also what makes `entrypoint.sh`'s `--reload-exclude 'apps/*/tests/*.py'` / `'apps/*/scripts/…'` globs take effect (§1e).

Traps: a bind mount cannot be partially excluded — masking a subpath with a deeper mount is the only lever (`.dockerignore` governs the build context, not runtime binds). `fs.inotify.max_user_watches` is **15,052**; a future mount that re-inflates the tree (363 directories after masking, as measured then) would exhaust it and fail more quietly than the poller did.
