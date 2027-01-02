"""The home service of /yt-dlp (yt-box/yt_box.py), real, with a made-up yt-dlp behind it.

The made-up one takes the same arguments, writes down each call, and behaves as its `plan` says:
what the video is, how large, how slow, or which error YouTube gives. Nothing reaches YouTube."""
import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "yt-box"))
import yt_box  # noqa: E402

PROGRAM = '''
import json, sys, time
from pathlib import Path
here = Path(sys.argv[0]).parent
plan = json.loads((here / "plan.json").read_text())
args = sys.argv[1:]
with open(here / "calls.jsonl", "a") as f:
    f.write(json.dumps(args) + "\\n")
if plan.get("error"):
    sys.exit(print(plan["error"], file=sys.stderr) or 1)
if "--dump-single-json" in args:
    time.sleep(plan.get("look_s", 0))
    info = {"id": args[-1][-11:], "title": "A song", "duration": 60, "live_status": "not_live",
            "filesize": 1000, **plan.get("info", {})}
    print(json.dumps(info))
    sys.exit()
out = Path(args[args.index("-o") + 1].replace("%(ext)s", plan.get("ext", "opus")))
with open(out, "wb") as f:
    for i in range(plan.get("parts", 1)):
        f.write(b"s" * plan.get("part", 1000))
        f.flush()
        print(i + 1, plan.get("parts", 1), flush=True)
        time.sleep(plan.get("part_s", 0))
'''


class Home:
    """The running service; `plan(...)` sets how YouTube behaves from the next call on."""

    def __init__(self, folder: Path):
        self.folder = folder
        (folder / "yt-dlp").write_text(PROGRAM)
        self.plan()
        self.box = yt_box.Box(folder / "state", folder / "yt-dlp")
        self.server = yt_box.serve(self.box, 0)
        self.address = "127.0.0.1:%d" % self.server.server_port
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def plan(self, **how):
        (self.folder / "plan.json").write_text(json.dumps(how))

    def calls(self) -> list[list[str]]:
        log = self.folder / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
