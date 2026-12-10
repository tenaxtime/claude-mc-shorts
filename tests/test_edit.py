"""Tests for engine/tools/edit.py (launcher discovery, Linux fonts, words.json loading)."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "engine" / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import edit  # noqa: E402


class TestLauncherAndGameJarPriority(unittest.TestCase):
    def test_launcher_dir_respects_mc_dir_and_os(self) -> None:
        self.assertEqual(edit.launcher_dir(windows=False, env={"MC_DIR": "/custom/mc"}), Path("/custom/mc"))

        with mock.patch("edit.sys.platform", "linux"):
            self.assertEqual(edit.launcher_dir(windows=False, env={}), Path.home() / ".minecraft")

        with mock.patch("edit.sys.platform", "darwin"):
            self.assertEqual(
                edit.launcher_dir(windows=False, env={}),
                Path.home() / "Library/Application Support/minecraft",
            )

        win_dir = edit.launcher_dir(windows=True, env={"APPDATA": "C:/Users/Test/AppData/Roaming"})
        self.assertEqual(win_dir, Path("C:/Users/Test/AppData/Roaming") / ".minecraft")

    def test_launcher_dirs_linux_includes_standard_and_third_party(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            xdg = home / ".local/share"
            with (
                mock.patch("edit.sys.platform", "linux"),
                mock.patch("edit.Path.home", return_value=home),
            ):
                dirs = edit.launcher_dirs(
                    windows=False,
                    env={"XDG_DATA_HOME": str(xdg)},
                    mc_dir=str(home / "explicit-mc"),
                )
            self.assertEqual(dirs[0], home / "explicit-mc")
            self.assertIn(home / ".minecraft", dirs)
            self.assertIn(home / ".var/app/com.mojang.Minecraft/.minecraft", dirs)
            self.assertIn(xdg / "PrismLauncher", dirs)
            self.assertIn(xdg / "multimc", dirs)
            self.assertIn(home / ".tlauncher", dirs)

    def test_game_jar_priority_mc_dir_over_loom_over_launcher(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mc = "1.21.11"

            loom_root = root / "gradle" / "caches" / "fabric-loom"
            loom_jar = loom_root / mc / "minecraft-client.jar"
            loom_jar.parent.mkdir(parents=True)
            loom_jar.write_bytes(b"loom")

            std_root = root / "std_mc"
            std_jar = std_root / "versions" / mc / f"{mc}.jar"
            std_jar.parent.mkdir(parents=True)
            std_jar.write_bytes(b"std")

            explicit_root = root / "explicit_mc"
            explicit_jar = explicit_root / "versions" / mc / f"{mc}.jar"
            explicit_jar.parent.mkdir(parents=True)
            explicit_jar.write_bytes(b"explicit")

            with (
                mock.patch("edit._mc_version", return_value=mc),
                mock.patch.object(edit, "GRADLE", root / "gradle"),
                mock.patch("edit.launcher_dirs", return_value=[std_root]),
                mock.patch.dict(os.environ, {}, clear=False),
            ):
                os.environ.pop("MC_DIR", None)
                # 1. Explicit --mc-dir wins over Loom and standard launcher
                self.assertEqual(edit.game_jar(mc_dir=str(explicit_root)), explicit_jar)
                # 2. Loom cache wins over standard launcher
                self.assertEqual(edit.game_jar(mc_dir=None), loom_jar)
                # 3. Standard launcher used when Loom cache has no jar
                loom_jar.unlink()
                self.assertEqual(edit.game_jar(mc_dir=None), std_jar)


class TestPlainCaptionLinuxFontFallback(unittest.TestCase):
    def test_plain_caption_uses_fc_match_and_loads_default_fallback(self) -> None:
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow not installed in system Python")

        fc_proc = mock.Mock(returncode=0, stdout="/nonexistent/fc-font.ttf\n")
        with (
            mock.patch("edit.shutil.which", return_value="/usr/bin/fc-match"),
            mock.patch("edit.subprocess.run", return_value=fc_proc) as run_mock,
            mock.patch("edit.os.path.exists", return_value=False),
        ):
            img = edit.plain_caption([("hello", "w"), ("world", "y")], font_size=48)
            self.assertGreater(img.width, 0)
            self.assertGreater(img.height, 0)
            run_mock.assert_called_once()
            self.assertEqual(run_mock.call_args[0][0][:2], ["fc-match", "-f"])


class TestWordsJsonAndPhraseTime(unittest.TestCase):
    def test_phrase_time_first_and_nth_occurrence(self) -> None:
        words = [
            {"w": "first", "t0": 0.1, "t1": 0.3},
            {"w": "level", "t0": 0.4, "t1": 0.6},
            {"w": "ten", "t0": 0.7, "t1": 0.9},
            {"w": "again", "t0": 1.0, "t1": 1.2},
            {"w": "level", "t0": 1.5, "t1": 1.7},
            {"w": "ten!", "t0": 1.8, "t1": 2.0},
        ]
        self.assertAlmostEqual(edit.phrase_time(words, "level ten"), 0.4)
        self.assertAlmostEqual(edit.phrase_time(words, "level ten#2"), 1.5)

    def test_build_loads_words_json_without_whisper(self) -> None:
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow not installed in system Python")

        with tempfile.TemporaryDirectory() as td:
            here = Path(td)
            words_path = here / "words.json"
            words_path.write_text(
                json.dumps([
                    {"w": "hello", "t0": 0.0, "t1": 0.4},
                    {"w": "world", "t0": 0.5, "t1": 0.9},
                    {"w": "creeper", "t0": 1.2, "t1": 1.6},
                ]),
                encoding="utf-8",
            )
            cfg = {
                "voice": "voice.wav",
                "words": "words.json",
                "shots": [
                    {"at": 0, "src": "scene1/cam1", "start": 0},
                    {"at": "creeper", "src": "scene1/cam1", "start": 1},
                ],
            }
            with (
                mock.patch("edit.whisper_words") as whisper_mock,
                mock.patch("edit.dur", return_value=3.0),
            ):
                with self.assertRaises(SystemExit) as ctx:
                    edit.build(cfg, here, here / "voice.wav", here / "out.mp4", here / "scenes", td)

            whisper_mock.assert_not_called()
            self.assertIn("no recording for scene scene1", str(ctx.exception))

    def test_preflight_validates_graphics_before_running_ffmpeg(self) -> None:
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow not installed in system Python")

        with tempfile.TemporaryDirectory() as td:
            here = Path(td)
            sc_dir = here / "scenes" / "s1"
            sc_dir.mkdir(parents=True)
            (sc_dir / "cam.mp4").write_bytes(b"fake")
            (sc_dir / "log.json").write_text(
                json.dumps({
                    "origin": [0, 0, 0],
                    "lead": 20,
                    "length": 60,
                    "player": {"columns": ["t", "rec"], "rows": [[0, 20], [60, 80]]},
                    "entities": {},
                    "events": [{"t": 0, "rec": 20, "name": "start"}],
                }),
                encoding="utf-8",
            )
            words = [{"w": "hello", "t0": 0.0, "t1": 0.4}, {"w": "world", "t0": 0.5, "t1": 0.9}]
            cfg = {
                "voice": "voice.wav",
                "words": words,
                "shots": [{"at": 0, "src": "s1/cam", "start": 0}],
                "graphics": [{"kind": "text", "text": "HI", "at": "missing phrase", "dur": 1.0}],
            }
            with (
                mock.patch("edit.dur", return_value=2.0),
                mock.patch("edit.font_sheet", return_value=mock.Mock()),
                mock.patch("edit.run") as ffmpeg_mock,
            ):
                with self.assertRaises(SystemExit) as ctx:
                    edit.build(cfg, here, here / "voice.wav", here / "out.mp4", here / "scenes", td)
            self.assertIn("missing phrase", str(ctx.exception))
            ffmpeg_mock.assert_not_called()

            # Valid config with check_only=True should succeed without running ffmpeg
            cfg["graphics"][0]["at"] = "hello"
            with (
                mock.patch("edit.dur", return_value=2.0),
                mock.patch("edit.font_sheet", return_value=mock.Mock()),
                mock.patch("edit.run") as ffmpeg_mock,
            ):
                edit.build(cfg, here, here / "voice.wav", here / "out.mp4", here / "scenes", td, check_only=True)
            ffmpeg_mock.assert_not_called()


def _scene_dir(root: Path, cams: dict, used: list | None = None) -> Path:
    """A recorded scene folder: log.json (rec = t + 20, video starts at rec 10), the given camera files."""
    sc = root / "scenes" / "s1"
    sc.mkdir(parents=True, exist_ok=True)
    (sc / "log.json").write_text(json.dumps({
        "origin": [0, 0, 0], "lead": 20, "length": 80,
        "player": {"columns": ["t", "rec"], "rows": [[0, 20], [40, 60], [80, 100]]},
        "entities": {}, "events": [{"t": 0, "rec": 20, "name": "start"}, {"t": 40, "rec": 60, "name": "mid"}],
    }), encoding="utf-8")
    for name, data in cams.items():
        (sc / f"{name}.mp4").write_bytes(data)
    if used is not None:
        (sc / "cameras_used.json").write_text(json.dumps(used), encoding="utf-8")
    return sc


WORDS = [{"w": "hello", "t0": 0.0, "t1": 0.4}, {"w": "world", "t0": 0.5, "t1": 0.9},
         {"w": "creeper", "t0": 1.2, "t1": 1.6}, {"w": "boom.", "t0": 1.8, "t1": 2.2}]


class TestFormatResolutionAndLayout(unittest.TestCase):
    def test_resolve_format(self) -> None:
        self.assertEqual(edit.resolve_format({}), ("short", 1080, 1920))
        self.assertEqual(edit.resolve_format({"format": "wide"}), ("wide", 1920, 1080))
        self.assertEqual(edit.resolve_format({"format": "long-form"}), ("wide", 1920, 1080))
        self.assertEqual(edit.resolve_format({"size": [1280, 720]}), ("wide", 1280, 720))
        self.assertEqual(edit.resolve_format({"size": [721, 1279]}), ("short", 720, 1280))   # even sizes for H.264
        with redirect_stdout(io.StringIO()):     # a size that contradicts the format: the size wins
            self.assertEqual(edit.resolve_format({"format": "short", "size": [1920, 1080]}), ("wide", 1920, 1080))
        for bad in ({"format": "square"}, {"size": [0, 1080]}, {"size": "1920x1080"}, {"size": [1920]}):
            with self.assertRaises(SystemExit):
                edit.resolve_format(bad)
        # the module-level names stay the short defaults
        self.assertEqual((edit.W, edit.H, edit.FPS), (1080, 1920, 30))

    def test_layout_short_is_unchanged_and_wide_has_its_own(self) -> None:
        s = edit.layout("short", 1080, 1920)
        self.assertEqual((s["cap_y"], s["cap_scale"], s["cap_small"], s["cap_max_w"], s["cap_font"]), (1150, 7, 5, 1000, 78))
        self.assertEqual((s["band_y"], s["text_size"], s["text_y"], s["chat_y"], s["iris_far"]), (1310, 12, 700, 1000, 1400))
        self.assertEqual(s["death"], (9, 470, 4, 640, 860, 960))
        self.assertEqual(s["pointer"], ((760, 1240), (600, 895)))
        w = edit.layout("wide", 1920, 1080)
        self.assertEqual((w["cap_y"], w["cap_scale"], w["max_words"]), (860, 5, 4))
        self.assertTrue(860 <= w["cap_y"] <= 900)
        self.assertEqual((w["text_size"], w["text_y"], w["iris_y"], w["chat_y"]), (10, 380, 480, 760))
        last_button = w["death"][5] + w["button_h"]
        self.assertLess(last_button, 1080)
        small = edit.layout("wide", 1280, 720)        # a custom size scales the defaults
        self.assertEqual(small["cap_y"], round(860 * 720 / 1080))

    def test_thumbnails_keep_the_video_shape(self) -> None:
        self.assertEqual(edit.thumb_size(1080, 1920), (216, 384))
        self.assertEqual(edit.thumb_size(1920, 1080), (384, 216))


class TestFilterGraphs(unittest.TestCase):
    def _r(self, **kw):
        r = {"d": 2.0, "speed": 1.0, "src": Path("a.mp4"), "ss": 1.0, "hold": 0.0, "pov_crop": False}
        r.update(kw)
        return r

    def test_wide_graph_covers_and_crops_never_stretches(self) -> None:
        W, H = 1920, 1080
        L = edit.layout("wide", W, H)
        band = {"src": Path("pov.mp4"), "ss": 1.0, "hold": 0.0, "hud": edit.hud_band("wide", W, H, L, (1920, 1080), 5)}
        r = self._r(split={"src": Path("b.mp4"), "ss": 0.5, "hold": 0.0}, band=band)
        ins, fc = edit.shot_graph({"shake": [0.3]}, r, False, (W, H), L)
        self.assertIn("scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1", fc)
        self.assertNotIn("scale=1920:1080,", fc)                       # no plain stretch
        self.assertNotIn(":1920:", fc)                                  # no 1920-tall crops from the short layout
        self.assertNotIn("1310", fc)
        self.assertIn("crop=960:1080:480:0", fc)                       # the middle half of the actual frame
        self.assertIn("drawbox=x=958:y=0:w=4:h=1080", fc)
        # the HUD: guiScale 5 asked, Minecraft draws 4 at 1080 rows; bottom-centre at the size the game draws it
        self.assertIn("crop=744:176:588:904,scale=744:176:flags=neighbor", fc)
        self.assertIn("overlay=588:904:shortest=1", fc)
        self.assertIn("s=1920x1080", fc)
        self.assertEqual(ins.count("-i"), 3)

    def test_short_graph_keeps_the_old_band_and_pov_crop(self) -> None:
        W, H = 1080, 1920
        L = edit.layout("short", W, H)
        band = {"src": Path("pov.mp4"), "ss": 1.0, "hold": 0.0, "hud": edit.hud_band("short", W, H, L, (1620, 2880), 5)}
        r = self._r(pov_crop=True, split={"src": Path("b.mp4"), "ss": 0.5, "hold": 0.0}, band=band)
        ins, fc = edit.shot_graph({}, r, True, (W, H), L)
        self.assertTrue(fc.startswith("[0:v]crop=1080:1920:270:960,scale=1080:1920:force_original_aspect_ratio=increase,"
                                      "crop=1080:1920,setsar=1,"), fc)
        self.assertIn("crop=540:1920:270:0", fc)
        self.assertIn("drawbox=x=538:y=0:w=4:h=1920", fc)
        self.assertIn("[2:v]crop=540:210:330:2670,scale=1080:420:flags=neighbor,setpts=(PTS-STARTPTS)/1.0[band]", fc)
        self.assertIn("overlay=0:1310:shortest=1", fc)
        self.assertNotIn("tpad", fc)

    def test_hold_pads_the_end_with_the_last_frame(self) -> None:
        L = edit.layout("wide", 1920, 1080)
        ins, fc = edit.shot_graph({}, self._r(hold=1.5), False, (1920, 1080), L)
        self.assertIn("tpad=stop_mode=clone:stop_duration=1.500", fc)
        self.assertLess(fc.index("fps=30"), fc.index("tpad"))


class TestPreflightWarnings(unittest.TestCase):
    def _build_check(self, here: Path, cfg: dict, probes: dict) -> str:
        buf = io.StringIO()
        with (
            mock.patch("edit.dur", return_value=3.0),
            mock.patch("edit.probe", side_effect=lambda f: probes.get(Path(f).name)),
            mock.patch("edit.run") as ffmpeg_mock,
            redirect_stdout(buf),
        ):
            edit.build(cfg, here, here / "voice.wav", here / "out.mp4", here / "scenes", str(here), check_only=True)
        ffmpeg_mock.assert_not_called()
        return buf.getvalue()

    def test_aspect_mismatch_and_too_short_sources_warn(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            here = Path(td)
            _scene_dir(here, {"hook": b"x", "wide": b"x"})
            cfg = {"format": "wide", "voice": "voice.wav", "words": WORDS, "captions": {"style": "plain"},
                   "shots": [{"at": 0, "src": "s1/hook", "start": 0}, {"at": "creeper", "src": "s1/wide", "start": "mid"}]}
            # hook: a vertical export; wide: right shape but 2.5 s long, while shot 2 needs 2.0 + 2.15 s
            out = self._build_check(here, cfg, {"hook.mp4": (1080, 1920, 10.0), "wide.mp4": (1920, 1080, 2.5)})
        self.assertIn("WARN shot 1: s1/hook is 1080x1920 (9:16) but this edit is wide (16:9): it will be centre-cropped; "
                      "re-export the camera in the wide format", out)
        self.assertRegex(out, r"WARN shot 2 \(s1/wide\) needs 2\.\d\d s of video from 2\.\d\d s but only 0\.\d\d s is left: "
                              r"\d\.\d\d s missing")
        self.assertIn("edit check OK: wide 1920x1080 (16:9), 2 shots", out)

    def test_short_edit_with_matching_sources_is_quiet(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            here = Path(td)
            _scene_dir(here, {"hook": b"x", "pov": b"x"},
                       used=[{"name": "hook"}, {"name": "pov", "pov": True, "width": 1620, "height": 2880}])
            cfg = {"voice": "voice.wav", "words": WORDS, "captions": {"style": "plain"},
                   "shots": [{"at": 0, "src": "s1/hook", "start": 0, "band": "s1/pov"},
                             {"at": "creeper", "src": "s1/pov", "start": 0}]}
            out = self._build_check(here, cfg, {"hook.mp4": (1080, 1920, 10.0), "pov.mp4": (1620, 2880, 10.0)})
        self.assertNotIn("WARN", out)
        self.assertIn("edit check OK: short 1080x1920 (9:16)", out)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg and ffprobe")
class TestRenderSmallWide(unittest.TestCase):
    """A real (tiny) render: cover-cropped sources, a split, a band, and a source too short for its shot."""

    def test_render_keeps_size_and_length(self) -> None:
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow not installed")
        with tempfile.TemporaryDirectory() as td:
            here = Path(td)
            sc = _scene_dir(here, {}, used=[{"name": "cam"}, {"name": "tall"}, {"name": "pov", "pov": True, "guiScale": 5}])

            def clip(name, size, secs, src="testsrc2"):
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"{src}=s={size}:r=30:d={secs}",
                                "-f", "lavfi", "-i", f"sine=f=300:d={secs}", "-c:v", "libx264", "-preset", "ultrafast",
                                "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(sc / f"{name}.mp4")], check=True)
            clip("cam", "320x180", 4)
            clip("tall", "180x320", 4)
            clip("pov", "640x360", 2.2, "smptebars")   # too short for the last shot
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=200:d=3", "-ar", "48000",
                            str(here / "voice.wav")], check=True)
            cfg = {"format": "wide", "size": [320, 180], "voice": "voice.wav", "words": WORDS, "out": "wide.mp4",
                   "captions": False,
                   "shots": [{"at": 0, "src": "s1/cam", "start": 0, "band": "s1/pov"},
                             {"at": "world", "src": "s1/tall", "start": 0, "split": {"src": "s1/cam", "start": 0}},
                             {"at": "creeper", "src": "s1/pov", "start": "mid", "shake": [0.2]}]}
            buf = io.StringIO()
            with mock.patch("edit.font_sheet", return_value=None), redirect_stdout(buf):
                edit.build(cfg, here, here / "voice.wav", here / "wide.mp4", here / "scenes", td)
            out = buf.getvalue()
            self.assertIn("s1/tall is 180x320 (9:16) but this edit is wide (16:9)", out)
            self.assertIn("shot 3 (s1/pov) needs", out)
            info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                                       "stream=codec_type,width,height:format=duration", "-of", "json",
                                                       str(here / "wide.mp4")]))
            v = next(st for st in info["streams"] if st["codec_type"] == "video")
            self.assertEqual((v["width"], v["height"]), (320, 180))
            self.assertAlmostEqual(float(info["format"]["duration"]), 3.35, delta=0.1)   # voice + tail, never short
            from PIL import Image
            with Image.open(here / "wide_cuts.png") as cuts:
                self.assertEqual(cuts.size, (384 * 3, 216))


if __name__ == "__main__":
    unittest.main()
