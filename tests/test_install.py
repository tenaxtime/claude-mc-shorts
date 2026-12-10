"""Tests for install.py (cross-platform skill installer).

Every test works on fake skill trees inside temporary directories and passes explicit
source_dir / home_dir / cwd to install.main(), so the real home directory and this repository
are never touched. Engine setup/doctor are always mocked (or skipped).
"""
from __future__ import annotations

import contextlib
import io
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Callable, Iterable, Optional
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import install  # noqa: E402

HEAVY_ENGINE_DIRS = ("pyenv", "run", "out", "jdk", "models", "build", ".gradle", "whisper", "expanded", "__pycache__")
_TMP_ROOT = Path(tempfile.gettempdir()).resolve()
_real_rmtree_force = install._rmtree_force
_rmtree_guard: Optional["mock._patch[Callable[[Path], None]]"] = None


def _guarded_rmtree_force(path: Path) -> None:
    """Safety net: tests may only delete things inside the temp dir, never this repository."""
    p = Path(path).resolve()
    if not install._is_within(p, _TMP_ROOT) or install._is_within(REPO_ROOT, p) or install._is_within(p, REPO_ROOT):
        raise AssertionError(f"test tried to delete {p}, outside the temp directory")
    _real_rmtree_force(path)


def setUpModule() -> None:
    global _rmtree_guard
    _rmtree_guard = mock.patch.object(install, "_rmtree_force", _guarded_rmtree_force)
    _rmtree_guard.start()


def tearDownModule() -> None:
    if _rmtree_guard is not None:
        _rmtree_guard.stop()


