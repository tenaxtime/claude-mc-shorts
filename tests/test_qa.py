"""Tests for engine/tools/qa.py (sanity checks on logs, videos and the finished edit) and check_smooth's fast_s."""
from __future__ import annotations

import json
import math
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "engine" / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import qa  # noqa: E402

COLS = ["t", "rec", "x", "y", "z", "yaw", "pitch", "onGround", "xpLevel", "xpTotal", "xpProgress", "slot",
        "handDamage", "health", "sleeping"]
ORIGIN = [100.0, 64.0, 200.0]
START = (100.0, 64.0, 200.0)
HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
try:
    import numpy as np  # noqa: F401
    from PIL import Image  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False


# ---------------------------------------------------------------- synthetic logs
def player(pos, yaw=None, og=None, health=None):
    rows = []
    for t, (x, y, z) in enumerate(pos):
        rows.append([t, t + 20, round(x, 3), round(y, 3), round(z, 3), yaw[t] if yaw else 0.0, 0.0,
                     og[t] if og else 1, 0, 0, 0.0, 0, 0, health[t] if health else 20.0, 0])
    return {"columns": COLS, "rows": rows}


def ent(pos, t0=0, etype="minecraft:creeper"):
    return {"type": etype, "columns": ["t", "rec", "x", "y", "z", "dist"],
            "rows": [[t0 + k, t0 + k + 20, round(x, 3), round(y, 3), round(z, 3), 3.0] for k, (x, y, z) in enumerate(pos)]}


def make_log(player_d, ents=None, events=None, length=None):
    return {"plan": "test", "origin": ORIGIN, "lead": 20,
            "length": length if length is not None else len(player_d["rows"]) - 1,
            "player": player_d, "entities": ents or {}, "events": events or []}


def line(n, step, start=START, axis=0):
    p, out = list(start), []
    for _ in range(n):
        out.append(tuple(p))
        p[axis] += step
    return out


def sprint_jump(n, start=START):
    """Rough Minecraft sprint-jumping: a 0.42 jump with a +0.2 sprint boost, air drag 0.91, gravity 0.08."""
    x, y, z = start
    vy, h, on, out, ogs = 0.0, 0.28, True, [], []
    for _ in range(n):
        out.append((x, y, z))
        ogs.append(1 if on else 0)
        if on:
            vy, h, on = 0.42, h + 0.2, False
        else:
            h = h * 0.91 + 0.026
        x += h
        y += vy
        vy = (vy - 0.08) * 0.98
        if y <= start[1]:
            y, vy, on, h = start[1], 0.0, True, max(0.28, h * 0.546 + 0.13)
    return out, ogs


def fall(n, y0=300.0, floor=64.0):
    """A long fall: reaches the 3.92 blocks/tick terminal speed, then lands."""
    y, vy, out = y0, 0.0, []
    for _ in range(n):
        out.append((START[0], y, START[2]))
        vy = max((vy - 0.08) * 0.98, -3.92)
        y = max(floor, y + vy)
        if y == floor:
            vy = 0.0
    return out


def knockback(n, v0=(0.9, 0.45)):
    """Walking still, then a creeper explosion's push: big, then slowing down (air drag, then ground friction)."""
    x, y, z = START
    vx = vy = 0.0
    out = []
    for t in range(n):
        out.append((x, y, z))
        if t == 20:
            vx, vy = v0
        x += vx
        y += vy
        if y > START[1] or vy > 0:
            vy = (vy - 0.08) * 0.98
            vx *= 0.91
        if y <= START[1]:
            y, vy, vx = START[1], 0.0, vx * 0.546
    return out


def idle(n, noise=0.002, seed=1):
    r = random.Random(seed)
    return [(START[0] + r.uniform(-noise, noise), START[1], START[2] + r.uniform(-noise, noise)) for _ in range(n)]


def kinds(issues, level=None):
    return [i["kind"] for i in issues if level is None or i["level"] == level]


class QATestCase(unittest.TestCase):
    def setUp(self) -> None:
        qa.RAISE = True      # a check's own bug fails the test instead of becoming an INFO line

    def tearDown(self) -> None:
        qa.RAISE = False


