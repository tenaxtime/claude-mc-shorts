"""Drone-style camera moves: name a move and what to film, get a smooth moving camera.

A camera in a plan can say
  {"name": "reveal", "move": "pull_up", "subject": [0, 1, 0], "from": 0, "to": 80}
instead of writing its own "keys". tools/visuals.expand() turns it into keys before the game sees the plan.

Shared fields (all optional except "move" and "subject"):
  subject  [x, y, z]  the point the camera films
  from/to  ticks      when the move starts and ends (default 0 .. the plan's length)
  heading  degrees    which side of the subject the camera works from: 0 = south of it (-z) looking north,
                      90 = west of it (-x) looking east, 180 = north (+z), -90 = east (+x) looking west
  dist     blocks     how far from the subject (each move has its own default)
  fov      degrees    field of view (default 70)
  roll     [a, b]     tilt the picture from a to b degrees during the move ([0, 360] = a barrel roll)
  bank     degrees    tilt into turns like a real drone (orbit, spiral, fly_by, swoop), e.g. 12

Moves: pull_up, over_reveal, dronie, fly_through, warp, orbit, spiral, fly_by, top_down, dolly_zoom, swoop, slide,
push_in. See MOVES below for what each one does.

Every move works in either video format (tools/formats.py): fov is vertical, so a subject is the same height in a 9:16
Short and a 16:9 wide video at the same distance; the wide frame is just about 3x as wide. On a move
camera "width" and "height" are move settings in blocks, not an export size: move cameras export at the plan's size.
"""
import math


def _ease_in_out(u):
    return u * u * (3 - 2 * u)


def _ease_out(u):
    return 1 - (1 - u) ** 3


def _ease_in(u):
    return u ** 3


def _lerp(a, b, u):
    return [a[i] + (b[i] - a[i]) * u for i in range(3)]


def _frame(h):
    """Unit vectors for a heading: back (subject -> camera), right (the camera's screen right)."""
    a = math.radians(h)
    return [-math.sin(a), 0.0, -math.cos(a)], [-math.cos(a), 0.0, math.sin(a)]


def _at(S, back, right, b=0.0, up=0.0, r=0.0):
    return [S[0] + back[0] * b + right[0] * r, S[1] + up, S[2] + back[2] * b + right[2] * r]


def _keys(c, fn, step=2):
    """Samples fn(u) -> (pos, look, fov) from "from" to "to" every `step` ticks, adds roll/bank."""
    t0, t1 = int(c.get("from", 0)), int(c["to"])
    roll = c.get("roll")
    keys, prev_yaw = [], None
    ts = list(range(t0, t1, step)) + [t1]
    for t in ts:
        u = (t - t0) / max(1, t1 - t0)
        pos, look, fov = fn(u)
        k = {"t": t, "pos": [round(x, 3) for x in pos], "look": [round(x, 3) for x in look], "fov": round(fov, 2)}
        r = 0.0
        if roll:
            r += roll[0] + (roll[1] - roll[0]) * _ease_in_out(u)
        if c.get("bank"):   # lean into the turn: how fast the camera's heading is changing
            yaw = math.degrees(math.atan2(look[0] - pos[0], look[2] - pos[2]))
            if prev_yaw is not None:
                d = (yaw - prev_yaw + 180) % 360 - 180
                r += max(-35.0, min(35.0, -d * float(c["bank"]) / max(1, step)))
            prev_yaw = yaw
        if r:
            k["roll"] = round(r, 2)
        keys.append(k)
    if c.get("bank") and len(keys) > 1 and "roll" in keys[1]:
        keys[0]["roll"] = keys[1]["roll"]
    return keys


# ------------------------------------------------------------------ the moves
def pull_up(c):
    """Starts low, close to the subject, and rises straight up while tilting down: the classic drone reveal of
    where something is. rise (14), dist (6)."""
    S, (back, right) = c["subject"], _frame(c.get("heading", 0))
    d, rise, fov = float(c.get("dist", 6)), float(c.get("rise", 14)), float(c.get("fov", 70))
    return lambda u: (_at(S, back, right, d * (1 + 0.5 * _ease_in_out(u)), 0.2 + rise * _ease_in_out(u)), S, fov)


def over_reveal(c):
    """Starts low behind something (a wall, a hill) looking at its top, then rises over it and tips down onto the
    subject: the subject is hidden, then revealed. dist (10), rise (5)."""
    S, (back, right) = c["subject"], _frame(c.get("heading", 0))
    d, rise, fov = float(c.get("dist", 10)), float(c.get("rise", 5)), float(c.get("fov", 70))

    def f(u):
        e = _ease_in_out(u)
        pos = _at(S, back, right, d * (1 - 0.25 * e), 0.6 + rise * e)
        look = _lerp(_at(S, back, right, d * 0.45, 1.6), S, _ease_in_out(min(1.0, u * 1.3)))
        return pos, look, fov
    return f


