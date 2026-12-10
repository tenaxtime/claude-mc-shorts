"""Tests for mcs.py, the step-by-step project helper."""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import mcs  # noqa: E402


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = mcs.main(argv)
    return rc, buf.getvalue()


class TestNewAndNext(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.base = Path(self.td.name).resolve()

    def tearDown(self) -> None:
        self.td.cleanup()

    def make(self, fmt: str = "short") -> Path:
        rc, out = run(["new", "Warden Escape", "--format", fmt, "--dir", str(self.base)])
        self.assertEqual(rc, 0)
        proj = self.base / "warden-escape"
        self.assertIn(str(proj), out)
        return proj

    def test_new_writes_project_json_and_steps(self) -> None:
        proj = self.make("wide")
        meta = json.loads((proj / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["format"], "wide")
        self.assertEqual(meta["out"], "video.mp4")
        self.assertTrue((proj / "plans").is_dir())
        self.assertIn("16:9", (proj / "STEPS.md").read_text(encoding="utf-8"))

    def test_new_rejects_unknown_format(self) -> None:
        with self.assertRaises(SystemExit):
            run(["new", "x", "--format", "square", "--dir", str(self.base)])

    def test_format_aliases(self) -> None:
        self.assertEqual(mcs.norm_format("16:9"), "wide")
        self.assertEqual(mcs.norm_format("Shorts"), "short")
        self.assertEqual(mcs.norm_format(None), "short")

    def test_next_walks_the_steps_in_order(self) -> None:
        proj = self.make()
        with mock.patch.object(mcs, "_script_check", return_value=(False, "")), \
                mock.patch.object(mcs, "_plans_check", return_value=(False, "")):
            _, out = run(["next", str(proj)])
            self.assertIn("STEP 1 of 9: TOPIC", out)
            (proj / "1-topic.md").write_text("Title: a\nFormat: b\nHook: c\nWhy: d\nTwist: e\n", encoding="utf-8")
            _, out = run(["next", str(proj)])
            self.assertIn("STEP 2 of 9: FACTS", out)
            (proj / "2-facts.md").write_text("claim | source | version\n" * 3, encoding="utf-8")
            (proj / "script.txt").write_text("One line here.\nAnother line.\n", encoding="utf-8")
            _, out = run(["next", str(proj)])
            self.assertIn("STEP 3 of 9: SCRIPT", out)   # the script check (mocked) didn't pass
        with mock.patch.object(mcs, "_script_check", return_value=(True, "")), \
                mock.patch.object(mcs, "_plans_check", return_value=(False, "")):
            _, out = run(["next", str(proj)])
            self.assertIn("STEP 4 of 9: VOICE", out)
            self.assertIn("voice", out)

    def test_a_later_step_never_counts_before_an_earlier_one(self) -> None:
        proj = self.make()
        (proj / "5-shots.md").write_text("| 1 | words | screen | build | line01/hook |\n", encoding="utf-8")
        with mock.patch.object(mcs, "_script_check", return_value=(False, "")), \
                mock.patch.object(mcs, "_plans_check", return_value=(True, "")):
            done, _ = mcs.status(mcs.Project(proj))
        self.assertEqual(done, [False] * 9)

    def test_outside_a_project_explains_how_to_start(self) -> None:
        with self.assertRaises(SystemExit) as cm:
            mcs.find_project(str(self.base))
        self.assertIn("new", str(cm.exception))


class TestTemplates(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        base = Path(self.td.name).resolve()
        run(["new", "Diamond Rain", "--dir", str(base)])
        self.proj = base / "diamond-rain"

    def tearDown(self) -> None:
        self.td.cleanup()

    def test_plan_template_is_sized_from_lines_json_and_prefixed(self) -> None:
        (self.proj / "lines.json").write_text(json.dumps([
            {"line": 1, "t0": 0.0, "t1": 2.5, "dur": 2.5, "ticks": 50, "text": "a"},
            {"line": 2, "t0": 2.6, "t1": 5.0, "dur": 2.4, "ticks": 48, "text": "b"},
        ]), encoding="utf-8")
        rc, _ = run(["template", "plan", "line02", "--project", str(self.proj), "--write"])
        self.assertEqual(rc, 0)
        plan = json.loads((self.proj / "plans" / "line02.json").read_text(encoding="utf-8"))
        self.assertEqual(plan["name"], "diamond-rain-line02")
        self.assertEqual(plan["length"], 68)   # the line's ticks + a little room
        self.assertEqual(plan["format"], "short")
        self.assertEqual((plan["export"]["width"], plan["export"]["height"]), (1080, 1920))
        for cam in plan["cameras"]:
            self.assertLessEqual(cam["to"], plan["length"])

    def test_plan_template_wide_and_no_overwrite(self) -> None:
        plan = mcs.plan_template("line01", "wide", 90)
        self.assertEqual((plan["export"]["width"], plan["export"]["height"]), (1920, 1080))
        run(["template", "plan", "line01", "--project", str(self.proj), "--write"])
        with self.assertRaises(SystemExit):
            run(["template", "plan", "line01", "--project", str(self.proj), "--write"])

    def test_plan_template_to_path_for_fact_tests(self) -> None:
        run(["template", "plan", "fact01", "--project", str(self.proj), "--to", "facts/fact01.json"])
        self.assertTrue((self.proj / "facts" / "fact01.json").is_file())
        self.assertFalse((self.proj / "plans" / "fact01.json").exists())

    def test_plan_template_passes_scene_check(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "engine" / "tools"))
        import scene  # noqa: E402
        path = self.proj / "plans" / "line01.json"
        path.write_text(json.dumps(mcs.plan_template("line01", "short", 80)), encoding="utf-8")
        plans = scene.load_plans([str(path)], write_expanded=False)
        scene.validate_plans(plans)   # raises SystemExit on any problem

    def test_edit_template_one_shot_per_line_with_unique_phrases(self) -> None:
        (self.proj / "script.txt").write_text(
            "The creeper waits.\nThe creeper waits again.\nThen it explodes.\n", encoding="utf-8")
        (self.proj / "plans" / "line01.json").write_text(json.dumps(mcs.plan_template("line01", "short", 80, "dr-")),
                                                         encoding="utf-8")
        cfg = mcs.edit_template(mcs.Project(self.proj))
        self.assertEqual(cfg["format"], "short")
        self.assertEqual(cfg["scenes"], "scenes")
        ats = [s["at"] for s in cfg["shots"]]
        self.assertEqual(ats, [0, "the creeper waits#2", "then it explodes"])
        self.assertTrue(all(s["src"] == "dr-line01/hook" for s in cfg["shots"]))

    def test_edit_template_phrases_resolve_with_edit_phrase_time(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "engine" / "tools"))
        import edit  # noqa: E402
        script = "Hide behind glass.\nThe creeper never sees you.\nGlass beats creepers.\n"
        (self.proj / "script.txt").write_text(script, encoding="utf-8")
        words, t = [], 0.0
        for w in script.split():
            words.append({"w": w, "t0": round(t, 3), "t1": round(t + 0.2, 3)})
            t += 0.25
        (self.proj / "words.json").write_text(json.dumps(words), encoding="utf-8")
        mcs.write_lines(mcs.Project(self.proj), quiet=True)
        cfg = mcs.edit_template(mcs.Project(self.proj))
        times = [edit.phrase_time(words, s["at"]) for s in cfg["shots"][1:]]
        self.assertEqual(times, sorted(times))
        self.assertGreater(times[0], 0)


class TestWrappers(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        base = Path(self.td.name).resolve()
        run(["new", "Tnt Duper", "--format", "wide", "--dir", str(base)])
        self.proj = base / "tnt-duper"
        for name in ("line01", "line02"):
            (self.proj / "plans" / f"{name}.json").write_text(
                json.dumps(mcs.plan_template(name, "wide", 80, "tnt-")), encoding="utf-8")

    def tearDown(self) -> None:
        self.td.cleanup()

    def calls(self, argv: list[str]) -> list[list[str]]:
        seen: list[list[str]] = []

        def fake(args, capture=False):
            seen.append([str(a) for a in args])
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(mcs, "run_tool", side_effect=fake):
            run(argv)
        return seen

    def test_preview_passes_every_plan_format_and_project_out(self) -> None:
        (c,) = self.calls(["preview", str(self.proj)])
        self.assertIn("--preview", c)
        self.assertIn("--keep-open", c)
        self.assertEqual(c[c.index("--format") + 1], "wide")
        self.assertEqual(Path(c[c.index("--out") + 1]), self.proj / "scenes")
        self.assertEqual(sum(1 for x in c if x.endswith(".json")), 2)   # no shell glob needed (PowerShell-safe)

    def test_film_records_new_plans_and_reexports_recorded_ones(self) -> None:
        rec = self.proj / "scenes" / "tnt-line01"
        rec.mkdir(parents=True)
        (rec / "log.json").write_text("{}", encoding="utf-8")
        (rec / "replay.zip").write_bytes(b"zip")
        os.utime(rec / "replay.zip", (9e9, 9e9))   # recorded after the plan was written
        calls = self.calls(["film", str(self.proj)])
        self.assertEqual(len(calls), 2)
        fresh, again = calls
        self.assertNotIn("--export", fresh)
        self.assertTrue(any(x.endswith("line02.json") for x in fresh))
        self.assertIn("--export", again)
        self.assertTrue(any(x.endswith("line01.json") for x in again))

    def test_film_only_named_scenes(self) -> None:
        (c,) = self.calls(["film", str(self.proj), "line02"])
        self.assertTrue(any(x.endswith("line02.json") for x in c))
        self.assertFalse(any(x.endswith("line01.json") for x in c))

    def test_voice_passes_extra_flags_to_tts(self) -> None:
        (self.proj / "script.txt").write_text("A whole line of script.\n", encoding="utf-8")
        with mock.patch.object(mcs, "write_lines"):
            (c,) = self.calls(["voice", str(self.proj), "--provider", "edge", "--speed", "1.1"])
        self.assertIn("speak", c)
        self.assertEqual(c[c.index("--provider") + 1], "edge")
        self.assertEqual(c[c.index("--speed") + 1], "1.1")
        self.assertEqual(Path(c[c.index("--out") + 1]), self.proj / "voice.wav")

    def test_commands_quote_paths_with_spaces(self) -> None:
        line = mcs.cmd_line(Path("/a b/mcs.py"), "next")
        self.assertIn("'/a b/mcs.py'" if os.name != "nt" else '"/a b/mcs.py"', line)


if __name__ == "__main__":
    unittest.main()
