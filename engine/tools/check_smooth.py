#!/usr/bin/env python3
"""Finds jumpy, choppy or laggy motion in a video, so nobody has to spot it by eye.

  python3 tools/check_smooth.py video.mp4 [more.mp4 ...]     (add --json for machine-readable output)

Three kinds of trouble, each with the seconds where it happens:
  frozen    a frame repeats while things move, and the next one jumps (the classic every-3rd-frame stutter).
  backward  the picture steps back for one frame and then carries on (the camera or world goes back, then forward).
  lurch     the camera speeds up for a frame or two and then nearly stops (or stalls, then catches up),
            in the middle of an otherwise steady move. This is what reads as "laggy".
Plus one warning:
  fast      the whole picture slides more than 7% of the frame width per frame for over 0.3 s (fast_s = where each
            such stretch starts, fast_d = how long it lasts): a camera move too fast to follow. Never a FAIL by itself.

How: every frame is split into 32 tiles; for each tile we measure how far the picture slid since the last frame
(phase correlation). The median slide is the camera's speed, the tile pattern is its direction. Things moving
inside the shot (falling items, mobs, particles) barely change the median, so they don't count as lurches.

Exit 1 (fail) when a video has: more than 5% frozen frames while moving, any backward step, or 2+ lurches.
A single lurch, or a too-fast stretch, is a warning. Cuts between shots are skipped (nothing matches across a cut), and so are the edit's
own effects (whips, shakes, punches, iris, flash) when tools/edit.py left a <video>_fx.json next to the video.
"""
import json
import os
import subprocess
import sys

if __name__ == "__main__":   # run under the engine's own Python (pyenv/: numpy), made by `scene.py setup`
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import _pyenv
    _pyenv.reexec()

import numpy as np

GY, GX = 8, 4           # tile grid (rows, columns)
MIN_GOOD = 12           # tiles that must match for the frame's motion to count (fewer = a cut or a flash)
MOVING = 0.5            # camera speed (px per frame at 270 px wide) below which nothing counts as moving
SURGE, STALL = 1.35, 0.7
FAST_SHARE = 0.07       # "fast": the median tile slides more than this share of the frame width per frame ...
FAST_S = 0.3            # ... for longer than this (seconds)
FAST_D = 18.0           # a step whose tiles can't be matched at all counts as fast too when the pixels change this much
                        # (mean 0-255 grey difference at 160 px wide: a slide past the tiles' reach), but only inside a
                        # stretch that also has measured fast steps, or that lasts twice as long (explosions, flashes)


def load(path, w):
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                                      "stream=width,height,r_frame_rate", "-of", "json", path],
                                     capture_output=True, text=True).stdout)
    s = info["streams"][0]
    h = int(round(s["height"] * w / s["width"] / 2)) * 2
    num, den = s["r_frame_rate"].split("/")
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vf", f"scale={w}:{h},format=gray",
                          "-f", "rawvideo", "-"], capture_output=True).stdout
    n = len(raw) // (w * h)
    return np.frombuffer(raw, np.uint8)[: n * w * h].reshape(n, h, w), float(num) / float(den)


def tile_ffts(f):
    h, w = f.shape
    th, tw = h // GY, w // GX
    t = f[:GY * th, :GX * tw].reshape(GY, th, GX, tw).transpose(0, 2, 1, 3).reshape(GY * GX, th, tw).astype(np.float64)
    t = (t - t.mean(axis=(1, 2), keepdims=True)) * np.outer(np.hanning(th), np.hanning(tw))
    return np.fft.fft2(t)


def tile_shifts(a, b):
    """How far each tile of frame b slid relative to frame a (sub-pixel), and how well it matched."""
    r = a * np.conj(b)
    r = np.real(np.fft.ifft2(r / (np.abs(r) + 1e-9)))
    n, th, tw = r.shape
    flat = r.reshape(n, -1)
    py, px = np.unravel_index(flat.argmax(1), (th, tw))
    peak = flat.max(1)
    k = np.arange(n)
    c = r[k, py, px]

    def sub(m, p):
        den = m - 2 * c + p
        return np.clip(np.where(den != 0, 0.5 * (m - p) / np.where(den != 0, den, 1), 0), -0.5, 0.5)

    x = px + sub(r[k, py, (px - 1) % tw], r[k, py, (px + 1) % tw])
    y = py + sub(r[k, (py - 1) % th, px], r[k, (py + 1) % th, px])
    x = np.where(x > tw / 2, x - tw, x)
    y = np.where(y > th / 2, y - th, y)
    return np.stack([x, y], 1), peak > 0.06


def cos(a, b):
    va, ga = a
    vb, gb = b
    both = ga & gb
    if both.sum() < MIN_GOOD:
        return np.nan
    x, y = va[both], vb[both]
    return float((x * y).sum() / (np.sqrt((x * x).sum() * (y * y).sum()) + 1e-9))


