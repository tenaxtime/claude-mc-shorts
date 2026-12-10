#!/usr/bin/env python3
"""Basic sanity checks ("QA") on what the pipeline made, so obviously broken output is caught without watching it.

  python3 tools/qa.py out/<scene> [more ...]   a recorded scene: log.json (+ plan.json) and every camera video
  python3 tools/qa.py video.mp4                one video: size, black / flat / flickering picture, smoothness, fast camera
  python3 tools/qa.py edit.json                the finished edit: its video, the voice timing, shot lengths, loudness
      --json     print the reports as JSON         --strict   exit 1 if anything FAILs (otherwise always exit 0)

What it looks for
  in log.json (every logged entity and the player; standard library only):
    teleport    a one-tick jump no real movement explains                                      FAIL
    too_fast    sustained speed above 12 blocks/s (sprint-jumping is ~7)                       WARN
    jitter      "bugging": going back and forth in place, or on-ground flickering             WARN (FAIL if long)
    fast_turn   the player's view turns more than 45 degrees in one tick (pov shots whip)      WARN
    fell        well below the stage floor for a while (fell through the floor / off the set) WARN
    drift       the recording ran unevenly (slow or fast motion in the replay)                WARN
    gone, died  an entity vanished / the player died before the scene ended                    INFO
  in every video:
    size (FAIL wrong shape, WARN wrong resolution), black (FAIL), flat single-colour picture, flicker, a too-fast
    camera, too short, plus the smoothness check's frozen frames / backward steps / lurches (tools/check_smooth.py)
  in the finished edit: the voice is cut off or starts late, long pauses, flash cuts and long shots, loudness.

Every line says where (player, creeper#1, camera hook, edit), when (seconds; for log.json: scene seconds = tick / 20,
with the tick) and a concrete fix. FAIL = a viewer will see something broken; WARN = probably wrong, look at those
seconds; INFO = for your information. QA never stops the pipeline and never raises: a check that can't run becomes an
INFO line. scene.py and edit.py print the report and write it to out/<scene>/qa.json and <out>_qa.json.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":   # run under the engine's own Python (pyenv/: numpy), made by `scene.py setup`
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import _pyenv
    _pyenv.reexec()

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import formats  # noqa: E402  (standard library only)

# ---------------------------------------------------------------- thresholds (blocks and ticks; 20 ticks = 1 s)
TPS = 20
# teleport: one tick's move bigger than any real movement. Walking is 0.22 blocks/tick, sprinting 0.28, sprint-jumping
# ~0.36 (0.5-0.6 on the jump tick), a creeper's explosion knocks back at most ~1 block/tick, a jump goes up 0.42, a fall
# tops out at 3.92 down. The step must also differ sharply from the steps around it (steady fast flight isn't a jump).
TP_H = 2.0              # horizontal blocks in one tick
TP_UP = 1.5             # blocks up in one tick
TP_DOWN = 4.0           # blocks down in one tick
TP_NEAR = 5             # ticks around a jump whose steps say what "normal" was
TP_PLAN_TICKS = 2       # a jump up to this many ticks after a plan's own tp command is the plan's doing (WARN)
NATURAL_TELEPORTERS = {"enderman", "shulker"}
FAST_H = 0.6            # too_fast: horizontal blocks/tick (12 blocks/s) ...
FAST_TICKS = 6          # ... for more than 5 ticks in a row
JIT_WIN = 12            # jitter: within this many ticks ...
JIT_REV = 4             # ... the motion reverses at least this often (normal jumping reverses twice per ~12 ticks) ...
JIT_NOISE = 0.03        # ... counting only steps longer than this (blocks; float noise and settling are smaller) ...
JIT_NET = 0.6           # ... while it ends up less than this far from where it started (blocks)
JIT_FLIPS = 6           # or: the player's onGround flips this often within JIT_WIN ticks while staying in place
JIT_FAIL_S = 1.5        # jitter lasting this long (seconds) is a FAIL
TURN_DEG = 45.0         # fast_turn: degrees of yaw or pitch in one tick (a "look" action turns 8 per tick by default)
FELL_DEPTH = 3.0        # fell: blocks below the stage floor (min of the origin's y and where it started) ...
FELL_TICKS = 10         # ... for more than this many ticks
DRIFT_TICKS = 4         # drift: half a second of game ticks recorded as more or fewer replay ticks than this
MERGE_GAP_S = 0.5       # hits of the same kind on the same subject closer than this become one issue
MAX_PER_KIND = 3        # issues of one kind per subject (the rest fold into one "N more" line)
MAX_PER_SUBJECT = 6     # issues per subject in all
PROJECTILES = {"arrow", "spectral_arrow", "trident", "snowball", "egg", "ender_pearl", "fireball", "small_fireball",
               "dragon_fireball", "wither_skull", "potion", "splash_potion", "lingering_potion", "experience_bottle",
               "firework_rocket", "llama_spit", "shulker_bullet", "fishing_bobber", "wind_charge",
               "breeze_wind_charge", "eye_of_ender", "tnt", "evoker_fangs"}   # fast or flung on purpose: no motion checks
# video (grey levels 0-255 on a 160 px wide copy)
BLACK_MEAN = 14.0       # black: mean brightness below this ...
BLACK_BRIGHT = 0.04     # ... and less than this share of pixels brighter than 48 (captions may sit on top) ...
BLACK_S = 0.3           # ... for longer than this (seconds)
FLAT_STD = 4.0          # flat: brightness spread below this (one colour: inside a block, the sky, an unloaded world) ...
FLAT_S = 0.5            # ... for longer than this
FLICK_AMP = 10.0        # flicker: 3/4 of a 4x4 grid of the picture brightens or darkens by this much in one frame ...
FLICK_ALT = 3           # ... and it swings back and forth this often ...
FLICK_WIN_S = 0.5       # ... within this many seconds
SHORT_RATIO = 0.85      # too short: under this share of the expected duration (and over 0.5 s short)
# the finished edit
LATE_VOICE_S = 0.3      # a Short's voice should start within this
PAUSE_S = 0.6           # a pause between words longer than this (the script rule is <= 0.35 s)
FLASH_CUT_S = 0.4       # a shot shorter than this
LONG_SHOT_S = {"short": 4.0, "wide": 10.0}   # a shot longer than this
LUFS_TARGET, LUFS_TOL, TRUE_PEAK_MAX = -14.0, 1.5, -1.0

RAISE = False           # tests set this: a check's own exception is raised instead of becoming an INFO line
LEVELS = ("FAIL", "WARN", "INFO")
_RANK = {"FAIL": 0, "WARN": 1, "INFO": 2}


# ---------------------------------------------------------------- issues
def _num(v, nd=2):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, nd) if math.isfinite(f) else None


def issue(level, kind, where, msg, fix="", t0=None, t1=None, tick=None, value=None):
    """One problem: level FAIL|WARN|INFO, what kind, where (player, creeper#1, camera hook, edit), seconds t0-t1."""
    d = {"level": level, "kind": kind, "where": where, "t0": _num(t0), "t1": _num(t1 if t1 is not None else t0)}
    if tick is not None:
        d["tick"] = int(tick)
    d["msg"] = msg
    d["fix"] = fix
    if value is not None and _num(value, 3) is not None:
        d["value"] = _num(value, 3)
    return d


def _guard(issues, name, where, fn, *args, **kw):
    """Run one check; an exception becomes an INFO issue instead of stopping the others."""
    try:
        res = fn(*args, **kw)
    except Exception as e:  # noqa: BLE001 - QA must never stop the pipeline
        if RAISE:
            raise
        issues.append(issue("INFO", "check_error", where, f"check {name} couldn't run: {type(e).__name__}: {e}",
                            "this one check was skipped; the others ran"))
        return None
    if isinstance(res, list):
        issues.extend(res)
    return res


def _value(issues, name, where, fn, *args, **kw):
    """Run a helper that returns a value (not issues); an exception becomes an INFO issue and the value None."""
    try:
        return fn(*args, **kw)
    except Exception as e:  # noqa: BLE001 - QA must never stop the pipeline
        if RAISE:
            raise
        issues.append(issue("INFO", "check_error", where, f"check {name} couldn't run: {type(e).__name__}: {e}",
                            "this one check was skipped; the others ran"))
        return None


def verdict(issues):
    levels = {i.get("level") for i in issues}
    return "FAIL" if "FAIL" in levels else ("WARN" if "WARN" in levels else "OK")


def _worse(a, b):
    """The more severe of two issues (level first, then value)."""
    ka = (_RANK.get(a.get("level"), 3), -(a.get("value") or 0))
    kb = (_RANK.get(b.get("level"), 3), -(b.get("value") or 0))
    return a if ka <= kb else b


def merge_issues(issues, gap=MERGE_GAP_S):
    """Issues of the same kind on the same subject that touch or lie within *gap* seconds become one, with a t0-t1 range
    and the worst one's message (plus how many there were)."""
    timed = [i for i in issues if i.get("t0") is not None]
    out = [dict(i) for i in issues if i.get("t0") is None]
    timed.sort(key=lambda i: (str(i.get("where")), str(i.get("kind")), i["t0"]))
    merged = []
    for it in timed:
        prev = merged[-1] if merged else None
        if (prev is not None and prev["where"] == it["where"] and prev["kind"] == it["kind"]
                and it["t0"] <= (prev["t1"] if prev["t1"] is not None else prev["t0"]) + gap):
            worst = _worse(prev, it)
            n = prev.get("_n", 1) + 1
            new = dict(worst)
            new["level"] = min(prev["level"], it["level"], key=lambda lv: _RANK.get(lv, 3))
            new["t0"] = min(prev["t0"], it["t0"])
            new["t1"] = max(prev["t1"] if prev["t1"] is not None else prev["t0"], it["t1"] if it["t1"] is not None else it["t0"])
            new["tick"] = prev.get("tick", it.get("tick"))
            if new["tick"] is None:
                new.pop("tick")
            new["_n"] = n
            merged[-1] = new
        else:
            merged.append(dict(it))
    for m in merged:
        n = m.pop("_n", 1)
        if n > 1:
            m["msg"] = f"{m['msg'].rstrip('.')} ({n} times between {m['t0']:.2f} and {m['t1']:.2f} s)"
    return out + merged


def _fold(rest, where, kind, level=None):
    worst = rest[0]
    for r in rest[1:]:
        worst = _worse(worst, r)
    times = [r["t0"] for r in rest if r.get("t0") is not None] + [r["t1"] for r in rest if r.get("t1") is not None]
    kinds = sorted({r["kind"] for r in rest})
    span = f" between {min(times):.2f} and {max(times):.2f} s" if times else ""
    what = kind if kind else "/".join(kinds)
    return issue(level or worst["level"], kind or "more", where,
                 f"{len(rest)} more {what} problems{span} (worst: {worst['msg'].rstrip('.')})", worst.get("fix", ""),
                 t0=min(times) if times else None, t1=max(times) if times else None)


def _sort_key(i):
    return (_RANK.get(i.get("level"), 3), i.get("t0") if i.get("t0") is not None else -1.0, str(i.get("where")))


def cap_issues(issues, per_kind=MAX_PER_KIND, per_subject=MAX_PER_SUBJECT):
    """At most *per_kind* issues of one kind and *per_subject* in all for each subject; the rest fold into one line."""
    by_kind = {}
    for i in issues:
        by_kind.setdefault((i.get("where"), i.get("kind")), []).append(i)
    capped = []
    for (where, kind), items in by_kind.items():
        items.sort(key=_sort_key)
        if len(items) > per_kind:
            keep, rest = items[:per_kind - 1], items[per_kind - 1:]
            capped += keep + [_fold(rest, where, kind)]
        else:
            capped += items
    by_where = {}
    for i in capped:
        by_where.setdefault(i.get("where"), []).append(i)
    out = []
    for where, items in by_where.items():
        items.sort(key=_sort_key)
        if len(items) > per_subject:
            out += items[:per_subject - 1] + [_fold(items[per_subject - 1:], where, None)]
        else:
            out += items
    return out


def tidy(issues):
    """Merge neighbouring hits, cap how many each subject gets, sort (FAIL first, then by time)."""
    return sorted(cap_issues(merge_issues(issues)), key=_sort_key)


# ---------------------------------------------------------------- log.json
class Track:
    """One subject's rows from log.json: t, x, y, z and whatever else was logged (rec, yaw, pitch, onGround, ...).
    Rows that can't be read, and rows that don't move forward in time, are dropped."""
    EXTRA = ("rec", "yaw", "pitch", "onGround", "health", "sleeping")

    def __init__(self, data):
        cols = data.get("columns") if isinstance(data, dict) else None
        rows = data.get("rows") if isinstance(data, dict) else None
        if not isinstance(cols, list) or not isinstance(rows, list):
            raise ValueError("no columns/rows")
        ix = {c: k for k, c in enumerate(cols) if isinstance(c, str)}
        missing = [c for c in ("t", "x", "y", "z") if c not in ix]
        if missing:
            raise ValueError(f"no {', '.join(missing)} column")
        self.t, self.x, self.y, self.z = [], [], [], []
        self.extra = {c: [] for c in self.EXTRA if c in ix}
        last = None
        for r in rows:
            if not isinstance(r, (list, tuple)):
                continue
            try:
                t = int(r[ix["t"]])
                p = (float(r[ix["x"]]), float(r[ix["y"]]), float(r[ix["z"]]))
                ex = {c: float(r[ix[c]]) for c in self.extra}
            except (TypeError, ValueError, IndexError, OverflowError):
                continue
            if not all(math.isfinite(v) for v in p + tuple(ex.values())) or (last is not None and t <= last):
                continue
            last = t
            self.t.append(t)
            self.x.append(p[0])
            self.y.append(p[1])
            self.z.append(p[2])
            for c, v in ex.items():
                self.extra[c].append(v)

    def __len__(self):
        return len(self.t)

    def col(self, name):
        return self.extra.get(name)

    def valid(self, i):
        """Step i (row i-1 -> row i) is one real tick: not across a gap, not from the subject's first row."""
        return 2 <= i < len(self.t) and self.t[i] - self.t[i - 1] == 1

    def step(self, i):
        return self.x[i] - self.x[i - 1], self.y[i] - self.y[i - 1], self.z[i] - self.z[i - 1]

    def steps(self):
        return [(i,) + self.step(i) for i in range(len(self.t)) if self.valid(i)]

    def sleeping(self, i):
        s = self.col("sleeping")
        return bool(s) and (s[i] > 0 or (i > 0 and s[i - 1] > 0))


def _secs(tick):
    return tick / TPS


def _short_type(etype):
    s = str(etype or "")
    return s.split(":", 1)[-1]


def _groups(ticks, gap):
    """Consecutive runs of sorted ticks, splitting where the gap is larger than *gap*."""
    out = []
    for t in ticks:
        if out and t - out[-1][-1] <= gap:
            out[-1].append(t)
        else:
            out.append([t])
    return out


def _stage(p, origin):
    if origin:
        p = (p[0] - origin[0], p[1] - origin[1], p[2] - origin[2])
    return f"({p[0]:.1f}, {p[1]:.1f}, {p[2]:.1f})"


def _cmds(ev):
    c = ev.get("cmd", ev.get("cmds"))
    return [c] if isinstance(c, str) else [x for x in (c or []) if isinstance(x, str)]


TP_CMD = re.compile(r"(^|\s|/)(tp|teleport|spreadplayers)\b|^!sleep\b")


def plan_tp_ticks(plan, events):
    """{tick: command} where the plan's own events teleport something (tp, teleport, spreadplayers, !sleep)."""
    out = {}
    named = {}
    for e in events:
        if isinstance(e, dict) and isinstance(e.get("t"), (int, float)):
            named.setdefault(str(e.get("name")), []).append(int(e["t"]))
    for ev in (plan or {}).get("events") or []:
        if not isinstance(ev, dict):
            continue
        hits = [c for c in _cmds(ev) if TP_CMD.search(c.strip())]
        if not hits:
            continue
        ticks = []
        if isinstance(ev.get("t"), (int, float)):
            t0 = int(ev["t"])
            ticks.append(t0)
            every, until = ev.get("every"), ev.get("until")
            if isinstance(every, int) and every > 0:
                end = int(until) if isinstance(until, (int, float)) else int((plan or {}).get("length") or t0)
                ticks += list(range(t0 + every, end + 1, every))
        if ev.get("id"):
            ticks += named.get(str(ev["id"]), [])
        for t in ticks:
            out.setdefault(t, hits[0])
    return out


def _vmed(vs):
    return tuple(statistics.median(c) for c in zip(*vs)) if vs else None


def _norm(v):
    return math.sqrt(sum(c * c for c in v))


def _teleports(tr, where, etype, origin, tp_ticks):
    steps = tr.steps()
    flagged = []
    for k, (i, dx, dy, dz) in enumerate(steps):
        h = math.hypot(dx, dz)
        if not (h > TP_H or dy > TP_UP or -dy > TP_DOWN) or tr.sleeping(i):
            continue
        v = (dx, dy, dz)
        mag = _norm(v)
        spike = True
        for side in (steps[max(0, k - 3):k], steps[k + 1:k + 4]):
            side = [s[1:] for s in side if abs(tr.t[s[0]] - tr.t[i]) <= TP_NEAR]
            m = _vmed(side)
            if m is not None and _norm((v[0] - m[0], v[1] - m[1], v[2] - m[2])) <= max(1.0, 0.5 * mag):
                spike = False        # its neighbours moved like this too: fast, but steady (see too_fast)
        if spike:
            flagged.append(i)
    out = []
    for g in _groups(flagged, 2):
        a, b = g[0] - 1, g[-1]
        p0, p1 = (tr.x[a], tr.y[a], tr.z[a]), (tr.x[b], tr.y[b], tr.z[b])
        dist = _norm((p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]))
        biggest = max(_norm(tr.step(i)) for i in g)
        tick = tr.t[g[0]]
        span = "in one tick" if len(g) == 1 else f"in {tr.t[b] - tr.t[a]} ticks"
        msg = f"teleported {max(dist, biggest):.1f} blocks {span}, from {_stage(p0, origin)} to {_stage(p1, origin)}"
        msg += " (stage coordinates)" if origin else ""
        fix = (f"a tp, !walkmob/!path or another position-setting command moved it (or the server snapped it back): "
               f"use walk/path actions for moves the camera sees, or cut away before t={tick} ({_secs(tick):.2f} s)")
        level = "FAIL"
        plan_cmd = next((tp_ticks[c] for c in range(tick - TP_PLAN_TICKS, tick + 1) if c in tp_ticks), None)
        if plan_cmd:
            level = "WARN"
            msg += f"; the plan's own command did it (\"{plan_cmd[:60]}\")"
            fix = f"fine if the camera isn't on it then; otherwise cut away before t={tick} ({_secs(tick):.2f} s)"
        elif _short_type(etype) in NATURAL_TELEPORTERS:
            level = "WARN"
            msg += f" ({ {'enderman': 'endermen'}.get(_short_type(etype), _short_type(etype) + 's')} teleport by themselves)"
            fix = ("give it NoAI:1b (or keep it out of water, rain and harm) if it must stay put, "
                   f"or cut away before t={tick}")
        out.append(issue(level, "teleport", where, msg, fix, _secs(tick), _secs(tr.t[b] + 1), tick, max(dist, biggest)))
    return out, set(flagged)