# ---------------------------------------------------------------- log checks
class TestNoFalsePositives(QATestCase):
    def assertClean(self, log, allow=()):
        issues = [i for i in qa.check_log(log) if i["kind"] not in allow]
        self.assertEqual(issues, [], "\n".join(qa.format_issue(i) for i in issues))

    def test_walking(self) -> None:
        self.assertClean(make_log(player(line(200, 0.216))))

    def test_sprinting(self) -> None:
        self.assertClean(make_log(player(line(200, 0.28))))

    def test_sprint_jumping(self) -> None:
        pos, ogs = sprint_jump(200)
        self.assertClean(make_log(player(pos, og=ogs)))

    def test_long_fall_at_terminal_speed(self) -> None:
        pos = fall(400, y0=1000.0)
        self.assertLess(min(b[1] - a[1] for a, b in zip(pos, pos[1:])), -3.8)
        self.assertClean(make_log(player(pos)))

    def test_jump_in_place_repeatedly(self) -> None:
        pos, ogs = [], []
        for _ in range(8):
            y, vy = 64.0, 0.42
            while True:
                pos.append((START[0], y, START[2]))
                ogs.append(1 if y == 64.0 else 0)
                y += vy
                vy = (vy - 0.08) * 0.98
                if y <= 64.0:
                    break
        self.assertClean(make_log(player(pos, og=ogs)))

    def test_idle_float_noise(self) -> None:
        self.assertClean(make_log(player(idle(200)), {"creeper#1": ent(idle(200, seed=2))}))

    def test_walk_there_and_back(self) -> None:
        there = line(30, 0.216)
        back = line(30, -0.216, start=(there[-1][0] + 0.216, 64.0, 200.0))
        self.assertClean(make_log(player(there + back)))

    def test_explosion_knockback_is_too_fast_at_most(self) -> None:
        issues = qa.check_log(make_log(player(knockback(120))))
        self.assertFalse([i for i in issues if i["level"] == "FAIL"], issues)
        self.assertLessEqual(set(kinds(issues)), {"too_fast"})

    def test_steady_fast_flight_is_not_a_teleport(self) -> None:
        issues = qa.check_log(make_log(player(line(100, 0.0)), {"minecart#1": ent(line(60, 2.5), etype="minecraft:minecart")}))
        self.assertNotIn("teleport", kinds(issues))
        self.assertIn("too_fast", kinds(issues))

    def test_projectiles_are_not_motion_checked(self) -> None:
        arrow = line(10, 0.0) + line(10, 3.0, start=(100.0, 66.0, 200.0))
        issues = qa.check_log(make_log(player(line(40, 0.0)), {"arrow#1": ent(arrow, etype="minecraft:arrow")}))
        self.assertEqual(issues, [])