def runmed(x, k=9):
    p = k // 2
    xp = np.pad(x, p, mode="edge")
    return np.array([np.nanmedian(xp[i:i + k]) if np.isfinite(xp[i:i + k]).any() else np.nan for i in range(len(x))])


def lurches(x, moving, swing=0.0):
    """Surge-then-stall (or stall-then-surge) moments in a speed series, inside otherwise steady motion.
    swing: the smallest difference between the fast and the slow step that counts (tiny wobbles are noise)."""
    trend = runmed(x)
    dev = x / (trend + 0.05)
    ok = np.isfinite(dev)
    out, i = [], 3
    while i < len(dev) - 3:
        if ok[i] and trend[i] >= moving and (dev[i] > SURGE or dev[i] < STALL):
            hi = dev[i] > SURGE
            hit = None
            for j in range(i + 1, min(i + 5, len(dev) - 1)):
                if not ok[j]:
                    break
                if (hi and dev[j] < STALL) or (not hi and dev[j] > SURGE):
                    pre, post = dev[max(0, i - 6):i - 1], dev[j + 2:j + 7]
                    pre, post = pre[np.isfinite(pre)], post[np.isfinite(post)]
                    if (len(pre) and len(post) and STALL < np.median(pre) < SURGE and STALL < np.median(post) < SURGE
                            and np.nanmax(x[i:j + 1]) - np.nanmin(x[i:j + 1]) >= swing):
                        hit = j
                    break
            if hit is not None:
                out.append((i + 1, float(np.nanmax(dev[i:hit + 1]) - np.nanmin(dev[i:hit + 1]))))
                i = hit + 3
                continue
        i += 1
    return out


