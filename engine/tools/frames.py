#!/usr/bin/env python3
"""Pull still frames out of the exported camera MP4s at the moments the log names.

Usage: python3 tools/frames.py out/<scene>
Writes out/<scene>/frames/<camera>_t<tick>_<event>.png for t = 0, every event, and the end.
The export covers replay ticks max(0, lead - 10) .. lead + length + 10, so a replay tick `rec` sits at
(rec - start) / 20 seconds into each video.
"""
import glob
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

out = sys.argv[1]
log = json.load(open(os.path.join(out, "log.json"), encoding="utf-8"))
start = max(0, log["lead"] - 10)
moments = []
for e in log["events"]:
    if e["name"].endswith(".appear"):
        continue
    moments.append((e["rec"], e["t"], e["name"]))
if len(moments) > 150:   # a rig logs every block's in/landed/gone (1,000+ moments): one still per tick is plenty
    by_rec = {}
    for rec, t, name in moments:
        by_rec.setdefault(rec, (rec, t, name))
    moments = sorted(by_rec.values())
os.makedirs(os.path.join(out, "frames"), exist_ok=True)
tasks = []
for mp4 in sorted(glob.glob(os.path.join(out, "*.mp4"))):
    cam = os.path.basename(mp4)[:-4]
    for rec, t, name in moments:
        sec = max(0.0, (rec - start) / 20.0)
        png = os.path.join(out, "frames", f"{cam}_t{t:03d}_{name.replace('#', '')}.png")
        tasks.append((mp4, sec, png))


def _extract(task):
    mp4, sec, png = task
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{sec:.3f}", "-i", mp4, "-frames:v", "1",
                    "-vf", "scale=540:-1", png], check=False)
    return f"{png} ({sec:.2f} s)"


if tasks:
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 2)) as ex:
        for line in ex.map(_extract, tasks):
            print(line)