def _too_fast(tr, where, skip):
    out, run = [], []

    def flush():
        if len(run) >= FAST_TICKS:
            top = max(h for _, h in run)
            t0, t1 = tr.t[run[0][0]], tr.t[run[-1][0]]
            out.append(issue("WARN", "too_fast", where,
                             f"moved at up to {top:.2f} blocks/tick ({top * TPS:.0f} blocks/s) for "
                             f"{(t1 - t0 + 1) / TPS:.2f} s; sprint-jumping is about 0.36 blocks/tick",
                             "check it's intended (knockback, riding, explosions); if not, lower the !walkmob/!path speed "
                             "or the command that pushes it", _secs(t0), _secs(t1 + 1), t0, top))
        run.clear()

    for i, dx, dy, dz in tr.steps():
        h = math.hypot(dx, dz)
        if h > FAST_H and i not in skip:
            if run and tr.t[i] - tr.t[run[-1][0]] != 1:
                flush()
            run.append((i, h))
        else:
            flush()
    flush()
    return out


def _jitter(tr, where):
    steps = {i: (dx, dy, dz) for i, dx, dy, dz in tr.steps()}
    hrev, vrev, last_h, last_v = [], [], None, None
    for i in sorted(steps):
        dx, dy, dz = steps[i]
        h = math.hypot(dx, dz)
        if h > JIT_NOISE:
            if last_h is not None and i - last_h[0] <= 3:
                a = last_h[1]
                if a[0] * dx + a[1] * dz < -0.5 * math.hypot(*a) * h:     # more than 120 degrees: back the other way
                    hrev.append(i)
            last_h = (i, (dx, dz))
        if abs(dy) > JIT_NOISE:
            if last_v is not None and i - last_v[0] <= 3 and (dy > 0) != (last_v[1] > 0):
                vrev.append(i)
            last_v = (i, dy)
    og = tr.col("onGround")
    flips = [i for i in steps if og and og[i] != og[i - 1]] if og else []

    def net(a, b, vertical=False):
        h = math.hypot(tr.x[b] - tr.x[a], tr.z[b] - tr.z[a])
        return max(h, abs(tr.y[b] - tr.y[a])) if vertical else h

    hits, counts = set(), {}
    for events, need, vert, what in ((hrev, JIT_REV, False, "direction"), (vrev, JIT_REV, True, "up/down"),
                                     (sorted(flips), JIT_FLIPS, True, "on-ground")):
        for k, r in enumerate(events):
            win = [e for e in events[:k + 1] if tr.t[e] > tr.t[r] - JIT_WIN]
            if len(win) >= need and net(win[0] - 1, r, vert) < JIT_NET:
                for row in range(win[0] - 1, r + 1):
                    hits.add(row)
                counts.setdefault(what, set()).update(win)
    if not hits:
        return []
    out = []
    rows = sorted(hits)
    for g in _groups(rows, 3):
        t0, t1 = tr.t[g[0]], tr.t[g[-1]]
        xs, zs, ys = [tr.x[i] for i in g], [tr.z[i] for i in g], [tr.y[i] for i in g]
        extent = max(math.hypot(max(xs) - min(xs), max(zs) - min(zs)), max(ys) - min(ys))
        parts = []
        for what, label in (("direction", "changed direction"), ("up/down", "bounced up/down"),
                            ("on-ground", "flipped on/off the ground")):
            n = len([e for e in counts.get(what, ()) if g[0] <= e <= g[-1]])
            if n:
                parts.append(f"{label} {n} times")
        dur = (t1 - t0 + 1) / TPS
        fix = ("stuck on a block edge or pushed by another entity: clear its path, give mobs no_push (or two teams with "
               "collisionRule never), or move it with walk/path")
        if where == "player":
            fix += "; a walk with a small \"within\" can circle its target: give it a larger \"within\""
        out.append(issue("FAIL" if dur >= JIT_FAIL_S else "WARN", "jitter", where,
                         f"jittered in place (\"bugging\"): {', '.join(parts)} in {dur:.2f} s while staying within "
                         f"{extent:.2f} blocks", fix, _secs(t0), _secs(t1 + 1), t0, dur))
    return out


