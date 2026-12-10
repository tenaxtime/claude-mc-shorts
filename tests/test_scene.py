"""Tests for engine/tools/scene.py (cross-platform Linux, macOS, Windows, and headless support)."""
from __future__ import annotations

import argparse
import io
import json
import os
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

import scene  # noqa: E402


class TestJdkUrlAndOsDetection(unittest.TestCase):
    def test_jdk_url_linux_mac_windows(self) -> None:
        cases = [
            ("Linux", "x86_64", "x64", "linux/x64"),
            ("Linux", "aarch64", "aarch64", "linux/aarch64"),
            ("Darwin", "arm64", "aarch64", "mac/aarch64"),
            ("Darwin", "x86_64", "x64", "mac/x64"),
            ("Windows", "AMD64", "x64", "windows/x64"),
            ("Windows", "ARM64", "x64", "windows/x64"),
        ]
        for sys_name, machine, expected_arch, expected_seg in cases:
            with (
                mock.patch("scene.platform.system", return_value=sys_name),
                mock.patch("scene.platform.machine", return_value=machine),
            ):
                arch, url = scene.jdk_url()
                self.assertEqual(arch, expected_arch)
                self.assertIn(f"/{expected_seg}/jdk/hotspot/normal/eclipse", url)


class TestDoctorAcrossOsesAndDistros(unittest.TestCase):
    def _run_doctor(
        self,
        *,
        sys_name: str,
        machine: str,
        win: bool,
        linux: bool,
        which_map: dict[str, str | None],
        env: dict[str, str],
        dri: list[Path] | None = None,
        tts_info: tuple[bool, str, str] = (True, "tts: edge (en-US-AndrewNeural)", ""),
    ) -> tuple[int, str]:
        buf = io.StringIO()
        fake_root = Path(tempfile.mkdtemp(prefix="scene-doc-"))
        (fake_root / "tools").mkdir(parents=True, exist_ok=True)
        (fake_root / "gradlew.bat").write_text("@echo off\n", encoding="utf-8")
        (fake_root / "gradlew").write_text("#!/bin/sh\n", encoding="utf-8")
        os.chmod(fake_root / "gradlew", 0o755)

        def fake_which(cmd: str) -> str | None:
            return which_map.get(cmd)

        fake_usage = mock.Mock(free=20 * 10**9)
        with (
            mock.patch.object(scene, "ROOT", fake_root),
            mock.patch.object(scene, "RUN", fake_root / "run"),
            mock.patch.object(scene, "LOCK", fake_root / "run" / ".game-lock"),
            mock.patch.object(scene, "WIN", win),
            mock.patch.object(scene, "LINUX", linux),
            mock.patch.object(scene, "PYCMD", "python" if win else "python3"),
            mock.patch("scene.platform.system", return_value=sys_name),
            mock.patch("scene.platform.machine", return_value=machine),
            mock.patch("scene.java_home", return_value=None),
            mock.patch("scene.flashback_jar", return_value=None),
            mock.patch("scene.whisper_cli", return_value=None),
            mock.patch("scene.game_running", return_value=False),
            mock.patch("scene.shutil.which", side_effect=fake_which),
            mock.patch("scene.shutil.disk_usage", return_value=fake_usage),
            mock.patch("scene._linux_dri_devices", return_value=dri or []),
            mock.patch("scene._linux_gl_renderer", return_value=(False, "")),
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch("_pyenv.missing", return_value=[]),
            mock.patch("_pyenv.has_module", return_value=False),
            mock.patch("tts.doctor_info", return_value=tts_info),
            redirect_stdout(buf),
        ):
            rc = scene.doctor(None)
        return rc, buf.getvalue()

    def test_linux_distros_fix_hints_and_tts(self) -> None:
        distro_cases = [
            ("apt-get", "sudo apt-get update && sudo apt-get install -y ffmpeg", "sudo apt-get update && sudo apt-get install -y xvfb"),
            ("pacman", "sudo pacman -S --needed ffmpeg", "sudo pacman -S --needed xorg-server-xvfb"),
            ("dnf", "sudo dnf install -y ffmpeg", "sudo dnf install -y xorg-x11-server-Xvfb"),
            ("zypper", "sudo zypper install -y ffmpeg", "sudo zypper install -y xvfb-run"),
            ("nix", "nix-env -iA nixpkgs.ffmpeg", "nix-env -iA nixpkgs.xvfb-run"),
        ]
        for pm_bin, exp_ff, exp_xvfb in distro_cases:
            rc, out = self._run_doctor(
                sys_name="Linux",
                machine="x86_64",
                win=False,
                linux=True,
                which_map={pm_bin: f"/usr/bin/{pm_bin}"},
                env={},
                tts_info=(True, "tts: edge (en-US-AndrewNeural)", ""),
            )
            self.assertEqual(rc, 1)
            self.assertIn("[OK  ] OS: Linux (x86_64)", out)
            self.assertIn(exp_ff, out)
            self.assertIn(exp_xvfb, out)
            self.assertIn("LIBGL_ALWAYS_SOFTWARE=1", out)
            self.assertIn("[OK  ] tts: edge (en-US-AndrewNeural)", out)

    def test_macos_and_windows_doctor_output(self) -> None:
        rc_mac, out_mac = self._run_doctor(
            sys_name="Darwin",
            machine="arm64",
            win=False,
            linux=False,
            which_map={},
            env={},
            tts_info=(False, "tts: elevenlabs missing ELEVENLABS_API_KEY", "set ELEVENLABS_API_KEY"),
        )
        self.assertEqual(rc_mac, 1)
        self.assertIn("[OK  ] OS: macOS (arm64)", out_mac)
        self.assertIn("brew install ffmpeg", out_mac)
        self.assertIn("tts: elevenlabs missing ELEVENLABS_API_KEY", out_mac)
        self.assertIn("set ELEVENLABS_API_KEY", out_mac)

        rc_win, out_win = self._run_doctor(
            sys_name="Windows",
            machine="AMD64",
            win=True,
            linux=False,
            which_map={},
            env={},
        )
        self.assertEqual(rc_win, 1)
        self.assertIn("[OK  ] OS: Windows (AMD64)", out_win)
        self.assertIn("winget install Gyan.FFmpeg", out_win)


