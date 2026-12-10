#!/usr/bin/env python3
"""Ready-made visualisations for scene plans: every number becomes a physical thing that moves.

A plan lists them under "visuals"; scene.py expands each one into props, setup commands and events before recording.
All positions are stage coordinates; all times are scene ticks ("t"). Every visual logs named moments the edit and
other events can use (e.g. "<id>.done").

  {"type": "tower",   "id": "dur", "at": [3, 0, 0], "block": "gold_block", "n": 12, "t": 20, "every": 3,
   "counter": {"from": 0, "to": 500, "color": "yellow"}}          blocks drop one by one into a stack; a number counts up
  {"type": "bars",    "id": "cmp", "at": [0, 0, 0], "values": [1, 2.5, 4], "blocks": ["red_concrete", "lime_concrete"],
   "labels": ["1x", "2.5x", "4x"], "height": 5, "t": 20, "every": 6}  a 3D bar chart that grows out of the ground
  {"type": "balance", "id": "sc", "at": [0, 0, 0], "t": 0, "left": [{"item": "copper_ingot", "n": 4, "t": 20}],
   "right": [{"item": "iron_block", "n": 9, "t": 50}], "tilt": [{"t": 22, "angle": -4}, {"t": 55, "angle": 22}]}
                                                                     a balance scale; left/right as seen from the south (camera looking +z); positive angle = right side down
  {"type": "counter", "id": "n", "at": [0, 4, 0], "steps": [[0, "81"], [20, "130"], [40, "164"]], "color": "yellow"}
  {"type": "staircase", "id": "st", "at": [0, 0, 0], "heights": [1, 2, 4, 8], "block": "anvil"... "dir": [1, 0, 0]}
  {"type": "grid",    "id": "g", "at": [0, 0, 0], "rows": 10, "cols": 20, "item": "tnt", "gap": 1.2, "t": 10,
   "label": "x200"}                                                   many copies popping in, row by row
  {"type": "rain",    "id": "r", "at": [0, 0, 0], "block": "gold_block", "n": 40, "radius": 2, "height": 14, "t": 10, "ticks": 40}
  {"type": "ring",    "id": "rg", "at": [0, 0, 0], "mob": "zombie", "n": 20, "radius": 5, "glow": [0]}   (1 in 20 glows)
  {"type": "measure", "id": "m", "from": [0, 0, 0], "to": [0, 0, 5], "label": "5 blocks", "t": 10, "color": "aqua"}
  {"type": "pour",    "id": "p", "at": [0, 0, 0], "t": 10, "becomes": "lava"}     a lava cauldron tips into a glass mould
  {"type": "floor_grid", "id": "cg", "at": [0, 0, 0], "cells": [["iron_ingot", null, "iron_ingot"], ...], "t": 10, "every": 4}
"""
import math
import random

DROP = 14   # ticks a "drop" prop takes to land
HIT = round(DROP * 0.6) - 1   # the tick it hits (the squash plays after); = its "landed" event


def _p(base, *offs):
    return [round(base[i] + sum(o[i] for o in offs), 3) for i in range(3)]


def tower(v):
    """Blocks drop one by one into a stack while a number counts up on top (counter.offset puts it beside)."""
    at, n, t0, every = v["at"], int(v.get("n", 8)), int(v.get("t", 0)), int(v.get("every", 3))
    out = {"props": [], "events": []}
    for i in range(n):
        out["props"].append({"id": f"{v['id']}_b{i}", "item": v.get("block", "gold_block"), "at": _p(at, [0, i, 0]),
                             "in": {"t": t0 + i * every, "anim": "drop", "height": v.get("drop_height", 6)},
                             "becomes": v.get("block", "gold_block"), "blend": "swap",
                             "sound": v.get("sound", "block.stone.place")})
    end = t0 + (n - 1) * every + DROP
    if v.get("counter"):
        c = v["counter"]
        lo, hi = float(c.get("from", 0)), float(c["to"])
        steps = []
        for i in range(n):
            val = lo + (hi - lo) * (i + 1) / n
            steps.append([t0 + i * every + HIT, _fmt(val, c)])
        steps.insert(0, [t0, _fmt(lo, c)])
        out.update(_merge(out, counter({"id": v["id"] + "_n", "at": _p(at, [0, n + 0.5, 0], c.get("offset", [0, 0, 0])), "steps": steps,
                                        "color": c.get("color", "yellow"), "size": c.get("size", 1.0), "follow": True,
                                        "rise": [[t0 + i * every + HIT, i + 1] for i in range(n)]})))
    out["events"].append({"t": end, "cmd": "!mark", "id": v["id"] + ".done"})   # a harmless command that names the moment
    return out


def _fmt(val, c):
    s = f"{val:,.0f}" if abs(val) >= 100 or float(val).is_integer() else f"{val:.1f}"
    return c.get("prefix", "") + s + c.get("suffix", "")


def counter(v):
    """A floating number that changes on the given ticks, with a little bump each time. steps: [[t, text], ...] or
    [[t, text, color], ...] to change colour as it goes."""
    at, steps = v["at"], v["steps"]
    rise = {t: h for t, h in v.get("rise", [])}
    props = []
    for k, step in enumerate(steps):
        t, text = step[0], step[1]
        col = step[2] if len(step) > 2 else v.get("color", "yellow")
        nxt = steps[k + 1][0] if k + 1 < len(steps) else None
        y_off = 0.0
        if v.get("follow") and rise:   # the number sits on top of a growing stack
            done = [h for tt, h in rise.items() if tt <= t]
            y_off = (max(done) if done else 0) - max(rise.values())
        p = {"id": f"{v['id']}_{k}", "text": str(text), "color": col, "bold": True,
             "at": _p(at, [0, y_off, 0]), "size": v.get("size", 1.0), "in": {"t": t, "anim": "none"},
             "keys": [{"t": 0, "scale": [1.25, 1.25, 1.25]}, {"t": 4, "scale": [1, 1, 1]}]}
        if nxt is not None:
            p["out"] = {"t": nxt, "anim": "none"}
        props.append(p)
    return {"props": props}


def bars(v):
    """A 3D bar chart: bars grow out of the ground one by one, each label pops on top."""
    at, vals = v["at"], [float(x) for x in v["values"]]
    t0, every, hmax = int(v.get("t", 0)), int(v.get("every", 6)), float(v.get("height", 5))
    gap, width = float(v.get("gap", 1.4)), float(v.get("width", 0.9))
    d = v.get("dir", [1, 0, 0])
    blocks = v.get("blocks", ["light_blue_concrete"])
    labels = v.get("labels") or [None] * len(vals)
    top = max(vals) or 1
    props = []
    for i, val in enumerate(vals):
        h = max(0.05, hmax * val / top)
        pos = _p(at, [d[0] * gap * i, 0, d[2] * gap * i])
        ticks = int(v.get("grow", 12 + 10 * val / top))
        props.append({"id": f"{v['id']}_bar{i}", "item": blocks[i % len(blocks)], "at": pos, "scale": [width, h, width],
                      "in": {"t": t0 + i * every, "anim": "grow", "ticks": ticks}})
        if labels[i]:
            props.append({"id": f"{v['id']}_lab{i}", "text": labels[i], "color": v.get("color", "white"), "bold": True,
                          "at": _p(pos, [0, h + 0.35, 0]), "size": v.get("label_size", 0.6),
                          "in": {"after": f"{v['id']}_bar{i}.landed", "anim": "pop"}})
    return {"props": props}


