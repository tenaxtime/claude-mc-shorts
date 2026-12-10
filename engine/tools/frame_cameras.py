#!/usr/bin/env python3
"""Turn "frame" cameras into moving cameras that keep their subjects in shot, using where they really were (log.json).

A plan camera can say WHAT to film instead of WHERE the camera goes:

  {"name": "two_shot", "from": 0, "to": 80,
   "frame": {"subjects": ["player", "creeper#1"], "size": "full", "angle": [30, 60], "height": 12}}

  subjects  "player", a watched entity from the log ("creeper#1", or "creeper" = the first one), or a point [x, y, z]
            (stage coordinates). Every subject is kept fully in frame for the whole shot.
  size      "wide" (lots of room), "full" (whole bodies, the default), "medium" (waist up), "close" (head and
            shoulders). Or "margin": 1.3 for a custom fit (1 = touching the frame edges).
  angle     where the camera stands, in degrees, around the subjects. Measured from the player's facing at the start
            of the shot: 0 = in front, looking at their face; 90 = their right side; -90 = their left; 180 = behind.
            ("around": "world" measures from the +x direction instead: 90 = +z.) A pair [a, b] eases from a to b
            over the shot (an orbit).
  height    camera elevation in degrees above the subjects (default 10). A pair eases too (a crane).
  fov       on the camera, as usual (default 60). Narrower = flatter, more "telephoto".
  smooth    ticks of smoothing on the subjects' movement (default 6), so the camera glides instead of jittering.

The camera keeps everything in the video's frame: the plan's export size (its "format": short = 1080x1920, 9:16;
wide = 1920x1080, 16:9; see tools/formats.py) or the camera's own width/height. Never closer than 2 blocks, never
below the subjects' feet. It does not check walls: on a cluttered set, pick angles with a clear view.
In a tall 9:16 frame the subjects' width usually decides the distance; in a 16:9 frame their height does, so a "size"
comes out closer and wider: "full" fills most of a 16:9 frame's height, "wide" puts the subject at about half of it.

Usage: frame_cameras.py PLAN.json LOG.json OUT_CAMERAS.json [--base CAMERAS.json]
Writes every camera of the plan (or of --base) to OUT_CAMERAS.json, with frame cameras turned into "keys".
tools/scene.py runs this by itself before each export.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import formats  # noqa: E402  (the video formats: the default frame size of a plan)

HEIGHTS = {"player": 1.8, "creeper": 1.7, "zombie": 1.95, "husk": 1.95, "drowned": 1.95, "skeleton": 1.99,
           "stray": 1.99, "spider": 0.9, "enderman": 2.9, "witch": 1.95, "villager": 1.95, "pillager": 1.95,
           "iron_golem": 2.7, "cat": 0.7, "wolf": 0.85, "pig": 0.9, "cow": 1.4, "sheep": 1.3, "chicken": 0.7,
           "horse": 1.6, "experience_orb": 0.5, "item": 0.25, "slime": 1.0, "warden": 2.9, "allay": 0.6}
WIDTHS = {"iron_golem": 0.8, "spider": 0.8, "warden": 0.6, "horse": 0.8, "experience_orb": 0.25, "item": 0.25}   # incl. swinging limbs
SIZES = {"wide": (0.0, 1.1, 1.7), "full": (0.0, 1.1, 1.25), "medium": (0.45, 1.1, 1.15), "close": (0.72, 1.12, 1.3)}   # (bottom, top as a share of height incl. headroom, margin)


def smoothstep(u):
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


class Track:
    """Positions of one subject per scene tick, stage-relative, with its height and width."""

    def __init__(self, rows, cols, origin, kind):
        ix, iy, iz = cols.index("x"), cols.index("y"), cols.index("z")
        self.byt = {r[0]: [r[ix] - origin[0], r[iy] - origin[1], r[iz] - origin[2]] for r in rows}
        self.ts = sorted(self.byt)
        base = kind.split(":")[-1].split("#")[0]
        self.h = HEIGHTS.get(base, 1.0)
        self.w = WIDTHS.get(base, 0.45)

    def at(self, t):
        if not self.ts:
            raise ValueError("no positions logged")
        if t <= self.ts[0]:
            return self.byt[self.ts[0]]
        if t >= self.ts[-1]:
            return self.byt[self.ts[-1]]
        while t not in self.byt:
            t -= 1
        return self.byt[t]

    def raw(self, t):
        return self.at(t)

    def smooth(self, t, w):
        ps = [self.at(t + k) for k in range(-w, w + 1)]
        return [sum(p[i] for p in ps) / len(ps) for i in range(3)]


class Fixed:
    def __init__(self, p):
        self.p, self.h, self.w = [float(v) for v in p], 0.0, 0.0

    def smooth(self, t, w):
        return self.p

    def raw(self, t):
        return self.p


def tracks_for(subjects, log):
    origin = log["origin"]
    out = []
    for s in subjects:
        if isinstance(s, list):
            out.append(Fixed(s))
        elif s == "player":
            pl = log["player"]
            out.append(Track(pl["rows"], pl["columns"], origin, "player"))
        else:
            ents = log.get("entities", {})
            key = s if s in ents else next((k for k in ents if k.split("#")[0] == s.replace("minecraft:", "")), None)
            if key is None:
                raise SystemExit(f'frame subject "{s}" isn\'t in the log: add its type to the plan\'s "watch" list '
                                 f'(logged: {", ".join(ents) or "nothing"})')
            e = ents[key]
            out.append(Track(e["rows"], e["columns"], origin, key))
    return out


def player_facing_az(log, t):
    """Compass angle (0 = +x, 90 = +z) the player faces at scene tick t."""
    pl = log["player"]
    cols, rows = pl["columns"], pl["rows"]
    iy = cols.index("yaw")
    row = min(rows, key=lambda r: abs(r[0] - t))
    yaw = math.radians(row[iy])
    fx, fz = -math.sin(yaw), math.cos(yaw)
    return math.degrees(math.atan2(fz, fx))


def fit(points, az, el, fov, aspect, margin, dmin=2.0):
    """Camera eye and look point that fit all points in a frame of this aspect (width/height) and vertical fov."""
    c = [sum(p[i] for p in points) / len(points) for i in range(3)]
    a, e = math.radians(az), math.radians(el)
    d = [math.cos(e) * math.cos(a), math.sin(e), math.cos(e) * math.sin(a)]     # from the subjects to the camera
    f = [-d[0], -d[1], -d[2]]                                                     # view direction
    r = [f[2], 0.0, -f[0]]
    rl = math.hypot(r[0], r[2]) or 1.0
    r = [r[0] / rl, 0.0, r[2] / rl]
    u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]]
    tv = math.tan(math.radians(fov / 2))
    th = tv * aspect
    need = dmin
    for p in points:
        q = [p[i] - c[i] for i in range(3)]
        dr = sum(q[i] * r[i] for i in range(3))
        du = sum(q[i] * u[i] for i in range(3))
        df = sum(q[i] * f[i] for i in range(3))
        need = max(need, abs(dr) * margin / th + df, abs(du) * margin / tv + df)
    return [c[i] + d[i] * need for i in range(3)], c


def pair(v, default):
    if v is None:
        v = default
    return (float(v[0]), float(v[1])) if isinstance(v, list) else (float(v), float(v))


def resolve(cam, plan, log):
    fr = cam["frame"]
    subjects = fr.get("subjects") or ["player"]
    tracks = tracks_for(subjects, log)
    lo, hi, margin = SIZES.get(fr.get("size", "full"), SIZES["full"])
    margin = float(fr.get("margin", margin))
    a0, a1 = pair(fr.get("angle"), 0)
    e0, e1 = pair(fr.get("height"), 10)
    fov = float(cam.get("fov", 60))
    w = int(fr.get("smooth", 6))
    pw, ph = formats.plan_size(plan)                 # the plan's export size, else its format's
    width = cam.get("width") or pw
    height = cam.get("height") or ph
    t0 = int(cam.get("from", 0))
    t1 = int(cam.get("to", plan.get("length", 100)))
    relative = fr.get("around", "player") == "player"
    base_az = player_facing_az(log, t0) if relative else 0.0
    keys = []
    step = 2
    ts = list(range(t0, t1, step)) + [t1]
    for t in ts:
        u = smoothstep((t - t0) / max(1, t1 - t0))
        az = base_az + a0 + (a1 - a0) * u
        el = e0 + (e1 - e0) * u
        pts, floor = [], None
        for tr in tracks:
            # the smoothed position steers the camera; the real one must stay in frame too (a sudden knockback)
            for p in (tr.smooth(t, w), tr.raw(t)):
                floor = p[1] if floor is None else min(floor, p[1])
                for y in (lo, hi):
                    for dx, dz in ((tr.w, 0), (-tr.w, 0), (0, tr.w), (0, -tr.w)):
                        pts.append([p[0] + dx, p[1] + y * tr.h, p[2] + dz])
        eye, look = fit(pts, az, el, fov, width / height, margin)
        eye[1] = max(eye[1], floor + 0.4)
        keys.append({"t": t, "pos": [round(v, 3) for v in eye], "look": [round(v, 3) for v in look], "fov": round(fov, 2)})
    out = {k: v for k, v in cam.items() if k not in ("frame", "pos", "look", "keys")}
    out["keys"] = keys
    return out


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    base = argv[argv.index("--base") + 1] if "--base" in argv else None
    if base:
        args.remove(base)
    if len(args) != 3:
        raise SystemExit(__doc__)
    plan = json.load(open(args[0], encoding="utf-8"))
    log = json.load(open(args[1], encoding="utf-8"))
    cams = json.load(open(base, encoding="utf-8")) if base else plan.get("cameras", [])
    out = [resolve(c, plan, log) if "frame" in c else c for c in cams]
    json.dump(out, open(args[2], "w", encoding="utf-8"), indent=1)
    n = sum(1 for c in cams if "frame" in c)
    print(f"frame cameras: {n} worked out from the log ({', '.join(c['name'] for c in cams if 'frame' in c) or 'none'})")


if __name__ == "__main__":
    main(sys.argv[1:])
