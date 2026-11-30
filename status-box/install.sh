#!/usr/bin/env bash
# Install (or re-install) the wai-lau.net/status page on the droplet: sudo bash status-box/install.sh
# The script itself is NOT copied anywhere -- wai-status.service runs /exec-fn/status-box/wai-status.py
# in place. This only installs the systemd units, the state/output dirs and the nginx snippet.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
install -d -m 755 -o www-data -g www-data /var/www/status /var/lib/wai-status
install -m 644 "$here/wai-status.service" "$here/wai-status.timer" /etc/systemd/system/
install -m 644 "$here/status.conf" /etc/nginx/snippets/status.conf
site=/etc/nginx/sites-available/default
grep -q "snippets/status.conf" "$site" || \
  sed -i 's|^\(\s*\)include snippets/monitoring.conf;.*|&\n\1include snippets/status.conf;     # public status page (exec-fn status-box/)|' "$site"
grep -q "snippets/status.conf" "$site" || { echo "install: could not add the include to $site" >&2; exit 1; }
systemctl daemon-reload
systemctl enable --now wai-status.timer
systemctl start wai-status.service
nginx -t && systemctl reload nginx
echo "install: done"
