#!/usr/bin/env bash
# Keeps yt-dlp current: YouTube changes often, and an old yt-dlp stops working within weeks.
# yt-update.timer runs this once a day as the user yt-update, the only one who can write $DIR.
#
# The new file is taken from yt-dlp's own release page and used only if the release's list of
# checksums carries the project's signature (the key is pinned beside this script) and the file
# matches that list and starts. The one before it stays as yt-dlp.old.
set -euo pipefail
DIR="${1:-/var/lib/yt-update}"
KEY="$(dirname "${BASH_SOURCE[0]}")/yt-dlp-signing-key.gpg"
REPO=https://github.com/yt-dlp/yt-dlp/releases

page="$(curl -fsSLI -o /dev/null -w '%{url_effective}' --proto '=https' "$REPO/latest")"
tag="${page##*/}"
[[ "$tag" =~ ^[0-9]{4}(\.[0-9]+){2,3}$ ]] || { echo "no release number in the answer"; exit 1; }
if [ "$(cat "$DIR/version" 2>/dev/null)" = "$tag" ] && [ -s "$DIR/yt-dlp" ]; then
  touch "$DIR/checked"
  echo "yt-dlp $tag is the newest"
  exit 0
fi

new="$(mktemp -d "$DIR/.new.XXXXXX")"
trap 'rm -rf "$new"' EXIT
for f in yt-dlp SHA2-256SUMS SHA2-256SUMS.sig; do
  curl -fsSL --proto '=https' --max-time 300 -o "$new/$f" "$REPO/download/$tag/$f"
done
gpgv --keyring "$KEY" "$new/SHA2-256SUMS.sig" "$new/SHA2-256SUMS" 2>&1 | tail -n 1
(cd "$new" && grep -E '^[0-9a-f]{64}  yt-dlp$' SHA2-256SUMS | sha256sum -c --quiet --strict -)
[ "$(python3 -I "$new/yt-dlp" --ignore-config --no-plugin-dirs --version)" = "$tag" ]

chmod 0644 "$new/yt-dlp"
[ ! -e "$DIR/yt-dlp" ] || cp -p "$DIR/yt-dlp" "$DIR/yt-dlp.old"
mv -f "$new/yt-dlp" "$DIR/yt-dlp"
echo "$tag" > "$DIR/version"
touch "$DIR/checked"
echo "yt-dlp is now $tag"
