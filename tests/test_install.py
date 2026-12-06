"""Tests for install.py (cross-platform skill installer)."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import install  # noqa: E402


def _make_fake_skill_repo(root: Path) -> Path:
    """Create a minimal fake mc-shorts repo with heavy/transient dirs in engine/."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "SKILL.md").write_text("---\nname: mc-shorts\ndescription: test\n---\n", encoding="utf-8")
    (root / "README.md").write_text("# mc-shorts\n", encoding="utf-8")
    (root / "LICENSE").write_text("MIT\n", encoding="utf-8")
    (root / "tts.example.json").write_text('{"provider": "edge"}\n', encoding="utf-8")

    (root / "references").mkdir()
    (root / "references" / "topics.md").write_text("# topics\n", encoding="utf-8")

    (root / "scripts").mkdir()
    (root / "scripts" / "check_script.py").write_text("print('ok')\n", encoding="utf-8")

    eng = root / "engine"
    (eng / "tools").mkdir(parents=True)
    (eng / "tools" / "scene.py").write_text("print('scene')\n", encoding="utf-8")
    (eng / "tools" / "__pycache__").mkdir()
    (eng / "tools" / "__pycache__" / "scene.cpython-312.pyc").write_bytes(b"pyc")

    for excluded in ("pyenv", "run", "out", "jdk", "models", "build", ".gradle", "whisper", "expanded", "__pycache__"):
        d = eng / excluded
        d.mkdir(parents=True, exist_ok=True)
        (d / "dummy.txt").write_text("heavy\n", encoding="utf-8")

    return root


