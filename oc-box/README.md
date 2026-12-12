# oc-box: the home side of /oc

`/oc` on wai-lau.net drives opencode on the home desktop. Design: ARCHITECTURE.md §20l.

| Piece | Where | What |
|---|---|---|
| `opencode-serve.service` | home, systemd user | `opencode serve` on `127.0.0.1:4096` |
| `oc-tunnel.service` | home, systemd user | `ssh -R 172.17.0.1:8133:127.0.0.1:4096` to the droplet |
| `api/oc_client.py` | droplet container | talks to `OC_URL` (default `http://172.17.0.1:8133`) |

## Install (home box)

1. Copy both units to `~/.config/systemd/user/`; set `WorkingDirectory` in
   `opencode-serve.service` to the project opencode should work in.
2. Optional password: put `OPENCODE_SERVER_PASSWORD=...` in `~/.secrets/opencode.env`
   (mode 600) and the same value as `OC_PASSWORD=...` in the droplet's `.env`.
3. `systemctl --user daemon-reload && systemctl --user enable --now opencode-serve oc-tunnel`
4. Check: `curl -s 127.0.0.1:4096/session` on the home box answers JSON; then
   `https://wai-lau.net/oc` stops saying "desktop offline".

The tunnel reuses the `wai-lau-tunnel` SSH alias from `tts-box/`.