def _fast_turn(tr, where):
    yaw, pitch = tr.col("yaw"), tr.col("pitch")
    if not yaw and not pitch:
        return []
    hits = []
    for i in range(len(tr)):
        if not tr.valid(i) or tr.sleeping(i):
            continue
        dyaw = abs((yaw[i] - yaw[i - 1] + 180.0) % 360.0 - 180.0) if yaw else 0.0   # the wrap at +-180 isn't a turn
        dp = abs(pitch[i] - pitch[i - 1]) if pitch else 0.0
        if max(dyaw, dp) > TURN_DEG:
            hits.append((tr.t[i], max(dyaw, dp), "left/right" if dyaw >= dp else "up/down"))
    out = []
    for g in _groups([h[0] for h in hits], 2):
        sel = [h for h in hits if g[0] <= h[0] <= g[-1]]
        top = max(sel, key=lambda h: h[1])
        out.append(issue("WARN", "fast_turn", where,
                         f"the view turned {top[1]:.0f} degrees {top[2]} in one tick: a pov shot whips here",
                         "turn with a \"look\" action and a lower \"speed\" (degrees per tick, default 8), "
                         "or keep pov cameras off this moment", _secs(g[0]), _secs(g[-1] + 1), g[0], top[1]))
    return out


def _fell(tr, where, origin_y, dig=0.0):
    floor = (min(origin_y, tr.y[0]) if origin_y is not None else tr.y[0]) - dig
    below = [i for i in range(len(tr)) if tr.y[i] < floor - FELL_DEPTH]
    out = []
    for g in _groups([tr.t[i] for i in below], 1):
        if len(g) <= FELL_TICKS:
            continue
        rows = [i for i in below if g[0] <= tr.t[i] <= g[-1]]
        low = min(tr.y[i] for i in rows)
        out.append(issue("WARN", "fell", where,
                         f"was {floor - low:.1f} blocks below the stage floor for {len(g) / TPS:.1f} s: it fell through "
                         f"the floor or off the set (or walked far downhill)",
                         "if not intended: put solid blocks under the action (a floor in \"set\"/setup), keep walk "
                         "targets on the stage, and don't let mobs get pushed off an edge",
                         _secs(g[0]), _secs(g[-1] + 1), g[0], floor - low))
    return out


