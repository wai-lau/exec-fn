# yt-box: the home half of wai-lau.net/yt-dlp

YouTube turns the droplet's address away, so the home server downloads and the site passes the
file on. How the two halves work together:
[ARCHITECTURE.md §20o](../docs/architecture/20-other-pages.md#20o-yt-dlp).

| Unit | User | What it does |
|---|---|---|
| `yt-box.service` | `yt-box` | `yt_box.py` on `127.0.0.1:8133`: a video id in, a sound file out |
| `yt-tunnel.service` | `yt-tunnel` | carries that port to the droplet's docker bridge, `172.17.0.1:8133` |
| `yt-update.timer` | `yt-update` | once a day: the newest yt-dlp from its release page, signature checked |

## Install or update

From the workstation; running it again is safe and restarts the service:

```bash
bash yt-box/install.sh homeserver
```

The tunnel needs its own key, once. In `/etc/yt-box` on the home server (root only): `tunnel_key`
(`ssh-keygen -t ed25519`), `ssh_config` (a `Host droplet` with address and login) and
`known_hosts` (the droplet's host key). The key's line in the droplet's `authorized_keys`, all on
one line:

```
restrict,port-forwarding,permitlisten="172.17.0.1:8133",permitopen="127.0.0.1:1",
command="/usr/sbin/nologin" ssh-ed25519 ... yt-tunnel
```

It opens that one listener. A command, another port and a connection into the droplet are refused
(tried 2027-01-02).

## What the service cannot do

- Reach the home network: the unit allows this machine and the internet, and no private address.
  It has no IPv6, because devices at home have public IPv6 addresses that no list could name.
- Read anyone's files, or write outside its own two folders.
- Fetch from anywhere but YouTube: a request holds 11 characters, never an address.
- Take the machine over: low priority, 1.5 cores, 1.5 GB of memory.

## When something is wrong

- `curl -s localhost:8133/health` on the home server: `ok`, whether guests are let in
  (`closed_by: "refused"` means YouTube turned this address away), `disk_ok`, and
  `yt_dlp_age_days`, the days since the release page was last reached (0 or 1 is normal).
- `journalctl -u yt-box`: one line per download, with who (guest or owner), how it ended and how
  long it took.
- A new yt-dlp is worse than the last one: `yt-dlp.old` is beside it in `/var/lib/yt-update`. Stop
  `yt-update.timer` before putting it back, or the next morning replaces it again.
- Close everything at once: `systemctl stop yt-tunnel`. The page then says that home can't be
  reached.
