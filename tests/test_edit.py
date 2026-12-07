"""Tests for engine/tools/edit.py (launcher discovery, Linux fonts, words.json loading)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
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


if __name__ == "__main__":
    unittest.main()
