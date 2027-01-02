---
paths:
  - "scripts/**"
  - "api/Dockerfile"
  - "docker-compose.yml"
  - "api/entrypoint.sh"
  - "api/worker-watchdog.sh"
  - "api/exec-fn.cron"
  - "bootstrap.sh"
  - "status-box/**"
  - "api/scripts/**"
  - "yt-box/**"
---

# Ops: cron, Docker volumes, the droplet

Loads when a script, the image or the compose file is touched. Deploying: the `deploy`
skill.

## Cron

Config baked into image at `/etc/cron.d/exec-fn`.

- 4:30 AM ET: `morning_cron.sh` → `POST /api/morning` (in-container)
- 4:45 AM ET: **HOST** cron `/etc/cron.d/exec-fn-boardcopy` → `scripts/board-offsite-copy.sh`
  (deploy user; logs to `/var/log/exec-fn/boardcopy/`): one encrypted copy of the board a night
  in a private repo. **ARCHITECTURE.md §3**.
- 5:00 AM ET: **HOST** cron `/etc/cron.d/exec-fn-graphify` → `scripts/graphify-daily.sh` (as the
  deploy user): graphify rebuild, then the /graph layout bake. Logs to
  `/var/log/exec-fn/graphify/` (deploy-user dir that install.sh makes; read-only in the
  container). `graphify-out` is gitignored — nothing committed. **`GRAPHIFY_VIZ_NODE_LIMIT` (12000)
  must stay above the repo's node count** or `/graph` 404s behind an exit-0 nightly.
  **ARCHITECTURE.md §17d**.
- 5:20 AM ET: **HOST** cron `/etc/cron.d/exec-fn-ccprobe` →
  `/usr/local/lib/exec-fn/cc-probe-daily.sh`
  (root; copy of `scripts/cc-probe-daily.sh`; logs to `/var/log/exec-fn/`):
  re-probes the sidecar agent's tool allowlist whenever the INSTALLED Agent SDK version changes;
  drift shouts nightly until fixed. **ARCHITECTURE.md §7**.
- 5:45 AM ET: **NOT CRON** — `tarot/openings_loop.py` probes the `/tarot` voice and tops up
  openings; its log `data/cron/…__tarotvoice.log` is the stamp. Only `FAIL (mode=homo)` is a real
  fault. **ARCHITECTURE.md §14e**.
- 5:10 AM ET: **HOST** cron `/etc/cron.d/exec-fn-security` →
  `/usr/local/lib/exec-fn/run-security.sh`
  → a copy of `api/scripts/security/refresh.py` (root; reads `/var/log`, writes `data/security.json`
  for `/security`). `SECURITY_OWNER_IP` in `/etc/exec-fn/security.env` (root, 600). flock-guarded;
  logs to `/var/log/exec-fn/YYYY-MM-DD__security.log`.
- **Root never runs or writes a file a container can change.** The api container runs as root and
  can write `api/data` (the code mounts are read-only), so the two root jobs run root-owned copies
  that
  `scripts/host-jobs/install.sh` writes from git objects on every deploy, and log to
  `/var/log/exec-fn/` (read-only in the container at `/app/host-logs`). Cron files are tracked:
  `scripts/host-jobs/exec-fn-security.cron`, `claude-box/exec-fn-ccprobe.cron`.

**MEMORY IS THE SCARCE RESOURCE ON THIS BOX** (1967MB RAM + 5GB swap). The OOM killer shoots by
badness score, not culprit — so cap spikes: browser suites via `systemd-run --user --scope -p
MemoryMax=…` (`run_capped`: 700M under 8 GB, 2G above, `BROWSER_MEM_MAX` overrides), graphify at
600MB. Check `free -m` and `sudo dmesg -T | grep -i
oom`; if a rebuild looks expensive, check `graphify-out` ownership first. **ARCHITECTURE.md §17**.

**EVERY cron job logs to `data/cron/YYYY-MM-DD__<job>.log`** — one file per JOB (writers are
different uids), shown on `/debug` via `/api/debug/cron`. Escape `%` as `\%` in crontab;
`morning_cron.sh` reports `${PIPESTATUS[0]}`. **ARCHITECTURE.md §17c**.

