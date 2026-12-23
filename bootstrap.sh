#!/bin/bash
# Droplet bootstrap — run once on a fresh Ubuntu 24.04 DigitalOcean droplet.
# Safe to re-run after a partial failure: it never replaces the live nginx site
# (certbot rewrote it for HTTPS; the HTTP template below is for a fresh box only),
# refuses to reset a checkout with uncommitted tracked changes (--discard
# overrides), and installs packages without upgrading the system.
#
# The certbot contact email is private config, not in this public file:
# CERTBOT_EMAIL in the environment or in /etc/exec-fn/bootstrap.env (root, 600):
#   sudo install -d -m 700 /etc/exec-fn
#   echo 'CERTBOT_EMAIL=you@example.com' | sudo tee /etc/exec-fn/bootstrap.env
#   sudo chmod 600 /etc/exec-fn/bootstrap.env
set -euo pipefail

REPO_DIR=/exec-fn
DOMAIN=wai-lau.net
DISCARD=0
[ "${1:-}" = "--discard" ] && DISCARD=1
if [ -z "${CERTBOT_EMAIL:-}" ] && [ -r /etc/exec-fn/bootstrap.env ]; then
    # shellcheck disable=SC1091
    . /etc/exec-fn/bootstrap.env
fi

echo "=== exec-fn bootstrap ==="

# ── system ────────────────────────────────────────────────────────────────────
# No `apt-get upgrade`: a re-run must not move every package on the live box.
apt-get update -y
apt-get install -y curl git ca-certificates gnupg

# ── docker ────────────────────────────────────────────────────────────────────
if ! command -v docker &>/dev/null; then
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
        | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    chmod a+r /etc/apt/keyrings/docker.gpg
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
        https://download.docker.com/linux/ubuntu \
        $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
        | tee /etc/apt/sources.list.d/docker.list > /dev/null
    apt-get update -y
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

# ── nginx + certbot + fail2ban ────────────────────────────────────────────────
apt-get install -y nginx certbot python3-certbot-nginx fail2ban

# noodle: a poll's link IS its key (the slug opens its sealed file; ?t= is a
# draft token), so both are masked out of the access log -- "combined" with
# $request rewritten. Must exist before the site config that names it.
cat > /etc/nginx/conf.d/noodle-log-mask.conf << 'MASKEOF'
map $request $noodle_req1 {
    "~^(?<nm1>.*?/(?:api/)?noodle/)[A-Za-z0-9_-]{22}(?<nm2>.*)$" "${nm1}<slug>${nm2}";
    default $request;
}
map $noodle_req1 $noodle_req {
    "~^(?<nt1>\S+ [^ ?]*\?(?:\S*&)?t=)[^ &]*(?<nt2>.*)$" "${nt1}<token>${nt2}";
    default $noodle_req1;
}
log_format masked '$remote_addr - $remote_user [$time_local] "$noodle_req" '
                  '$status $body_bytes_sent "$http_referer" "$http_user_agent"';
MASKEOF

# Basic HTTP config, written on a FRESH box only: certbot rewrites this file for
# HTTPS, so writing it again on a re-run would take the live site back to plain
# HTTP. Change the live config by hand (see ARCHITECTURE.md §1) and mirror it here.
NGINX_SITE=/etc/nginx/sites-available/exec-fn
if [ -e "$NGINX_SITE" ]; then
    echo "nginx: $NGINX_SITE exists (the live site); left as it is"
else
cat > "$NGINX_SITE" << 'NGINXEOF'
# The app runs under `uvicorn --reload` on purpose: editing api/*.py on the
# droplet IS the deploy. The reloader holds the listen socket in the parent and
# swaps the worker underneath, so a new connection is never refused -- but a
# request that lands on the OLD worker while it drains gets its connection
# closed with no response, and nginx turns that into a 502. Measured on the live
# box: 20 of 220 requests to / across two reloads came back 502, while the same
# probe straight at 127.0.0.1:8080 saw none.
#
# Hence an explicit upstream listed TWICE -- nginx allows one try per peer, so a
# single-server upstream can never retry -- never marked down, with a retry on a
# dropped or timed-out connection. Same probe after the change: 220/220 200s.
upstream execfn_app {
    server 127.0.0.1:8080 max_fails=0;
    server 127.0.0.1:8080 max_fails=0;
}

server {
    listen 80;
    server_name wai-lau.net;
    access_log /var/log/nginx/access.log masked;   # noodle slugs + tokens masked

    # A pasted screenshot on /cc arrives as base64 in a JSON body, and nginx's
    # 1m DEFAULT rejected it with its own HTML 413 before the app saw it (fixed
    # on the live box 2026-09-13, reported as "[ request failed (413) ] when
    # uploading image"). The app's caps are the real ones -- 4 images, 5MB
    # base64 each, 24MB body -- and they answer in JSON the page can render.
    client_max_body_size 25m;

    location / {
        proxy_pass http://execfn_app;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 120s;

        # Ride out a worker swap instead of surfacing it as a 502.
        # `non_idempotent` is deliberately NOT set: a retried POST/PATCH would
        # apply a mutation twice, so this covers the GETs that serve pages and
        # assets, which is where the 502 was visible. NOT http_503 either --
        # this app returns a real 503 when the home box or the printer is
        # unreachable, and retrying that would only delay an honest answer.
        proxy_connect_timeout 3s;
        proxy_next_upstream error timeout http_502;
        proxy_next_upstream_tries 3;
        proxy_next_upstream_timeout 20s;
    }
}
NGINXEOF
fi