class TestKeepAwakeAndGamePids(unittest.TestCase):
    def test_keep_awake_command_selection(self) -> None:
        with (
            mock.patch.object(scene, "WIN", False),
            mock.patch.object(scene, "LINUX", True),
            mock.patch("scene.shutil.which", side_effect=lambda c: "/usr/bin/systemd-inhibit" if c == "systemd-inhibit" else None),
            mock.patch("scene.subprocess.Popen") as popen_mock,
        ):
            scene.keep_awake(1234)
            cmd = popen_mock.call_args[0][0]
            self.assertEqual(cmd[0], "systemd-inhibit")
            self.assertIn("--what=idle:sleep", cmd)

        with (
            mock.patch.object(scene, "WIN", False),
            mock.patch.object(scene, "LINUX", True),
            mock.patch("scene.shutil.which", side_effect=lambda c: "/usr/bin/gnome-session-inhibit" if c == "gnome-session-inhibit" else None),
            mock.patch("scene.subprocess.Popen") as popen_mock,
        ):
            scene.keep_awake(1234)
            cmd = popen_mock.call_args[0][0]
            self.assertEqual(cmd[0], "gnome-session-inhibit")

        with (
            mock.patch.object(scene, "WIN", False),
            mock.patch.object(scene, "LINUX", False),
            mock.patch("scene.shutil.which", side_effect=lambda c: "/usr/bin/caffeinate" if c == "caffeinate" else None),
            mock.patch("scene.subprocess.Popen") as popen_mock,
        ):
            scene.keep_awake(1234)
            cmd = popen_mock.call_args[0][0]
            self.assertEqual(cmd, ["caffeinate", "-dimsu", "-w", "1234"])

        with (
            mock.patch.object(scene, "WIN", True),
            mock.patch("scene.subprocess.Popen") as popen_mock,
        ):
            scene.keep_awake(5678)
            cmd = popen_mock.call_args[0][0]
            self.assertEqual(cmd[0], sys.executable)
            self.assertEqual(cmd[1], "-c")
            self.assertIn("SetThreadExecutionState", cmd[2])
            self.assertEqual(cmd[3], "5678")

    def test_game_pids_linux_proc_fallback_without_pgrep(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pid_file = Path(td) / "game.pid"
            pid_file.write_text("4242\n", encoding="utf-8")

            fake_proc_cmdline = mock.Mock()
            fake_proc_cmdline.exists.return_value = True
            fake_proc_cmdline.read_bytes.return_value = b"/opt/jdk/bin/java\x00-Dscene.home=/tmp\x00"

            orig_path = scene.Path

            def path_factory(p: object) -> Path:
                if str(p) == "/proc/4242/cmdline":
                    return fake_proc_cmdline
                return orig_path(p)  # type: ignore[arg-type]

            with (
                mock.patch.object(scene, "WIN", False),
                mock.patch.object(scene, "GAME_PID", pid_file),
                mock.patch("scene.shutil.which", return_value=None),
                mock.patch("scene.pid_alive", return_value=True),
                mock.patch("scene.Path", side_effect=path_factory),
            ):
                self.assertEqual(scene.game_pids(), [4242])

            # Non-java unrelated process should not match
            fake_proc_cmdline.read_bytes.return_value = b"/usr/bin/bash\x00"
            with (
                mock.patch.object(scene, "WIN", False),
                mock.patch.object(scene, "GAME_PID", pid_file),
                mock.patch("scene.shutil.which", return_value=None),
                mock.patch("scene.pid_alive", return_value=True),
                mock.patch("scene.Path", side_effect=path_factory),
            ):
                self.assertEqual(scene.game_pids(), [])


class TestHeadlessLaunch(unittest.TestCase):
    def test_headless_xvfb_wrapping_and_env(self) -> None:
        with (
            mock.patch.object(scene, "WIN", False),
            mock.patch.object(scene, "LINUX", True),
            mock.patch("scene.shutil.which", side_effect=lambda c: "/usr/bin/xvfb-run" if c == "xvfb-run" else None),
            mock.patch("scene._linux_dri_devices", return_value=[]),
            mock.patch.dict(os.environ, {"DISPLAY": ":0", "WAYLAND_DISPLAY": "wayland-0"}, clear=True),
        ):
            cmd, env = scene._build_launch_cmd_and_env(Path("/opt/jdk"), "Actor", headless=True)
            self.assertEqual(cmd[:5], ["xvfb-run", "-a", "-s", "-screen 0 1280x720x24", str(scene.ROOT / "gradlew")])
            self.assertNotIn("WAYLAND_DISPLAY", env)
            self.assertEqual(env.get("LIBGL_ALWAYS_SOFTWARE"), "1")
            self.assertEqual(env.get("SCENE_ENCODER"), "libopenh264")
            self.assertEqual(env.get("JAVA_HOME"), "/opt/jdk")

    def test_scene_headless_env_var_enables_headless(self) -> None:
        with mock.patch.dict(os.environ, {"SCENE_HEADLESS": "1"}, clear=False):
            self.assertTrue(scene._env_truthy("SCENE_HEADLESS"))
        with mock.patch.dict(os.environ, {"SCENE_HEADLESS": "0"}, clear=False):
            self.assertFalse(scene._env_truthy("SCENE_HEADLESS"))


class TestPlanValidation(unittest.TestCase):
    def test_validate_plans_catches_missing_watch_and_bad_camera(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.json"
            p.write_text(
                '{"name": "bad", "length": 100, "cameras": ['
                '{"name": "c1", "from": 0, "to": 60, "frame": {"subjects": ["player", "warden#1"]}}'
                ']}',
                encoding="utf-8",
            )
            plans = scene.load_plans([str(p)], write_expanded=False)
            with self.assertRaises(SystemExit) as ctx:
                scene.validate_plans(plans)
            self.assertIn("warden#1", str(ctx.exception))
            self.assertIn("watch", str(ctx.exception))

            p.write_text(
                '{"name": "ok", "length": 100, "watch": ["warden"], "cameras": ['
                '{"name": "c1", "from": 0, "to": 60, "frame": {"subjects": ["player", "warden#1"]}}'
                ']}',
                encoding="utf-8",
            )
            plans_ok = scene.load_plans([str(p)], write_expanded=False)
            scene.validate_plans(plans_ok)


class TestPlanFormats(unittest.TestCase):
    """The "format" key / --format: the export size always ends up in the plan the game reads."""

    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.dir = Path(self.td.name)
        engine = self.dir / "engine"
        patches = [mock.patch.object(scene, "ENGINE", engine), mock.patch.object(scene, "INBOX", engine / "inbox"),
                   mock.patch.object(scene, "GAME_OUT", engine / "out")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def plan(self, name: str, **extra) -> Path:
        d = {"name": name, "length": 40, "cameras": [{"name": "c1", "pos": [3, 2, 0], "look": [0, 1, 0]}], **extra}
        p = self.dir / f"{name}.json"
        p.write_text(json.dumps(d), encoding="utf-8")
        return p

    def test_load_plans_materializes_size_for_short_and_wide(self) -> None:
        cases = [
            ({}, None, "short", (1080, 1920)),
            ({"format": "wide"}, None, "wide", (1920, 1080)),
            ({"format": "16:9"}, None, "wide", (1920, 1080)),
            ({}, "wide", "wide", (1920, 1080)),                                     # --format wide as the default
            ({"format": "short"}, "wide", "short", (1080, 1920)),                   # the plan's own format wins
            ({"export": {"width": 1280, "height": 720, "fps": 60}}, "short", "wide", (1280, 720)),   # explicit size wins
            ({"format": "wide", "export": {"width": 1080, "height": 1920}}, None, "wide", (1080, 1920)),
            ({"export": {"fps": 60}}, "wide", "wide", (1920, 1080)),
        ]
        for i, (extra, default, fmt, size) in enumerate(cases):
            p = self.plan(f"p{i}", **extra)
            [(path, name, d)] = scene.load_plans([str(p)], write_expanded=False, default_format=default)
            self.assertEqual(d["format"], fmt, extra)
            self.assertEqual((d["export"]["width"], d["export"]["height"]), size, extra)
            if "fps" in extra.get("export", {}):
                self.assertEqual(d["export"]["fps"], 60)
        with self.assertRaises(SystemExit):
            scene.load_plans([str(self.plan("bad", format="square"))], write_expanded=False)
        with self.assertRaises(SystemExit):
            scene.load_plans([str(self.plan("ok"))], write_expanded=False, default_format="square")

    def test_inbox_copy_has_the_size_even_without_visuals(self) -> None:
        skin = self.dir / "skins" / "me.png"
        skin.parent.mkdir()
        skin.write_bytes(b"png")
        p = self.plan("plain_wide", format="wide", looks={"skin": "skins/me.png"})
        [(path, name, d)] = scene.load_plans([str(p)], write_expanded=True)
        self.assertNotEqual(path, p.resolve())                  # the copy, not the original file
        self.assertEqual(path.parent, scene.ENGINE / "expanded")
        sent = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((sent["export"]["width"], sent["export"]["height"]), (1920, 1080))
        self.assertEqual(Path(sent["looks"]["skin"]), skin.resolve())   # relative paths still point at the files
        with redirect_stdout(io.StringIO()):
            scene.validate_plans([(path, name, d)])
        with (
            mock.patch.object(scene, "RUN", self.dir / "run"),
            mock.patch.object(scene, "LOOKS", self.dir / "run" / "resourcepacks" / "looks"),
        ):
            username, fp = scene.build_looks([(path, name, d)])     # the skin is found from the copy too
        self.assertEqual(username, "Actor")
        self.assertTrue(fp)

        # the file dropped into the inbox is that copy
        with (
            mock.patch("scene.time.sleep"),
            mock.patch("scene.game_running", return_value=False),
        ):
            scene.INBOX.mkdir(parents=True)
            ok, err = scene.run_step(path, name, "record", 60)
        self.assertFalse(ok)
        dropped = json.loads((scene.INBOX / f"{name}.record.json").read_text(encoding="utf-8"))
        self.assertEqual((dropped["export"]["width"], dropped["export"]["height"]), (1920, 1080))

        # a short plan that already says everything is sent as it is
        p2 = self.plan("full_short", format="short", export={"width": 1080, "height": 1920})
        [(path2, _, _)] = scene.load_plans([str(p2)], write_expanded=True)
        self.assertEqual(path2, p2.resolve())

    def test_preview_uses_the_plans_real_size(self) -> None:
        p = self.plan("prev", format="wide",
                      cameras=[{"name": "c1", "pos": [3, 2, 0], "look": [0, 1, 0]},
                               {"name": "fp", "pov": True, "width": 1920, "height": 1080, "fps": 60}])
        [(path, name, d)] = scene.load_plans([str(p)], write_expanded=False)
        prev = json.loads(scene.preview_plan(path, d).read_text(encoding="utf-8"))
        self.assertEqual((prev["export"]["width"], prev["export"]["height"]), (480, 270))
        self.assertEqual(prev["export"]["fps"], scene.PREVIEW_FPS)
        fp = next(c for c in prev["cameras"] if c["name"] == "fp")
        self.assertEqual((fp["width"], fp["height"], fp["fps"]), (480, 270, scene.PREVIEW_FPS))
        short = scene.preview_plan(path, {"name": "s", "length": 10, "cameras": []})
        self.assertEqual(json.loads(short.read_text())["export"]["height"], 480)

    def test_validate_warns_on_mixed_aspects_and_fails_on_bad_sizes(self) -> None:
        p = self.plan("mixed", format="wide",
                      cameras=[{"name": "c1", "pos": [3, 2, 0], "look": [0, 1, 0]},
                               {"name": "tall", "pos": [3, 2, 0], "look": [0, 1, 0], "width": 1080, "height": 1920}])
        plans = scene.load_plans([str(p)], write_expanded=False)
        buf = io.StringIO()
        with redirect_stdout(buf):
            warns = scene.validate_plans(plans)
        self.assertTrue(any("mix aspects" in w and "'tall' is 1080x1920 (9:16)" in w for w in warns), warns)
        self.assertIn("WARN", buf.getvalue())

        for bad in ({"export": {"width": 0, "height": 1080}}, {"export": {"width": -1920, "height": 1080}}):
            plans = scene.load_plans([str(self.plan("bad", **bad))], write_expanded=False)
            with self.assertRaises(SystemExit) as ctx:
                scene.validate_plans(plans)
            self.assertIn("positive", str(ctx.exception))
        plans = scene.load_plans([str(self.plan("badcam", cameras=[{"name": "c", "pov": True, "width": 0}]))],
                                 write_expanded=False)
        with self.assertRaises(SystemExit):
            scene.validate_plans(plans)

        plans = scene.load_plans([str(self.plan("conflict", format="wide", export={"width": 1080, "height": 1920}))],
                                 write_expanded=False)
        with redirect_stdout(io.StringIO()):
            warns = scene.validate_plans(plans)
        self.assertTrue(any("explicit export size wins" in w for w in warns), warns)

    def test_check_prints_format_size_and_pov_hud(self) -> None:
        p = self.plan("chk", cameras=[{"name": "fp", "pov": True}])
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = scene.check(argparse.Namespace(plans=[str(p)], format="wide"))
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("OK chk: wide 1920x1080 (16:9)", out)
        self.assertIn("pov 'fp': 1920x1080, HUD at guiScale 4 (asked 5", out)
        self.assertEqual(scene._format_arg("Long"), "wide")
        with self.assertRaises(argparse.ArgumentTypeError):
            scene._format_arg("square")


class TestDefaultLook(unittest.TestCase):
    """Shaders on by default (when installed and there's a GPU) and the video settings written before each start."""

    def _run_dir(self, td, shaders=True):
        run = Path(td) / "run"
        if shaders:
            (run / "optional-mods").mkdir(parents=True)
            (run / "optional-mods" / "iris-fabric-1.jar").write_bytes(b"")
            (run / "optional-mods" / "sodium-fabric-1.jar").write_bytes(b"")
            (run / "shaderpacks").mkdir(parents=True)
            (run / "shaderpacks" / "ComplementaryReimagined_r5.zip").write_bytes(b"")
        return run

    def test_default_shaders_on_with_gpu_off_without(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            run = self._run_dir(td)
            with mock.patch.object(scene, "RUN", run), mock.patch.object(scene, "LINUX", False), \
                    mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("LIBGL_ALWAYS_SOFTWARE", None)
                self.assertEqual(scene.default_shaders(), (True, ""))
                with mock.patch.dict(os.environ, {"LIBGL_ALWAYS_SOFTWARE": "1"}):
                    on, why = scene.default_shaders()
                    self.assertFalse(on)
                    self.assertIn("GPU", why)
            with mock.patch.object(scene, "RUN", run), mock.patch.object(scene, "LINUX", True), \
                    mock.patch.object(scene, "_linux_dri_devices", return_value=[Path("/dev/dri/renderD128")]), \
                    mock.patch.dict(os.environ, {"DISPLAY": ":0"}):
                os.environ.pop("LIBGL_ALWAYS_SOFTWARE", None)
                self.assertTrue(scene.default_shaders()[0])
                self.assertFalse(scene.default_shaders(headless=True)[0])   # xvfb = software OpenGL
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(scene, "RUN", self._run_dir(td, shaders=False)):
                on, why = scene.default_shaders()
                self.assertFalse(on)
                self.assertIn("setup", why)

    def test_load_plans_fills_shaders_but_keeps_the_plans_choice(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            a, b = Path(td) / "a.json", Path(td) / "b.json"
            a.write_text(json.dumps({"name": "a", "length": 20}))
            b.write_text(json.dumps({"name": "b", "length": 20, "export": {"shaders": False}}))
            plans = scene.load_plans([a, b], write_expanded=False, default_shaders=True)
            got = {name: d["export"].get("shaders") for _p, name, d in plans}
            self.assertEqual(got, {"a": True, "b": False})
            plans = scene.load_plans([a], write_expanded=False)
            self.assertNotIn("shaders", plans[0][2]["export"])

    def test_video_options_written_and_others_kept(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            (run / "options.txt").write_text("renderDistance:8\nfov:0.0\nresourcePacks:[\"vanilla\"]\n")
            with mock.patch.object(scene, "RUN", run):
                scene.use_looks_pack()
                scene.use_looks_pack()   # twice: no duplicates
            lines = (run / "options.txt").read_text().splitlines()
            self.assertIn("fov:0.0", lines)
            self.assertIn("renderDistance:16", lines)
            self.assertIn("chunkSectionFadeInTime:0.0", lines)
            self.assertIn('resourcePacks:["vanilla","file/scene-engine-looks"]', lines)
            self.assertEqual(sum(l.startswith("renderDistance:") for l in lines), 1)

    def test_setup_downloads_shaders_unless_no_shaders(self) -> None:
        with mock.patch.object(sys, "argv", ["scene.py", "setup", "--no-shaders"]), \
                mock.patch.object(scene, "setup", return_value=0) as fake_setup, \
                mock.patch.dict(sys.modules, {"_pyenv": mock.MagicMock()}), self.assertRaises(SystemExit):
            scene.main()
        self.assertTrue(fake_setup.call_args[0][0].no_shaders)


if __name__ == "__main__":
    unittest.main()
