#!/usr/bin/env bash
# Install or update the home half of wai-lau.net/yt-dlp. From the workstation:
#
#   bash yt-box/install.sh homeserver        copies this folder there and runs itself there
#
# Running it again is safe. The tunnel starts only once its key and address are in /etc/yt-box,
# which is done by hand one time (README.md).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIB=/usr/local/lib/yt-box

if [ "${1:-}" != "--here" ]; then
  host="${1:?which host?}"
  there="$(ssh "$host" 'mktemp -d /tmp/yt-box.XXXXXX')"
  # shellcheck disable=SC2029  # the folder name is meant to be filled in here
  tar -C "$HERE" --exclude=__pycache__ -cf - . | ssh "$host" "tar -C '$there' -xf -"
  # shellcheck disable=SC2029  # the folder name is meant to be filled in here
  ssh "$host" "sudo bash '$there/install.sh' --here; code=\$?; rm -r '$there'; exit \$code"
  exit
fi

for pkg in nodejs ffmpeg gpgv curl; do
  dpkg -s "$pkg" >/dev/null 2>&1 || apt-get install -y --no-install-recommends "$pkg"
done
install -D -m 0644 "$HERE/yt-box.sysusers" /etc/sysusers.d/yt-box.conf
systemd-sysusers /etc/sysusers.d/yt-box.conf
install -d -m 0755 "$LIB"
install -d -m 0700 /etc/yt-box
install -m 0644 "$HERE/yt_box.py" "$HERE/yt-update.sh" "$LIB/"
# gpgv reads the key only in its binary form: the armoured text without its frame and checksum
sed -n '/^$/,/^=/p' "$HERE/yt-dlp-signing-key.asc" | sed '/^=/d' | base64 -d > "$LIB/key.tmp"
chmod 0644 "$LIB/key.tmp"
mv -f "$LIB/key.tmp" "$LIB/yt-dlp-signing-key.gpg"
for unit in yt-box.service yt-tunnel.service yt-update.service yt-update.timer; do
  install -m 0644 "$HERE/$unit" /etc/systemd/system/
done
systemctl daemon-reload
systemctl start yt-update.service
systemctl enable -q --now yt-update.timer yt-box.service
systemctl restart yt-box.service
if [ -s /etc/yt-box/tunnel_key ] && [ -s /etc/yt-box/ssh_config ]; then
  systemctl enable -q yt-tunnel.service
  systemctl restart yt-tunnel.service
else
  echo "no key in /etc/yt-box yet: the tunnel is not started (README.md)"
fi
systemctl is-active yt-box.service
