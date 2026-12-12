# oc-box: the home side of /oc

`/oc` on wai-lau.net drives opencode on the home desktop. Design: ARCHITECTURE.md §20l.

| Piece | Where | What |
|---|---|---|
| `opencode-serve.service` | home, systemd user | `qwen serve`: opencode serve in the qwen sandbox, on `127.0.0.1:4096` |
| `oc-tunnel.service` | home, systemd user | `ssh -R 172.17.0.1:8133:127.0.0.1:4096` to the droplet |
| `api/oc_client.py` | droplet container | talks to `OC_URL` (default `http://172.17.0.1:8133`) |

## Install (home box)

1. Copy both units to `~/.config/systemd/user/`; set `WorkingDirectory` in
   `opencode-serve.service` to the repo whose Qwen sessions /oc should drive.
2. Optional password: put `OPENCODE_SERVER_PASSWORD=...` in `~/.config/qwen/serve.env`
   (mode 600) and the same value, alone, in the droplet's `/exec-fn/api/data/oc_password`
   (gitignored, mode 600; read per request, no restart). `OC_PASSWORD` in `.env` also works
   but needs the container recreated.
3. `systemctl --user daemon-reload && systemctl --user enable --now opencode-serve oc-tunnel`
4. Check: `curl -s 127.0.0.1:4096/session` on the home box answers JSON; then
   `https://wai-lau.net/oc` stops saying "desktop offline".

The tunnel reuses the `wai-lau-tunnel` SSH alias from `tts-box/`.

## Sharing the TUI's session

`qwen serve` keeps opencode sandboxed (the model has bash, edit and the web), with the same
session database as a TUI started by `qwen` in that repo. To watch and type in the same live
session from the desktop and from /oc, run the TUI as a client of the server instead:
`qwen attach` (it continues the last session; `qwen attach -s <id>` picks one). Pick that
session on /oc with `/sessions` and `/resume N`.