class TestLogProblems(QATestCase):
    def setUp(self) -> None:
        super().setUp()
        self.still = player(line(120, 0.0))

    def test_teleport(self) -> None:
        cp = line(68, 0.1, start=(102.0, 64.0, 205.0))
        cp += line(52, 0.1, start=(cp[-1][0] + 6.0, 64.0, 205.0))
        issues = qa.check_log(make_log(self.still, {"creeper#1": ent(cp)}))
        tp = [i for i in issues if i["kind"] == "teleport"]
        self.assertEqual(len(tp), 1, issues)
        self.assertEqual((tp[0]["level"], tp[0]["where"], tp[0]["tick"], tp[0]["t0"], tp[0]["t1"]),
                         ("FAIL", "creeper#1", 68, 3.4, 3.45))
        self.assertIn("teleported 6.0 blocks in one tick", tp[0]["msg"])
        self.assertIn("t=68", tp[0]["fix"])
        self.assertTrue(qa.format_issue(tp[0]).startswith("QA FAIL [creeper#1] 3.40-3.45 s (t=68): teleported 6.0 blocks"))

    def test_teleport_by_the_plans_own_command_is_a_warning(self) -> None:
        cp = line(40, 0.0, start=(102.0, 64.0, 205.0)) + line(40, 0.0, start=(110.0, 64.0, 205.0))
        plan = {"events": [{"t": 40, "cmd": ["say hi", "tp @e[type=creeper] 10 0 5"]}]}
        tp = [i for i in qa.check_log(make_log(self.still, {"creeper#1": ent(cp)}), plan) if i["kind"] == "teleport"]
        self.assertEqual([i["level"] for i in tp], ["WARN"])
        self.assertIn("the plan's own command", tp[0]["msg"])

    def test_enderman_teleport_is_a_warning(self) -> None:
        cp = line(40, 0.0, start=(102.0, 64.0, 205.0)) + line(40, 0.0, start=(120.0, 64.0, 205.0))
        tp = qa.check_log(make_log(self.still, {"enderman#1": ent(cp, etype="minecraft:enderman")}))
        self.assertEqual([(i["kind"], i["level"]) for i in tp], [("teleport", "WARN")])

    def test_teleport_up_and_through_the_floor(self) -> None:
        up = line(30, 0.0) + line(30, 0.0, start=(100.0, 66.0, 200.0))
        down = line(30, 0.0) + line(30, 0.0, start=(100.0, 59.0, 200.0))
        self.assertIn("teleport", kinds(qa.check_log(make_log(player(up))), "FAIL"))
        self.assertIn("teleport", kinds(qa.check_log(make_log(player(down))), "FAIL"))

    def test_too_fast(self) -> None:
        z = line(40, 0.05, start=(95.0, 64.0, 195.0)) + line(20, 0.9, start=(97.0, 64.0, 195.0))
        z += line(40, 0.0, start=(115.0, 64.0, 195.0))
        issues = qa.check_log(make_log(self.still, {"zombie#1": ent(z, etype="minecraft:zombie")}))
        self.assertEqual([(i["kind"], i["level"], i["where"]) for i in issues], [("too_fast", "WARN", "zombie#1")])
        self.assertIn("knockback, riding, explosions", issues[0]["fix"])
        self.assertEqual(issues[0]["tick"], 41)

    def test_jitter_short_is_warn_long_is_fail(self) -> None:
        short = line(30, 0.0) + [(100.0 + (0.1 if k % 2 else 0.0), 64.0, 200.0) for k in range(16)] + line(30, 0.0)
        long_ = line(10, 0.0) + [(100.0 + (0.12 if k % 2 else 0.0), 64.0, 200.0) for k in range(60)]
        a = qa.check_log(make_log(self.still, {"creeper#1": ent(short)}))
        b = qa.check_log(make_log(self.still, {"creeper#1": ent(long_)}))
        self.assertEqual([(i["kind"], i["level"]) for i in a], [("jitter", "WARN")])
        self.assertEqual([(i["kind"], i["level"]) for i in b], [("jitter", "FAIL")])
        self.assertIn("no_push", b[0]["fix"])
        self.assertIn("bugging", b[0]["msg"])

    def test_jitter_up_and_down(self) -> None:
        pos = line(20, 0.0) + [(100.0, 64.0 + (0.08 if k % 2 else 0.0), 200.0) for k in range(20)] + line(20, 0.0)
        self.assertEqual(kinds(qa.check_log(make_log(self.still, {"pig#1": ent(pos, etype="minecraft:pig")}))), ["jitter"])

    def test_player_on_ground_flicker(self) -> None:
        og = [1] * 20 + [k % 2 for k in range(20)] + [1] * 20
        issues = qa.check_log(make_log(player(line(60, 0.0), og=og)))
        self.assertEqual(kinds(issues), ["jitter"])
        self.assertIn("on/off the ground", issues[0]["msg"])

    def test_fast_yaw_and_wrap_around(self) -> None:
        through_wrap = [(-170 + 10 * k) % 360 - 180 for k in range(100)]    # 10 degrees a tick across +-180
        unbounded = [350.0 + 5 * k for k in range(100)]                    # Minecraft's yaw isn't wrapped
        snap = [0.0] * 50 + [90.0] * 50
        wrap_snap = [170.0] * 50 + [-100.0] * 50                           # 90 degrees, the short way round
        still = player(line(100, 0.0))
        for yaw in (through_wrap, unbounded):
            self.assertEqual(qa.check_log(make_log(player(line(100, 0.0), yaw=yaw))), [])
        for yaw in (snap, wrap_snap):
            issues = qa.check_log(make_log(player(line(100, 0.0), yaw=yaw)))
            self.assertEqual([(i["kind"], i["level"], i["tick"]) for i in issues], [("fast_turn", "WARN", 50)])
            self.assertIn("90 degrees", issues[0]["msg"])
        self.assertEqual(qa.check_log(make_log(still)), [])

    def test_fell_below_the_stage(self) -> None:
        pig = line(30, 0.0, start=(99.0, 64.0, 199.0))
        for k in range(1, 11):     # falls 9 blocks over 10 ticks (no teleport), then lies there
            pig.append((99.0, 64.0 - 0.9 * k, 199.0))
        pig += line(30, 0.0, start=(99.0, 55.0, 199.0))
        issues = qa.check_log(make_log(self.still, {"pig#1": ent(pig, etype="minecraft:pig")}))
        self.assertEqual([(i["kind"], i["level"]) for i in issues], [("fell", "WARN")])
        self.assertIn("fell through the floor", issues[0]["msg"])

    def test_dig_down_is_not_falling(self) -> None:
        pos = line(20, 0.0) + [(100.0, 64.0 - 0.5 * k, 200.0) for k in range(1, 11)] + line(40, 0.0, start=(100.0, 59.0, 200.0))
        self.assertIn("fell", kinds(qa.check_log(make_log(player(pos)))))
        self.assertNotIn("fell", kinds(qa.check_log(make_log(player(pos)), {"actions": [{"do": "dig", "n": 5}]})))

    def test_gone_and_died(self) -> None:
        hp = [20.0] * 80 + [0.0] * 40
        log = make_log(player(line(120, 0.0), health=hp), {"creeper#1": ent(line(50, 0.0))},
                       [{"name": "creeper#1.appear", "t": 0}, {"name": "creeper#1.gone", "t": 50, "rec": 70},
                        {"name": "prop1.gone", "t": 20}])
        issues = qa.check_log(log)
        self.assertEqual(sorted((i["kind"], i["level"], i["where"], i["tick"]) for i in issues),
                         [("died", "INFO", "player", 80), ("gone", "INFO", "creeper#1", 50)])

    def test_gone_at_the_end_is_not_reported(self) -> None:
        log = make_log(player(line(60, 0.0)), {"creeper#1": ent(line(59, 0.0))},
                       [{"name": "creeper#1.gone", "t": 59}])
        self.assertEqual(qa.check_log(log), [])

    def test_recording_drift_and_early_end(self) -> None:
        d = player(line(100, 0.0))
        for r in d["rows"][50:]:
            r[1] += 8                                  # 8 replay ticks lost at t=50: the replay jumps
        issues = qa.check_log(make_log(d, length=140))
        self.assertEqual(sorted(kinds(issues)), ["drift", "short_log"])