def dronie(c):
    """Starts close on the subject's face and flies backwards and up, fast, still looking at it: the world opens up
    around them. dist [2.5, 18], rise (10)."""
    S, (back, right) = c["subject"], _frame(c.get("heading", 0))
    d0, d1 = c.get("dist", [2.5, 18])
    rise, fov = float(c.get("rise", 10)), float(c.get("fov", 70))
    return lambda u: (_at(S, back, right, d0 + (d1 - d0) * _ease_in_out(u), 0.4 + rise * _ease_in_out(u) ** 1.3), S, fov)


def fly_through(c):
    """Flies through a gap (a doorway, an arch, between trees) toward the subject; the view widens as it passes
    the gap, for speed. gap [x, y, z] (required), before (12) blocks of run-up, after (5)."""
    S, G = c["subject"], c["gap"]
    dx, dz = S[0] - G[0], S[2] - G[2]
    n = math.hypot(dx, dz) or 1.0
    fwd = [dx / n, 0.0, dz / n]
    before, after, fov = float(c.get("before", 12)), float(c.get("after", 5)), float(c.get("fov", 70))
    A = [G[0] - fwd[0] * before, G[1], G[2] - fwd[2] * before]
    B = [G[0] + fwd[0] * after, G[1] - 0.3, G[2] + fwd[2] * after]
    gu = before / (before + after)

    def f(u):
        e = u + 0.25 * math.sin(math.pi * u) * (0.5 - u)          # a little faster through the gap
        pos = _lerp(A, B, e)
        look = _lerp([pos[0] + fwd[0] * 10, G[1] - 0.2, pos[2] + fwd[2] * 10], S, _ease_in_out(max(0.0, (u - gu) / (1 - gu))))
        boost = math.exp(-((u - gu) / 0.18) ** 2)                 # widest right at the gap
        return pos, look, fov + 22 * boost
    return f


def warp(c):
    """Rushes at the subject from far away, accelerating, with the view stretching wide like a jump to light speed,
    then snaps back to normal right in front of it. dist [34, 3.5]."""
    S, (back, right) = c["subject"], _frame(c.get("heading", 0))
    d0, d1 = c.get("dist", [34, 3.5])
    fov = float(c.get("fov", 65))

    def f(u):
        acc = lambda x: x ** 2.2                    # gets going quickly, then keeps accelerating
        e = acc(u) if u < 0.85 else acc(0.85) + (1 - acc(0.85)) * _ease_out((u - 0.85) / 0.15)
        stretch = 60 * math.sin(math.pi * min(1.0, u / 0.88)) ** 2 if u < 0.88 else 0.0
        return _at(S, back, right, d0 + (d1 - d0) * e, 0.3), S, fov + stretch
    return f


def orbit(c):
    """Circles the subject at the same height. turn [a, b] = headings to go round (default [-40, 60]), dist (8),
    height (2)."""
    S = c["subject"]
    a0, a1 = c.get("turn", [-40, 60])
    d, hgt, fov = float(c.get("dist", 8)), float(c.get("height", 2)), float(c.get("fov", 70))

    def f(u):
        back, right = _frame(a0 + (a1 - a0) * _ease_in_out(u))
        return _at(S, back, right, d, hgt), S, fov
    return f


def spiral(c):
    """Circles the subject while climbing (a corkscrew): turn [a, b] (default [0, 270]), dist [a, b] (default [6, 12]),
    height [a, b] (default [1, 16])."""
    S = c["subject"]
    a0, a1 = c.get("turn", [0, 270])
    d0, d1 = c.get("dist", [6, 12])
    h0, h1 = c.get("height", [1, 16])
    fov = float(c.get("fov", 70))

    def f(u):
        e = _ease_in_out(u)
        back, right = _frame(a0 + (a1 - a0) * e)
        return _at(S, back, right, d0 + (d1 - d0) * e, h0 + (h1 - h0) * e), S, fov
    return f


def fly_by(c):
    """Shoots past the subject close and fast, turning to keep it in view the whole way (a whip of a pass).
    pass_dist (2.5), span (10) blocks either side, height (1.2)."""
    S, (back, right) = c["subject"], _frame(c.get("heading", 0))
    pd, span, hgt, fov = float(c.get("pass_dist", 2.5)), float(c.get("span", 10)), float(c.get("height", 1.2)), float(c.get("fov", 70))
    return lambda u: (_at(S, back, right, pd, hgt, -span + 2 * span * u), S, fov)