def _drift(tr, where, slow):
    rec = tr.col("rec")
    if not rec:
        return []
    hits = []
    for i in range(len(tr) - 10):
        if tr.t[i + 10] - tr.t[i] != 10:
            continue
        if any(a - 10 <= tr.t[i + 10] and tr.t[i] <= b + 10 for a, b in slow):
            continue
        dr = rec[i + 10] - rec[i]
        if abs(dr - 10) > DRIFT_TICKS:
            hits.append((tr.t[i], dr))
    out = []
    for g in _groups([h[0] for h in hits], 10):
        worst = max((h for h in hits if g[0] <= h[0] <= g[-1]), key=lambda h: abs(h[1] - 10))
        out.append(issue("WARN", "drift", where,
                         f"the recording ran unevenly: 10 game ticks were recorded as {worst[1]:.0f} replay ticks "
                         f"(slow or fast motion in the video)",
                         "record again (scene.py retakes when this happens; close heavy programs), or give this stretch "
                         "a \"slow\" window in the plan", _secs(g[0]), _secs(g[-1] + 10), g[0], abs(worst[1] - 10)))
    return out


def _slow_windows(plan):
    s = (plan or {}).get("slow") or []
    out = []
    for w in ([s] if isinstance(s, dict) else s):
        if isinstance(w, dict) and isinstance(w.get("from"), (int, float)) and isinstance(w.get("to"), (int, float)):
            out.append((w["from"], w["to"]))
    return out


def _gone_and_died(log, tracks, length):
    out = []
    ents = log.get("entities") if isinstance(log.get("entities"), dict) else {}
    for e in log.get("events") if isinstance(log.get("events"), list) else []:
        if not isinstance(e, dict) or not str(e.get("name", "")).endswith(".gone"):
            continue
        label = str(e["name"])[:-5]
        t = e.get("t")
        if label not in ents or not isinstance(t, (int, float)) or (length is not None and t >= length):
            continue
        etype = _short_type((ents.get(label) or {}).get("type")) if isinstance(ents.get(label), dict) else ""
        out.append(issue("INFO", "gone", label,
                         f"{label}{f' ({etype})' if etype else ''} vanished at t={int(t)}, before the scene ends"
                         f"{f' (t={int(length)})' if length is not None else ''}: it exploded, died or despawned",
                         "fine if intended (an explosion, a kill); otherwise give it PersistenceRequired:1b / "
                         "Invulnerable:1b and keep it away from lava, the void and attacks", _secs(t), _secs(t), int(t)))
    tr = tracks.get("player")
    hp = tr.col("health") if tr else None
    if hp:
        dead = next((i for i, h in enumerate(hp) if h <= 0), None)
        if dead is not None and (length is None or tr.t[dead] < length):
            t = tr.t[dead]
            out.append(issue("INFO", "died", "player", f"the player's health reached 0 at t={t}: the player died",
                             "fine if the death is the point; otherwise give the plan \"player\": {\"protect\": true} "
                             "or keep the player away from damage", _secs(t), _secs(t), t))
    return out


def _short_log(tr, length):
    if tr is None or not len(tr) or length is None or tr.t[-1] >= length - 2:
        return []
    return [issue("WARN", "short_log", "player",
                  f"the log stops at t={tr.t[-1]}, but the plan is {int(length)} ticks long: the recording ended early",
                  "check the game (scene.py status, run/scene-engine/game.log) and record again",
                  _secs(tr.t[-1]), _secs(length), tr.t[-1])]


def check_log(log, plan=None):
    """Problems in a scene's log.json (positions per tick of the player and every watched entity). Standard library only;
    never raises (a check that can't run becomes an INFO issue)."""
    issues = []
    if not isinstance(log, dict):
        return [issue("INFO", "check_error", "log", "log.json isn't a JSON object: nothing to check",
                      "record the scene again")]
    plan = plan if isinstance(plan, dict) else {}
    length = _num(log.get("length"), 0) if _num(log.get("length"), 0) is not None else _num(plan.get("length"), 0)
    origin = log.get("origin")
    origin = (tuple(float(v) for v in origin) if isinstance(origin, list) and len(origin) == 3
              and all(_num(v) is not None for v in origin) else None)
    events = log.get("events") if isinstance(log.get("events"), list) else []
    tp_ticks = _value(issues, "plan teleports", "log", plan_tp_ticks, plan, events) or {}
    if not isinstance(tp_ticks, dict):
        tp_ticks = {}
    slow = _value(issues, "slow windows", "log", _slow_windows, plan) or []
    dig = 0.0
    for a in plan.get("actions") or []:
        if isinstance(a, dict) and a.get("do") == "dig":
            dig += _num(a.get("n"), 0) or 1.0
    subjects = []
    if isinstance(log.get("player"), dict):
        subjects.append(("player", None, log["player"]))
    else:
        issues.append(issue("WARN", "no_player", "player", "log.json has no player rows: the recording is broken",
                            "record the scene again"))
    ents = log.get("entities")
    if isinstance(ents, dict):
        for label, data in ents.items():
            subjects.append((str(label), data.get("type") if isinstance(data, dict) else None, data))
    tracks = {}
    for where, etype, data in subjects:
        tr = _value(issues, "reading rows", where, Track, data)
        if not isinstance(tr, Track) or len(tr) < 2:
            if where == "player" and isinstance(tr, Track):
                issues.append(issue("WARN", "no_player", "player", f"log.json has {len(tr)} usable player rows: the "
                                    "recording is broken", "record the scene again"))
            continue
        tracks[where] = tr
        mine = []
        if _short_type(etype) not in PROJECTILES:
            res = _value(mine, "teleport", where, _teleports, tr, where, etype, origin, tp_ticks)
            skip = set()
            if isinstance(res, tuple):
                mine += res[0]
                skip = res[1]
            _guard(mine, "too_fast", where, _too_fast, tr, where, skip)
            _guard(mine, "jitter", where, _jitter, tr, where)
            _guard(mine, "fell", where, _fell, tr, where, origin[1] if origin else None, dig if where == "player" else 0.0)
        if where == "player":
            _guard(mine, "fast_turn", where, _fast_turn, tr, where)
            _guard(mine, "drift", where, _drift, tr, where, slow)
            _guard(mine, "short_log", where, _short_log, tr, length)
        issues += mine
    _guard(issues, "gone/died", "log", _gone_and_died, log, tracks, length)
    return tidy(issues)