class TestResolveTargets(unittest.TestCase):
    def test_standard_targets_global_and_project(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            proj = Path(td) / "proj"

            pairs = install.resolve_targets(
                ["universal", "claude", "gemini", "cursor", "codex", "copilot", "antigravity"],
                scope="global",
                project_dir=proj,
                home_dir=home,
            )
            by_name = dict(pairs)
            self.assertEqual(by_name["universal"], home.resolve() / ".agents" / "skills" / "mc-shorts")
            self.assertEqual(by_name["claude"], home.resolve() / ".claude" / "skills" / "mc-shorts")
            self.assertEqual(by_name["gemini"], home.resolve() / ".gemini" / "skills" / "mc-shorts")
            self.assertEqual(by_name["cursor"], home.resolve() / ".cursor" / "skills" / "mc-shorts")
            self.assertEqual(by_name["codex"], home.resolve() / ".codex" / "skills" / "mc-shorts")
            # Copilot is always project-scoped even when scope="global"
            self.assertEqual(by_name["copilot"], proj.resolve() / ".github" / "skills" / "mc-shorts")
            self.assertEqual(by_name["antigravity"], home.resolve() / ".gemini" / "config" / "skills" / "mc-shorts")

            proj_pairs = dict(
                install.resolve_targets(
                    ["universal", "claude", "antigravity"],
                    scope="project",
                    project_dir=proj,
                    home_dir=home,
                )
            )
            self.assertEqual(proj_pairs["universal"], proj.resolve() / ".agents" / "skills" / "mc-shorts")
            self.assertEqual(proj_pairs["claude"], proj.resolve() / ".claude" / "skills" / "mc-shorts")
            self.assertEqual(proj_pairs["antigravity"], proj.resolve() / ".agents" / "skills" / "mc-shorts")

    def test_custom_dir_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "my-agent-skills"
            pairs = dict(install.resolve_targets(["custom"], custom_dir=base))
            self.assertEqual(pairs["custom"], base / "mc-shorts")

            exact = Path(td) / "mc-shorts"
            pairs_exact = dict(install.resolve_targets(["custom"], custom_dir=exact))
            self.assertEqual(pairs_exact["custom"], exact)

    def test_custom_requires_custom_dir(self) -> None:
        with self.assertRaises(ValueError):
            install.resolve_targets(["custom"])


class TestInstallAndUninstall(unittest.TestCase):
    def test_symlink_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = _make_fake_skill_repo(root / "src")
            dest = root / "dest" / ".agents" / "skills" / "mc-shorts"

            used = install.install_target(src, dest, mode="symlink")
            self.assertEqual(used, "symlink")
            self.assertTrue(dest.is_symlink())
            self.assertEqual(dest.resolve(), src.resolve())
            self.assertTrue((dest / "SKILL.md").is_file())
            self.assertTrue((dest / "references" / "topics.md").is_file())
            self.assertTrue((dest / "scripts" / "check_script.py").is_file())
            self.assertTrue((dest / "engine" / "tools" / "scene.py").is_file())

            self.assertTrue(install.uninstall_target(dest))
            self.assertFalse(dest.exists())
            self.assertFalse(dest.is_symlink())
            self.assertFalse(install.uninstall_target(dest))

    def test_copy_excludes_heavy_engine_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = _make_fake_skill_repo(root / "src")
            dest = root / "dest" / ".claude" / "skills" / "mc-shorts"

            used = install.install_target(src, dest, mode="copy")
            self.assertEqual(used, "copy")
            self.assertTrue(dest.is_dir())
            self.assertFalse(dest.is_symlink())

            self.assertTrue((dest / "SKILL.md").is_file())
            self.assertTrue((dest / "references" / "topics.md").is_file())
            self.assertTrue((dest / "scripts" / "check_script.py").is_file())
            self.assertTrue((dest / "engine" / "tools" / "scene.py").is_file())

            for excluded in ("pyenv", "run", "out", "jdk", "models", "build", ".gradle", "whisper", "expanded", "__pycache__"):
                self.assertFalse((dest / "engine" / excluded).exists(), f"{excluded} should be excluded")
            self.assertFalse((dest / "engine" / "tools" / "__pycache__").exists())

            self.assertTrue(install.uninstall_target(dest))
            self.assertFalse(dest.exists())

    def test_windows_symlink_fallback_to_copy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = _make_fake_skill_repo(root / "src")
            dest = root / "dest" / ".cursor" / "skills" / "mc-shorts"

            with mock.patch("install.os.symlink", side_effect=OSError("SeCreateSymbolicLinkPrivilege missing")):
                used = install.install_target(src, dest, mode="symlink")

            self.assertEqual(used, "copy")
            self.assertTrue((dest / "SKILL.md").is_file())
            self.assertTrue((dest / "engine" / "tools" / "scene.py").is_file())
            self.assertFalse((dest / "engine" / "pyenv").exists())

    def test_dry_run_makes_no_changes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = _make_fake_skill_repo(root / "src")
            dest = root / "dest" / ".gemini" / "skills" / "mc-shorts"

            used = install.install_target(src, dest, mode="copy", dry_run=True)
            self.assertEqual(used, "dry-run")
            self.assertFalse(dest.exists())

            self.assertFalse(install.uninstall_target(dest, dry_run=True))

            dest.mkdir(parents=True)
            (dest / "marker.txt").write_text("keep", encoding="utf-8")
            self.assertTrue(install.uninstall_target(dest, dry_run=True))
            self.assertTrue((dest / "marker.txt").exists())

    def test_main_cli_project_and_custom_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "proj"
            custom = Path(td) / "custom-skills"
            proj.mkdir()

            rc = install.main([
                "--targets", "universal,codex,copilot",
                "--custom-dir", str(custom),
                "--scope", "project",
                "--project-dir", str(proj),
                "--mode", "copy",
                "--skip-setup",
                "--non-interactive",
            ])
            self.assertEqual(rc, 0)

            expected = [
                proj / ".agents" / "skills" / "mc-shorts",
                proj / ".codex" / "skills" / "mc-shorts",
                proj / ".github" / "skills" / "mc-shorts",
                custom / "mc-shorts",
            ]
            for path in expected:
                self.assertTrue((path / "SKILL.md").is_file(), f"Missing SKILL.md in {path}")
                self.assertTrue((path / "engine" / "tools" / "scene.py").is_file())

            # Dry-run uninstall should leave files intact
            rc_dry = install.main([
                "--targets", "universal,codex,copilot",
                "--custom-dir", str(custom),
                "--scope", "project",
                "--project-dir", str(proj),
                "--uninstall",
                "--dry-run",
                "--non-interactive",
            ])
            self.assertEqual(rc_dry, 0)
            for path in expected:
                self.assertTrue(path.exists())

            # Real uninstall removes all of them
            rc_un = install.main([
                "--targets", "universal,codex,copilot",
                "--custom-dir", str(custom),
                "--scope", "project",
                "--project-dir", str(proj),
                "--uninstall",
                "--non-interactive",
            ])
            self.assertEqual(rc_un, 0)
            for path in expected:
                self.assertFalse(path.exists())


class TestInteractivePrompt(unittest.TestCase):
    def test_prompt_multi_select_spaces_and_commas(self) -> None:
        answers = iter(["2, 3 5", "global", "copy", "2"])
        with mock.patch("builtins.input", side_effect=lambda _prompt="": next(answers)):
            choices = install._prompt_interactive()
        self.assertEqual(choices["targets"], ["claude", "gemini", "codex"])
        self.assertEqual(choices["scope"], "global")
        self.assertEqual(choices["mode"], "copy")
        self.assertEqual(choices["tts"], "kokoro")
        self.assertIsNone(choices["custom_dir"])
        self.assertIsNone(choices["project_dir"])

    def test_prompt_reprompts_on_invalid_and_empty_custom_dir(self) -> None:
        answers = iter(["bogus", "9", "", "/tmp/my-skills", "project", "/tmp/my-proj", "", "invalid_tts", ""])
        with mock.patch("builtins.input", side_effect=lambda _prompt="": next(answers)):
            choices = install._prompt_interactive()
        self.assertEqual(choices["targets"], ["custom"])
        self.assertEqual(choices["custom_dir"], Path("/tmp/my-skills"))
        self.assertEqual(choices["project_dir"], Path("/tmp/my-proj"))
        self.assertEqual(choices["scope"], "project")
        self.assertEqual(choices["mode"], "symlink")
        self.assertEqual(choices["tts"], "edge")

    def test_main_select_flag_runs_interactive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "proj"
            proj.mkdir()
            answers = iter(["copilot", str(proj), "copy", "6"])
            with mock.patch("builtins.input", side_effect=lambda _prompt="": next(answers)):
                rc = install.main(["--select", "--skip-setup"])
            self.assertEqual(rc, 0)
            self.assertTrue((proj / ".github" / "skills" / "mc-shorts" / "SKILL.md").is_file())

    def test_concise_setup_and_doctor_hides_noisy_ok_lines(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = _make_fake_skill_repo(Path(td) / "skill")
            fake_proc = mock.MagicMock()
            fake_proc.stdout = iter([
                "java: OK (/usr/lib/jvm/java-25)\n",
                "Requirement already satisfied: numpy in ./pyenv\n",
                "flashback: downloading flashback.jar (4 MB) from Modrinth ...\n",
                "python packages: OK (numpy, Pillow, yt-dlp, certifi, edge-tts)\n",
            ])
            fake_proc.wait.return_value = 0
            fake_doc = mock.MagicMock(returncode=0, stdout="[OK  ] Python 3.12\n", stderr="")

            buf = []
            with mock.patch("install.shutil.which", return_value="/usr/bin/ffmpeg"), \
                 mock.patch("install.subprocess.Popen", return_value=fake_proc), \
                 mock.patch("install.subprocess.run", return_value=fake_doc), \
                 mock.patch("builtins.print", side_effect=lambda *a, **_kw: buf.append(" ".join(str(x) for x in a))):
                rc = install._run_setup_and_doctor(root, "edge", True, True, verbose=False)

            self.assertEqual(rc, 0)
            joined = "\n".join(buf)
            self.assertIn("Setting up Scene Engine (TTS: edge)...", joined)
            self.assertIn("downloading flashback.jar", joined)
            self.assertIn("Scene Engine setup: OK", joined)
            self.assertIn("Environment check: OK", joined)
            self.assertNotIn("Requirement already satisfied", joined)
            self.assertNotIn("java: OK", joined)
            self.assertNotIn("[OK  ] Python 3.12", joined)

    def test_interactive_elevenlabs_prompts_api_key_and_sets_default(self) -> None:
        answers = iter(["1", "global", "symlink", "4", "sk-eleven-secret"])
        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch("builtins.input", side_effect=lambda _prompt="": next(answers)),
        ):
            choices = install._prompt_interactive()
        self.assertEqual(choices["tts"], "elevenlabs")
        self.assertEqual(choices["tts_api_key"], "sk-eleven-secret")


if __name__ == "__main__":
    unittest.main()
