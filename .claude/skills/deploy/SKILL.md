---
name: deploy
description: >-
  Use after pushing exec-fn from the local checkout (~/src/exec-fn) to put the change live on
  the droplet, or when a rebuild of the container is needed. Not for the droplet claude, whose
  edits in /exec-fn are already live.
---

# Deploy exec-fn to the droplet

Push first: the droplet deploys `origin/master`, never local commits. Then:

```bash
source ~/.secrets; ssh "$DROPLET" 'bash /exec-fn/scripts/deploy.sh'
```

`scripts/deploy.sh` is fetch + `reset --hard` + `submodule update --init`, then restarts the
container ONLY when image inputs or compose changed or a bind went stale; most deploys restart
nothing (`api/` hot-reloads, `web/` and templates are read per request).

- Never `git pull` or `git stash` on the droplet: the bind-mounted dirs (the nightfall submodule,
  the untracked `graphify-out/`) make both fragile, and both have caused outages
  (ARCHITECTURE.md §1).
- It REFUSES over uncommitted tracked changes on the droplet (another session's work). Find out
  whose they are; `--discard` overrides only when they are known to be throwaway.
- **No `sudo` on the git half**: only docker needs it; the tree belongs to the deploy user
  (chowned back on 2026-09-12).
- **Rebuild only if** `Dockerfile`, `requirements.txt`, `entrypoint.sh`, `worker-watchdog.sh` or
  `exec-fn.cron` changed: on the droplet, `cd /exec-fn && docker compose up -d --build`.

## Check it live

- `ssh "$DROPLET" 'cd /exec-fn && git log --oneline -1'` shows the pushed commit.
- `curl -s -o /dev/null -w '%{http_code}\n' https://wai-lau.net/` answers 200.
- Load the page or call the route the change touched and check the effect.