# ---------------------------------------------------------------- video
def _have_ffmpeg():
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def probe(path):
    """{width, height, fps, duration, audio} of a video (ffprobe)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "stream=codec_type,width,height,r_frame_rate:format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, timeout=120)
    info = json.loads(r.stdout or "{}")
    streams = info.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    out = {"audio": any(s.get("codec_type") == "audio" for s in streams),
           "duration": _num((info.get("format") or {}).get("duration"), 3)}
    if v:
        num, _, den = str(v.get("r_frame_rate") or "0/1").partition("/")
        out.update(width=int(v.get("width") or 0), height=int(v.get("height") or 0),
                   fps=(float(num) / float(den or 1)) if float(den or 1) else 0.0)
    return out


def _ratio(w, h):
    g = math.gcd(int(w), int(h)) or 1
    return f"{int(w) // g}:{int(h) // g}"


def _size_issues(info, expect_size, alt_sizes, aspect_only, where):
    w, h = info.get("width"), info.get("height")
    if not w or not h:
        return []
    cands = [tuple(int(v) for v in s) for s in [expect_size] + list(alt_sizes or []) if s and len(s) == 2 and all(s)]
    if not cands or (w, h) in cands:
        return []
    exp = cands[0]
    if any(formats.aspect_close((w, h), c) for c in cands):
        if aspect_only:
            return []
        return [issue("WARN", "size", where, f"the video is {w}x{h}, expected {exp[0]}x{exp[1]} (same shape, other "
                      "resolution)", "set the export width/height (plan \"export\" or the camera's own) to the format's "
                      "size, or drop the override, then export again")]
    return [issue("FAIL", "size", where, f"the video is {w}x{h} ({_ratio(w, h)}), but should be {exp[0]}x{exp[1]} "
                  f"({_ratio(*exp)}): the wrong shape", "use the right \"format\" (\"short\" 9:16 or \"wide\" 16:9) "
                  "and remove width/height overrides that change the shape, then export again")]


def _skip_mask(n, fps, skip):
    import numpy as np
    mask = np.zeros(n, bool)
    times = np.arange(n) / fps
    for w in skip or []:
        try:
            t0, t1 = float(w[0]), float(w[1])
        except (TypeError, ValueError, IndexError):
            continue
        mask |= (times >= t0 - 0.05) & (times <= t1 + 0.05)
    return mask


def _bool_runs(arr):
    """[(start, end_exclusive), ...] of True stretches."""
    out, start = [], None
    for k, v in enumerate(list(arr) + [False]):
        if v and start is None:
            start = k
        elif not v and start is not None:
            out.append((start, k))
            start = None
    return out


def frame_stats(frames):
    """Per frame: mean brightness, spread, share of bright pixels, and a 4x4 grid of region means (numpy)."""
    import numpy as np
    n = len(frames)
    mean, std, bright, grid = (np.zeros(n), np.zeros(n), np.zeros(n), np.zeros((n, 4, 4)))
    if not n:
        return mean, std, bright, grid
    _, h, w = frames.shape
    h4, w4 = max(1, h // 4), max(1, w // 4)
    for s in range(0, n, 128):          # in chunks: a long video's frames as floats would not fit in memory at once
        c = frames[s:s + 128].astype(np.float32)
        mean[s:s + 128] = c.mean(axis=(1, 2))
        std[s:s + 128] = c.std(axis=(1, 2))
        bright[s:s + 128] = (c > 48).mean(axis=(1, 2))
        if h >= 4 and w >= 4:
            grid[s:s + 128] = c[:, :4 * h4, :4 * w4].reshape(len(c), 4, h4, 4, w4).mean(axis=(2, 4))
    return mean, std, bright, grid


def _picture_issues(stats, fps, skip, where, edit):
    import numpy as np
    mean, std, bright, grid = stats
    n = len(mean)
    out = []
    if not n or not fps:
        return out
    mask = _skip_mask(n, fps, skip)
    black = (mean < BLACK_MEAN) & (bright < BLACK_BRIGHT) & ~mask
    for a, b in _bool_runs(black):
        if (b - a) / fps > BLACK_S:
            at = " from the first frame" if a == 0 else (" to the end" if b == n else "")
            fix = ("a shot's \"start\" is past its camera video's end, or an effect blacks out the picture: check this "
                   "second's shot" if edit else
                   "the camera is inside a block, the world hadn't loaded yet, or it's very dark: move the camera (or "
                   "its keys) out of blocks, add \"lead\", light the set, then export again")
            out.append(issue("FAIL", "black", where, f"the picture is black for {(b - a) / fps:.2f} s{at}", fix,
                             a / fps, b / fps, value=(b - a) / fps))
    flat = (std < FLAT_STD) & ~black & ~mask & (mean >= BLACK_MEAN)
    for a, b in _bool_runs(flat):
        if (b - a) / fps > FLAT_S:
            out.append(issue("WARN", "flat", where, f"the picture is one flat colour (brightness {mean[a]:.0f}) for "
                             f"{(b - a) / fps:.2f} s: the camera is inside a block, staring at the sky, or the world "
                             "didn't render", "aim the camera (or its keys) at the action and keep it out of blocks; "
                             "check the contact sheet / frames", a / fps, b / fps, value=(b - a) / fps))
    if n > 2:
        rd = np.diff(grid.reshape(n, 16), axis=0)
        up = (rd > FLICK_AMP).mean(axis=1) >= 0.75
        down = (rd < -FLICK_AMP).mean(axis=1) >= 0.75
        steps = [(k, 1 if up[k] else -1) for k in range(n - 1) if (up[k] or down[k]) and not (mask[k] or mask[k + 1])]
        alts, prev = [], None
        for k, s in steps:
            if prev is not None and k - prev[0] <= 3 and s != prev[1]:
                alts.append(k)
            prev = (k, s)
        win = max(1, int(round(FLICK_WIN_S * fps)))
        hit = np.zeros(n, bool)
        for j, k in enumerate(alts):
            inwin = [a for a in alts[:j + 1] if a > k - win]
            if len(inwin) >= FLICK_ALT:
                hit[max(0, inwin[0] - 1):k + 2] = True
        for a, b in _bool_runs(hit):
            out.append(issue("WARN", "flicker", where, f"the brightness flickers up and down for {(b - a) / fps:.2f} s "
                             "(lightning, a strobing light, a creeper's fuse filling the frame, or a render glitch)",
                             "if it isn't meant to: re-export (a render glitch), or move the camera so the flashing "
                             "thing doesn't fill the frame", a / fps, b / fps, value=(b - a) / fps))
    return out


def smooth_issues(r, where, edit=False):
    """check_smooth.analyse()'s result (or a smooth.json entry) as issues: frozen frames, backward steps, lurches, and
    stretches where the camera moves too fast."""
    out = []
    if not isinstance(r, dict):
        return out
    again = ("re-render the edit" if edit else "then export again (scene.py run --export)")
    fs = _num(r.get("frozen_share"), 3) or 0.0
    frozen = [x for x in r.get("frozen_s") or [] if _num(x) is not None]
    if fs > 0.05:
        out.append(issue("FAIL", "frozen", where, f"{fs * 100:.0f}% of the moving frames repeat (a stutter), e.g. at "
                         + ", ".join(f"{x}s" for x in frozen[:5]),
                         f"the export dropped frames: close heavy programs and {again}; if it's always at the same "
                         "moment, space the camera keys there evenly",
                         frozen[0] if frozen else None, frozen[-1] if frozen else None, value=fs))
    for b in r.get("backward_s") or []:
        out.append(issue("FAIL", "backward", where, "the picture steps back for one frame and then carries on",
                         "check the camera keys around this second (times must increase, no repeated positions) and "
                         f"anything moved by commands here, {again}", b, b, value=1))
    lurch = [x for x in r.get("lurch_s") or [] if _num(x) is not None]
    for x in lurch:
        out.append(issue("FAIL" if len(lurch) >= 2 else "WARN", "lurch", where,
                         "the camera surges then stalls (reads as lag)",
                         f"camera keys too far apart or unevenly spaced here: add or even out keys, {again}", x, x,
                         value=1))
    for s, d in zip(r.get("fast_s") or [], (r.get("fast_d") or []) + [None] * len(r.get("fast_s") or [])):
        d = _num(d) or 0.3
        out.append(issue("WARN", "fast_camera", where, f"the whole picture slides more than "
                         f"{100 * _fast_share():.0f}% of the frame width per frame for {d:.2f} s: too fast to follow",
                         "spread the move over more ticks (keys further apart), use a slower orbit, or cut instead of "
                         "panning" + ("" if not edit else "; or mark it as a whip"), s, (_num(s) or 0) + d, value=d))
    return out


def _fast_share():
    try:
        import check_smooth
        return check_smooth.FAST_SHARE
    except Exception:  # noqa: BLE001
        return 0.07


def check_video(path, expect_size=None, skip=None, expect_duration=None, smooth=None, where="video",
                aspect_only=False, alt_sizes=None, edit=False):
    """Problems in one video: wrong size or shape, black / flat / flickering picture, too short, and (from
    tools/check_smooth.py: pass its result as *smooth*, or None to run it, or False to skip it) frozen frames, backward
    steps, lurches and a too-fast camera. *skip*: [[t0, t1, ...], ...] seconds the edit changes the picture on purpose
    (default: <video>_fx.json). Never raises."""
    issues = []
    path = Path(path)
    if not path.exists():
        return [issue("FAIL", "missing", where, f"no video at {path}", "export it again")]
    if not _have_ffmpeg():
        return [issue("INFO", "check_error", where, "ffmpeg/ffprobe not found: the video checks were skipped",
                      "install ffmpeg (scene.py doctor says how)")]
    if skip is None:
        skip = _value(issues, "skip windows", where, _fx_windows, path) or []
    info = _value(issues, "probe", where, probe, path)
    if not isinstance(info, dict):
        return tidy(issues)
    if not info.get("width"):
        issues.append(issue("FAIL", "no_picture", where, "the file has no video stream", "export it again"))
        return tidy(issues)
    _guard(issues, "size", where, _size_issues, info, expect_size, alt_sizes, aspect_only, where)
    dur = info.get("duration")
    if expect_duration and dur is not None and dur < SHORT_RATIO * expect_duration and expect_duration - dur > 0.5:
        issues.append(issue("WARN", "short", where, f"the video is only {dur:.2f} s long; expected about "
                            f"{expect_duration:.2f} s", "the render stopped early: re-run the edit" if edit else
                            "the export stopped early: check the game log, then export again", dur, expect_duration,
                            value=expect_duration - dur))
    try:
        import numpy  # noqa: F401
        import check_smooth
    except Exception as e:  # noqa: BLE001
        if RAISE:
            raise
        issues.append(issue("INFO", "check_error", where, f"numpy isn't available ({e}): the picture checks were skipped",
                            "run the tools under the engine's Python (python3 tools/scene.py setup makes it)"))
        return tidy(issues)
    small = _value(issues, "decode", where, check_smooth.load, str(path), 160)
    if isinstance(small, tuple) and len(small[0]):
        stats = _value(issues, "frame stats", where, frame_stats, small[0])
        if stats is not None:
            _guard(issues, "black/flat/flicker", where, _picture_issues, stats, small[1], skip, where, edit)
    elif isinstance(small, tuple):
        issues.append(issue("FAIL", "no_picture", where, "no frames could be decoded from the video",
                            "export it again"))
        return tidy(issues)
    if smooth is not False:
        if not isinstance(smooth, dict) or "fast_s" not in smooth:
            smooth = _value(issues, "smoothness", where, check_smooth.analyse, str(path),
                            small if isinstance(small, tuple) else None)
        _guard(issues, "smoothness", where, smooth_issues, smooth, where, edit)
    return tidy(issues)


def _fx_windows(video):
    fx = Path(video).with_name(Path(video).stem + "_fx.json")
    if not fx.exists():
        return []
    return [w for w in json.loads(fx.read_text(encoding="utf-8")).get("skip", []) if isinstance(w, (list, tuple))]


# ---------------------------------------------------------------- a scene: out/<scene>/
def _read_json(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _rel(p):
    try:
        r = os.path.relpath(str(p))
        return r if not r.startswith("..") else str(p)
    except ValueError:
        return str(p)


def _expected_seconds(cam, log):
    """How long a camera's video should be: the replay ticks it covers (as Exporter.java picks them) / 20."""
    rows = ((log or {}).get("player") or {}).get("rows") or []
    cols = ((log or {}).get("player") or {}).get("columns") or []
    if not rows or "t" not in cols or "rec" not in cols:
        return None
    ti, ri = cols.index("t"), cols.index("rec")

    def rec_of(t):
        return next((r[ri] for r in rows if r[ti] >= t), rows[-1][ri])
    lead = _num(log.get("lead"), 0)
    lead = 20 if lead is None else lead
    start = rec_of(cam["from"]) if isinstance(cam.get("from"), (int, float)) else max(0, lead - 10)
    end = rec_of(cam["to"]) if isinstance(cam.get("to"), (int, float)) else rows[-1][ri] + 10
    return (float(end) - float(start)) / TPS if end > start else None