class TestMergeCapAndReport(QATestCase):
    def test_merge_neighbours(self) -> None:
        a = qa.issue("FAIL", "teleport", "creeper#1", "teleported 3.0 blocks in one tick", "fix", 1.0, 1.05, 20, 3.0)
        b = qa.issue("FAIL", "teleport", "creeper#1", "teleported 7.0 blocks in one tick", "fix", 1.3, 1.35, 26, 7.0)
        c = qa.issue("FAIL", "teleport", "creeper#1", "teleported 4.0 blocks in one tick", "fix", 5.0, 5.05, 100, 4.0)
        d = qa.issue("FAIL", "teleport", "player", "teleported 4.0 blocks in one tick", "fix", 1.1, 1.15, 22, 4.0)
        out = qa.tidy([a, b, c, d])
        self.assertEqual(len(out), 3)
        m = next(i for i in out if i["where"] == "creeper#1" and i["t0"] == 1.0)
        self.assertEqual((m["t1"], m["tick"]), (1.35, 20))
        self.assertIn("7.0 blocks", m["msg"])
        self.assertIn("2 times between 1.00 and 1.35 s", m["msg"])

    def test_cap_per_kind_and_subject(self) -> None:
        many = [qa.issue("WARN", "too_fast", "zombie#1", f"fast {k}", "slow it", k * 2.0, k * 2.0 + 0.3, k * 40, 1.0)
                for k in range(10)]
        many += [qa.issue("WARN", f"kind{k}", "zombie#1", f"other {k}", "", 30.0 + k, 30.5 + k) for k in range(6)]
        out = qa.tidy(many)
        self.assertLessEqual(len(out), qa.MAX_PER_SUBJECT)
        self.assertEqual(sum(1 for i in out if i["kind"] == "too_fast"), min(qa.MAX_PER_KIND, len(out)))
        folded = [i for i in out if "more" in i["msg"]]
        self.assertTrue(folded)
        self.assertTrue(all(i["level"] == "WARN" for i in out))

    def test_long_log_output_stays_short(self) -> None:
        pos = []
        for k in range(30):                  # a mob teleporting back and forth every second for 30 s
            pos += line(20, 0.0, start=(100.0 + (8.0 if k % 2 else 0.0), 64.0, 200.0))
        issues = qa.check_log(make_log(player(line(600, 0.0)), {"creeper#1": ent(pos)}))
        self.assertLessEqual(len([i for i in issues if i["where"] == "creeper#1"]), qa.MAX_PER_SUBJECT)
        self.assertTrue(any("more teleport problems" in i["msg"] for i in issues))

    def test_report_and_summary(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        rep = {"scene": "line02", "file": str(tmp / "qa.json"), "verdict": "FAIL", "issues": [
            qa.issue("FAIL", "teleport", "creeper#1", "teleported 6.2 blocks in one tick", "cut away before t=68",
                     3.4, 3.45, 68),
            qa.issue("WARN", "fast_camera", "camera hook", "too fast", "slow it", 2.0, 2.5),
            qa.issue("WARN", "size", "camera hook", "the video is 540x960", "fix the size"),
            qa.issue("INFO", "gone", "creeper#1", "creeper#1 vanished", "", 4.0, 4.0, 80)]}
        lines = []
        qa.print_report(rep, say=lines.append)
        self.assertEqual(lines[0], "QA FAIL [creeper#1] 3.40-3.45 s (t=68): teleported 6.2 blocks in one tick. "
                                   "fix: cut away before t=68")
        self.assertEqual(lines[2], "QA WARN [camera hook]: the video is 540x960. fix: fix the size")
        self.assertTrue(lines[-1].startswith("QA line02: 1 FAIL, 2 WARN, 1 INFO -> "))
        self.assertIn("qa.json (the run continued; fix FAIL items and re-run, look at WARN seconds in the video)", lines[-1])
        ok = {"scene": "line01", "verdict": "OK", "issues": []}
        lines = []
        qa.print_report(ok, say=lines.append)
        self.assertEqual(lines, ["QA line01: OK"])
        s = qa.summarize([ok, rep])
        self.assertIn("2 checked): 1 FAIL, 0 WARN, 1 OK", s)
        self.assertIn("FAIL line02: teleport [creeper#1] 3.40 s; fast_camera [camera hook] 2.00 s; size [camera hook]", s)
        self.assertLess(s.index("line02"), s.index("line01"))
        self.assertEqual(qa.verdict(rep["issues"]), "FAIL")
        self.assertEqual(qa.verdict(rep["issues"][3:]), "OK")


class TestNeverCrash(unittest.TestCase):
    def setUp(self) -> None:
        qa.RAISE = False

    def test_malformed_logs(self) -> None:
        bad = [None, "junk", [], {}, {"player": None}, {"player": {"columns": ["t"], "rows": [[1], "x", None]}},
               {"player": {"columns": ["t", "rec", "x", "y", "z"], "rows": [[0, 0, "a", None, {}], [1, 1, 1, 2]]},
                "entities": {"x#1": None, "y#1": {"columns": "no"}, "z#1": {"columns": ["t", "x", "y", "z"],
                                                                             "rows": [[0, 1, 2, 3], [1, 1, 2, float("nan")]]}},
                "events": "bad", "origin": "here", "length": "long"},
               {"player": {"columns": COLS, "rows": [[t, t, 1.0, 64.0, 1.0, "yaw", 0, 1, 0, 0, 0, 0, 0, 20, 0]
                                                     for t in range(5)]}, "events": [None, {"name": 5}, {"name": "a.gone"}]}]
        for log in bad:
            out = qa.check_log(log, plan={"events": "x", "slow": [None, {"from": "a"}], "actions": [None, {"do": "dig"}]})
            self.assertIsInstance(out, list)
            for i in out:
                self.assertIn(i["level"], qa.LEVELS)
                qa.format_issue(i)

    def test_a_crashing_check_becomes_info(self) -> None:
        orig = qa._jitter
        try:
            qa._jitter = lambda *a: 1 / 0
            out = qa.check_log(make_log(player(line(40, 0.0))))
        finally:
            qa._jitter = orig
        self.assertEqual([(i["level"], i["kind"]) for i in out], [("INFO", "check_error")])
        self.assertIn("check jitter couldn't run: ZeroDivisionError", out[0]["msg"])

    def test_scene_dir_without_videos(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "log.json").write_text(json.dumps(make_log(player(line(60, 0.216)))))
        (tmp / "cameras_used.json").write_text(json.dumps([{"name": "hook"}]))
        rep = qa.check_scene(tmp)
        self.assertEqual(rep["verdict"], "OK")
        self.assertEqual(kinds(rep["issues"]), ["no_videos"])
        self.assertEqual(json.loads((tmp / "qa.json").read_text())["scene"], tmp.name)
        empty = qa.check_scene(tmp / "nope")
        self.assertEqual(empty["verdict"], "OK")
        self.assertIn("check_error", kinds(empty["issues"]))

    def test_log_checks_need_only_the_standard_library(self) -> None:
        code = ("import sys, json; sys.modules['numpy'] = None; sys.path.insert(0, sys.argv[1]); import qa; "
                "log = json.loads(sys.argv[2]); print(json.dumps(qa.check_log(log)))")
        cp = line(30, 0.0) + line(30, 0.0, start=(110.0, 64.0, 200.0))
        r = subprocess.run([sys.executable, "-c", code, str(TOOLS_DIR), json.dumps(make_log(player(line(60, 0.0)),
                            {"creeper#1": ent(cp)}))], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(kinds(json.loads(r.stdout)), ["teleport"])


# ---------------------------------------------------------------- video checks (tiny ffmpeg clips)
W, H = 180, 320
ENC = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True, timeout=120)


@unittest.skipUnless(HAVE_FFMPEG and HAVE_NUMPY, "needs ffmpeg and numpy")
class TestVideo(QATestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import numpy as np
        from PIL import Image
        cls.tmp = Path(tempfile.mkdtemp())
        t = cls.tmp
        rng = np.random.default_rng(3)
        blocks = rng.integers(0, 255, (H // 6 + 1, 2600 // 6 + 1), dtype=np.uint8)
        img = np.kron(blocks, np.ones((6, 6), np.uint8))[:H, :2600]
        Image.fromarray(np.stack([img, img // 2 + 60, 255 - img], -1)).save(t / "noise.png")
        ff("-f", "lavfi", "-i", f"testsrc=s={W}x{H}:r=30:d=2.6", "-vf",
           "drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill:enable='between(t,1,1.6)'", *ENC, t / "black.mp4")
        ff("-f", "lavfi", "-i", f"testsrc=s={W}x{H}:r=30:d=2", *ENC, t / "normal.mp4")
        # a pan over a textured picture: 16 px per frame at 180 px wide = 8.9% of the frame width (fast), 2 px = slow
        ff("-loop", "1", "-framerate", "30", "-i", t / "noise.png", "-vf", f"crop={W}:{H}:'n*16':0", "-t", "1.5",
           *ENC, t / "fast.mp4")
        ff("-loop", "1", "-framerate", "30", "-i", t / "noise.png", "-vf", f"crop={W}:{H}:'n*2':0", "-t", "1.5",
           *ENC, t / "slow.mp4")
        ff("-f", "lavfi", "-i", f"color=c=0x4060c0:s={W}x{H}:r=30:d=1.2", *ENC, t / "flat.mp4")
        ff("-loop", "1", "-framerate", "30", "-i", t / "noise.png", "-vf",
           f"crop={W}:{H}:0:0,lutyuv=y=val*0.35:enable='lt(mod(n\\,4)\\,2)'", "-t", "1.5", *ENC, t / "flicker.mp4")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_black_segment(self) -> None:
        issues = qa.check_video(self.tmp / "black.mp4", expect_size=(W, H))
        black = [i for i in issues if i["kind"] == "black"]
        self.assertEqual(len(black), 1, issues)
        self.assertEqual(black[0]["level"], "FAIL")
        self.assertAlmostEqual(black[0]["t0"], 1.0, delta=0.05)
        self.assertAlmostEqual(black[0]["t1"], 1.6, delta=0.1)
        # the same seconds inside a skip window (an edit effect) don't count
        skipped = qa.check_video(self.tmp / "black.mp4", expect_size=(W, H), skip=[[0.9, 1.7, "iris"]], smooth=False)
        self.assertNotIn("black", kinds(skipped))

    def test_normal_clip_is_clean(self) -> None:
        issues = qa.check_video(self.tmp / "normal.mp4", expect_size=(W, H), expect_duration=2.0)
        self.assertEqual([i for i in issues if i["level"] != "INFO"], [], issues)

    def test_size_and_duration(self) -> None:
        v = self.tmp / "normal.mp4"
        wrong_shape = qa.check_video(v, expect_size=(1920, 1080), smooth=False)
        self.assertEqual([(i["kind"], i["level"]) for i in wrong_shape], [("size", "FAIL")])
        self.assertIn("wrong shape", wrong_shape[0]["msg"])
        other_res = qa.check_video(v, expect_size=(360, 640), smooth=False)
        self.assertEqual([(i["kind"], i["level"]) for i in other_res], [("size", "WARN")])
        self.assertEqual(qa.check_video(v, expect_size=(360, 640), smooth=False, aspect_only=True), [])
        self.assertEqual(qa.check_video(v, expect_size=(360, 640), alt_sizes=[(W, H)], smooth=False), [])
        short = qa.check_video(v, expect_size=(W, H), expect_duration=10.0, smooth=False)
        self.assertEqual([(i["kind"], i["level"]) for i in short], [("short", "WARN")])

    def test_flat_picture(self) -> None:
        issues = qa.check_video(self.tmp / "flat.mp4", expect_size=(W, H), smooth=False)
        self.assertEqual([(i["kind"], i["level"]) for i in issues], [("flat", "WARN")])

    def test_flicker(self) -> None:
        issues = qa.check_video(self.tmp / "flicker.mp4", expect_size=(W, H), smooth=False)
        self.assertEqual([(i["kind"], i["level"]) for i in issues], [("flicker", "WARN")])

    def test_fast_camera(self) -> None:
        import check_smooth
        fast = check_smooth.analyse(str(self.tmp / "fast.mp4"))
        self.assertTrue(fast["fast_s"], fast)
        self.assertEqual(len(fast["fast_s"]), len(fast["fast_d"]))
        self.assertGreater(fast["fast_d"][0], 1.0)
        self.assertNotEqual(fast["verdict"], "OK")
        self.assertIn("1 too fast", check_smooth.line(fast))
        issues = qa.check_video(self.tmp / "fast.mp4", expect_size=(W, H), smooth=fast)
        self.assertEqual([(i["kind"], i["level"]) for i in issues], [("fast_camera", "WARN")])
        # qa runs the smoothness check itself when it isn't given one
        self.assertIn("fast_camera", kinds(qa.check_video(self.tmp / "fast.mp4", expect_size=(W, H))))

    def test_slow_pan_unchanged(self) -> None:
        import check_smooth
        r = check_smooth.analyse(str(self.tmp / "slow.mp4"))
        self.assertEqual((r["verdict"], r["fast_s"], r["backward_s"], r["lurch_s"]), ("OK", [], [], []))
        for key in ("video", "fps", "frames", "frozen_share", "frozen_s", "backward_s", "lurch_s", "lurch_size",
                    "skipped", "verdict"):
            self.assertIn(key, r)
        self.assertIn("0 too fast", check_smooth.line(r))
        self.assertTrue(check_smooth.line({k: v for k, v in r.items() if k not in ("fast_s", "fast_d")}))

    def test_smooth_json_entries_become_issues(self) -> None:
        r = {"video": "x.mp4", "frozen_share": 0.2, "frozen_s": [1.0, 1.1], "backward_s": [2.5], "lurch_s": [3.0],
             "fast_s": [4.0], "fast_d": [0.5], "verdict": "FAIL"}
        self.assertEqual(sorted((i["kind"], i["level"]) for i in qa.smooth_issues(r, "camera hook")),
                         [("backward", "FAIL"), ("fast_camera", "WARN"), ("frozen", "FAIL"), ("lurch", "WARN")])

    def test_scene_dir(self) -> None:
        d = self.tmp / "scene1"
        d.mkdir(exist_ok=True)
        shutil.copy(self.tmp / "black.mp4", d / "hook.mp4")
        shutil.copy(self.tmp / "slow.mp4", d / "pov.mp4")
        # 33 ticks logged: a camera without from/to covers replay ticks lead-10 .. last+10 = 2.6 s (black.mp4);
        # the pov camera covers t=0..30 = 1.5 s (slow.mp4)
        cp = line(16, 0.0) + line(17, 0.0, start=(110.0, 64.0, 200.0))
        (d / "log.json").write_text(json.dumps(make_log(player(line(33, 0.0)), {"creeper#1": ent(cp)})))
        (d / "plan.json").write_text(json.dumps({"name": "scene1", "export": {"width": W, "height": H}}))
        (d / "cameras_used.json").write_text(json.dumps([{"name": "hook"}, {"name": "pov", "pov": True, "from": 0,
                                                          "to": 30, "width": W * 2, "height": H * 2},
                                                         {"name": "orbit"}]))
        (d / "smooth.json").write_text(json.dumps([{"video": str(d / "hook.mp4"), "frozen_share": 0.0, "frozen_s": [],
                                                     "backward_s": [1.5], "lurch_s": [], "fast_s": [], "fast_d": [],
                                                     "verdict": "FAIL"}]))
        rep = qa.check_scene(d)
        got = {(i["where"], i["kind"], i["level"]) for i in rep["issues"]}
        self.assertTrue({("creeper#1", "teleport", "FAIL"), ("camera hook", "black", "FAIL"),
                         ("camera hook", "backward", "FAIL"), ("camera orbit", "missing", "WARN")} <= got, got)
        self.assertFalse([i for i in rep["issues"] if i["where"] == "camera pov" and i["level"] != "INFO"])
        self.assertEqual(rep["verdict"], "FAIL")
        self.assertEqual(json.loads((d / "qa.json").read_text())["verdict"], "FAIL")

    def test_edit(self) -> None:
        t = self.tmp
        ff("-f", "lavfi", "-i", f"testsrc=s={W}x{H}:r=30:d=5", "-f", "lavfi", "-i", "sine=f=440:d=5", "-shortest",
           *ENC, "-c:a", "aac", t / "short.mp4")
        ff("-f", "lavfi", "-i", "sine=f=300:d=4.6", t / "voice.wav")
        (t / "short_fx.json").write_text(json.dumps({"skip": [[0.85, 1.15, "cut"]]}))
        words = [{"w": "creepers", "t0": 0.05, "t1": 0.5}, {"w": "explode", "t0": 0.55, "t1": 1.0},
                 {"w": "when", "t0": 1.9, "t1": 2.1}, {"w": "close", "t0": 2.15, "t1": 4.5}]
        shots = [{"t": 0.0, "src": "s1/hook"}, {"t": 0.3, "src": "s1/pov"}, {"t": 0.55, "src": "s1/orbit"}]
        cfg = {"voice": "voice.wav", "out": "short.mp4", "format": "short", "size": [W, H]}
        rep = qa.check_edit(t / "short.mp4", cfg, words=words, shots=shots, here=t)
        got = {(i["kind"], i["level"]) for i in rep["issues"]}
        self.assertTrue({("pause", "WARN"), ("flash_cut", "WARN"), ("long_shot", "WARN")} <= got, got)
        self.assertNotIn("size", {k for k, _ in got})
        self.assertNotIn("late_voice", {k for k, _ in got})
        pause = next(i for i in rep["issues"] if i["kind"] == "pause")
        self.assertEqual((pause["t0"], pause["t1"]), (1.0, 1.9))
        self.assertTrue(Path(rep["file"]).name == "short_qa.json" and Path(rep["file"]).exists())
        self.assertEqual(json.loads(Path(rep["file"]).read_text())["issues"], rep["issues"])
        # the format's own size when edit.json gives none: same shape, other resolution
        rep2 = qa.check_edit(t / "short.mp4", {"voice": "voice.wav", "format": "short"}, words=words[:1], shots=[], here=t)
        self.assertIn(("size", "WARN"), {(i["kind"], i["level"]) for i in rep2["issues"]})
        late = qa.check_edit(t / "short.mp4", {"format": "short", "size": [W, H]},
                             words=[{"w": "so", "t0": 0.8, "t1": 1.0}], shots=[], here=t, smooth=False)
        self.assertIn("late_voice", kinds(late["issues"]))


if __name__ == "__main__":
    unittest.main()