def fast_runs(speed, d, nomatch, fps, width):
    """Stretches where the whole picture slides too fast to follow: [(first step, steps), ...].
    speed: camera slide per step in px at *width* (NaN where unmatched or skipped); d: pixel change per step (NaN where
    skipped); nomatch: steps whose tiles didn't match (before skipping)."""
    px = FAST_SHARE * width
    measured = np.isfinite(speed) & (np.nan_to_num(speed, nan=0.0) >= px)
    blind = nomatch & np.isfinite(d) & (np.nan_to_num(d, nan=0.0) >= FAST_D)
    cand = measured | blind
    need = max(2, int(np.ceil(FAST_S * fps)))
    out, i, n = [], 0, len(cand)
    while i < n:
        if not cand[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and (cand[j + 1] or (j + 2 < n and cand[j + 2])):   # one odd step doesn't break a stretch
            j += 1
        length = j - i + 1
        if length >= need and (measured[i:j + 1].sum() >= 2 or length >= 2 * need):
            out.append((i, length))
        i = j + 1
    return out


def skip_windows(path):
    """Seconds where the edit moves the picture on purpose, from <video>_fx.json (written by tools/edit.py)."""
    from pathlib import Path
    fx = Path(path).with_name(Path(path).stem + "_fx.json")
    try:
        return [(float(w[0]), float(w[1])) for w in json.loads(fx.read_text()).get("skip", [])]
    except (OSError, ValueError):
        return []


def analyse(path, small=None):
    """small: (frames, fps) from load(path, 160) when the caller already decoded them (tools/qa.py), else decoded here."""
    small, fps = small if small is not None else load(path, 160)
    big, _ = load(path, 270)
    d = np.abs(np.diff(small.astype(np.int16), axis=0)).mean(axis=(1, 2))   # pixel change, step i = frame i -> i+1
    # cuts: one huge pixel jump between otherwise calm steps. Nothing is judged across a cut (+-2 steps).
    dtrend = runmed(d)
    cuts = [i for i in range(len(d)) if d[i] > 15 and d[i] > 5 * dtrend[i]]
    # the edit's own effects (cuts, whips, shakes, punches, iris, flash) when an _fx.json says where they are
    windows = skip_windows(path)
    masked = np.zeros(len(d), bool)
    for c in cuts:
        masked[max(0, c - 2):c + 3] = True
    for t0, t1 in windows:
        masked[max(0, int(t0 * fps) - 2):int(t1 * fps) + 2] = True
    d[masked] = np.nan
    # frozen frames
    moving_frames, frozen = 0, []
    for i in range(1, len(d) - 1):
        around = max(d[i - 1], d[i + 1])
        # motion on BOTH sides (move, stop, jump): a still picture with one blinking thing (a creeper's fuse flash)
        # is not a stutter
        if not np.isfinite(around) or not np.isfinite(d[i]) or min(d[i - 1], d[i + 1]) < 0.4:
            continue
        moving_frames += 1
        if d[i] < 0.15 * around:
            frozen.append(i + 1)
    # camera motion per step (one frame's tile FFTs at a time: a long video's would not fit in memory all at once)
    steps, speed = [], []
    prev = tile_ffts(big[0]) if len(big) else None
    for i in range(1, len(big)):
        cur = tile_ffts(big[i])
        v, good = tile_shifts(cur, prev)
        prev = cur
        steps.append((v, good))
        speed.append(float(np.median(np.linalg.norm(v[good], axis=1))) if good.sum() >= MIN_GOOD else np.nan)
    speed = np.array(speed, dtype=float)
    nomatch = np.isnan(speed)
    speed[masked] = np.nan
    # too fast: the whole picture slides more than FAST_SHARE of the frame width per frame for over FAST_S seconds
    fast = fast_runs(speed, d, nomatch, fps, big.shape[2]) if len(speed) else []
    trend = runmed(speed)
    dev = speed / (trend + 0.05)
    ok = np.isfinite(dev)
    # backward: the picture reverses at full speed for one step, then carries on the old way. Two tests:
    #  - motion: this step points straight against the last one (a natural turn-around slows down first),
    #    and two steps later the motion runs the old way again;
    #  - pixels: a frame is an exact copy of the one two frames back (an old frame shown again).
    # Things moving inside the shot make directions noisy (cosines near 0), so only a near-total reversal counts.
    back = set()
    for i in range(1, len(steps) - 2):
        if not ok[i - 1:i + 3].all() or trend[i] < MOVING:
            continue
        if (speed[i - 1] >= MOVING and speed[i] >= 0.5 * speed[i - 1]
                and cos(steps[i], steps[i - 1]) < -0.7 and cos(steps[i + 2], steps[i - 1]) > 0.5):
            back.add(i + 1)
    g = small.astype(np.int16)
    for k in range(2, len(g)):
        step = d[k - 1]                                   # frame k-1 -> k
        # only while the camera moves: in a still shot, a prop popping in overshoots and settles back (A, B, A) on purpose
        if not (np.isfinite(trend[k - 1]) and trend[k - 1] >= MOVING):
            continue
        if step >= 1.0 and np.abs(g[k] - g[k - 2]).mean() < 0.15 * step:
            back.add(k)
    backward = sorted(b for b in back if not any(0 < b - o <= 2 for o in back))
    # lurch: a surge then a stall (or the reverse) within 4 steps, with steady motion before and after.
    # Things inside the shot (a pile of falling items, a block landing) can swing the slide too, so a slide lurch
    # only counts when something says it's the camera: the overall pixel change lurches at the same moment, or the
    # motion around it is coherent (consecutive steps point the same way, so the camera's move is what you see).
    coh = np.array([np.nan] + [cos(steps[k], steps[k - 1]) if ok[k] and ok[k - 1] else np.nan for k in range(1, len(steps))])
    by_pixels = lurches(d, 1.0)
    lurch = []
    for i, a in lurches(speed, MOVING, swing=0.6):
        win = coh[max(0, i - 7):i + 6]
        win = win[np.isfinite(win)]
        if any(abs(i - j) <= 2 for j, _ in by_pixels) or (len(win) and np.median(win) > 0.5):
            lurch.append((i, a))
    frozen_share = len(frozen) / moving_frames if moving_frames else 0.0
    fail = frozen_share > 0.05 or len(backward) > 0 or len(lurch) >= 2
    return {
        "video": path, "fps": fps, "frames": int(len(small)),
        "frozen_share": round(frozen_share, 3), "frozen_s": sorted({round(i / fps, 1) for i in frozen}),
        "backward_s": [round(i / fps, 2) for i in backward],
        "lurch_s": [round(i / fps, 2) for i, _ in lurch], "lurch_size": [round(a, 1) for _, a in lurch],
        "skipped": len(cuts) + len(windows),
        "verdict": "FAIL" if fail else ("WARN" if lurch or fast else "OK"),
        "fast_s": [round((i + 1) / fps, 2) for i, _ in fast], "fast_d": [round(n / fps, 2) for _, n in fast],
    }


def line(r):
    def secs(xs, n=8):
        return ", ".join(f"{x}s" for x in xs[:n]) + (" ..." if len(xs) > n else "")
    parts = [f"{r['frozen_share'] * 100:.0f}% frozen" + (f" ({secs(r['frozen_s'])})" if r["frozen_s"] else "")]
    parts.append(f"{len(r['backward_s'])} backward" + (f" ({secs(r['backward_s'])})" if r["backward_s"] else ""))
    parts.append(f"{len(r['lurch_s'])} lurch" + (f" ({secs(r['lurch_s'])})" if r["lurch_s"] else ""))
    fast = r.get("fast_s") or []
    parts.append(f"{len(fast)} too fast" + (f" ({secs(fast)})" if fast else ""))
    if r.get("skipped"):
        parts.append(f"{r['skipped']} cuts/effects skipped")
    return f"{r['verdict']:4s} {r['video']}: " + ", ".join(parts)


def main():
    args = [a for a in sys.argv[1:] if a != "--json"]
    if not args:
        sys.exit(__doc__)
    results = [analyse(p) for p in args]
    if "--json" in sys.argv:
        print(json.dumps(results, indent=1))
    else:
        for r in results:
            print(line(r))
    sys.exit(1 if any(r["verdict"] == "FAIL" for r in results) else 0)


if __name__ == "__main__":
    main()