def _finish(report, issues, file=None):
    report["issues"] = issues
    report["verdict"] = verdict(issues)
    if file is not None:
        report["file"] = str(file)
        try:
            Path(file).write_text(json.dumps(report, indent=1), encoding="utf-8")
        except OSError as e:
            report["issues"].append(issue("INFO", "check_error", "qa", f"couldn't write {file}: {e}", ""))
    return report


def check_scene(out_dir, smooth=None):
    """QA for one recorded scene (out/<scene>/): its log.json (+ plan.json) and every exported camera, reusing
    smooth.json. Writes out/<scene>/qa.json and returns {"scene", "issues", "verdict", "file"}. Never raises."""
    out = Path(out_dir)
    report = {"scene": out.name, "dir": str(out)}
    issues = []
    try:
        log = _read_json(out / "log.json")
        plan = _read_json(out / "plan.json")
        plan = plan if isinstance(plan, dict) else {}
        if log is None:
            issues.append(issue("INFO", "check_error", "log", "no readable log.json: the log checks were skipped",
                                "record the scene (scene.py run PLAN.json)"))
        else:
            issues += check_log(log, plan)
        cams = _read_json(out / "cameras_used.json")
        if not isinstance(cams, list):
            cams = plan.get("cameras") if isinstance(plan.get("cameras"), list) else []
        cams = [c for c in cams if isinstance(c, dict) and c.get("name")]
        if not cams:
            cams = [{"name": p.stem} for p in sorted(out.glob("*.mp4")) if not p.stem.endswith(("_qa", "_fx"))]
        sm = _read_json(out / "smooth.json") if smooth is None else smooth
        by_stem = {}
        for r in sm if isinstance(sm, list) else []:
            if isinstance(r, dict) and r.get("video"):
                by_stem[Path(str(r["video"])).stem] = r
        videos = [(c, out / f"{c['name']}.mp4") for c in cams]
        if not any(v.exists() for _, v in videos):
            if cams:
                issues.append(issue("INFO", "no_videos", "cameras", "no camera videos to check yet (recorded only?)",
                                    "export the cameras: scene.py run --export PLAN.json"))
        else:
            try:
                psize = formats.plan_size(plan)
            except Exception:  # noqa: BLE001 - an odd "format" shouldn't stop the video checks
                psize = formats.size(None)
            for cam, video in videos:
                where = f"camera {cam['name']}"
                if not video.exists():
                    issues.append(issue("WARN", "missing", where, f"camera {cam['name']} wasn't exported (no "
                                        f"{video.name})", "check the export step's output and export again"))
                    continue
                csize = (cam.get("width") or psize[0], cam.get("height") or psize[1])
                exp = _value(issues, "expected duration", where, _expected_seconds, cam, log)
                issues += check_video(video, expect_size=csize, alt_sizes=[psize], skip=[], expect_duration=exp,
                                      smooth=by_stem.get(video.stem) if smooth is not False else False, where=where,
                                      aspect_only=bool(cam.get("pov")))
    except Exception as e:  # noqa: BLE001
        if RAISE:
            raise
        issues.append(issue("INFO", "check_error", "qa", f"the scene check stopped early: {type(e).__name__}: {e}", ""))
    issues.sort(key=_sort_key)
    return _finish(report, issues, out / "qa.json")