def top_down(c):
    """Straight above the subject, rising while the picture slowly turns: the god's-eye view. height [a, b]
    (default [8, 26]), spin degrees (90)."""
    S, h = c["subject"], c.get("heading", 0)
    h0, h1 = c.get("height", [8, 26])
    spin, fov = float(c.get("spin", 90)), float(c.get("fov", 70))

    def f(u):
        e = _ease_in_out(u)
        back, right = _frame(h + spin * e)
        return _at(S, back, right, 0.35, h0 + (h1 - h0) * e), S, fov   # a hair off vertical so the turn reads
    return f


def dolly_zoom(c):
    """The vertigo shot: the camera backs away while zooming in, so the subject stays the same size and the world
    behind it stretches. dist [a, b] (default [4, 12]), fov is the starting fov (default 75)."""
    S, (back, right) = c["subject"], _frame(c.get("heading", 0))
    d0, d1 = c.get("dist", [4, 12])
    f0 = float(c.get("fov", 75))
    k = math.tan(math.radians(f0) / 2) * d0

    def f(u):
        d = d0 + (d1 - d0) * _ease_in_out(u)
        return _at(S, back, right, d, 0.2), S, math.degrees(2 * math.atan(k / d))
    return f


def swoop(c):
    """Dives from high and far down to the subject's eye level and levels out, like a bird landing. dist [a, b]
    (default [16, 4]), height [a, b] (default [14, 0.2])."""
    S, (back, right) = c["subject"], _frame(c.get("heading", 0))
    d0, d1 = c.get("dist", [16, 4])
    h0, h1 = c.get("height", [14, 0.2])
    fov = float(c.get("fov", 70))

    def f(u):
        e = _ease_in_out(u)
        return _at(S, back, right, d0 + (d1 - d0) * e, h0 + (h1 - h0) * _ease_out(u) ** 0.8), S, fov
    return f


def slide(c):
    """Slides sideways past the subject at a steady distance; near things pass faster than far ones (parallax).
    width (6) blocks of travel, dist (7), height (1); "track": true keeps the subject centred instead of drifting."""
    S, (back, right) = c["subject"], _frame(c.get("heading", 0))
    w, d, hgt, fov = float(c.get("width", 6)), float(c.get("dist", 7)), float(c.get("height", 1)), float(c.get("fov", 70))
    track = c.get("track", True)

    def f(u):
        x = -w / 2 + w * _ease_in_out(u)
        pos = _at(S, back, right, d, hgt, x)
        look = S if track else _at(S, back, right, 0, 0, x)
        return pos, look, fov
    return f


def push_in(c):
    """Moves straight in on the subject, slowing as it arrives. dist [a, b] (default [10, 3]), height (0.3)."""
    S, (back, right) = c["subject"], _frame(c.get("heading", 0))
    d0, d1 = c.get("dist", [10, 3])
    hgt, fov = float(c.get("height", 0.3)), float(c.get("fov", 65))
    return lambda u: (_at(S, back, right, d0 + (d1 - d0) * _ease_out(u), hgt), S, fov)


MOVES = {"pull_up": pull_up, "over_reveal": over_reveal, "dronie": dronie, "fly_through": fly_through, "warp": warp,
         "orbit": orbit, "spiral": spiral, "fly_by": fly_by, "top_down": top_down, "dolly_zoom": dolly_zoom,
         "swoop": swoop, "slide": slide, "push_in": push_in}


def expand_cameras(plan):
    """Turns every camera with a "move" into a keys camera. Returns the plan (changed in place)."""
    for c in plan.get("cameras", []):
        if "move" not in c:
            continue
        name = c["move"]
        if name not in MOVES:
            raise SystemExit(f'camera {c.get("name")}: unknown move "{name}" (moves: {", ".join(MOVES)})')
        if "subject" not in c:
            raise SystemExit(f'camera {c.get("name")}: a "{name}" move needs "subject": [x, y, z]')
        c.setdefault("to", int(plan.get("length", 100)))
        c["keys"] = _keys(c, MOVES[name](c), int(c.get("step", 2)))
        for k in ("move", "subject", "heading", "dist", "rise", "gap", "before", "after", "turn", "height", "spin",
                  "pass_dist", "span", "width", "track", "roll", "bank", "step"):
            c.pop(k, None)
    return plan