Logs: `docker compose logs api` or `docker compose exec api tail -f /var/log/exec-fn.log`

---

## Docker volumes

| Volume | Mount | Purpose |
|--------|-------|---------|
| `./api` | `/app` (ro) | Python source (uvicorn `--reload`) |
| `./api/data` | `/app/data` | Persistent data, the only writable repo folder |
| `./api/templates` | `/app/templates` (ro) | Templates (hot-reload) |
| `./web` | `/app/static` (ro) | Static files (hot-reload) |
| `./apps` | `/app/apps` (ro) | App submodules (spire, noodle): `api` on `sys.path`, `web/` in the `/` mount, templates in `_tmpl` — **ARCHITECTURE.md §1e** |
| `./nightfall-incident` | `/app/nightfall` (ro) | The game submodule (built output only) |
| `./graphify-out` | `/app/graphify-out` (ro) | `/graph` artifact |
| `./mtg/data` | `/app/mtg/data` (ro) | MTG rules/cards data |
| `gcal-auth` | `/root/.config/gcal` | Google Calendar token; `calendars.json` (calendars and feeds to read); `owner.json` (private prompt wording) |
| `rmapi-auth` | `/root/.config/rmapi` | reMarkable device token (named volume; the rmapi binary is gone, the volume is KEPT on purpose) |
| *(tmpfs)* | `/app/nightfall/nightfall-src` | **A MASK, not a mount** — an empty tmpfs shadowing the game's source tree |

**The app may write only under `/app/data`** and the two `/root` volumes. A new mount inside `/app`
needs its mount point made in `bootstrap.sh`: docker cannot create one in a read-only tree.
**ARCHITECTURE.md §1**.

**Don't remove the tmpfs mask** — it keeps uvicorn's `--reload` poller from walking `nightfall-src/`
(was 44% of a core). **ARCHITECTURE.md §17e**.

---

## Droplet

OS: Ubuntu 24.04 · Domain: `wai-lau.net`

- nginx: 80 → HTTPS; 443 → upstream `execfn_app` (127.0.0.1:8080), **listed twice** so a `--reload`
  swap retries instead of 502ing (no `non_idempotent`, no `http_503` retry). `client_max_body_size
  25m`. A 502/504 (the app restarting) gets `web/errors/loading.html`, served by nginx itself from
  `/exec-fn` (`error_page` + an `internal` alias); it reloads once the app answers. Live config
  `/etc/nginx/sites-enabled/default`; backups in `/etc/nginx/backups/`, **never `sites-enabled/`**.
  **ARCHITECTURE.md §1d**. Access log format `masked` (`conf.d/noodle-log-mask.conf`) hides noodle
  slugs + `t=` tokens. **§1d**.
- Certs: `/etc/letsencrypt/live/wai-lau.net/` (auto-renews)
- SSH: key-only (password auth disabled), **direct root login disabled** (`PermitRootLogin no`); log
  in as the deploy user (sudo NOPASSWD; the login is `$DROPLET` in `~/.secrets`). fail2ban active.
- Container: `restart: unless-stopped`. `api/worker-watchdog.sh` stops uvicorn after about 90 s
  without an answer (dead or hung worker, a broken `.py` left saved), so docker restarts it.
  **ARCHITECTURE.md §1**.

Fresh setup: `sudo bash bootstrap.sh` (certbot email from `CERTBOT_EMAIL` or
`/etc/exec-fn/bootstrap.env`, never the public file). A re-run leaves the live nginx site alone,
refuses over uncommitted tracked changes (`--discard` overrides) and never runs `apt-get upgrade`.

**yt-box/** runs on the home server (`ssh homeserver`), not the droplet: the downloads behind
`/yt-dlp`. Put a change live with `bash yt-box/install.sh homeserver`; `deploy.sh` does not.
**ARCHITECTURE.md §20o**, `yt-box/README.md`.