# ---------------------------------------------------------------- the finished edit
def _duration(p):
    return probe(p).get("duration")


def loudness(path):
    """(integrated LUFS, true peak dBTP) of a file's audio (ffmpeg ebur128)."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "ebur128=peak=true",
                        "-f", "null", "-"], capture_output=True, text=True, timeout=600)
    tail = r.stderr.rsplit("Summary:", 1)[-1] if "Summary:" in r.stderr else ""
    i = re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", tail)
    p = re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", tail)
    f = lambda xs: (float("-inf") if xs[0] == "-inf" else float(xs[0])) if xs else None  # noqa: E731
    return f(i), f(p)


def _loud_issues(video):
    lufs, peak = loudness(video)
    out = []
    if lufs is None:
        return [issue("INFO", "check_error", "edit", "couldn't measure the loudness", "")]
    if not math.isfinite(lufs) or abs(lufs - LUFS_TARGET) > LUFS_TOL:
        out.append(issue("WARN", "loudness", "edit", f"integrated loudness is {lufs:.1f} LUFS (target "
                         f"{LUFS_TARGET:.0f} +- {LUFS_TOL})", "edit.py normalises to -14 LUFS: re-run it; if one loud "
                         "sound effect dominates, lower its \"vol\" (or game_audio_db)", value=lufs))
    if peak is not None and math.isfinite(peak) and peak > TRUE_PEAK_MAX:
        out.append(issue("WARN", "true_peak", "edit", f"true peak is {peak:.1f} dBTP (above {TRUE_PEAK_MAX:.0f}: it "
                         "can clip on phones)", "lower the loudest sound effect or game_audio_db, then re-run edit.py",
                         value=peak))
    return out


def _load_words(cfg, here):
    w = cfg.get("words")
    if isinstance(w, list):
        return w
    p = Path(here) / (w or "words.json")
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _word_issues(words, fmt, video_dur, voice_dur):
    out = []
    ws = [w for w in words if isinstance(w, dict) and _num(w.get("t0")) is not None and _num(w.get("t1")) is not None]
    if fmt == "short" and ws and float(ws[0]["t0"]) > LATE_VOICE_S:
        out.append(issue("WARN", "late_voice", "edit", f"the voice starts only at {float(ws[0]['t0']):.2f} s: a Short "
                         "should talk from the first frame", "trim the silence at the start of the voice (or "
                         "regenerate it), delete words.json so it's re-timed, then re-run edit.py", 0,
                         float(ws[0]["t0"]), value=float(ws[0]["t0"])))
    for a, b in zip(ws, ws[1:]):
        gap = float(b["t0"]) - float(a["t1"])
        if gap > PAUSE_S:
            out.append(issue("WARN", "pause", "edit", f"{gap:.2f} s of silence between \"{a.get('w', '')}\" and "
                             f"\"{b.get('w', '')}\" (the script rule is at most 0.35 s)",
                             "tighten the voice: regenerate it with that sentence in one line, or cut the silence out "
                             "of the voice file; then delete words.json so it's re-timed", float(a["t1"]),
                             float(b["t0"]), value=gap))
    return out


def _shot_issues(shots, fmt, end):
    out = []
    ss = sorted([s for s in shots if isinstance(s, dict) and _num(s.get("t")) is not None], key=lambda s: float(s["t"]))
    lo, hi = formats.info(fmt)["cut_every"]
    for k, s in enumerate(ss):
        t = float(s["t"])
        d = _num(s.get("d"))
        if d is None:
            nxt = float(ss[k + 1]["t"]) if k + 1 < len(ss) else end
            if nxt is None:
                continue
            d = nxt - t
        src = s.get("src", "?")
        if d < FLASH_CUT_S:
            out.append(issue("WARN", "flash_cut", "edit", f"shot {k + 1} ({src}) is on screen for only {d:.2f} s: a "
                             "flash cut", "give it more words: move the next shot's \"at\" later, or drop this shot",
                             t, t + d, value=d))
        elif d > LONG_SHOT_S[fmt]:
            out.append(issue("WARN", "long_shot", "edit", f"shot {k + 1} ({src}) runs {d:.1f} s without a cut ({fmt} "
                             f"videos cut every {lo:g}-{hi:g} s)", "split it: add a shot (another camera, a punch or a "
                             "split) at a phrase in the middle", t, t + d, value=d))
    return out


def check_edit(video, edit_cfg=None, words=None, shots=None, here=None, total=None, smooth=None):
    """QA for the finished edit: the video checks (with the edit's own effects skipped, size from the edit's format),
    the voice (cut off, late start, long pauses), shot lengths and loudness. shots: [{"t": start s, "src", "d"?}]
    (d defaults to the next shot's start; the last runs to the end). Writes <out>_qa.json; never raises."""
    video = Path(video)
    cfg = edit_cfg if isinstance(edit_cfg, dict) else {}
    here = Path(here) if here else video.parent
    report = {"edit": video.stem, "video": str(video)}
    issues = []
    try:
        try:
            fmt = formats.normalize(cfg.get("format"))
        except ValueError as e:
            issues.append(issue("INFO", "check_error", "edit", str(e), "fix \"format\" in edit.json"))
            fmt = formats.DEFAULT_FORMAT
        try:
            size = tuple(int(v) for v in cfg["size"])
            assert len(size) == 2 and all(v > 0 for v in size)
        except (KeyError, TypeError, ValueError, AssertionError):
            size = formats.size(fmt)
        have = _have_ffmpeg()
        voice_dur = video_dur = None
        if have and cfg.get("voice") and (here / cfg["voice"]).exists():
            voice_dur = _value(issues, "voice duration", "edit", _duration, here / cfg["voice"])
        if have and video.exists():
            video_dur = _value(issues, "video duration", "edit", _duration, video)
        if total is None and voice_dur:
            total = voice_dur + float(cfg.get("tail", 0.35))
        issues += check_video(video, expect_size=size, skip=None, expect_duration=total, smooth=smooth, where="edit",
                              edit=True)
        if voice_dur and video_dur is not None:
            if video_dur < voice_dur - 0.15:
                issues.append(issue("WARN", "voice_cut", "edit", f"the video ({video_dur:.2f} s) ends before the voice "
                                    f"({voice_dur:.2f} s): the last words are cut off", "re-run edit.py; if it repeats, "
                                    "check the voice file and \"tail\"", video_dur, voice_dur))
            elif video_dur > voice_dur + float(cfg.get("tail", 0.35)) + 1.5:
                issues.append(issue("WARN", "silent_tail", "edit", f"{video_dur - voice_dur:.1f} s of picture after the "
                                    "voice ends", "end the video with the voice (\"tail\" in edit.json)", voice_dur,
                                    video_dur))
        info = formats.info(fmt)
        if video_dur and video_dur > info["max_seconds"]:
            issues.append(issue("WARN", "too_long", "edit", f"the video is {video_dur:.0f} s long; a {info['label']} "
                                f"should stay under {info['max_seconds']:.0f} s", "cut the script down"))
        if words is None:
            words = _value(issues, "words", "edit", _load_words, cfg, here)
        if isinstance(words, list):
            _guard(issues, "voice timing", "edit", _word_issues, words, fmt, video_dur, voice_dur)
        end = total or video_dur or voice_dur
        if end is None and isinstance(words, list) and words:
            end = _num(words[-1].get("t1")) if isinstance(words[-1], dict) else None
        if isinstance(shots, list):
            _guard(issues, "shot lengths", "edit", _shot_issues, shots, fmt, end)
        if have and video.exists():
            _guard(issues, "loudness", "edit", _loud_issues, video)
    except Exception as e:  # noqa: BLE001
        if RAISE:
            raise
        issues.append(issue("INFO", "check_error", "edit", f"the edit check stopped early: {type(e).__name__}: {e}", ""))
    edit_own = [i for i in issues if i.get("kind") in ("pause", "flash_cut", "long_shot")]
    issues = [i for i in issues if i not in edit_own] + cap_issues(edit_own, per_kind=4, per_subject=12)
    issues.sort(key=_sort_key)
    return _finish(report, issues, video.with_name(video.stem + "_qa.json"))


def check_edit_json(path):
    """check_edit() from an edit.json: finds the video, words.json and the shot times like edit.py does."""
    path = Path(path)
    issues = []
    cfg = _read_json(path)
    if not isinstance(cfg, dict):
        return _finish({"edit": path.stem, "video": None}, [issue("INFO", "check_error", "edit",
                       f"{path} isn't a readable edit.json", "")])
    here = path.parent
    video = here / cfg.get("out", "short.mp4")
    words = _value(issues, "words", "edit", _load_words, cfg, here)
    total = None
    if _have_ffmpeg() and cfg.get("voice") and (here / cfg["voice"]).exists():
        vd = _value(issues, "voice duration", "edit", _duration, here / cfg["voice"])
        total = vd + float(cfg.get("tail", 0.35)) if vd else None
    shots = []
    try:
        import edit as _edit
        lead = getattr(_edit, "CUT_LEAD", 0.08)
        for k, s in enumerate(cfg.get("shots") or []):
            at = s.get("at", 0)
            try:
                if k == 0:
                    t = 0.0
                elif isinstance(at, (int, float)):
                    t = float(at)
                else:
                    t = _edit.phrase_time(words or [], str(at)) - lead
            except SystemExit as e:
                issues.append(issue("INFO", "check_error", "edit", f"shot {k + 1}: {e}", "fix the shot's \"at\" phrase"))
                continue
            shots.append({"t": max(0.0, t), "src": s.get("src")})
    except Exception as e:  # noqa: BLE001
        if RAISE:
            raise
        issues.append(issue("INFO", "check_error", "edit", f"couldn't work out the shot times: {e}", ""))
    rep = check_edit(video, cfg, words=words if isinstance(words, list) else None, shots=shots, here=here, total=total)
    if issues:
        rep["issues"] = sorted(rep["issues"] + issues, key=_sort_key)
        _finish(rep, rep["issues"], rep.get("file"))
    return rep


def check_file(path):
    """One video on its own (no expected size): picture, smoothness, too-fast camera."""
    return _finish({"video": str(path)}, check_video(path, where=Path(path).stem))


# ---------------------------------------------------------------- reporting
def format_issue(i):
    t0, t1 = i.get("t0"), i.get("t1")
    when = ""
    if t0 is not None:
        when = f"{t0:.2f}-{t1:.2f} s" if t1 is not None and abs(t1 - t0) >= 0.005 else f"{t0:.2f} s"
    if i.get("tick") is not None:
        when += f" (t={i['tick']})"
    head = f"QA {i.get('level', 'INFO')} [{i.get('where', '?')}]" + (f" {when}" if when else "")
    fix = f" fix: {i['fix']}" if i.get("fix") else ""
    return f"{head}: {str(i.get('msg', '')).rstrip('.')}.{fix}"


def _name(report):
    return report.get("scene") or report.get("edit") or Path(str(report.get("video") or "?")).name


def print_report(report, say=print):
    """One line per issue, then a summary line saying where the full report is."""
    issues = report.get("issues") or []
    for i in issues:
        say(format_issue(i))
    n = {lv: sum(1 for i in issues if i.get("level") == lv) for lv in LEVELS}
    dest = f" -> {_rel(report['file'])}" if report.get("file") else ""
    info = f", {n['INFO']} INFO" if n["INFO"] else ""
    if n["FAIL"] or n["WARN"]:
        say(f"QA {_name(report)}: {n['FAIL']} FAIL, {n['WARN']} WARN{info}{dest} (the run continued; fix FAIL items and "
            "re-run, look at WARN seconds in the video)")
    else:
        say(f"QA {_name(report)}: OK{info}{dest}")


def summarize(reports):
    """A few lines over many reports (the end of a run): which scenes/edits FAILed or WARNed, and on what."""
    reports = [r for r in reports if isinstance(r, dict)]
    if not reports:
        return "QA summary: nothing checked"
    counts = {v: sum(1 for r in reports if r.get("verdict") == v) for v in ("FAIL", "WARN", "OK")}
    lines = [f"QA summary ({len(reports)} checked): {counts['FAIL']} FAIL, {counts['WARN']} WARN, {counts['OK']} OK"]
    for r in sorted(reports, key=lambda r: {"FAIL": 0, "WARN": 1}.get(r.get("verdict"), 2)):
        bad = [i for i in r.get("issues") or [] if i.get("level") in ("FAIL", "WARN")]
        if not bad:
            lines.append(f"  OK   {_name(r)}")
            continue
        items = []
        for i in bad[:4]:
            t = f" {i['t0']:.2f} s" if i.get("t0") is not None else ""
            items.append(f"{i['kind']} [{i['where']}]{t}")
        more = f" +{len(bad) - 4} more" if len(bad) > 4 else ""
        dest = f" -> {_rel(r['file'])}" if r.get("file") else ""
        lines.append(f"  {r.get('verdict', '?'):4s} {_name(r)}: {'; '.join(items)}{more}{dest}")
    if counts["FAIL"]:
        lines.append("  Fix the FAIL items (each qa.json has every line with a fix) and re-run those; check WARN seconds "
                     "in the videos.")
    return "\n".join(lines)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    flags = {a for a in argv if a.startswith("--")}
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    reports = []
    for a in args:
        p = Path(a)
        if p.is_dir():
            reports.append(check_scene(p))
        elif p.name in ("log.json", "plan.json", "smooth.json", "cameras_used.json", "qa.json"):
            reports.append(check_scene(p.parent))
        elif p.suffix.lower() == ".json":
            reports.append(check_edit_json(p))
        elif p.exists():
            reports.append(check_file(p))
        else:
            reports.append(_finish({"video": str(p)}, [issue("INFO", "check_error", "qa", f"no such file: {p}", "")]))
    if "--json" in flags:
        print(json.dumps(reports, indent=1))
    else:
        for r in reports:
            print_report(r)
        if len(reports) > 1:
            print(summarize(reports))
    return 1 if "--strict" in flags and any(r.get("verdict") == "FAIL" for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