ln -sf "$NGINX_SITE" /etc/nginx/sites-enabled/exec-fn
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload-or-restart nginx

# SSL (skip if cert already exists)
if [ ! -f /etc/letsencrypt/live/${DOMAIN}/fullchain.pem ]; then
    if [ -z "${CERTBOT_EMAIL:-}" ]; then
        echo "certbot: set CERTBOT_EMAIL (environment or /etc/exec-fn/bootstrap.env) and re-run"
        exit 1
    fi
    certbot --nginx -d ${DOMAIN} --non-interactive --agree-tos --email "${CERTBOT_EMAIL}"
fi

# ── ssh hardening ─────────────────────────────────────────────────────────────
sed -i 's/^#*PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
systemctl restart sshd

# ── hosaka reverse-tunnel sshd config ─────────────────────────────────────────
# The home GPU box reverse-tunnels its TTS server to 172.17.0.1:8123 here.
# GatewayPorts: let the -R forward bind the docker-bridge IP (not just loopback).
# ClientAlive*: probe idle tunnel clients so a dead home box's session is reaped
#   (~90s) and its port frees — without this a home-box reboot leaves an orphaned
#   sshd squatting :8123 and the respawning tunnel flaps forever, unable to rebind.
cat > /etc/ssh/sshd_config.d/10-gatewayports.conf <<'EOF'
GatewayPorts clientspecified
EOF
cat > /etc/ssh/sshd_config.d/20-hosaka-keepalive.conf <<'EOF'
# Reap dead reverse-tunnel sessions so a stale -R bind frees its port.
ClientAliveInterval 30
ClientAliveCountMax 3
EOF
sshd -t && systemctl reload ssh

# ── enable services on boot ───────────────────────────────────────────────────
systemctl enable docker nginx fail2ban
systemctl start docker nginx fail2ban

# ── repo ──────────────────────────────────────────────────────────────────────
if [ ! -d ${REPO_DIR} ]; then
    # Submodules (nightfall-incident, apps/*) are registered with ssh URLs; a
    # fresh box has no GitHub key, so read them over https for this clone only.
    git -c url."https://github.com/".insteadOf=git@github.com: \
        clone --recurse-submodules https://github.com/wai-lau/exec-fn ${REPO_DIR}
else
    # Deterministic update (matches the deploy skill's pattern): a plain
    # `git pull` can hit a merge conflict on a droplet with local drift and
    # abort the whole script under set -e. fetch + reset --hard never
    # conflicts, keeping a partial-failure re-run idempotent.
    # The reset discards tracked changes, so it refuses over any (another
    # session's live work), like scripts/deploy.sh. --discard overrides.
    dirty="$(git -C ${REPO_DIR} status --porcelain --untracked-files=no --ignore-submodules=dirty)"
    if [ -n "$dirty" ] && [ "$DISCARD" -eq 0 ]; then
        echo "bootstrap: REFUSED -- uncommitted tracked changes in ${REPO_DIR}:"
        echo "$dirty" | sed 's/^/  /'
        echo "Commit them, or re-run with --discard to throw them away."
        exit 1
    fi
    git -C ${REPO_DIR} fetch origin
    git -C ${REPO_DIR} reset --hard origin/master
    git -C ${REPO_DIR} -c url."https://github.com/".insteadOf=git@github.com: \
        submodule update --init
fi

# ── mount points ──────────────────────────────────────────
# docker-compose.yml mounts ./api read-only at /app and the rest inside it, and docker cannot make
# a missing mount point in a read-only tree: the container would not start.
mkdir -p ${REPO_DIR}/api/{data,static,apps,graphify-out,mtg/data,nightfall,host-logs}

# ── .env check ────────────────────────────────────────────────────────────────
if [ ! -f ${REPO_DIR}/.env ]; then
    echo ""
    echo "  .env not found. Create ${REPO_DIR}/.env with:"
    echo ""
    echo "    API_KEY=<your-web-auth-key>"
    echo "    ANTHROPIC_API_KEY=sk-ant-..."
    echo ""
    echo "  Then run: cd ${REPO_DIR} && docker compose up --build -d"
    echo ""
    exit 0
fi

# ── launch ────────────────────────────────────────────────────────────────────
cd ${REPO_DIR}
docker compose up --build -d

echo ""
echo "=== bootstrap complete ==="
echo "    site:  https://${DOMAIN}"
echo "    logs:  docker compose logs -f"
echo "    cron:  docker compose exec api tail -f /var/log/exec-fn.log"