def _make_fake_skill_repo(root: Path, installer: bool = True, skill_name: str = "mc-shorts") -> Path:
    """Create a minimal fake mc-shorts download with heavy/transient dirs in engine/."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "SKILL.md").write_text(f"---\nname: {skill_name}\ndescription: test\n---\n", encoding="utf-8")
    (root / "README.md").write_text("# mc-shorts\n", encoding="utf-8")
    (root / "LICENSE").write_text("MIT\n", encoding="utf-8")
    (root / "tts.example.json").write_text('{"provider": "edge"}\n', encoding="utf-8")
    (root / "mcs.py").write_text("print('mcs')\n", encoding="utf-8")
    if installer:
        (root / "install.py").write_text("print('installer')\n", encoding="utf-8")
        (root / "setup.sh").write_text("#!/bin/sh\n", encoding="utf-8")

    (root / "references").mkdir()
    (root / "references" / "topics.md").write_text("# topics\n", encoding="utf-8")

    (root / "scripts").mkdir()
    (root / "scripts" / "check_script.py").write_text("print('ok')\n", encoding="utf-8")

    eng = root / "engine"
    (eng / "tools").mkdir(parents=True)
    (eng / "tools" / "scene.py").write_text("print('scene')\n", encoding="utf-8")
    (eng / "tools" / "__pycache__").mkdir()
    (eng / "tools" / "__pycache__" / "scene.cpython-312.pyc").write_bytes(b"pyc")

    for excluded in HEAVY_ENGINE_DIRS:
        d = eng / excluded
        d.mkdir(parents=True, exist_ok=True)
        (d / "dummy.txt").write_text("heavy\n", encoding="utf-8")

    return root


class _Answers:
    """Fake input(): returns the given answers in order and records every prompt."""

    def __init__(self, answers: Iterable[str]) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    def __call__(self, prompt: str = "") -> str:
        self.prompts.append(prompt)
        if not self.answers:
            raise AssertionError(f"Unexpected prompt: {prompt!r}")
        return self.answers.pop(0)


def _run_main(
    argv: list[str],
    *,
    src: Path,
    home: Path,
    cwd: Path,
    answers: Optional[_Answers] = None,
) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.ExitStack() as stack:
        stack.enter_context(contextlib.redirect_stdout(out))
        stack.enter_context(contextlib.redirect_stderr(err))
        if answers is not None:
            stack.enter_context(mock.patch("builtins.input", side_effect=answers))
        rc = install.main(argv, source_dir=src, home_dir=home, cwd=cwd)
    return rc, out.getvalue() + err.getvalue()


def _quiet(func: Callable[..., object], *args: object, **kwargs: object) -> tuple[object, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        result = func(*args, **kwargs)
    return result, out.getvalue()


def _mock_setup(setup_rc: int = 0, doctor_rc: int = 0) -> contextlib.ExitStack:
    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch.object(install, "_run_engine_setup", return_value=setup_rc))
    stack.enter_context(mock.patch.object(install, "_run_doctor", return_value=doctor_rc))
    return stack


class _TempTestCase(unittest.TestCase):
    """Gives each test a temp root with a fake download (src), a fake home and a work dir."""

    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name).resolve()
        self.src = _make_fake_skill_repo(self.root / "Downloads" / "ai-mc-shorts")
        self.home = self.root / "home"
        self.home.mkdir()
        self.work = self.root / "work"
        self.work.mkdir()

    def tearDown(self) -> None:
        self._td.cleanup()

    def run_main(self, argv: list[str], answers: Optional[_Answers] = None, cwd: Optional[Path] = None) -> tuple[int, str]:
        return _run_main(argv, src=self.src, home=self.home, cwd=cwd or self.work, answers=answers)

    def dest(self, *parts: str) -> Path:
        return self.home.joinpath(*parts, "mc-shorts")


class TestResolveTargets(unittest.TestCase):
    def test_standard_targets_global_and_project(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            proj = Path(td) / "proj"

            pairs, _ = _quiet(
                install.resolve_targets,
                ["universal", "claude", "gemini", "cursor", "codex", "copilot", "antigravity"],
                scope="global",
                project_dir=proj,
                home_dir=home,
            )
            by_name = dict(pairs)  # type: ignore[arg-type]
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


class TestInstallAndUninstall(_TempTestCase):
    def test_symlink_and_uninstall(self) -> None:
        dest = self.root / "dest" / ".agents" / "skills" / "mc-shorts"

        used, _ = _quiet(install.install_target, self.src, dest, mode="symlink")
        self.assertEqual(used, "symlink")
        self.assertTrue(dest.is_symlink())
        self.assertEqual(dest.resolve(), self.src.resolve())
        self.assertTrue((dest / "SKILL.md").is_file())
        self.assertTrue((dest / "references" / "topics.md").is_file())
        self.assertTrue((dest / "scripts" / "check_script.py").is_file())
        self.assertTrue((dest / "engine" / "tools" / "scene.py").is_file())

        self.assertTrue(_quiet(install.uninstall_target, dest)[0])
        self.assertFalse(dest.exists())
        self.assertFalse(dest.is_symlink())
        self.assertTrue(self.src.is_dir(), "removing a link must not touch its target")
        self.assertFalse(_quiet(install.uninstall_target, dest)[0])

    def test_copy_excludes_heavy_engine_dirs(self) -> None:
        dest = self.root / "dest" / ".claude" / "skills" / "mc-shorts"

        used, _ = _quiet(install.install_target, self.src, dest, mode="copy")
        self.assertEqual(used, "copy")
        self.assertTrue(dest.is_dir())
        self.assertFalse(dest.is_symlink())

        self.assertTrue((dest / "SKILL.md").is_file())
        self.assertTrue((dest / "mcs.py").is_file())
        self.assertTrue((dest / "references" / "topics.md").is_file())
        self.assertTrue((dest / "scripts" / "check_script.py").is_file())
        self.assertTrue((dest / "engine" / "tools" / "scene.py").is_file())
        self.assertFalse((dest / "install.py").exists(), "the installer itself is not part of the skill")

        for excluded in HEAVY_ENGINE_DIRS:
            self.assertFalse((dest / "engine" / excluded).exists(), f"{excluded} should be excluded")
        self.assertFalse((dest / "engine" / "tools" / "__pycache__").exists())

        self.assertTrue(_quiet(install.uninstall_target, dest)[0])
        self.assertFalse(dest.exists())

    def test_copy_skips_missing_items(self) -> None:
        (self.src / "mcs.py").unlink()
        dest = self.root / "dest" / "mc-shorts"
        _quiet(install.install_target, self.src, dest, mode="copy")
        self.assertTrue((dest / "SKILL.md").is_file())
        self.assertFalse((dest / "mcs.py").exists())
        self.assertIn("mcs.py", install.COPY_ITEMS)

    def test_reinstall_copy_keeps_engine_downloads_and_drops_stale_files(self) -> None:
        dest = self.root / "dest" / "mc-shorts"
        _quiet(install.install_target, self.src, dest, mode="copy")
        (dest / "engine" / "jdk").mkdir()
        (dest / "engine" / "jdk" / "java").write_text("big\n", encoding="utf-8")
        (dest / "references" / "stale.md").write_text("old\n", encoding="utf-8")
        (dest / "engine" / "tools" / "stale.py").write_text("old\n", encoding="utf-8")

        used, _ = _quiet(install.install_target, self.src, dest, mode="copy")
        self.assertEqual(used, "copy")
        self.assertTrue((dest / "engine" / "jdk" / "java").is_file(), "setup downloads survive a reinstall")
        self.assertFalse((dest / "references" / "stale.md").exists())
        self.assertFalse((dest / "engine" / "tools" / "stale.py").exists())
        self.assertTrue((dest / "references" / "topics.md").is_file())

    def test_windows_symlink_fallback_to_copy(self) -> None:
        dest = self.root / "dest" / ".cursor" / "skills" / "mc-shorts"

        with mock.patch("install.os.symlink", side_effect=OSError("SeCreateSymbolicLinkPrivilege missing")):
            used, _ = _quiet(install.install_target, self.src, dest, mode="symlink")

        self.assertEqual(used, "copy")
        self.assertTrue((dest / "SKILL.md").is_file())
        self.assertTrue((dest / "engine" / "tools" / "scene.py").is_file())
        self.assertFalse((dest / "engine" / "pyenv").exists())

    def test_windows_junction_used_when_symlink_fails(self) -> None:
        dest = self.root / "dest" / "mc-shorts"
        real_symlink = os.symlink
        calls: list[tuple[Path, Path]] = []

        def fake_junction(target: Path, link: Path) -> None:
            calls.append((Path(target), Path(link)))
            real_symlink(target, link, target_is_directory=True)

        with mock.patch.object(install, "_IS_WINDOWS", True), \
             mock.patch("install.os.symlink", side_effect=OSError("no privilege")), \
             mock.patch.object(install, "_create_junction", side_effect=fake_junction):
            used, _ = _quiet(install.install_target, self.src, dest, mode="symlink")

        self.assertEqual(used, "junction")
        self.assertEqual(calls, [(self.src, dest.parent.resolve() / dest.name)])

    def test_windows_junction_failure_falls_back_to_copy(self) -> None:
        dest = self.root / "dest" / "mc-shorts"
        with mock.patch.object(install, "_IS_WINDOWS", True), \
             mock.patch("install.os.symlink", side_effect=OSError("no privilege")), \
             mock.patch.object(install, "_create_junction", side_effect=OSError("junction failed")):
            used, out = _quiet(install.install_target, self.src, dest, mode="symlink")
        self.assertEqual(used, "copy")
        self.assertIn("junction", str(out))
        self.assertTrue((dest / "SKILL.md").is_file())
        self.assertFalse(dest.is_symlink())

    def test_dry_run_makes_no_changes(self) -> None:
        dest = self.root / "dest" / ".gemini" / "skills" / "mc-shorts"

        used, _ = _quiet(install.install_target, self.src, dest, mode="copy", dry_run=True)
        self.assertEqual(used, "dry-run")
        self.assertFalse(dest.exists())

        self.assertFalse(_quiet(install.uninstall_target, dest, dry_run=True)[0])

        dest.mkdir(parents=True)
        (dest / "marker.txt").write_text("keep", encoding="utf-8")
        self.assertTrue(_quiet(install.uninstall_target, dest, dry_run=True)[0])
        self.assertTrue((dest / "marker.txt").exists())

    def test_main_cli_project_and_custom_and_uninstall(self) -> None:
        proj = self.root / "proj"
        custom = self.root / "custom-skills"
        proj.mkdir()

        common = [
            "--targets", "universal,codex,copilot",
            "--custom-dir", str(custom),
            "--scope", "project",
            "--project-dir", str(proj),
            "--non-interactive",
        ]
        rc, _ = self.run_main(common + ["--mode", "copy", "--skip-setup"])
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
        self.assertFalse(expected[0].is_symlink(), "first target is a real copy")
        for path in expected[1:]:
            self.assertTrue(path.is_symlink(), f"{path} should link to the first copy")
            self.assertEqual(path.resolve(), expected[0].resolve())
        self.assertTrue(self.src.is_dir(), "non-interactive install without --cleanup keeps the download")

        # Dry-run uninstall should leave files intact
        rc_dry, _ = self.run_main(common + ["--uninstall", "--dry-run"])
        self.assertEqual(rc_dry, 0)
        for path in expected:
            self.assertTrue(path.exists())

        # Real uninstall removes all of them
        rc_un, _ = self.run_main(common + ["--uninstall"])
        self.assertEqual(rc_un, 0)
        for path in expected:
            self.assertFalse(path.exists())
            self.assertFalse(path.is_symlink())


class TestFolderInstall(_TempTestCase):
    def test_dir_installs_real_copy_and_agents_md(self) -> None:
        folder = self.root / "my-videos"
        with _mock_setup():
            rc, out = self.run_main(["--dir", str(folder), "--non-interactive"])
        self.assertEqual(rc, 0)

        dest = folder / "mc-shorts"
        self.assertTrue(dest.is_dir())
        self.assertFalse(dest.is_symlink())
        for rel in ("SKILL.md", "mcs.py", "references/topics.md", "scripts/check_script.py", "engine/tools/scene.py"):
            self.assertTrue((dest / rel).is_file(), rel)
        for excluded in HEAVY_ENGINE_DIRS:
            self.assertFalse((dest / "engine" / excluded).exists(), f"{excluded} should be excluded")
        self.assertFalse((dest / "install.py").exists())

        agents = (folder / "AGENTS.md").read_text(encoding="utf-8")
        self.assertTrue(agents.startswith(install.AGENTS_MD_BEGIN))
        self.assertIn("## Minecraft videos (mc-shorts)", agents)
        self.assertIn("read `mc-shorts/SKILL.md` and follow it step by step", agents)
        self.assertIn("Run commands from inside `mc-shorts/`.", agents)
        self.assertTrue(agents.rstrip().endswith(install.AGENTS_MD_END))

        self.assertTrue(self.src.is_dir(), "folder installs never delete the download unless --cleanup")
        self.assertIn(str(dest), out)
        self.assertIn(install.SAY_FOLDER, out)

    def test_folder_defaults_to_cwd(self) -> None:
        rc, _ = self.run_main(["--folder", "--skip-setup", "-y"], cwd=self.work)
        self.assertEqual(rc, 0)
        self.assertTrue((self.work / "mc-shorts" / "SKILL.md").is_file())
        self.assertTrue((self.work / "AGENTS.md").is_file())
        self.assertFalse(self.dest(".agents", "skills").exists(), "folder mode installs nothing globally")

    def test_relative_dir_is_relative_to_cwd(self) -> None:
        rc, _ = self.run_main(["--dir", "sub", "--skip-setup", "-y"], cwd=self.work)
        self.assertEqual(rc, 0)
        self.assertTrue((self.work / "sub" / "mc-shorts" / "SKILL.md").is_file())

    def test_agents_md_append_update_and_idempotent(self) -> None:
        folder = self.work
        agents = folder / "AGENTS.md"
        agents.write_text("# My project\n\nUse tabs.\n", encoding="utf-8")

        self.assertEqual(_quiet(install.update_agents_md, folder)[0], "added")
        first = agents.read_text(encoding="utf-8")
        self.assertTrue(first.startswith("# My project\n\nUse tabs.\n\n" + install.AGENTS_MD_BEGIN))
        self.assertEqual(first.count(install.AGENTS_MD_BEGIN), 1)

        self.assertEqual(_quiet(install.update_agents_md, folder)[0], "unchanged")
        self.assertEqual(agents.read_text(encoding="utf-8"), first)

        # An older block is replaced in place; text around it is kept.
        old = first.replace("follow it step by step", "OLD TEXT") + "\n## Later section\n"
        agents.write_text(old, encoding="utf-8")
        self.assertEqual(_quiet(install.update_agents_md, folder)[0], "updated")
        updated = agents.read_text(encoding="utf-8")
        self.assertNotIn("OLD TEXT", updated)
        self.assertIn("follow it step by step", updated)
        self.assertIn("# My project", updated)
        self.assertIn("## Later section", updated)
        self.assertEqual(updated.count(install.AGENTS_MD_BEGIN), 1)

        # Running the full installer twice leaves AGENTS.md byte-identical.
        self.run_main(["--folder", "--skip-setup", "-y"])
        once = agents.read_bytes()
        self.run_main(["--folder", "--skip-setup", "-y"])
        self.assertEqual(agents.read_bytes(), once)

    def test_agents_md_keeps_crlf_line_endings(self) -> None:
        agents = self.work / "AGENTS.md"
        agents.write_bytes(b"# Notes\r\nKeep CRLF.\r\n")
        _quiet(install.update_agents_md, self.work)
        data = agents.read_bytes()
        self.assertTrue(data.startswith(b"# Notes\r\nKeep CRLF.\r\n\r\n<!-- mc-shorts:begin -->\r\n"))
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))

    def test_no_agents_md(self) -> None:
        rc, out = self.run_main(["--folder", "--no-agents-md", "--skip-setup", "-y"])
        self.assertEqual(rc, 0)
        self.assertTrue((self.work / "mc-shorts" / "SKILL.md").is_file())
        self.assertFalse((self.work / "AGENTS.md").exists())
        self.assertNotIn("AGENTS.md", out)

    def test_refuses_to_install_into_source_non_interactive(self) -> None:
        rc, out = self.run_main(["--folder", "--skip-setup", "-y"], cwd=self.src / "engine")
        self.assertEqual(rc, 2)
        self.assertIn("--dir", out)
        self.assertIn("project folder", out)
        self.assertFalse((self.src / "engine" / "mc-shorts").exists())
        self.assertFalse((self.src / "engine" / "AGENTS.md").exists())

        rc2, _ = self.run_main(["--dir", str(self.src), "--skip-setup", "-y"])
        self.assertEqual(rc2, 2)
        self.assertFalse((self.src / "mc-shorts").exists())
        self.assertFalse((self.src / "AGENTS.md").exists())

    def test_interactive_folder_inside_source_reprompts_with_parent_default(self) -> None:
        answers = _Answers(["1", str(self.src), "", "7"])
        with mock.patch("builtins.input", side_effect=answers):
            choices, out = _quiet(install._prompt_interactive, source_dir=self.src, cwd=self.src / "engine", home_dir=self.home)
        self.assertEqual(answers.answers, [])
        self.assertEqual(choices["install_mode"], "folder")  # type: ignore[index]
        self.assertEqual(choices["folder"], self.src.parent)  # type: ignore[index]
        self.assertIn(f"[{self.src.parent}]", answers.prompts[1])
        self.assertIn("Pick your own project folder", str(out))
        self.assertFalse(choices["cleanup"])  # type: ignore[index]

    def test_folder_install_runs_setup_once_in_the_copy(self) -> None:
        with _mock_setup() as _stack:
            rc, _ = self.run_main(["--folder", "--tts", "kokoro", "-y"])
            setup_mock = install._run_engine_setup
            doctor_mock = install._run_doctor
            self.assertEqual(rc, 0)
            self.assertEqual(setup_mock.call_count, 1)  # type: ignore[attr-defined]
            self.assertEqual(setup_mock.call_args[0][0], self.work / "mc-shorts")  # type: ignore[attr-defined]
            self.assertEqual(setup_mock.call_args[0][1], "kokoro")  # type: ignore[attr-defined]
            self.assertEqual(doctor_mock.call_count, 1)  # type: ignore[attr-defined]

    def test_folder_dry_run_changes_nothing(self) -> None:
        rc, out = self.run_main(["--folder", "--dry-run", "-y"])
        self.assertEqual(rc, 0)
        self.assertFalse((self.work / "mc-shorts").exists())
        self.assertFalse((self.work / "AGENTS.md").exists())
        self.assertIn("[dry-run] Would copy mc-shorts", out)
        self.assertIn("[dry-run] Would create", out)


class TestGlobalInstall(_TempTestCase):
    def test_first_target_real_copy_others_linked(self) -> None:
        rc, out = self.run_main(["--global", "--targets", "universal,claude,gemini", "--skip-setup", "-y"])
        self.assertEqual(rc, 0)
        universal = self.dest(".agents", "skills")
        claude = self.dest(".claude", "skills")
        gemini = self.dest(".gemini", "skills")

        self.assertTrue(universal.is_dir())
        self.assertFalse(universal.is_symlink())
        self.assertTrue((universal / "mcs.py").is_file())
        for link in (claude, gemini):
            self.assertTrue(link.is_symlink(), f"{link} should be a link")
            self.assertEqual(link.resolve(), universal.resolve())
            self.assertTrue((link / "SKILL.md").is_file())
        self.assertIn(f"(link to {universal})", out)
        self.assertIn(install.SAY_GLOBAL, out)

    def test_links_fall_back_to_copies_when_symlink_fails(self) -> None:
        with mock.patch("install.os.symlink", side_effect=OSError("not allowed")):
            rc, _ = self.run_main(["--targets", "universal,claude,gemini", "--skip-setup", "-y"])
        self.assertEqual(rc, 0)
        for dest in (self.dest(".agents", "skills"), self.dest(".claude", "skills"), self.dest(".gemini", "skills")):
            self.assertTrue((dest / "SKILL.md").is_file())
            self.assertFalse(dest.is_symlink())
            self.assertFalse((dest / "engine" / "pyenv").exists())

    def test_setup_runs_once_for_linked_targets(self) -> None:
        with _mock_setup():
            rc, _ = self.run_main(["--targets", "universal,claude,gemini", "-y"])
            self.assertEqual(rc, 0)
            self.assertEqual(install._run_engine_setup.call_count, 1)  # type: ignore[attr-defined]
            self.assertEqual(install._run_engine_setup.call_args[0][0], self.dest(".agents", "skills"))  # type: ignore[attr-defined]
            self.assertEqual(install._run_doctor.call_count, 1)  # type: ignore[attr-defined]

    def test_setup_runs_in_each_fallback_copy(self) -> None:
        with _mock_setup(), mock.patch("install.os.symlink", side_effect=OSError("not allowed")):
            rc, _ = self.run_main(["--targets", "universal,claude,gemini", "-y"])
            self.assertEqual(rc, 0)
            called = [c[0][0] for c in install._run_engine_setup.call_args_list]  # type: ignore[attr-defined]
        self.assertEqual(
            called,
            [self.dest(".agents", "skills"), self.dest(".claude", "skills"), self.dest(".gemini", "skills")],
        )

    def test_duplicate_destinations_are_installed_once(self) -> None:
        proj = self.root / "proj"
        rc, _ = self.run_main(
            ["--targets", "universal,antigravity", "--scope", "project", "--project-dir", str(proj), "--skip-setup", "-y"]
        )
        self.assertEqual(rc, 0)
        dest = proj / ".agents" / "skills" / "mc-shorts"
        self.assertTrue((dest / "SKILL.md").is_file())
        self.assertFalse(dest.is_symlink())

    def test_developer_symlink_mode_links_every_target_to_source(self) -> None:
        rc, out = self.run_main(["--targets", "universal,claude", "--mode", "symlink", "--cleanup", "--skip-setup", "-y"])
        self.assertEqual(rc, 0)
        for dest in (self.dest(".agents", "skills"), self.dest(".claude", "skills")):
            self.assertTrue(dest.is_symlink())
            self.assertEqual(dest.resolve(), self.src)
        self.assertTrue(self.src.is_dir(), "--mode symlink never deletes the source")
        self.assertIn("developer mode", out)

    def test_refuses_destination_that_contains_the_source(self) -> None:
        src = _make_fake_skill_repo(self.root / "skills" / "mc-shorts" / "download")
        rc, out = _run_main(
            ["--targets", "custom", "--custom-dir", str(self.root / "skills"), "--skip-setup", "-y"],
            src=src, home=self.home, cwd=self.work,
        )
        self.assertEqual(rc, 2)
        self.assertIn("contains the downloaded mc-shorts folder", out)
        self.assertTrue((src / "SKILL.md").is_file())

    def test_destination_that_is_the_source_is_used_in_place(self) -> None:
        src = _make_fake_skill_repo(self.dest(".agents", "skills"))
        rc, out = _run_main(
            ["--targets", "universal,claude", "--cleanup", "--skip-setup", "-y"],
            src=src, home=self.home, cwd=self.work,
        )
        self.assertEqual(rc, 0)
        self.assertTrue((src / "install.py").is_file(), "the source is never replaced or deleted")
        claude = self.dest(".claude", "skills")
        self.assertTrue(claude.is_symlink())
        self.assertEqual(claude.resolve(), src)
        self.assertIn("Kept the downloaded folder", out)

    def test_non_interactive_default_is_global_universal(self) -> None:
        rc, _ = self.run_main(["-y", "--skip-setup"])
        self.assertEqual(rc, 0)
        self.assertTrue((self.dest(".agents", "skills") / "SKILL.md").is_file())
        self.assertFalse((self.work / "mc-shorts").exists())

    def test_dry_run_global_changes_nothing(self) -> None:
        rc, out = self.run_main(["--targets", "universal,claude", "--dry-run", "--cleanup", "-y"])
        self.assertEqual(rc, 0)
        self.assertFalse(self.dest(".agents", "skills").exists())
        self.assertFalse(self.dest(".claude", "skills").exists())
        self.assertIn("[dry-run] Would delete the downloaded folder", out)
        self.assertTrue(self.src.is_dir())


class TestCleanupRules(_TempTestCase):
    def blocker(self, src: Optional[Path] = None, dests: Iterable[Path] = (), mode: str = "copy") -> Optional[str]:
        return install.cleanup_blocker(src or self.src, dests, mode, self.home)

    def test_allows_clean_non_git_download(self) -> None:
        self.assertIsNone(self.blocker(dests=[self.dest(".agents", "skills")]))

    def test_refuses_missing_skill_md_installer_or_other_skill(self) -> None:
        (self.src / "SKILL.md").unlink()
        self.assertIn("SKILL.md", self.blocker() or "")

        no_installer = _make_fake_skill_repo(self.root / "no-installer", installer=False)
        self.assertIn("install.py", self.blocker(no_installer) or "")

        other = _make_fake_skill_repo(self.root / "other-skill", skill_name="something-else")
        self.assertIn("not the mc-shorts skill", self.blocker(other) or "")

    def test_refuses_symlink_mode(self) -> None:
        self.assertIn("developer mode", self.blocker(mode="symlink") or "")

    def test_refuses_dest_inside_source_or_source_inside_dest(self) -> None:
        self.assertIn("installed inside it", self.blocker(dests=[self.src / ".github" / "skills" / "mc-shorts"]) or "")
        self.assertIn("inside an install location", self.blocker(dests=[self.src.parent]) or "")

    def test_refuses_link_pointing_at_source(self) -> None:
        link = self.dest(".claude", "skills")
        link.parent.mkdir(parents=True)
        os.symlink(self.src, link, target_is_directory=True)
        self.assertIn("is a link to it", self.blocker(dests=[link]) or "")

    def test_refuses_home_and_filesystem_root(self) -> None:
        home_download = _make_fake_skill_repo(self.root / "home-download")
        self.assertIn("home directory", install.cleanup_blocker(home_download, (), "copy", home_download) or "")
        self.assertIn("home directory", install.cleanup_blocker(self.root, (), "copy", self.home / "x") or "")
        root = Path(self.src.anchor)
        self.assertIn("filesystem root", install.cleanup_blocker(root, (), "copy", self.home) or "")

    def test_cleanup_deletes_clean_download_after_install(self) -> None:
        with _mock_setup():
            rc, out = self.run_main(["--targets", "claude", "--cleanup", "-y"])
        self.assertEqual(rc, 0)
        self.assertFalse(self.src.exists())
        self.assertTrue((self.dest(".claude", "skills") / "SKILL.md").is_file())
        self.assertIn(f"Deleted the downloaded folder: {self.src}", out)
        self.assertNotIn("cd ..", out)

    def test_non_interactive_without_cleanup_keeps_source(self) -> None:
        rc, out = self.run_main(["--targets", "claude", "--skip-setup", "-y"])
        self.assertEqual(rc, 0)
        self.assertTrue(self.src.is_dir())
        self.assertIn(f"Kept the downloaded folder: {self.src}", out)

    def test_keep_source_keeps_it(self) -> None:
        rc, out = self.run_main(["--targets", "claude", "--keep-source", "--skip-setup", "-y"])
        self.assertEqual(rc, 0)
        self.assertTrue(self.src.is_dir())
        self.assertIn("--keep-source", out)

    def test_keep_and_cleanup_are_mutually_exclusive(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            install.main(["--cleanup", "--keep-source", "-y"], source_dir=self.src, home_dir=self.home, cwd=self.work)
        self.assertEqual(cm.exception.code, 2)

    def test_failed_setup_keeps_source(self) -> None:
        with _mock_setup(setup_rc=3):
            rc, out = self.run_main(["--targets", "claude", "--cleanup", "-y"])
        self.assertEqual(rc, 3)
        self.assertTrue(self.src.is_dir())
        self.assertIn("engine setup did not finish", out)

    def test_doctor_problems_do_not_block_cleanup(self) -> None:
        with _mock_setup(doctor_rc=1):
            rc, out = self.run_main(["--targets", "claude", "--cleanup", "-y"])
        self.assertEqual(rc, 1)
        self.assertFalse(self.src.exists())
        self.assertIn("need attention", out)

    def test_tells_user_to_leave_deleted_folder(self) -> None:
        with _mock_setup():
            rc, out = self.run_main(["--targets", "claude", "--cleanup", "-y"], cwd=self.src)
        self.assertEqual(rc, 0)
        self.assertFalse(self.src.exists())
        self.assertIn("cd ..", out)

    def test_dry_run_reports_refusal_reason(self) -> None:
        (self.src / "SKILL.md").write_text("---\nname: other\n---\n", encoding="utf-8")
        rc, out = self.run_main(["--targets", "claude", "--cleanup", "--dry-run", "-y"])
        self.assertEqual(rc, 0)
        self.assertIn("[dry-run] Would keep the downloaded folder", out)
        self.assertIn("cleanup refused because", out)
        self.assertTrue(self.src.is_dir())

        rc2, out2 = self.run_main(["--targets", "claude", "--dry-run", "-y"])
        self.assertEqual(rc2, 0)
        self.assertIn("cleanup not requested", out2)
        self.assertIn("--cleanup would be refused", out2)

    def test_delete_failure_is_reported_not_raised(self) -> None:
        with mock.patch.object(install, "_rmtree_force", side_effect=PermissionError("in use")):
            ok, out = _quiet(install.delete_source, self.src)
        self.assertFalse(ok)
        self.assertIn(str(self.src), str(out))
        self.assertIn("delete it yourself", str(out))

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "POSIX permissions only")
    def test_rmtree_force_removes_read_only_files_and_dirs(self) -> None:
        locked = self.src / ".git" / "objects" / "ab"
        locked.mkdir(parents=True)
        obj = locked / "cdef"
        obj.write_text("x", encoding="utf-8")
        os.chmod(obj, stat.S_IREAD)
        os.chmod(locked, stat.S_IREAD | stat.S_IEXEC)
        try:
            install._rmtree_force(self.src)
        finally:
            if locked.exists():
                os.chmod(locked, stat.S_IRWXU)
        self.assertFalse(self.src.exists())


class TestGitCleanupRules(_TempTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.env = dict(
            os.environ,
            HOME=str(self.home),
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="Test",
            GIT_AUTHOR_EMAIL="test@example.com",
            GIT_COMMITTER_NAME="Test",
            GIT_COMMITTER_EMAIL="test@example.com",
        )
        env_patch = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        env_patch.start()
        self.addCleanup(env_patch.stop)

        self.remote = self.root / "remote.git"
        self.git(self.root, "init", "--bare", str(self.remote))
        self.git(self.src, "-c", "init.defaultBranch=main", "init")
        self.git(self.src, "add", "-A")
        self.git(self.src, "-c", "commit.gpgsign=false", "commit", "-m", "init")

    def git(self, cwd: Path, *args: str) -> str:
        res = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=self.env)
        if res.returncode != 0:
            self.fail(f"git {' '.join(args)} failed: {res.stderr}")
        return res.stdout

    def push_upstream(self) -> None:
        self.git(self.src, "remote", "add", "origin", str(self.remote))
        self.git(self.src, "push", "-u", "origin", "main")

    def blocker(self) -> Optional[str]:
        return install.cleanup_blocker(self.src, (), "copy", self.home)

    def test_refuses_without_upstream(self) -> None:
        self.assertIn("no upstream", self.blocker() or "")

    def test_clean_and_pushed_is_allowed_and_deleted(self) -> None:
        self.push_upstream()
        self.assertIsNone(self.blocker())
        with _mock_setup():
            rc, out = self.run_main(["--targets", "claude", "--cleanup", "-y"])
        self.assertEqual(rc, 0, out)
        self.assertFalse(self.src.exists(), out)
        self.assertTrue((self.dest(".claude", "skills") / "SKILL.md").is_file())

    def test_refuses_dirty_repo(self) -> None:
        self.push_upstream()
        (self.src / "references" / "topics.md").write_text("edited\n", encoding="utf-8")
        self.assertIn("uncommitted changes", self.blocker() or "")
        with _mock_setup():
            rc, out = self.run_main(["--targets", "claude", "--cleanup", "-y"])
        self.assertEqual(rc, 0)
        self.assertTrue(self.src.is_dir())
        self.assertIn("Kept the downloaded folder", out)
        self.assertIn("uncommitted changes", out)

    def test_refuses_untracked_files(self) -> None:
        self.push_upstream()
        (self.src / "notes.txt").write_text("mine\n", encoding="utf-8")
        self.assertIn("uncommitted changes", self.blocker() or "")

    def test_refuses_unpushed_commits(self) -> None:
        self.push_upstream()
        (self.src / "references" / "new.md").write_text("new\n", encoding="utf-8")
        self.git(self.src, "add", "-A")
        self.git(self.src, "-c", "commit.gpgsign=false", "commit", "-m", "local only")
        reason = self.blocker() or ""
        self.assertIn("1 commit(s) not pushed", reason)
        self.assertIn("origin/main", reason)

    def test_refuses_stashed_changes(self) -> None:
        self.push_upstream()
        (self.src / "references" / "topics.md").write_text("wip\n", encoding="utf-8")
        self.git(self.src, "stash")
        self.assertIn("stash", self.blocker() or "")


class TestUninstall(_TempTestCase):
    def test_uninstall_folder_removes_copy_and_agents_md(self) -> None:
        rc, _ = self.run_main(["--folder", "--skip-setup", "-y"])
        self.assertEqual(rc, 0)
        rc, out = self.run_main(["--folder", "--uninstall", "-y"])
        self.assertEqual(rc, 0)
        self.assertFalse((self.work / "mc-shorts").exists())
        self.assertFalse((self.work / "AGENTS.md").exists(), "AGENTS.md with only our block is deleted")
        self.assertIn("Removed folder", out)

    def test_uninstall_folder_keeps_other_agents_md_content(self) -> None:
        agents = self.work / "AGENTS.md"
        agents.write_text("# Team rules\nBe nice.\n", encoding="utf-8")
        self.run_main(["--dir", str(self.work), "--skip-setup", "-y"])
        self.assertIn(install.AGENTS_MD_BEGIN, agents.read_text(encoding="utf-8"))
        self.run_main(["--dir", str(self.work), "--uninstall", "-y"])
        self.assertEqual(agents.read_text(encoding="utf-8"), "# Team rules\nBe nice.\n")

    def test_remove_agents_md_block_between_sections(self) -> None:
        agents = self.work / "AGENTS.md"
        block = "\n".join((install.AGENTS_MD_BEGIN, "x", install.AGENTS_MD_END))
        agents.write_text(f"# A\n\n{block}\n\n# B\n", encoding="utf-8")
        self.assertEqual(_quiet(install.remove_agents_md_block, self.work)[0], "removed")
        self.assertEqual(agents.read_text(encoding="utf-8"), "# A\n\n# B\n")
        self.assertEqual(_quiet(install.remove_agents_md_block, self.work)[0], "absent")

    def test_uninstall_global_removes_links_first(self) -> None:
        self.run_main(["--targets", "universal,claude,gemini", "--skip-setup", "-y"])
        rc, out = self.run_main(["--targets", "universal,claude,gemini", "--uninstall", "-y"])
        self.assertEqual(rc, 0)
        for parts in ((".agents", "skills"), (".claude", "skills"), (".gemini", "skills")):
            dest = self.dest(*parts)
            self.assertFalse(dest.exists() or dest.is_symlink(), dest)
        lines = out.splitlines()
        link_lines = [i for i, ln in enumerate(lines) if ln.startswith("Removed link")]
        folder_lines = [i for i, ln in enumerate(lines) if ln.startswith("Removed folder")]
        self.assertEqual(len(link_lines), 2)
        self.assertEqual(len(folder_lines), 1)
        self.assertLess(max(link_lines), folder_lines[0])
        self.assertNotIn("Warning", out)
        self.assertTrue(self.src.is_dir())

    def test_uninstall_real_copy_warns_about_remaining_links(self) -> None:
        self.run_main(["--targets", "universal,claude,gemini", "--skip-setup", "-y"])
        rc, out = self.run_main(["--targets", "universal", "--uninstall", "-y"])
        self.assertEqual(rc, 0)
        self.assertFalse(self.dest(".agents", "skills").exists())
        self.assertIn("Warning", out)
        self.assertIn("--targets claude", out)
        self.assertIn("--targets gemini", out)

        rc2, out2 = self.run_main(["--targets", "claude,gemini", "--uninstall", "-y"])
        self.assertEqual(rc2, 0)
        self.assertFalse(self.dest(".claude", "skills").is_symlink())
        self.assertEqual(out2.count("Removed link"), 2)

    def test_uninstall_never_removes_the_source(self) -> None:
        src = _make_fake_skill_repo(self.dest(".agents", "skills"))
        rc, out = _run_main(["--targets", "universal", "--uninstall", "-y"], src=src, home=self.home, cwd=self.work)
        self.assertEqual(rc, 0)
        self.assertTrue((src / "SKILL.md").is_file())
        self.assertIn("Not removing", out)


class TestCliFlags(_TempTestCase):
    def assert_usage_error(self, argv: list[str]) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            install.main(argv, source_dir=self.src, home_dir=self.home, cwd=self.work)
        self.assertEqual(cm.exception.code, 2)

    def test_conflicting_flags(self) -> None:
        self.assert_usage_error(["--folder", "--global", "-y"])
        self.assert_usage_error(["--dir", str(self.work), "--global", "-y"])
        self.assert_usage_error(["--dir", str(self.work), "--targets", "claude", "-y"])
        self.assert_usage_error(["--folder", "--mode", "symlink", "-y"])

    def test_help_mentions_both_install_types(self) -> None:
        text = install.build_parser().format_help()
        for flag in ("--folder", "--global", "--dir", "--no-agents-md", "--cleanup", "--keep-source", "--mode", "qwen3"):
            self.assertIn(flag, text)


class TestInteractivePrompt(_TempTestCase):
    def prompt(self, answers: _Answers, **kwargs: object) -> tuple[dict[str, object], str]:
        kwargs.setdefault("source_dir", self.src)
        kwargs.setdefault("cwd", self.work)
        kwargs.setdefault("home_dir", self.home)
        with mock.patch("builtins.input", side_effect=answers):
            choices, out = _quiet(install._prompt_interactive, **kwargs)
        self.assertEqual(answers.answers, [], "every answer should be used")
        return choices, out  # type: ignore[return-value]

    def test_prompt_multi_select_spaces_and_commas(self) -> None:
        choices, _ = self.prompt(_Answers(["2", "2, 3 5", "global", "n", "2"]))
        self.assertEqual(choices["install_mode"], "global")
        self.assertEqual(choices["targets"], ["claude", "gemini", "codex"])
        self.assertEqual(choices["scope"], "global")
        self.assertEqual(choices["mode"], "copy")
        self.assertFalse(choices["cleanup"])
        self.assertEqual(choices["tts"], "kokoro")
        self.assertIsNone(choices["custom_dir"])
        self.assertIsNone(choices["project_dir"])

    def test_prompt_reprompts_on_invalid_and_empty_custom_dir(self) -> None:
        answers = _Answers(["x", "", "bogus", "9", "", "/tmp/my-skills", "project", "/tmp/my-proj", "", "invalid_tts", ""])
        choices, out = self.prompt(answers)
        self.assertEqual(choices["install_mode"], "global")
        self.assertEqual(choices["targets"], ["custom"])
        self.assertEqual(choices["custom_dir"], Path("/tmp/my-skills"))
        self.assertEqual(choices["project_dir"], Path("/tmp/my-proj"))
        self.assertEqual(choices["scope"], "project")
        self.assertTrue(choices["cleanup"], "Enter at the cleanup question means yes")
        self.assertEqual(choices["tts"], "edge")
        self.assertIn("Invalid choice", out)
        self.assertIn("Invalid TTS choice", out)

    def test_menu_text(self) -> None:
        _, out = self.prompt(_Answers(["2", "1", "", "n", "1"]))
        self.assertIn("How do you want to install mc-shorts?", out)
        self.assertIn("1) Folder install  - copy mc-shorts into a folder; any AI that works in that folder can use it", out)
        self.assertIn("2) Global install  - install into specific AI agents (Claude Code, Gemini CLI, Cursor, Codex, ...)", out)
        self.assertIn("[Recommended]", out)
        self.assertIn("qwen3", out)
        self.assertIn("Qwen3-TTS (Alibaba Cloud DASHSCOPE_API_KEY, or a local / OpenAI-compatible server)", out)
        self.assertNotIn("symlink/copy", out)

    def test_cleanup_question_text_and_skip_when_unsafe(self) -> None:
        answers = _Answers(["2", "1", "", "y", "1"])
        self.prompt(answers)
        self.assertIn(f"After installing, delete the downloaded folder {self.src}? [Y/n]", answers.prompts[3])

        (self.src / "install.py").unlink()
        answers2 = _Answers(["2", "1", "", "1"])
        choices, out = self.prompt(answers2)
        self.assertFalse(choices["cleanup"])
        self.assertIn("will be kept", out)
        self.assertFalse(any("delete the downloaded folder" in p for p in answers2.prompts))

    def test_cleanup_preset_skips_question(self) -> None:
        choices, _ = self.prompt(_Answers(["2", "1", "", "1"]), cleanup_preset=False)
        self.assertFalse(choices["cleanup"])

    def test_interactive_elevenlabs_prompts_api_key(self) -> None:
        with mock.patch.dict(os.environ):
            os.environ.pop("ELEVENLABS_API_KEY", None)
            answers = _Answers(["2", "1", "global", "n", "4", "sk-eleven-secret"])
            choices, _ = self.prompt(answers)
        self.assertEqual(choices["tts"], "elevenlabs")
        self.assertEqual(choices["tts_api_key"], "sk-eleven-secret")
        self.assertTrue(answers.prompts[-1].startswith("ELEVENLABS_API_KEY"))

    def test_api_key_not_asked_when_env_var_set(self) -> None:
        with mock.patch.dict(os.environ, {"DASHSCOPE_API_KEY": "already-set"}):
            choices, _ = self.prompt(_Answers(["1", "", "6"]))
        self.assertEqual(choices["tts"], "qwen3")
        self.assertEqual(choices["tts_api_key"], "")

    def test_tts_key_env_mapping(self) -> None:
        self.assertEqual(
            install.TTS_KEY_ENV,
            {"elevenlabs": "ELEVENLABS_API_KEY", "openai": "OPENAI_API_KEY", "qwen3": "DASHSCOPE_API_KEY"},
        )

    def test_main_interactive_folder_flow_with_qwen3_key(self) -> None:
        answers = _Answers(["1", "", "6", "sk-dash"])
        with mock.patch.dict(os.environ), _mock_setup():
            os.environ.pop("DASHSCOPE_API_KEY", None)
            rc, out = self.run_main(["-i"], answers=answers)
            setup_call = install._run_engine_setup.call_args  # type: ignore[attr-defined]
        self.assertEqual(rc, 0)
        self.assertEqual(answers.answers, [])
        self.assertEqual(setup_call[0][0], self.work / "mc-shorts")
        self.assertEqual(setup_call[0][1], "qwen3")
        self.assertEqual(setup_call[1]["tts_api_key"], "sk-dash")
        self.assertTrue(setup_call[1]["set_tts_default"])
        self.assertTrue(answers.prompts[-1].startswith("DASHSCOPE_API_KEY (optional"))
        self.assertTrue((self.work / "mc-shorts" / "SKILL.md").is_file())
        self.assertTrue((self.work / "AGENTS.md").is_file())
        self.assertTrue(self.src.is_dir(), "folder install asks no cleanup question and keeps the download")
        self.assertIn(install.SAY_FOLDER, out)

    def test_main_interactive_global_flow_with_cleanup(self) -> None:
        answers = _Answers(["2", "2,1", "", "", "1"])
        with _mock_setup():
            rc, out = self.run_main(["-i"], answers=answers)
            self.assertEqual(install._run_engine_setup.call_count, 1)  # type: ignore[attr-defined]
        self.assertEqual(rc, 0)
        claude = self.dest(".claude", "skills")
        universal = self.dest(".agents", "skills")
        self.assertTrue(claude.is_dir())
        self.assertFalse(claude.is_symlink(), "the first target chosen gets the real copy")
        self.assertTrue(universal.is_symlink())
        self.assertEqual(universal.resolve(), claude)
        self.assertFalse(self.src.exists(), "the download is deleted after a successful install")
        self.assertIn(install.SAY_GLOBAL, out)

    def test_main_interactive_global_cleanup_declined(self) -> None:
        answers = _Answers(["2", "1", "", "n", "7"])
        with _mock_setup():
            rc, out = self.run_main(["-i"], answers=answers)
        self.assertEqual(rc, 0)
        self.assertTrue(self.src.is_dir())
        self.assertIn("Kept the downloaded folder", out)

    def test_main_select_flag_runs_interactive_with_keep_source(self) -> None:
        proj = self.root / "proj"
        proj.mkdir()
        answers = _Answers(["2", "copilot", str(proj), "7"])
        rc, _ = self.run_main(["--select", "--skip-setup", "--keep-source"], answers=answers)
        self.assertEqual(rc, 0)
        self.assertTrue((proj / ".github" / "skills" / "mc-shorts" / "SKILL.md").is_file())
        self.assertTrue(self.src.is_dir())

    def test_main_interactive_cancel(self) -> None:
        with mock.patch("builtins.input", side_effect=EOFError):
            rc, out = self.run_main(["-i"])
        self.assertEqual(rc, 1)
        self.assertIn("Cancelled", out)


class TestSetupAndDoctor(_TempTestCase):
    def test_concise_setup_and_doctor_hides_noisy_ok_lines(self) -> None:
        fake_proc = mock.MagicMock()
        fake_proc.stdout = iter([
            "java: OK (/usr/lib/jvm/java-25)\n",
            "Requirement already satisfied: numpy in ./pyenv\n",
            "flashback: downloading flashback.jar (4 MB) from Modrinth ...\n",
            "python packages: OK (numpy, Pillow, yt-dlp, certifi, edge-tts)\n",
        ])
        fake_proc.wait.return_value = 0
        fake_doc = mock.MagicMock(returncode=0, stdout="[OK  ] Python 3.12\n", stderr="")

        buf: list[str] = []
        with mock.patch("install.shutil.which", return_value="/usr/bin/ffmpeg"), \
             mock.patch("install.subprocess.Popen", return_value=fake_proc), \
             mock.patch("install.subprocess.run", return_value=fake_doc), \
             mock.patch("builtins.print", side_effect=lambda *a, **_kw: buf.append(" ".join(str(x) for x in a))):
            rc = install._run_setup_and_doctor(self.src, "edge", True, True, verbose=False)

        self.assertEqual(rc, 0)
        joined = "\n".join(buf)
        self.assertIn("Setting up Scene Engine (TTS: edge)...", joined)
        self.assertIn("downloading flashback.jar", joined)
        self.assertIn("Scene Engine setup: OK", joined)
        self.assertIn("Environment check: OK", joined)
        self.assertNotIn("Requirement already satisfied", joined)
        self.assertNotIn("java: OK", joined)
        self.assertNotIn("[OK  ] Python 3.12", joined)

    def test_qwen3_key_reaches_setup_doctor_and_user_config(self) -> None:
        fake_proc = mock.MagicMock()
        fake_proc.stdout = iter(["tts: qwen3 ready\n"])
        fake_proc.wait.return_value = 0
        fake_doc = mock.MagicMock(returncode=0, stdout="", stderr="")

        with mock.patch("install.shutil.which", return_value="/usr/bin/ffmpeg"), \
             mock.patch("install.subprocess.Popen", return_value=fake_proc) as popen, \
             mock.patch("install.subprocess.run", return_value=fake_doc) as run, \
             mock.patch.object(install, "_save_tts_api_key") as save:
            rc, _ = _quiet(
                install._run_setup_and_doctor, self.src, "qwen3", False, False,
                verbose=False, set_tts_default=True, tts_api_key="sk-dash",
            )

        self.assertEqual(rc, 0)
        setup_cmd = popen.call_args[0][0]
        self.assertEqual(setup_cmd[-3:], ["--tts", "qwen3", "--set-tts-default"])
        self.assertEqual(popen.call_args[1]["env"]["DASHSCOPE_API_KEY"], "sk-dash")
        self.assertEqual(run.call_args[1]["env"]["DASHSCOPE_API_KEY"], "sk-dash")
        save.assert_called_once_with(self.src, "qwen3", "sk-dash", set_default=True)

    def test_no_key_means_inherited_env(self) -> None:
        self.assertIsNone(install._tts_child_env("edge", "sk"))
        self.assertIsNone(install._tts_child_env("qwen3", ""))
        env = install._tts_child_env("openai", "sk-o")
        self.assertIsNotNone(env)
        self.assertEqual(env["OPENAI_API_KEY"], "sk-o")  # type: ignore[index]


if __name__ == "__main__":
    unittest.main()