def balance(v):
    """A balance scale. A real pillar; the beam, rods and pans are props that move together; items drop onto the pans
    and ride them. The beam eases to each tilt with a small overshoot, like a real scale settling."""
    at, t0 = v["at"], int(v.get("t", 0))
    L, H, Y = float(v.get("beam", 5.0)), float(v.get("hang", 2.6)), float(v.get("height", 5.0))
    pan_w = float(v.get("pan", 2.2))
    end_t = int(v.get("until", 400))
    # angle per tick: eased moves with overshoot between targets
    targets = sorted(v.get("tilt", []), key=lambda k: k["t"])
    ang = {}
    cur = 0.0
    for t in range(t0, end_t + 1):
        ang[t] = cur
    for k, tg in enumerate(targets):
        a0 = ang.get(tg["t"], cur)
        a1, dur = float(tg["angle"]), int(tg.get("ticks", 14))
        for t in range(tg["t"], end_t + 1):
            u = min(1.0, (t - tg["t"]) / dur)
            c, w = 1.70158, u - 1
            e = 1 + (c + 1) * w ** 3 + c * w ** 2            # ease out with overshoot
            ang[t] = a0 + (a1 - a0) * e
    piv = _p(at, [0, Y, 0])

    def end_pos(t, side):
        # "left"/"right" as seen by a camera south of the scale looking north (+z): left = +x, right = -x.
        # side +1 = left, -1 = right; a positive angle puts the right end down.
        a = math.radians(ang[t])
        return [piv[0] + side * L / 2 * math.cos(a), piv[1] + side * L / 2 * math.sin(a), piv[2]]

    setup = [f"fill ~{at[0]:.0f} ~{at[1]:.0f} ~{at[2]:.0f} ~{at[0]:.0f} ~{at[1] + Y - 1:.0f} ~{at[2]:.0f} {v.get('pillar', 'polished_deepslate_wall')}"]
    step = 1   # a key every tick: fast tilts stay smooth
    ts = list(range(t0, end_t + 1, step))
    rel = lambda t: t - t0
    props = [{"id": f"{v['id']}_beam", "item": v.get("beam_block", "dark_oak_planks"), "at": _p(piv, [0, -0.15, 0]),
              "scale": [L + 0.4, 0.3, 0.3], "in": {"t": t0, "anim": "none"},
              "keys": [{"t": rel(t), "rot": [0, 0, ang[t]]} for t in ts]},
             {"id": f"{v['id']}_hub", "item": v.get("hub_block", "gold_block"), "at": _p(piv, [0, -0.3, 0]),
              "scale": [0.6, 0.6, 0.6], "in": {"t": t0, "anim": "none"}}]
    for side, name in ((1, "left"), (-1, "right")):
        e0 = end_pos(t0, side)
        props.append({"id": f"{v['id']}_pan_{name}", "item": v.get("pan_block", "smooth_stone_slab"), "at": [e0[0], e0[1] - H, e0[2]],
                      "scale": [pan_w, 0.25, pan_w], "in": {"t": t0, "anim": "none"},
                      "keys": [{"t": rel(t), "offset": [round(end_pos(t, side)[0] - e0[0], 3), round(end_pos(t, side)[1] - e0[1], 3), 0]} for t in ts]})
        props.append({"id": f"{v['id']}_rod_{name}", "block": v.get("rod_block", "iron_chain[axis=y]"), "at": [e0[0], e0[1] - H + 0.2, e0[2]],
                      "scale": [1, H - 0.2, 1], "in": {"t": t0, "anim": "none"},
                      "keys": [{"t": rel(t), "offset": [round(end_pos(t, side)[0] - e0[0], 3), round(end_pos(t, side)[1] - e0[1], 3), 0]} for t in ts]})
        # things dropped onto this pan ride it
        for g, grp in enumerate(v.get(name, [])):
            n, ti, item, size = int(grp.get("n", 1)), int(grp.get("t", t0)), grp["item"], float(grp.get("size", 0.7))
            cols = max(1, int(math.ceil(math.sqrt(n))))
            for j in range(n):
                cx = ((j % cols) - (cols - 1) / 2) * (pan_w / cols) * 0.85
                cz = ((j // cols) - (cols - 1) / 2) * (pan_w / cols) * 0.85
                layer = j // (cols * cols)
                tj = ti + j * int(grp.get("every", 2))
                base = end_pos(tj, side)
                start = [base[0] + cx, base[1] - H + 0.25 + layer * size, base[2] + cz]
                keys = [{"t": t - tj, "offset": [round(end_pos(t, side)[0] - base[0], 3), round(end_pos(t, side)[1] - base[1], 3), 0]}
                        for t in range(tj, end_t + 1, step)]
                props.append({"id": f"{v['id']}_{name}{g}_{j}", "item": item, "at": [round(x, 3) for x in start], "size": size,
                              "yaw": (j * 37) % 360, "rot": grp.get("rot", [0, 0, 0]), "in": {"t": tj, "anim": "drop", "height": float(grp.get("drop", 3))},
                              "sound": grp.get("sound", "block.metal.place"), "keys": keys})
    events = [{"t": tg["t"] + int(tg.get("ticks", 14)), "cmd": "!mark", "id": f"{v['id']}.tilt{k}"} for k, tg in enumerate(targets)]
    return {"setup": setup, "props": props, "events": events}


def staircase(v):
    """Columns of rising height built block by block: a curve you watch climb (doubling costs)."""
    at, hs, d = v["at"], v["heights"], v.get("dir", [1, 0, 0])
    t0, every = int(v.get("t", 0)), int(v.get("every", 4))
    out = {"props": []}
    k = 0
    for i, h in enumerate(hs):
        for y in range(int(h)):
            out["props"].append({"id": f"{v['id']}_{i}_{y}", "item": v.get("block", "stone_bricks"),
                                 "at": _p(at, [d[0] * i, y, d[2] * i]), "in": {"t": t0 + k * every, "anim": "pop", "ticks": 6},
                                 "becomes": v.get("block", "stone_bricks"), "blend": "swap"})
            k += 1
    return out


def grid(v):
    """Many copies popping in row by row ("x200"): scale shown by repetition."""
    at, rows, cols, gap = v["at"], int(v["rows"]), int(v["cols"]), float(v.get("gap", 1.2))
    t0, every = int(v.get("t", 0)), int(v.get("every", 2))
    props = []
    for r in range(rows):
        for c in range(cols):
            props.append({"id": f"{v['id']}_{r}_{c}", "item": v.get("item", "tnt"), "size": v.get("size", 0.8),
                          "at": _p(at, [(c - (cols - 1) / 2) * gap, 0, r * gap]), "in": {"t": t0 + r * every, "anim": "pop", "ticks": 6}})
    out = {"props": props}
    if v.get("label"):
        props.append({"id": v["id"] + "_label", "text": v["label"], "color": v.get("color", "yellow"), "bold": True, "size": v.get("label_size", 2.0),
                      "at": _p(at, [0, v.get("label_y", 3), (rows - 1) * gap / 2]), "in": {"t": t0 + rows * every + 6, "anim": "pop"}})
    return out


def rain(v):
    """Blocks raining from the sky onto a spot and piling up (each lands on the pile in its column, then is a real block)."""
    import random
    rnd = random.Random(v.get("seed", 7))
    at, n, r = v["at"], int(v.get("n", 30)), int(round(float(v.get("radius", 2))))
    t0, ticks, h = int(v.get("t", 0)), int(v.get("ticks", 40)), float(v.get("height", 14))
    blk = v.get("block", "gold_block")
    cols = [(dx, dz) for dx in range(-r, r + 1) for dz in range(-r, r + 1) if dx * dx + dz * dz <= r * r + r]
    height = {c: 0 for c in cols}
    props = []
    for i in range(n):
        # favour the middle and lower columns, so it piles like a heap
        c = min(rnd.sample(cols, 3), key=lambda q: height[q] + 0.6 * math.hypot(*q))
        y = height[c]
        height[c] += 1
        props.append({"id": f"{v['id']}_{i}", "item": blk, "at": [at[0] + c[0], at[1] + y, at[2] + c[1]],
                      "in": {"t": t0 + int(ticks * i / n), "anim": "drop", "height": h, "ticks": 18},
                      "becomes": blk, "blend": "swap", "sound": v.get("sound", "block.metal.place")})
    return {"props": props}


def ring(v):
    """A ring of mobs facing the middle (a percentage as a crowd); pair with "sweep" to take them out in turn."""
    at, n, rad = v["at"], int(v.get("n", 20)), float(v.get("radius", 5))
    glow = set(v.get("glow", []))
    setup = []
    for i in range(n):
        a = 2 * math.pi * i / n
        x, z = at[0] + rad * math.sin(a), at[2] + rad * math.cos(a)
        rot = (math.degrees(math.atan2(x - at[0], -(z - at[2]))) + 360) % 360
        tags = f'Tags:["{v["id"]}","{v["id"]}_{i}"]'
        setup.append(f"summon {v.get('mob', 'zombie')} ~{x:.2f} ~{at[1]} ~{z:.2f} {{NoAI:1b,PersistenceRequired:1b,Silent:1b,"
                     f"Rotation:[{rot:.0f}f,0f],{tags}{',Glowing:1b' if i in glow else ''}}}")
    return {"setup": setup}


def measure(v):
    """A measuring tape that draws itself from one point to another, with its length ("8 blocks")."""
    a, b = v["from"], v["to"]
    dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    yaw = math.degrees(math.atan2(dx, dz))
    pitch = -math.degrees(math.atan2(dy, math.hypot(dx, dz)))
    t0, ticks = int(v.get("t", 0)), int(v.get("ticks", 16))
    col = {"aqua": "light_blue_concrete", "yellow": "yellow_concrete", "red": "red_concrete"}.get(v.get("color", "yellow"), "yellow_concrete")
    tape = {"id": v["id"] + "_tape", "item": col, "bright": True, "at": a, "rot": [pitch, yaw, 0],
            "in": {"t": t0, "anim": "none"},
            "keys": [{"t": 0, "scale": [0.12, 0.08, 0.001], "offset": [0, 0, 0]},
                     {"t": ticks, "scale": [0.12, 0.08, length], "offset": [dx / 2, dy / 2, dz / 2]}]}
    props = [tape]
    if v.get("label"):
        props.append({"id": v["id"] + "_label", "text": v["label"], "color": v.get("color", "yellow"), "bold": True,
                      "size": v.get("label_size", 0.7), "at": _p(a, [dx / 2, dy / 2 + 0.6, dz / 2]), "in": {"t": t0 + ticks, "anim": "pop"}})
    return {"props": props}


def pour(v):
    """A lava cauldron tips over, a stream of lava fills a glass mould while its glow lights up the room. "becomes":
    the block it turns into at the end (default real lava; false = stays the stand-in, the smoothest under shaders)."""
    at, t0 = v["at"], int(v.get("t", 0))
    fill_ticks = int(v.get("fill_ticks", 80))
    setup = [f"fill ~{at[0] - 1} ~{at[1] - 1} ~{at[2] - 1} ~{at[0] + 1} ~{at[1] - 1} ~{at[2] + 1} polished_blackstone",
             f"fill ~{at[0] - 1} ~{at[1]} ~{at[2] - 1} ~{at[0] + 1} ~{at[1]} ~{at[2] + 1} polished_blackstone",
             f"fill ~{at[0] - 1} ~{at[1] + 1} ~{at[2] - 1} ~{at[0] + 1} ~{at[1] + 2} ~{at[2] + 1} glass hollow",
             f"fill ~{at[0]} ~{at[1] + 1} ~{at[2]} ~{at[0]} ~{at[1] + 2} ~{at[2]} air",
             f"fill ~{at[0]} ~{at[1]} ~{at[2] - 2} ~{at[0]} ~{at[1] + 2} ~{at[2] - 2} polished_blackstone_wall"]
    # molten stand-in: a cube wearing the game's own animated lava texture (mod item model sceneengine:molten), so the
    # swap to real lava is invisible. "molten": "<item>" uses another item instead.
    molten = ({"item": v["molten"]} if v.get("molten") else
              {"item": "stone", "components": {"minecraft:item_model": "sceneengine:molten"}})
    props = [
        {"id": v["id"] + "_crucible", "block": "lava_cauldron", "at": _p(at, [0, 3, -1.5]), "pivot": [0, 0, 0.5], "in": {"t": t0, "anim": "none"},
         "keys": [{"t": 0, "rot": [0, 0, 0]}, {"t": 18, "rot": [100, 0, 0]}, {"t": 18 + fill_ticks + 6, "rot": [100, 0, 0]},
                  {"t": 18 + fill_ticks + 28, "rot": [0, 0, 0]}]},
        {"id": v["id"] + "_stream", **molten, "at": _p(at, [0, 1, 0.05]), "bright": True,
         "in": {"t": t0 + 16, "anim": "none"},
         "keys": [{"t": 0, "offset": [0, 2.2, 0], "scale": [0.14, 0.0, 0.14]}, {"t": 6, "offset": [0, 0, 0], "scale": [0.14, 2.2, 0.14]}],
         "out": {"t": t0 + 22 + fill_ticks, "anim": "pop", "ticks": 6}},
        # the fill ends exactly where real lava's surface is (8/9 of a block) and swaps in the same tick: nothing to see
        {"id": v["id"] + "_fill", **molten, "at": _p(at, [0, 1, 0]), "bright": True, "scale": [0.998, 8 / 9, 0.998],
         "in": {"t": t0 + 22, "anim": "grow", "ticks": fill_ticks}}]
    if v.get("becomes", "lava"):    # "becomes": false keeps the stand-in (no swap at all: under shaders real lava glows differently)
        props[-1].update({"becomes": v.get("becomes", "lava"), "blend": v.get("blend", "swap")})
    # the mould lights its surroundings as it fills: an invisible light block in the cell ramps from 3 to 15
    events = [{"t": t0 + 22 + round(fill_ticks * (k - 3) / 12), "cmd": f"setblock ~{at[0]} ~{at[1] + 1} ~{at[2]} light[level={k}]"}
              for k in range(3, 16)]
    events += [{"t": t0 + 22, "every": 4, "until": t0 + 22 + fill_ticks,
               "cmd": [f"particle lava ~{at[0]} ~{at[1] + 2.1} ~{at[2]} 0.2 0.1 0.2 0 2 force",
                       f"particle smoke ~{at[0]} ~{at[1] + 2.3} ~{at[2]} 0.25 0.1 0.25 0.01 3 force"]},
              {"t": t0 + 22, "every": 10, "until": t0 + 22 + fill_ticks, "cmd": f"playsound minecraft:block.lava.pop block @a ~{at[0]} ~{at[1] + 1} ~{at[2]} 1 1"},
              {"after": v["id"] + "_fill.landed", "cmd": [f"particle cloud ~{at[0]} ~{at[1] + 2.2} ~{at[2]} 0.35 0.3 0.35 0.03 30 force",
                                                          f"playsound minecraft:block.fire.extinguish block @a ~{at[0]} ~{at[1] + 1} ~{at[2]} 1 1"]}]
    return {"setup": setup, "props": props, "events": events, "rules": {"freezeFluids": True}}


def floor_grid(v):
    """A crafting grid painted on the floor; items pop into its cells one by one."""
    at, cells = v["at"], v["cells"]
    t0, every, cs = int(v.get("t", 0)), int(v.get("every", 4)), int(v.get("cell", 2))
    setup, props = [], []
    n = len(cells)
    for r in range(n):
        for c in range(len(cells[r])):
            x0, z0 = at[0] + (c - 1) * (cs + 1) - cs // 2, at[2] + (r - 1) * (cs + 1) - cs // 2
            setup.append(f"fill ~{x0 - 1} ~{at[1] - 1} ~{z0 - 1} ~{x0 + cs} ~{at[1] - 1} ~{z0 + cs} {v.get('line', 'blue_concrete')}")
    for r in range(n):
        for c in range(len(cells[r])):
            x0, z0 = at[0] + (c - 1) * (cs + 1) - cs // 2, at[2] + (r - 1) * (cs + 1) - cs // 2
            setup.append(f"fill ~{x0} ~{at[1] - 1} ~{z0} ~{x0 + cs - 1} ~{at[1] - 1} ~{z0 + cs - 1} {v.get('cell_block', 'white_concrete')}")
    k = 0
    for r in range(n):
        for c in range(len(cells[r])):
            if not cells[r][c]:
                continue
            cx, cz = at[0] + (c - 1) * (cs + 1) - cs // 2 + cs / 2, at[2] + (r - 1) * (cs + 1) - cs // 2 + cs / 2
            props.append({"id": f"{v['id']}_{r}_{c}", "item": cells[r][c], "size": v.get("size", 1.6), "at": [cx, at[1] + 0.05, cz],
                          "rot": [-90, 0, 0], "in": {"t": t0 + k * every, "anim": "pop"}, "sound": "entity.item.pickup"})
            k += 1
    return {"setup": setup, "props": props}


TYPES = {"tower": tower, "bars": bars, "balance": balance, "counter": counter, "staircase": staircase, "grid": grid,
         "rain": rain, "ring": ring, "measure": measure, "pour": pour, "floor_grid": floor_grid}


# ------------------------------------------------------------------ more devices (from studying the best Minecraft explainers)
def _label(id_, text, at, t, color="yellow", size=0.7, after=None, anim="pop", follow=None):
    p = {"id": id_, "text": text, "color": color, "bold": True, "at": at, "size": size, "in": {"anim": anim}}
    if after:
        p["in"]["after"] = after
    else:
        p["in"]["t"] = t
    if follow:
        p["follow"] = follow
    return p


def _bar(id_, a, b, t, ticks, item="yellow_concrete", thick=0.1, bright=True):
    """A thin straight bar from a to b that draws itself from a over `ticks`."""
    dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    length = math.sqrt(dx * dx + dy * dy + dz * dz) or 0.001
    yaw = math.degrees(math.atan2(dx, dz))
    pitch = -math.degrees(math.atan2(dy, math.hypot(dx, dz)))
    return {"id": id_, "item": item, "bright": bright, "at": [round(x, 3) for x in a], "rot": [pitch, yaw, 0],
            "in": {"t": t, "anim": "none"},
            "keys": [{"t": 0, "scale": [thick, thick, 0.001], "offset": [0, -thick / 2, 0]},
                     {"t": max(1, ticks), "scale": [thick, thick, length], "offset": [dx / 2, dy / 2 - thick / 2, dz / 2]}]}


def gauge(v):
    """A glass tube that fills to a percentage, with the number on top."""
    at, h, val = v["at"], int(v.get("height", 4)), float(v["value"])
    t0, ticks = int(v.get("t", 0)), int(v.get("ticks", 30))
    setup = [f"fill ~{at[0]} ~{at[1]} ~{at[2]} ~{at[0]} ~{at[1] + h - 1} ~{at[2]} {v.get('tube', 'glass')}"]
    props = [{"id": v["id"] + "_fill", "item": v.get("fill", "yellow_concrete"), "bright": True, "at": _p(at, [0, 0.02, 0]),
              "scale": [0.8, max(0.02, h * min(1.0, val) - 0.04), 0.8], "in": {"t": t0, "anim": "grow", "ticks": ticks}},
             _label(v["id"] + "_label", v.get("label", f"{val * 100:.0f}%"), _p(at, [0, h + 0.4, 0]), 0, v.get("color", "yellow"),
                    v.get("label_size", 0.8), after=v["id"] + "_fill.landed")]
    return {"setup": setup, "props": props}


def loot_wall(v):
    """A wall of coloured blocks split by percentage (85% fish / 10% junk / 5% treasure), built row by row, labelled."""
    at, w, hgt = v["at"], int(v.get("width", 10)), int(v.get("height", 10))
    t0, every = int(v.get("t", 0)), int(v.get("every", 2))
    cats = v["parts"]   # [{"name", "pct", "block", "color"}]
    total = w * hgt
    cells, k = [], 0
    for c in cats:
        cnt = int(round(total * float(c["pct"]) / 100))
        cells += [c] * cnt
    cells = cells[:total] + [cats[-1]] * max(0, total - len(cells))
    props, labels, row_of = [], [], {}
    for i, c in enumerate(cells):
        x, y = i % w, i // w
        props.append({"id": f"{v['id']}_{i}", "item": c["block"], "size": 0.95,
                      "at": _p(at, [x - (w - 1) / 2, y, 0]), "in": {"t": t0 + y * every, "anim": "pop", "ticks": 5}})
        row_of[c["name"]] = y
    # labels beside the wall (screen left when filmed from the south), each at the middle of its section, never overlapping
    last_y = -99.0
    for c in cats:
        rows = [i_ // w for i_, q in enumerate(cells) if q is c]
        if not rows:
            continue
        mid = (min(rows) + max(rows) + 1) / 2 - 0.3
        y = max(mid, last_y + 0.9)
        last_y = y
        labels.append(_label(f"{v['id']}_l_{c['name']}", f"{c['pct']}% {c['name']}", _p(at, [(w - 1) / 2 + 0.8 + 0.25 * len(c["name"]), y, 0]),
                             t0 + max(rows) * every + 6, c.get("color", "white"), v.get("label_size", 0.6)))
    return {"props": props + labels}


def dice(v):
    """A real die (white, black pips, drawn by tools/die.py) that pops out, tumbles toward the camera with two bounces
    and lands showing "top" (1-6, default 6). "mark": "check"/"cross" pops a green tick or red cross over it as it lands;
    "result" pops above that. "block" swaps the die for a plain block."""
    at, t0 = v["at"], int(v.get("t", 0))
    d = v.get("toward", [0, 0, -3])
    size, fy = v.get("size", 0.9), v.get("face_yaw", 0)
    # extra turn that brings the wanted number to the top (proved by plans/showcase/die_test.json: at rest 6 is up,
    # 2 faces -z, 3 faces +x; pitch +90 brings 2 up, roll +90 brings 3 up)
    tp, tr = {6: (0, 0), 2: (90, 0), 1: (180, 0), 5: (-90, 0), 3: (0, 90), 4: (0, -90)}[int(v.get("top", 6))]
    keys, steps = [], 26
    for i in range(steps + 1):
        u = i / steps
        e = 1 - (1 - u) ** 2                                   # fast at first, slowing to a stop
        hop = abs(math.sin(math.pi * u * 2.2)) * (1 - u) * 1.6
        hop += 0.21 * size * min(1.0, (1 - u) * 5)             # corners clear the ground while it spins
        keys.append({"t": i, "offset": [d[0] * u, hop, d[2] * u], "rot": [(720 + tp) * e, (360 + fy) * e, tr * e]})
    die = {"id": v["id"] + "_die", "at": at, "in": {"t": t0, "anim": "pop", "ticks": 4}, "keys": keys, "sound": "block.stone.place"}
    if v.get("block"):
        die.update({"item": v["block"], "size": size})
    else:   # a player head wearing the die texture: twice the size makes a full cube; it turns about its own middle
        die.update({"item": "player_head", "size": size * 2, "pivot": [0, size / 2, 0],
                    "components": {"minecraft:profile": {"texture": "sceneengine:entity/die"}}})
    props = [die]
    events = [{"t": t0 + k, "cmd": f"playsound minecraft:block.bone_block.place block @a ~{at[0] + d[0] * k / steps:.2f} ~ ~{at[2] + d[2] * k / steps:.2f} 1.5 1.3"}
              for k in (12, 24)]   # the two bounces (where the hop touches down)
    y = size + 0.35
    if v.get("mark"):
        ok = v["mark"] == "check"
        props.append(_label(v["id"] + "_mark", "\u2714" if ok else "\u2718", _p(at, [d[0], y, d[2]]), t0 + steps - 1,
                            "green" if ok else "red", v.get("mark_size", 1.1)))
        events.append({"t": t0 + steps - 1, "cmd": f"playsound minecraft:{'entity.experience_orb.pickup' if ok else 'block.note_block.bass'} "
                                                   f"block @a ~{at[0] + d[0]:.2f} ~1 ~{at[2] + d[2]:.2f} 2 {1.2 if ok else 0.7}"})
        y += 1.0
    if v.get("result"):
        props.append(_label(v["id"] + "_res", v["result"], _p(at, [d[0], y, d[2]]), t0 + steps + 3, v.get("color", "green"), 0.8))
    return {"props": props, "events": events}


def dice_row(v):
    """Rolls landing one by one in a row, each marked with a tick or a cross, and a counter above that climbs with every
    tick: "rolls": [{"top": 5, "ok": true}, ...]. The counter shows the share of ticks out of all rolls ("75%")."""
    at, t0 = v["at"], int(v.get("t", 0))
    rolls, every, gap = v["rolls"], int(v.get("every", 12)), float(v.get("gap", 1.25))
    d = v.get("toward", [0, 0, -2.5])
    n = len(rolls)
    out = {"props": [], "events": []}
    steps, oks = [[t0, v.get("start_text", "0%")]], 0
    for j, r in enumerate(rolls):
        target = _p(at, [(j - (n - 1) / 2) * gap * v.get("dir", -1), 0, 0])
        one = dice({"id": f"{v['id']}_{j}", "at": [target[0] - d[0], target[1], target[2] - d[2]], "toward": d, "t": t0 + j * every,
                    "top": r.get("top", 6), "mark": "check" if r.get("ok", True) else "cross", "size": v.get("size", 0.9)})
        out["props"] += one["props"]
        out["events"] += one["events"]
        if r.get("ok", True):
            oks += 1
            steps.append([t0 + j * every + 25, v.get("format", "{}%").format(round(100 * oks / n))])
    c = counter({"id": v["id"] + "_count", "at": _p(at, [0, v.get("counter_y", 2.6), 0]), "steps": steps,
                 "color": v.get("color", "green"), "size": v.get("counter_size", 1.3)})
    out["props"] += c["props"]
    return out


def timer(v):
    """Seconds counting up (or down) in the air: "35.4 s". Optionally follows an entity.
    "ramp": true colours it green -> yellow -> gold -> red as it nears its end (a timer running out).
    "ease": "out" rolls fast then slows (a counter landing on its number)."""
    t0, ticks = int(v.get("t", 0)), int(v.get("ticks", 60))
    a, b = float(v.get("from", 0)), float(v["to"])
    fmt = v.get("format", "{:.1f} s")
    steps = []
    for k in range(0, ticks + 1, 2):
        u = k / ticks
        if v.get("ease") == "out":
            u = 1 - (1 - u) ** 3
        step = [t0 + k, fmt.format(a + (b - a) * u)]
        if v.get("ramp"):
            step.append("green" if u < 0.45 else "yellow" if u < 0.65 else "gold" if u < 0.85 else "red")
        steps.append(step)
    c = counter({"id": v["id"], "at": v["at"], "steps": steps, "color": v.get("color", "green"), "size": v.get("size", 0.8)})
    if v.get("follow"):
        for p in c["props"]:
            p["follow"] = v["follow"]
            p.pop("keys", None)
    return c


def price_tag(v):
    """A hanging tag with a number, swinging gently on a chain."""
    at, t0 = v["at"], int(v.get("t", 0))
    swing = [{"t": k, "rot": [0, 0, 8 * math.sin(k / 7) * math.exp(-k / 60)]} for k in range(0, 80, 2)]
    return {"props": [
        {"id": v["id"] + "_chain", "block": "iron_chain[axis=y]", "at": _p(at, [0, 0.55, 0]), "scale": [1, 0.8, 1], "in": {"t": t0, "anim": "pop"}},
        {"id": v["id"] + "_tag", "item": v.get("tag_block", "white_concrete"), "at": _p(at, [0, 0, 0]), "scale": [1.4, 0.55, 0.08],
         "pivot": [0, 0.55, 0], "in": {"t": t0, "anim": "pop"}, "keys": swing},
        {"id": v["id"] + "_text", "text": v["text"], "color": v.get("color", "dark_green"), "bold": True, "size": v.get("size", 0.45),
         "at": _p(at, [0, 0.12, -0.08]), "in": {"t": t0 + 4, "anim": "pop"}}]}


def ceiling(v):
    """A limit made physical: icons ripple out from a point until they form a flat ceiling."""
    at, rad, t0 = v["at"], int(v.get("radius", 8)), int(v.get("t", 0))
    speed, gap = float(v.get("speed", 1.5)), float(v.get("gap", 1.0))
    props = []
    n = int(rad / gap)
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            d = math.hypot(i, j)
            if d * gap > rad:
                continue
            props.append({"id": f"{v['id']}_{i}_{j}", "item": v.get("item", "barrier"), "size": v.get("size", 0.8),
                          "at": _p(at, [i * gap, 0, j * gap]), "in": {"t": t0 + int(d * speed), "anim": "pop", "ticks": 5}})
    if v.get("label"):
        props.append(_label(v["id"] + "_label", v["label"], _p(at, [0, 0.8, 0]), t0, v.get("color", "red"), v.get("label_size", 1.0)))
    return {"props": props}


def heatmap(v):
    """Paints the floor by distance from a point, ring by ring (light levels, spread, range): real blocks."""
    at, rad, t0, every = v["at"], int(v.get("radius", 10)), int(v.get("t", 0)), int(v.get("every", 2))
    cols = v.get("colors", ["yellow_concrete", "orange_concrete", "red_concrete", "magenta_concrete", "purple_concrete", "blue_concrete"])
    metric = v.get("metric", "manhattan")
    rings = {}
    for i in range(-rad, rad + 1):
        for j in range(-rad, rad + 1):
            d = abs(i) + abs(j) if metric == "manhattan" else int(round(math.hypot(i, j)))
            if d > rad:
                continue
            rings.setdefault(d, []).append((i, j))
    events = []
    for d, cells in sorted(rings.items()):
        blk = cols[min(len(cols) - 1, d * len(cols) // (rad + 1))]
        events.append({"t": t0 + d * every, "cmd": [f"setblock ~{at[0] + i} ~{at[1] - 1} ~{at[2] + j} {blk}" for i, j in cells]})
    return {"events": events}


def area(v):
    """A square outline on the ground drawing itself (a chunk, a spawn area), with its size and numbered spots."""
    at, size, t0 = v["at"], float(v.get("size", 16)), int(v.get("t", 0))
    y = at[1] + 0.06
    c = [[at[0], y, at[2]], [at[0] + size, y, at[2]], [at[0] + size, y, at[2] + size], [at[0], y, at[2] + size]]
    item = {"yellow": "yellow_concrete", "green": "lime_concrete", "red": "red_concrete", "aqua": "light_blue_concrete"}.get(v.get("color", "yellow"), "yellow_concrete")
    props = [_bar(f"{v['id']}_e{k}", c[k], c[(k + 1) % 4], t0 + k * 6, 8, item, 0.15) for k in range(4)]
    if v.get("label"):
        props.append(_label(v["id"] + "_w", v["label"], [at[0] + size / 2, y + 0.4, at[2] - 0.3], t0 + 8, v.get("color", "yellow"), 0.6))
        props.append(_label(v["id"] + "_h", v["label"], [at[0] - 0.3, y + 0.4, at[2] + size / 2], t0 + 14, v.get("color", "yellow"), 0.6))
    for k, spot in enumerate(v.get("spots", [])):
        props.append(_label(f"{v['id']}_s{k}", str(k + 1), [spot[0], y + 0.5, spot[1]], t0 + 26 + 4 * k, "white", 0.6))
    return {"props": props}


def path(v):
    """A route drawn on the ground segment by segment (the way to walk, a tunnel line), with an optional step count."""
    pts, t0, per = v["points"], int(v.get("t", 0)), int(v.get("ticks", 8))
    item = {"green": "lime_concrete", "yellow": "yellow_concrete", "aqua": "light_blue_concrete", "red": "red_concrete"}.get(v.get("color", "green"), "lime_concrete")
    props = [_bar(f"{v['id']}_{k}", [a[0], a[1] + 0.06, a[2]], [b[0], b[1] + 0.06, b[2]], t0 + k * per, per, item, v.get("thick", 0.14))
             for k, (a, b) in enumerate(zip(pts, pts[1:]))]
    if v.get("label"):
        e = pts[-1]
        props.append(_label(v["id"] + "_label", v["label"], [e[0], e[1] + 0.8, e[2]], t0 + per * (len(pts) - 1), v.get("color", "green"), 0.7))
    return {"props": props}


def dims_box(v):
    """A glowing wireframe box with its sizes ("5 WIDE", "4 TALL"), drawn edge by edge."""
    a, s_ = v["at"], v["size"]          # at = a bottom corner, size = [x, y, z]
    t0 = int(v.get("t", 0))
    x0, y0, z0 = a
    x1, y1, z1 = x0 + s_[0], y0 + s_[1], z0 + s_[2]
    corners = [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]
    edges = [(corners[k], corners[(k + 1) % 4]) for k in range(4)]
    edges += [((x, y1, z), (x2, y1, z2)) for (x, _, z), (x2, _, z2) in list(edges)]
    edges += [((x, y0, z), (x, y1, z)) for (x, _, z) in corners]
    item = {"aqua": "light_blue_concrete", "yellow": "yellow_concrete", "red": "red_concrete", "green": "lime_concrete"}.get(v.get("color", "aqua"), "light_blue_concrete")
    props = [_bar(f"{v['id']}_{k}", list(e[0]), list(e[1]), t0 + k * 2, 6, item, 0.07) for k, e in enumerate(edges)]
    if v.get("width_label"):
        props.append(_label(v["id"] + "_wl", v["width_label"], [(x0 + x1) / 2, y1 + 0.4, z0], t0 + 26, v.get("color", "aqua"), 0.55))
    if v.get("height_label"):
        props.append(_label(v["id"] + "_hl", v["height_label"], [x0 - 0.2, (y0 + y1) / 2, z0], t0 + 30, v.get("color", "aqua"), 0.55))
    return {"props": props}


def verdict(v):
    """A yes/no label over something: "WATER ✔" in green or "LAVA ✘" in red."""
    ok = v.get("ok", True)
    text = v["text"] + (" \u2714" if ok else " \u2718")
    return {"props": [_label(v["id"], text, v["at"], int(v.get("t", 0)), "green" if ok else "red", v.get("size", 0.7),
                             after=v.get("after"))]}


def xray(v):
    """An x-ray cutaway: the ground in a box disappears layer by layer from the top, leaving the ores floating."""
    a, b = v["from"], v["to"]
    t0, every = int(v.get("t", 0)), int(v.get("every", 3))
    keep = v.get("remove", ["#minecraft:base_stone_overworld", "dirt", "grass_block", "gravel", "coarse_dirt", "sand", "clay"])
    ys = range(int(max(a[1], b[1])), int(min(a[1], b[1])) - 1, -1)
    events = []
    for k, y in enumerate(ys):
        events.append({"t": t0 + k * every, "cmd": [f"fill ~{a[0]} ~{y} ~{a[2]} ~{b[0]} ~{y} ~{b[2]} air replace {blk}" for blk in keep]})
    return {"events": events}


def pyramid(v):
    """A pyramid (or any stepped stack) building itself layer by layer, blocks popping in a few ticks apart."""
    at, base, t0 = v["at"], int(v.get("base", 7)), int(v.get("t", 0))
    every, blk = int(v.get("every", 1)), v.get("block", "iron_block")
    props, k, layer = [], 0, 0
    size = base
    while size > 0:
        half = size // 2
        for i in range(-half, half + 1):
            for j in range(-half, half + 1):
                props.append({"id": f"{v['id']}_{layer}_{i}_{j}", "item": blk, "at": _p(at, [i, layer, j]),
                              "in": {"t": t0 + k * every, "anim": "pop", "ticks": 5}, "becomes": blk, "blend": "swap"})
                k += 1
        layer += 1
        size -= 2
    out = {"props": props}
    if v.get("counter"):
        steps = [[t0, "0"]] + [[t0 + i * every + 5, f"{i + 1:,}"] for i in range(0, k, max(1, k // 12))] + [[t0 + k * every + 5, f"{k:,}"]]
        out["props"] += counter({"id": v["id"] + "_n", "at": _p(at, [0, layer + 1.5, 0]), "steps": steps, "color": "yellow", "size": 1.2})["props"]
    return out


def crane(v):
    """A block lowered from the sky on a chain, then let go (or set down)."""
    at, t0, ticks = v["at"], int(v.get("t", 0)), int(v.get("ticks", 40))
    top = float(v.get("from_height", 10))
    stop = float(v.get("to_height", 1))
    down = [{"t": 0, "offset": [0, top - stop, 0]}, {"t": ticks, "offset": [0, 0, 0]}]
    props = [{"id": v["id"] + "_chain", "block": "iron_chain[axis=y]", "at": _p(at, [0, stop + 1, 0]), "scale": [1, 12, 1],
              "in": {"t": t0, "anim": "none"}, "keys": down},
             {"id": v["id"] + "_load", "item": v.get("block", "obsidian"), "size": v.get("size", 1.2), "at": _p(at, [0, stop, 0]),
              "in": {"t": t0, "anim": "none"}, "keys": down}]
    if v.get("release"):
        props[1]["out"] = {"t": t0 + ticks + int(v.get("hold", 10)), "anim": "drop"}
    return {"props": props}


def mystery(v):
    """A glowing "?" block alone in the dark: the thing the video will reveal."""
    at, t0 = v["at"], int(v.get("t", 0))
    return {"props": [
        {"id": v["id"] + "_block", "item": v.get("block", "crying_obsidian"), "size": v.get("size", 1.4), "at": at, "idle": "bob spin",
         "in": {"t": t0, "anim": "pop"}},
        _label(v["id"] + "_q", "?", _p(at, [0, v.get("size", 1.4) + 0.3, 0]), t0 + 6, v.get("color", "light_purple"), 1.4)],
        "events": [{"t": t0, "every": 3, "until": t0 + int(v.get("ticks", 100)),
                    "cmd": f"particle portal ~{at[0]} ~{at[1] + 0.8} ~{at[2]} 0.5 0.6 0.5 0.4 6 force"}]}


def void_stage(v):
    """A black room around a spot with one soft light: a stage for hero props (a reveal, a price, a single block)."""
    at, r, h = v["at"], int(v.get("size", 7)) // 2, int(v.get("height", 7))
    setup = [f"fill ~{at[0] - r} ~{at[1] - 1} ~{at[2] - r} ~{at[0] + r} ~{at[1] + h} ~{at[2] + r} {v.get('block', 'black_concrete')} hollow",
             f"fill ~{at[0] - r + 1} ~{at[1]} ~{at[2] - r + 1} ~{at[0] + r - 1} ~{at[1] + h - 1} ~{at[2] + r - 1} air",
             f"setblock ~{at[0]} ~{at[1] + h - 1} ~{at[2]} light[level={v.get('light', 9)}]"]
    if v.get("open_side"):   # leave the camera side open
        setup.append(f"fill ~{at[0] - r} ~{at[1]} ~{at[2] - r} ~{at[0] + r} ~{at[1] + h - 1} ~{at[2] - r} air")
    return {"setup": setup}


def showcase(v):
    """A museum display: red carpet, a glass case on a gold stand, the item spinning inside, sparkles."""
    at, t0 = v["at"], int(v.get("t", 0))
    x, y, z = at
    setup = [f"fill ~{x} ~{y - 1} ~{z - 4} ~{x} ~{y - 1} ~{z - 1} red_wool",
             f"setblock ~{x} ~{y} ~{z} gold_block",
             f"fill ~{x} ~{y + 1} ~{z} ~{x} ~{y + 2} ~{z} glass"]
    props = [{"id": v["id"] + "_item", "item": v["item"], "size": v.get("size", 0.9), "at": [x, y + 1.15, z], "idle": "spin",
              "glint": v.get("glint", False), "in": {"t": t0, "anim": "pop"}}]
    events = [{"t": t0, "every": 4, "until": t0 + int(v.get("ticks", 120)), "cmd": f"particle wax_on ~{x} ~{y + 1.6} ~{z} 0.4 0.5 0.4 0 2 force"}]
    return {"setup": setup, "props": props, "events": events}


def sweep(v):
    """A sequenced wave round a ring of mobs (from a "ring" visual): each flashes red in turn (and dies, if "kill")."""
    n, t0, every = int(v["n"]), int(v.get("t", 0)), int(v.get("every", 1))
    dmg = 1000 if v.get("kill") else 0.01
    return {"events": [{"t": t0 + i * every, "cmd": f"damage @e[tag={v['ring']}_{i},limit=1] {dmg} minecraft:generic"} for i in range(n)]}


def glow(v):
    """Outline an entity through walls (the game's own glowing effect): shows a hitbox, a hidden mob, the target."""
    return {"events": [{"t": int(v.get("t", 0)), "cmd": f"effect give {v.get('target', '@e[type=zombie]')} glowing {int(v.get('seconds', 10))} 0 true"}]}


def bossbar(v):
    """The game's boss bar (shows in first-person exports with the HUD)."""
    i = v["id"]
    t0 = int(v.get("t", 0))
    ev = [{"t": t0, "cmd": [f'bossbar add sceneengine:{i} "{v.get("name", "")}"', f"bossbar set sceneengine:{i} color {v.get('color', 'pink')}",
                            f"bossbar set sceneengine:{i} max 100", f"bossbar set sceneengine:{i} value {int(v.get('value', 100))}",
                            f"bossbar set sceneengine:{i} players @a"]}]
    for t, val in v.get("changes", []):
        ev.append({"t": int(t), "cmd": f"bossbar set sceneengine:{i} value {int(val)}"})
    return {"events": ev}


def stat(v):
    """Numbers floating over an entity and riding with it ("15 m/s", "Y {y}" = its live height)."""
    return {"props": [_label(v["id"], v["text"], v.get("offset", [0, 2.4, 0]), int(v.get("t", 0)), v.get("color", "yellow"),
                             v.get("size", 0.6), follow=v.get("target", "player"))]}


TYPES.update({"gauge": gauge, "loot_wall": loot_wall, "dice": dice, "dice_row": dice_row, "timer": timer, "price_tag": price_tag, "ceiling": ceiling,
              "heatmap": heatmap, "area": area, "path": path, "dims_box": dims_box, "verdict": verdict, "xray": xray,
              "pyramid": pyramid, "crane": crane, "mystery": mystery, "void_stage": void_stage, "showcase": showcase,
              "sweep": sweep, "glow": glow, "bossbar": bossbar, "stat": stat})


# ------------------------------------------------------------------ new devices
def wheel(v):
    """A probability wheel on the ground: coloured slices by percentage; a pointer spins, slows and stops on the result."""
    at, R, t0 = v["at"], int(v.get("radius", 7)), int(v.get("t", 0))
    parts = v["parts"]          # [{"name", "pct", "block", "color"}]
    total = sum(float(p_["pct"]) for p_ in parts)
    bounds, acc = [], 0.0
    for p_ in parts:
        a0 = acc / total * 360
        acc += float(p_["pct"])
        bounds.append((a0, acc / total * 360, p_))
    setup = []
    for i in range(-R, R + 1):
        for j in range(-R, R + 1):
            if i * i + j * j > R * R:
                continue
            ang = (math.degrees(math.atan2(i, j)) + 360) % 360
            blk = next((b[2]["block"] for b in bounds if b[0] <= ang < b[1]), parts[-1]["block"])
            setup.append(f"setblock ~{at[0] + i} ~{at[1] - 1} ~{at[2] + j} {blk}")
    res = v.get("result", parts[-1]["name"])
    target = next(((b[0] + b[1]) / 2 for b in bounds if b[2]["name"] == res), 0)
    spins, ticks = int(v.get("spins", 3)), int(v.get("ticks", 60))
    final = 360 * spins + target
    # the pointer is a big flat arrow lying on the wheel, spinning round its own centre (a pivot off-centre makes the
    # game glide its position in a straight line across the hub during a fast spin)
    # an item whose picture points to its top-right corner (arrow, spectral_arrow) lies flat pointing 225 degrees round
    # from +z at yaw 0 (checked on plans/showcase/pointer_test.json), so yaw = target + 135
    keys = [{"t": k, "rot": [-90, final * (1 - (1 - k / ticks) ** 3) + 135, 0]} for k in range(0, ticks + 1, 1)]
    props = [{"id": v["id"] + "_ptr", "item": v.get("pointer", "arrow"), "at": _p(at, [0, 0.08, 0]), "size": v.get("pointer_size", R * 1.1),
              "in": {"t": t0, "anim": "none"}, "keys": keys},
             {"id": v["id"] + "_hub", "item": "gold_block", "size": 0.5, "at": _p(at, [0, 0.05, 0]), "in": {"t": t0, "anim": "pop"}},
             _label(v["id"] + "_res", res, _p(at, v.get("result_at", [0, 2.2, 0])), t0 + ticks + 4, next((b[2].get("color", "yellow") for b in bounds if b[2]["name"] == res), "yellow"), 1.0)]
    return {"setup": setup, "props": props}


def hourglass(v):
    """An hourglass: the top empties while the bottom fills (time passing)."""
    at, t0, ticks = v["at"], int(v.get("t", 0)), int(v.get("ticks", 80))
    x, y, z = at
    setup = [f"fill ~{x - 1} ~{y} ~{z - 1} ~{x + 1} ~{y + 1} ~{z + 1} glass hollow", f"fill ~{x - 1} ~{y + 3} ~{z - 1} ~{x + 1} ~{y + 4} ~{z + 1} glass hollow",
             f"setblock ~{x} ~{y + 2} ~{z} glass_pane", f"fill ~{x - 1} ~{y - 1} ~{z - 1} ~{x + 1} ~{y - 1} ~{z + 1} dark_oak_planks",
             f"fill ~{x - 1} ~{y + 5} ~{z - 1} ~{x + 1} ~{y + 5} ~{z + 1} dark_oak_planks"]
    sand = v.get("sand", "sand")
    props = [{"id": v["id"] + "_top", "item": sand, "at": [x, y + 3.02, z], "scale": [0.95, 1.9, 0.95], "in": {"t": t0, "anim": "none"},
              "keys": [{"t": 0, "scale": [0.95, 1.9, 0.95]}, {"t": ticks, "scale": [0.95, 0.01, 0.95]}]},
             {"id": v["id"] + "_bot", "item": sand, "at": [x, y + 0.02, z], "scale": [0.95, 1.9, 0.95], "in": {"t": t0, "anim": "grow", "ticks": ticks}},
             {"id": v["id"] + "_stream", "item": sand, "at": [x, y + 0.5, z], "scale": [0.08, 2.6, 0.08], "in": {"t": t0, "anim": "none"},
              "out": {"t": t0 + ticks, "anim": "none"}}]
    return {"setup": setup, "props": props}


def dial(v):
    """A speedometer-style dial: the needle swings from 0 to the value and settles with a wobble."""
    at, t0 = v["at"], int(v.get("t", 0))
    frac = max(0.0, min(1.0, float(v["value"]) / float(v.get("max", 100))))
    R = float(v.get("radius", 2.5))
    setup = []
    for i in range(-int(R) - 1, int(R) + 2):
        for j in range(0, int(R) + 2):
            if i * i + j * j <= R * R:
                ang = math.degrees(math.atan2(-i, j))            # -90 (left) .. 90 (right)
                blk = "lime_concrete" if ang < -30 else ("yellow_concrete" if ang < 30 else "red_concrete")
                setup.append(f"setblock ~{at[0] + i} ~{at[1] + j} ~{at[2]} {blk}")
    target = -90 + 180 * frac
    keys = []
    for k in range(0, 41, 2):
        u = k / 40
        c, w = 2.2, u - 1
        e = 1 + (c + 1) * w ** 3 + c * w ** 2
        keys.append({"t": k, "rot": [0, 0, -90 + (target + 90) * e]})
    props = [{"id": v["id"] + "_needle", "item": "black_concrete", "at": _p(at, [0.5, 0, -0.6]), "scale": [0.18, R * 0.9, 0.12],
              "pivot": [0, 0, 0], "in": {"t": t0, "anim": "none"}, "keys": keys},
             _label(v["id"] + "_val", v.get("label", str(v["value"])), _p(at, [0.5, R + 1.2, -0.6]), t0 + 40, v.get("color", "white"), 0.9)]
    return {"setup": setup, "props": props}


def tally(v):
    """Tally marks popping in, in fives (the fifth across)."""
    at, n, t0, every = v["at"], int(v["n"]), int(v.get("t", 0)), int(v.get("every", 6))
    props = []
    for i in range(n):
        g, k = divmod(i, 5)
        x = at[0] - g * 2.2 - k * 0.35
        if k < 4:
            pr = {"at": [x, at[1], at[2]], "rot": [0, 0, 0]}
        else:
            pr = {"at": [at[0] - g * 2.2 - 0.55, at[1] + 0.1, at[2] - 0.05], "rot": [0, 0, 62]}
        props.append({"id": f"{v['id']}_{i}", "item": v.get("block", "white_concrete"), "scale": [0.12, 1.2, 0.12],
                      "in": {"t": t0 + i * every, "anim": "pop", "ticks": 4}, "sound": "block.wood.place", **pr})
    return {"props": props}


def countdown(v):
    """3, 2, 1 (and a last word) popping big in the world, one per second."""
    words = v.get("words", ["3", "2", "1", "GO!"])
    t0, gap = int(v.get("t", 0)), int(v.get("every", 20))
    steps = [[t0 + i * gap, w] for i, w in enumerate(words)]
    c = counter({"id": v["id"], "at": v["at"], "steps": steps, "color": v.get("color", "red"), "size": v.get("size", 2.0)})
    c["props"][-1]["out"] = {"t": t0 + len(words) * gap, "anim": "pop"}
    return c


def ruler(v):
    """A vertical scale with ticks and numbers beside a shaft or a cliff (Y levels, heights)."""
    at, top, bottom = v["at"], int(v["top"]), int(v["bottom"])
    step, t0 = int(v.get("step", 5)), int(v.get("t", 0))
    props = [_bar(v["id"] + "_line", [at[0], top, at[2]], [at[0], bottom, at[2]], t0, 16, "white_concrete", 0.12)]
    for k, yv in enumerate(range(top, bottom - 1, -step)):
        props.append(_bar(f"{v['id']}_t{k}", [at[0], yv, at[2]], [at[0] + 0.5, yv, at[2]], t0 + 4 + k * 2, 3, "white_concrete", 0.1))
        props.append(_label(f"{v['id']}_n{k}", v.get("prefix", "Y ") + str(yv + int(v.get("y_offset", 0))), [at[0] + 1.3, yv - 0.15, at[2]],
                            t0 + 6 + k * 2, v.get("color", "yellow"), 0.45))
    return {"props": props}


def ripple_rings(v):
    """Rings spreading out from a point, wave after wave (a sound, a vibration, a range)."""
    at, R, t0 = v["at"], float(v.get("radius", 8)), int(v.get("t", 0))
    waves, gap, grow = int(v.get("waves", 3)), int(v.get("gap", 12)), int(v.get("ticks", 20))
    rgb = v.get("rgb", [0.2, 0.9, 1.0])
    ev = []
    for w in range(waves):
        for k in range(0, grow, 2):
            r = 0.5 + (R - 0.5) * k / grow
            ev.append({"t": t0 + w * gap + k, "cmd": f"!ring {at[0]} {at[1] + 0.1} {at[2]} {r:.2f} 1 {rgb[0]} {rgb[1]} {rgb[2]}"})
    return {"events": ev}


def sphere(v):
    """A sphere outline of particles growing to a radius (explosion power, a mob's range, a spawn sphere)."""
    at, R, t0, ticks = v["at"], float(v.get("radius", 4)), int(v.get("t", 0)), int(v.get("ticks", 16))
    rgb = v.get("rgb", [1.0, 0.4, 0.1])
    ev = []
    for k in range(0, ticks + int(v.get("hold", 20)), 2):
        r = R * min(1.0, k / ticks)
        pts = []
        n_lat = 7
        for a in range(1, n_lat):
            th = math.pi * a / n_lat
            n = max(6, int(24 * math.sin(th)))
            for b in range(n):
                ph = 2 * math.pi * b / n
                pts.append((at[0] + r * math.sin(th) * math.cos(ph), at[1] + r * math.cos(th), at[2] + r * math.sin(th) * math.sin(ph)))
        ev.append({"t": t0 + k, "cmd": [f"particle dust{{color:[{rgb[0]},{rgb[1]},{rgb[2]}],scale:0.9}} ~{x:.2f} ~{y:.2f} ~{z:.2f} 0 0 0 0 1 force"
                                        for x, y, z in pts]})
    return {"events": ev}


def marker(v):
    """A bouncing "you are here" arrow over a spot."""
    return {"props": [{"id": v["id"], "text": v.get("symbol", "\u25bc"), "color": v.get("color", "red"), "bold": True,
                       "size": v.get("size", 1.2), "at": v["at"], "idle": "bob", "in": {"t": int(v.get("t", 0)), "anim": "pop"}}]
            + ([_label(v["id"] + "_l", v["label"], _p(v["at"], [0, 0.9, 0]), int(v.get("t", 0)) + 4, v.get("color", "red"), 0.6)] if v.get("label") else [])}


def versus(v):
    """Two sides on a split floor with their names and a big VS between them."""
    at, w, t0 = v["at"], int(v.get("width", 5)), int(v.get("t", 0))
    x, y, z = at
    setup = [f"fill ~{x - w} ~{y - 1} ~{z - w} ~{x - 1} ~{y - 1} ~{z + w} {v.get('left_floor', 'red_concrete')}",
             f"fill ~{x + 1} ~{y - 1} ~{z - w} ~{x + w} ~{y - 1} ~{z + w} {v.get('right_floor', 'blue_concrete')}",
             f"fill ~{x} ~{y - 1} ~{z - w} ~{x} ~{y - 1} ~{z + w} white_concrete"]
    props = [_label(v["id"] + "_vs", "VS", [x, y + 2.5, z], t0 + 10, "yellow", 1.6),
             _label(v["id"] + "_l", v["left"], [x + w / 2 + 0.5, y + 3.6, z], t0, "red", 0.8),
             _label(v["id"] + "_r", v["right"], [x - w / 2 - 0.5, y + 3.6, z], t0 + 5, "aqua", 0.8)]
    return {"setup": setup, "props": props}


def inventory_floor(v):
    """The inventory as a giant floor to stand in: 3 rows + the hotbar, slots numbered if asked."""
    at, cs = v["at"], int(v.get("cell", 2))
    x0, y, z0 = at
    setup, props = [], []
    rows = [(r, z0 + r * (cs + 1)) for r in range(3)] + [(3, z0 + 3 * (cs + 1) + 1)]
    setup.append(f"fill ~{x0 - 1} ~{y - 1} ~{z0 - 1} ~{x0 + 9 * (cs + 1)} ~{y - 1} ~{rows[-1][1] + cs} light_gray_concrete")
    for r, zz in rows:
        for c in range(9):
            xx = x0 + c * (cs + 1)
            setup.append(f"fill ~{xx} ~{y - 1} ~{zz} ~{xx + cs - 1} ~{y - 1} ~{zz + cs - 1} gray_concrete")
    for k, item in enumerate(v.get("items", [])):     # [[slot index 0-35, "item"], ...]
        slot, it = item
        r, c = (3, slot) if slot < 9 else ((slot - 9) // 9, (slot - 9) % 9)
        zz = dict(rows)[r]
        props.append({"id": f"{v['id']}_{k}", "item": it, "size": cs * 0.8, "rot": [-90, 0, 0],
                      "at": [x0 + c * (cs + 1) + cs / 2, y + 0.05, zz + cs / 2], "in": {"t": int(v.get("t", 0)) + 3 * k, "anim": "pop"}})
    return {"setup": setup, "props": props}


def burst(v):
    """Items bursting out of a point and scattering on the ground (loot, a chest exploding)."""
    import random
    rnd = random.Random(v.get("seed", 3))
    at, n, t0 = v["at"], int(v.get("n", 16)), int(v.get("t", 0))
    items = v.get("items", ["diamond", "emerald", "gold_ingot"])
    props = []
    for i in range(n):
        a = rnd.uniform(0, 2 * math.pi)
        dist = rnd.uniform(1.0, float(v.get("radius", 3.5)))
        up = rnd.uniform(1.2, 2.4)
        T = 16
        keys = []
        for k in range(0, T + 1, 2):
            u = k / T
            keys.append({"t": k, "offset": [math.sin(a) * dist * u, up * 4 * u * (1 - u), math.cos(a) * dist * u], "rot": [0, 360 * u * 2, 0]})
        props.append({"id": f"{v['id']}_{i}", "item": items[i % len(items)], "size": v.get("size", 0.6), "at": at,
                      "in": {"t": t0, "anim": "none"}, "keys": keys})
    return {"props": props, "events": [{"t": t0, "cmd": [f"particle poof ~{at[0]} ~{at[1] + 0.5} ~{at[2]} 0.3 0.3 0.3 0.05 20 force",
                                                          f"playsound minecraft:entity.item.pickup block @a ~{at[0]} ~{at[1]} ~{at[2]} 1 0.8"]}]}


TYPES.update({"wheel": wheel, "hourglass": hourglass, "dial": dial, "tally": tally, "countdown": countdown, "ruler": ruler,
              "ripple_rings": ripple_rings, "sphere": sphere, "marker": marker, "versus": versus,
              "inventory_floor": inventory_floor, "burst": burst})


# ------------------------------------------------------------------ effects from studying the best explainers (11-28)
def _who(target):
    """A command selector for the player or a person (mannequin) by id."""
    return "@p" if target in (None, "player") else f"@e[tag={target},limit=1]"


MOB_HEADS = ["zombie_head", "creeper_head", "skeleton_skull", "piglin_head", "wither_skeleton_skull", "dragon_head", "player_head"]


def head_swap(v):
    """The character's head flicks through mob heads, fast at first and slowing like a slot machine, then lands on
    "final" with a ding and sparks ("particle"; keep it small: a close-up camera makes particles huge). Pair it with a camera pushing in: the hook of a "rarest head" video."""
    t0, n, every = int(v.get("t", 0)), int(v.get("n", 16)), float(v.get("every", 2))
    heads = v.get("heads", MOB_HEADS)
    who = _who(v.get("target"))
    rnd = random.Random(v.get("seed", 3))
    events, t, prev = [], float(t0), None
    for k in range(n):
        h = rnd.choice([x for x in heads if x != prev])
        prev = h
        events.append({"t": int(round(t)), "cmd": [f"item replace entity {who} armor.head with minecraft:{h}",
                                                   f"playsound minecraft:block.note_block.hat player @a ~ ~ ~ 1.2 {1.4 + 0.3 * (k % 2)}"]})
        t += every * (1 + 3.0 * (k / n) ** 3)            # slows down towards the end
    end = int(round(t))
    events.append({"t": end, "cmd": [f"item replace entity {who} armor.head with minecraft:{v.get('final', 'wither_skeleton_skull')}",
                                     "playsound minecraft:block.note_block.pling player @a ~ ~ ~ 3 1.5",
                                     "playsound minecraft:entity.player.levelup player @a ~ ~ ~ 1.5 1.4",
                                     f"execute at {who} run particle {v.get('particle', 'electric_spark')} ~ ~1.9 ~ 0.35 0.3 0.35 0.25 18 force"]})
    events.append({"t": end, "cmd": "!mark", "id": v.get("id", "hs") + ".done"})
    return {"events": events}


def trail_point(v, u):
    """Where the number trail is at u (0 = start, 1 = top): a rising curl. Cameras can follow it with this."""
    at, H, R, turns = v["at"], float(v.get("height", 60)), float(v.get("radius", 4)), float(v.get("turns", 0.6))
    a = 2 * math.pi * turns * u
    return [at[0] + R * math.sin(a), at[1] + 1.2 + H * u ** 1.1, at[2] + R * (1 - math.cos(a))]


def trail_tip(v, t):
    """How far up the number trail has got at tick t (0..1): for a camera chasing its tip."""
    t0, n, per, ease = int(v.get("t", 0)), int(v.get("n", 50)), float(v.get("per_tick", 1.0)), float(v.get("ease", 1.0))
    dur = (n - 1) / per
    return max(0.0, min(1.0, (t - t0) / dur)) ** (1 / ease)


def number_trail(v):
    """A chain of digits ("0 0 0 0 ...") shooting up into the sky along a curl, one digit after another: odds too big
    to say. "ease" below 1 starts slow (the first digits climb out of the start point) and speeds up. trail_point() and
    trail_tip() give its path and progress so a camera can chase the tip."""
    t0, n, per, ease = int(v.get("t", 0)), int(v.get("n", 50)), float(v.get("per_tick", 1.0)), float(v.get("ease", 1.0))
    text, size = str(v.get("text", "0")), float(v.get("size", 1.8))
    dur = (n - 1) / per
    props, ev = [], []
    for i in range(n):
        u = i / max(1, n - 1)
        t = t0 + int(round(dur * u ** ease))
        ch = text[i % len(text)]
        props.append({"id": f"{v['id']}_{i}", "text": ch, "color": v.get("color", "white"), "bold": True, "size": size,
                      "at": [round(c, 3) for c in trail_point(v, u)], "in": {"t": t, "anim": "pop", "ticks": 4}})
        if i % 3 == 0:
            ev.append({"t": t, "cmd": f"playsound minecraft:block.note_block.bit block @a ~ ~ ~ 0.6 {min(2.0, 0.6 + 1.4 * i / n):.2f}"})
    return {"props": props, "events": ev}


DIE_TURNS = {6: (0, 0), 2: (90, 0), 1: (180, 0), 5: (-90, 0), 3: (0, 90), 4: (0, -90)}


def dice_pile(v):
    """Hundreds of dice raining onto a heap that grows (each lands on top of its column, tumbling as it falls)."""
    at, n, t0, ticks = v["at"], int(v.get("n", 120)), int(v.get("t", 0)), int(v.get("ticks", 60))
    size, r, h = float(v.get("size", 0.6)), float(v.get("radius", 2.2)), float(v.get("height", 9))
    rnd = random.Random(v.get("seed", 7))
    step = size * 1.02
    cells = [(i * step, k * step) for i in range(-12, 13) for k in range(-12, 13) if (i * step) ** 2 + (k * step) ** 2 <= r * r]
    height = {c: 0 for c in cells}
    props, comp = [], {"minecraft:profile": {"texture": "sceneengine:entity/die"}}
    for j in range(n):
        c = min(rnd.sample(cells, 4), key=lambda q: height[q] + 0.9 * math.hypot(*q) / step)   # a heap: low and central first
        y = height[c] * size
        height[c] += 1
        tp, tr = DIE_TURNS[rnd.randint(1, 6)]
        fy = rnd.uniform(-25, 25)
        final = [tp, fy, tr]
        start = [tp + rnd.choice([-1, 1]) * rnd.uniform(200, 400), fy + rnd.uniform(-180, 180), tr + rnd.uniform(-120, 120)]
        fall = 7          # a "drop" of 12 ticks falls for 7
        keys = [{"t": i, "rot": [round(start[a] + (final[a] - start[a]) * (i / fall), 1) for a in range(3)]} for i in range(fall + 1)]
        p = {"id": f"{v['id']}_{j}", "item": "player_head", "components": comp, "size": size * 2, "pivot": [0, size / 2, 0],
             "at": _p(at, [c[0] + rnd.uniform(-0.04, 0.04), y, c[1] + rnd.uniform(-0.04, 0.04)]),
             "in": {"t": t0 + int(ticks * (j / n) ** 0.8), "anim": "drop", "height": h, "ticks": 12}, "keys": keys}
        if j % 4 == 0:
            p["sound"] = "block.bone_block.place"
        props.append(p)
    return {"props": props}


def tooltip(v):
    """An item's hover tooltip floating in the air, like the game's own: a title, grey lines, and a durability bar that
    can drain ("drain": {"t", "to", "ticks"}). Lines: [["Unbreaking III", "gray"], ...].
    "size" 0.2 (default) is about 2.6 blocks wide: it fills a vertical Short's width from about 4 blocks away; 0.3 needs
    about 6 blocks. Too big for the shot and it runs off the sides. A wide 16:9 frame is about 3x wider at the same
    distance (fov is vertical): there it fills about a third of the width from 4 blocks, so go closer or bigger."""
    at, t0 = v["at"], int(v.get("t", 0))
    title, tcol = v.get("title", "Diamond Pickaxe"), v.get("title_color", "aqua")
    lines = v.get("lines", [])
    dur = v.get("durability")            # [now, max]
    seg = int(v.get("bar", 14))

    def rich(cur):
        comps = [{"text": title, "color": tcol}]
        for txt, col in lines:
            comps.append({"text": "\n" + txt, "color": col})
        if dur:
            mx = dur[1]
            comps.append({"text": f"\nDurability: {cur} / {mx}", "color": "white"})
            full = max(0, min(seg, round(seg * cur / mx)))
            colr = "green" if cur > mx * 0.5 else "yellow" if cur > mx * 0.2 else "red"
            comps.append({"text": "\n" + "\u2588" * full, "color": colr})
            comps.append({"text": "\u2588" * (seg - full), "color": "dark_gray"})
        return [""] + comps

    base = {"background": v.get("background", "#F0100010"), "size": v.get("size", 0.2), "at": at}
    steps = [(t0, dur[0] if dur else 0)]
    dr = v.get("drain")
    if dur and dr:
        a, b, tk = dur[0], int(dr["to"]), int(dr.get("ticks", 40))
        for k in list(range(1, tk, 2)) + [tk]:      # ends exactly on "to"
            steps.append((int(dr["t"]) + k, round(a + (b - a) * k / tk)))
    props = []
    for k, (t, cur) in enumerate(steps):
        p = dict(base, id=f"{v['id']}_{k}", rich=rich(cur), **{"in": {"t": t, "anim": "pop" if k == 0 else "none"}})
        if k + 1 < len(steps):
            p["out"] = {"t": steps[k + 1][0], "anim": "none"}
        props.append(p)
    return {"props": props}


GRID_BLOCKS = [f"{c}_{k}" for c in ["white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray", "light_gray", "cyan",
                                    "purple", "blue", "brown", "green", "red", "black"]
               for k in ["wool", "concrete", "terracotta", "glazed_terracotta", "concrete_powder"]] + \
              ["diamond_ore", "gold_ore", "emerald_ore", "redstone_ore", "lapis_ore", "coal_ore", "iron_ore", "copper_ore",
               "oak_planks", "spruce_planks", "birch_planks", "cherry_planks", "crimson_planks", "warped_planks", "bamboo_planks",
               "mossy_cobblestone", "bricks", "prismarine", "purpur_block", "end_stone", "netherrack", "glowstone", "sea_lantern",
               "honeycomb_block", "slime_block", "sculk", "amethyst_block", "tnt", "bookshelf", "crafting_table", "pumpkin",
               "melon", "hay_block", "gold_block", "diamond_block", "emerald_block", "lapis_block", "redstone_block", "obsidian"]


def block_grid(v):
    """A big square of different blocks that pops in from the middle out and turns slowly as one piece ("over 900
    possible blocks"). side x side blocks; "spin" degrees per tick."""
    at, side, t0 = v["at"], int(v.get("side", 15)), int(v.get("t", 0))
    gap, size, spin = float(v.get("gap", 1.0)), float(v.get("size", 0.9)), float(v.get("spin", 1.5))
    until = int(v.get("until", 200))
    rnd = random.Random(v.get("seed", 5))
    blocks = v.get("blocks", GRID_BLOCKS)
    props = []
    for i in range(side):
        for k in range(side):
            dx, dz = (i - (side - 1) / 2) * gap, (k - (side - 1) / 2) * gap
            appear = t0 + int(math.hypot(dx, dz) / gap * float(v.get("wave", 1.5)))
            props.append({"id": f"{v['id']}_{i}_{k}", "item": rnd.choice(blocks), "size": size, "at": _p(at, [dx, 0, dz]),
                          "pivot": [-dx, size / 2, -dz], "in": {"t": appear, "anim": "pop", "ticks": 5},
                          "keys": [{"t": u, "rot": [0, round(spin * (appear - t0 + u), 2), 0]} for u in range(0, until - appear + 1, 2)]})
    return {"props": props}


TYPES.update({"head_swap": head_swap, "number_trail": number_trail, "dice_pile": dice_pile, "tooltip": tooltip,
              "block_grid": block_grid})


def _merge(a, b):
    out = dict(a)
    for k, v in b.items():
        if k == "rules":
            out.setdefault("rules", {}).update(v)
        else:
            out[k] = out.get(k, []) + v
    return out


def expand(plan):
    """Returns a copy of the plan with choreo sugar, camera "move"s (tools/moves.py), and "visuals" expanded."""
    import copy
    import choreo
    import moves
    plan = choreo.expand_plan(plan)
    plan = moves.expand_cameras(copy.deepcopy(plan))
    vis = plan.get("visuals")
    if not vis:
        return plan
    out = dict(plan)
    acc = {}
    for v in vis:
        if v.get("type") not in TYPES:
            raise SystemExit(f'unknown visual type "{v.get("type")}" (known: {", ".join(TYPES)})')
        if "id" not in v:
            raise SystemExit(f"every visual needs an id: {v}")
        acc = _merge(acc, TYPES[v["type"]](v))
    out["setup"] = plan.get("setup", []) + acc.get("setup", [])
    out["props"] = plan.get("props", []) + acc.get("props", [])
    out["events"] = plan.get("events", []) + acc.get("events", [])
    if acc.get("rules"):
        out["rules"] = {**acc["rules"], **plan.get("rules", {})}
    if acc.get("slow"):   # visuals that summon hundreds of props in one tick ask for a slowed window (tools/kit.py rig)
        # overlapping windows become one, at the slowest rate any of them asked for
        win = []
        for w in sorted(plan.get("slow", []) + acc["slow"], key=lambda w: w["from"]):
            if win and w["from"] <= win[-1]["to"] + 1:
                win[-1]["to"] = max(win[-1]["to"], w["to"])
                win[-1]["rate"] = min(win[-1].get("rate", 4), w.get("rate", 4))
            else:
                win.append(dict(w))
        out["slow"] = win
    out.pop("visuals")
    return out


def needs_expand(plan):
    import choreo
    return choreo.needs_expand(plan)


# block props that move like real things: rig, score_bar, block_clock, slot_board, pole (tools/kit.py)
from kit import KIT_TYPES  # noqa: E402
from choreo import CHOREO_TYPES  # noqa: E402
TYPES.update(KIT_TYPES)
TYPES.update(CHOREO_TYPES)
