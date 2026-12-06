#!/usr/bin/env python3
"""Cross-platform installer for the mc-shorts skill.

Installs mc-shorts into universal (~/.agents/skills/mc-shorts) and agent-specific
skill directories via symlink (default, with automatic copy fallback on Windows)
or copy mode, then optionally runs scene.py setup and doctor.

Standard library only (Python 3.9+).
"""
from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Optional

SKILL_NAME = "mc-shorts"

TARGET_CHOICES = (
    "universal",
    "claude",
    "gemini",
    "cursor",
    "codex",
    "copilot",
    "antigravity",
    "custom",
)

STANDARD_TARGETS = (
    "universal",
    "claude",
    "gemini",
    "cursor",
    "codex",
    "copilot",
    "antigravity",
)

# Relative paths from home (global) or project root (project) to the skills parent dir.
_TARGET_REL_DIRS = {
    "universal": Path(".agents") / "skills",
    "claude": Path(".claude") / "skills",
    "gemini": Path(".gemini") / "skills",
    "cursor": Path(".cursor") / "skills",
    "codex": Path(".codex") / "skills",
    "copilot": Path(".github") / "skills",
    "antigravity": Path(".gemini") / "config" / "skills",
}

COPY_ITEMS = (
    "SKILL.md",
    "references",
    "scripts",
    "engine",
    "tts.example.json",
    "LICENSE",
    "README.md",
)

# Heavy or transient directories inside engine/ excluded in --mode copy.
ENGINE_EXCLUDED_DIRS = frozenset({
    "pyenv",
    "run",
    "out",
    "build",
    ".gradle",
    "jdk",
    "models",
    "whisper",
    "expanded",
    "__pycache__",
})


def check_python_version() -> None:
    """Exit with a clear message if Python is older than 3.9."""
    if sys.version_info < (3, 9):
        ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        print(
            f"Error: mc-shorts requires Python 3.9 or newer (found {ver}).\n"
            "Install Python 3.9+ from https://www.python.org/downloads/ or your OS package manager.",
            file=sys.stderr,
        )
        sys.exit(1)


def _normalize_targets(raw_targets: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_targets:
        for part in str(item).split(","):
            name = part.strip().lower()
            if not name:
                continue
            if name not in TARGET_CHOICES:
                raise ValueError(
                    f"Unknown target {name!r}. Valid targets: {', '.join(TARGET_CHOICES)}"
                )
            if name not in seen:
                seen.add(name)
                out.append(name)
    return out


def resolve_targets(
    targets: Iterable[str],
    scope: str = "global",
    project_dir: Optional[Path] = None,
    custom_dir: Optional[Path] = None,
    home_dir: Optional[Path] = None,
) -> list[tuple[str, Path]]:
    """Resolve target names into (target_name, destination_path) pairs."""
    if scope not in ("global", "project"):
        raise ValueError(f"Invalid scope {scope!r}; expected 'global' or 'project'.")

    home = Path(home_dir).expanduser().resolve() if home_dir else Path.home().resolve()
    proj = Path(project_dir).expanduser().resolve() if project_dir else Path.cwd().resolve()
    normalized = _normalize_targets(targets)

    resolved: list[tuple[str, Path]] = []
    for name in normalized:
        if name == "custom":
            if not custom_dir:
                raise ValueError("Target 'custom' requires --custom-dir <path>.")
            cpath = Path(custom_dir).expanduser()
            if not cpath.is_absolute():
                cpath = (Path.cwd() / cpath).resolve()
            dest = cpath if cpath.name == SKILL_NAME else cpath / SKILL_NAME
            resolved.append((name, dest))
            continue

        rel = _TARGET_REL_DIRS[name]
        if name == "copilot":
            if scope == "global":
                print(
                    "Note: GitHub Copilot skills are project-scoped; "
                    f"using {proj / rel / SKILL_NAME} instead of a global directory."
                )
            dest = proj / rel / SKILL_NAME
        elif name == "antigravity" and scope == "project":
            dest = proj / ".agents" / "skills" / SKILL_NAME
        else:
            base = home if scope == "global" else proj
            dest = base / rel / SKILL_NAME
        resolved.append((name, dest))

    return resolved


def _remove_existing(path: Path) -> None:
    """Remove an existing file, symlink, junction, or directory."""
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def _copy_engine_tree(src_engine: Path, dst_engine: Path) -> None:
    """Copy engine/ while skipping heavy/transient directories."""
    def _ignore(dirpath: str, names: list[str]) -> set[str]:
        rel = Path(dirpath).relative_to(src_engine)
        ignored: set[str] = set()
        for n in names:
            if n == "__pycache__" or n.endswith(".pyc"):
                ignored.add(n)
            elif rel == Path(".") and n in ENGINE_EXCLUDED_DIRS:
                ignored.add(n)
        return ignored

    shutil.copytree(src_engine, dst_engine, ignore=_ignore, dirs_exist_ok=True)


def _copy_skill_tree(source_dir: Path, dest_path: Path) -> None:
    """Copy skill files from source_dir to dest_path."""
    dest_path.mkdir(parents=True, exist_ok=True)
    for item in COPY_ITEMS:
        src = source_dir / item
        if not src.exists():
            continue
        dst = dest_path / item
        if item == "engine" and src.is_dir():
            _copy_engine_tree(src, dst)
        elif src.is_dir():
            shutil.copytree(
                src,
                dst,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                dirs_exist_ok=True,
            )
        else:
            shutil.copy2(src, dst)


def install_target(
    source_dir: Path,
    dest_path: Path,
    mode: str = "symlink",
    dry_run: bool = False,
) -> str:
    """Install mc-shorts from source_dir to dest_path.

    Returns the mode actually used: 'symlink', 'copy', or 'dry-run'.
    Falls back to 'copy' automatically if symlinking fails (e.g. Windows privileges).
    """
    if mode not in ("symlink", "copy"):
        raise ValueError(f"Invalid mode {mode!r}; expected 'symlink' or 'copy'.")

    src = Path(source_dir).resolve()
    dst = Path(dest_path)

    if src == dst.resolve() if dst.exists() and not dst.is_symlink() else False:
        return mode

    if dry_run:
        print(f"[dry-run] Would install ({mode}): {dst} <- {src}")
        return "dry-run"

    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink() or dst.exists():
        _remove_existing(dst)

    if mode == "symlink":
        try:
            os.symlink(src, dst, target_is_directory=True)
            print(f"Installed (symlink): {dst} -> {src}")
            return "symlink"
        except (OSError, NotImplementedError) as exc:
            print(
                f"Symlink unavailable for {dst} ({exc}); falling back to copy mode."
            )
            mode = "copy"

    _copy_skill_tree(src, dst)
    print(f"Installed (copy): {dst}")
    return "copy"


def uninstall_target(dest_path: Path, dry_run: bool = False) -> bool:
    """Remove mc-shorts from dest_path. Returns True if removed or would remove."""
    dst = Path(dest_path)
    if not dst.is_symlink() and not dst.exists():
        print(f"Not installed (skipping): {dst}")
        return False

    if dry_run:
        print(f"[dry-run] Would remove: {dst}")
        return True

    _remove_existing(dst)
    print(f"Removed: {dst}")
    return True


def _ffmpeg_advice() -> str:
    system = platform.system().lower()
    if system == "darwin":
        return "  macOS:   brew install ffmpeg"
    if system == "windows":
        return "  Windows: winget install Gyan.FFmpeg"
    return (
        "  Linux:   sudo apt install ffmpeg   (Debian/Ubuntu)\n"
        "           sudo dnf install ffmpeg   (Fedora)\n"
        "           sudo pacman -S ffmpeg     (Arch)"
    )


def _is_progress_line(line: str) -> bool:
    """Return True for setup lines worth showing in concise (non-verbose) mode."""
    low = line.lower()
    if not low or low.startswith("requirement already satisfied") or low.startswith("[notice]"):
        return False
    return any(
        kw in low
        for kw in (
            "downloading",
            "making ",
            "installing ",
            "setting up ",
            "error",
            "failed",
            "couldn't",
            "warning",
            "setup note:",
        )
    )


def _save_tts_api_key(skill_dir: Path, provider: str, api_key: str, set_default: bool = True) -> None:
    """Persist an API key entered during setup into ~/.config/mc-shorts/tts.json."""
    tools_dir = skill_dir / "engine" / "tools"
    if not (tools_dir / "tts.py").is_file():
        return
    if str(tools_dir) not in sys.path:
        sys.path.insert(0, str(tools_dir))
    import tts  # type: ignore[import-not-found]

    saved = tts.save_user_config(provider=provider, api_key=api_key, set_default=set_default)
    print(f"Saved {provider} config to {saved}")


def _run_setup_and_doctor(
    skill_dir: Path,
    tts_provider: str,
    shaders: bool,
    whisper: bool,
    verbose: bool = False,
    set_tts_default: bool = False,
    tts_api_key: str = "",
) -> int:
    scene_py = skill_dir / "engine" / "tools" / "scene.py"
    if not scene_py.exists():
        print(f"Warning: {scene_py} not found; skipping engine setup.", file=sys.stderr)
        return 0

    if shutil.which("ffmpeg") is None:
        print(
            "\nHeads up: 'ffmpeg' was not found on your PATH. Video editing requires ffmpeg.\n"
            "Install it with:\n" + _ffmpeg_advice() + "\n"
        )

    setup_cmd = [sys.executable, str(scene_py), "setup"]
    if whisper:
        setup_cmd.append("--whisper")
    if shaders:
        setup_cmd.append("--shaders")
    if tts_provider:
        setup_cmd.extend(["--tts", tts_provider])
        if set_tts_default and tts_provider != "none":
            setup_cmd.append("--set-tts-default")

    doctor_cmd = [sys.executable, str(scene_py), "doctor"]
    child_env: Optional[dict[str, str]] = None
    if tts_api_key and tts_provider in ("elevenlabs", "openai"):
        env_var = "ELEVENLABS_API_KEY" if tts_provider == "elevenlabs" else "OPENAI_API_KEY"
        child_env = dict(os.environ, **{env_var: tts_api_key})

    if verbose:
        print(f"\nRunning engine setup: {' '.join(setup_cmd)}")
        rc = subprocess.call(setup_cmd, env=child_env)
        if rc != 0:
            print(
                f"\nSetup exited with code {rc}. You can re-run it anytime with:\n"
                f"  {' '.join(setup_cmd)}",
                file=sys.stderr,
            )
            return rc

        if tts_api_key and tts_provider in ("elevenlabs", "openai"):
            _save_tts_api_key(skill_dir, tts_provider, tts_api_key, set_default=set_tts_default)

        print(f"\nRunning environment check: {' '.join(doctor_cmd)}")
        doc_rc = subprocess.call(doctor_cmd, env=child_env)
        if doc_rc != 0:
            print(
                "\nSome checks reported missing items above. Follow the fix hints printed by doctor,\n"
                "then re-run: " + " ".join(doctor_cmd),
                file=sys.stderr,
            )
        return doc_rc

    tts_note = f" (TTS: {tts_provider})" if tts_provider and tts_provider != "none" else ""
    print(f"\nSetting up Scene Engine{tts_note}...")
    popen_kwargs: dict[str, object] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
    }
    if child_env is not None:
        popen_kwargs["env"] = child_env
    proc = subprocess.Popen(setup_cmd, **popen_kwargs)  # type: ignore[arg-type]
    captured: list[str] = []
    shown: set[int] = set()
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        line = raw_line.rstrip("\r\n")
        idx = len(captured)
        captured.append(line)
        if _is_progress_line(line):
            print(f"  {line}")
            shown.add(idx)
    rc = proc.wait()
    if rc != 0:
        for idx, line in enumerate(captured):
            if idx not in shown and line.strip():
                print(f"  {line}", file=sys.stderr)
        print(
            f"\nSetup exited with code {rc}. Re-run with --verbose for full logs:\n"
            f"  {' '.join(setup_cmd)}",
            file=sys.stderr,
        )
        return rc
    if tts_api_key and tts_provider in ("elevenlabs", "openai"):
        _save_tts_api_key(skill_dir, tts_provider, tts_api_key, set_default=set_tts_default)
    print("Scene Engine setup: OK")

    print("Verifying environment...")
    run_kwargs: dict[str, object] = {"capture_output": True, "text": True}
    if child_env is not None:
        run_kwargs["env"] = child_env
    doc_res = subprocess.run(doctor_cmd, **run_kwargs)  # type: ignore[arg-type]
    if doc_res.returncode == 0:
        print("Environment check: OK")
    else:
        if doc_res.stdout:
            print(doc_res.stdout.rstrip())
        if doc_res.stderr:
            print(doc_res.stderr.rstrip(), file=sys.stderr)
        print(
            "\nSome checks reported missing items above. Follow the fix hints printed above,\n"
            "then re-run: " + " ".join(doctor_cmd),
            file=sys.stderr,
        )
    return doc_res.returncode


def _prompt_interactive() -> dict[str, object]:
    print("\n=== mc-shorts Installer ===\n")
    print("Select target AI agent skill directories:")
    print("  1) universal    (~/.agents/skills/mc-shorts) [Recommended]")
    print("  2) claude       (~/.claude/skills/mc-shorts)")
    print("  3) gemini       (~/.gemini/skills/mc-shorts)")
    print("  4) cursor       (~/.cursor/skills/mc-shorts)")
    print("  5) codex        (~/.codex/skills/mc-shorts)")
    print("  6) copilot      (<project>/.github/skills/mc-shorts)")
    print("  7) antigravity  (~/.gemini/config/skills/mc-shorts)")
    print("  8) all          (all standard targets above)")
    print("  9) custom       (specify a directory)")
    print("\nEnter one or more numbers or names (comma- or space-separated, e.g. 1,2 or claude,gemini):")

    mapping = {
        "1": ["universal"],
        "2": ["claude"],
        "3": ["gemini"],
        "4": ["cursor"],
        "5": ["codex"],
        "6": ["copilot"],
        "7": ["antigravity"],
        "8": list(STANDARD_TARGETS),
        "9": ["custom"],
    }

    targets: list[str] = []
    while not targets:
        raw = input("Targets [1]: ").strip() or "1"
        parsed: list[str] = []
        for part in re.split(r"[\s,]+", raw):
            token = part.strip().lower()
            if not token:
                continue
            if token in mapping:
                for t in mapping[token]:
                    if t not in parsed:
                        parsed.append(t)
            elif token in TARGET_CHOICES:
                if token not in parsed:
                    parsed.append(token)
            else:
                print(f"Ignoring unrecognized choice: {token}")
        if parsed:
            targets = parsed
        else:
            print("No valid target selected. Enter 1-9 or a target name (e.g. claude, gemini, antigravity).")

    custom_dir: Optional[Path] = None
    if "custom" in targets:
        while custom_dir is None:
            c = input("Custom destination directory: ").strip()
            if c:
                custom_dir = Path(c)
            else:
                print("Custom destination directory cannot be empty.")

    if targets == ["copilot"]:
        scope = "project"
    else:
        scope_in = input("Scope (global/project) [global]: ").strip().lower() or "global"
        scope = scope_in if scope_in in ("global", "project") else "global"

    project_dir: Optional[Path] = None
    if scope == "project" or "copilot" in targets:
        proj_in = input("Project directory [.]: ").strip()
        if proj_in:
            project_dir = Path(proj_in)

    mode_in = input("Install mode (symlink/copy) [symlink]: ").strip().lower() or "symlink"
    mode = mode_in if mode_in in ("symlink", "copy") else "symlink"

    tts_menu = (
        ("1", "edge", "Free cloud TTS via Microsoft Edge, native word timings [Recommended]"),
        ("2", "kokoro", "Offline local neural TTS (downloads ~300 MB model)"),
        ("3", "piper", "Ultra-light offline local TTS"),
        ("4", "elevenlabs", "Cloud TTS (requires ELEVENLABS_API_KEY)"),
        ("5", "openai", "Cloud TTS (requires OPENAI_API_KEY)"),
        ("6", "none", "Skip TTS setup"),
    )
    print("\nSelect default TTS module:")
    for num, name, desc in tts_menu:
        print(f"  {num}) {name:<11} {desc}")

    tts_by_num = {num: name for num, name, _ in tts_menu}
    tts_valid = {name for _, name, _ in tts_menu} | {"custom", "file"}
    tts_in = ""
    while not tts_in:
        raw_tts = input("TTS module [1]: ").strip().lower() or "1"
        if raw_tts in tts_by_num:
            tts_in = tts_by_num[raw_tts]
        elif raw_tts in tts_valid:
            tts_in = raw_tts
        else:
            print(f"Invalid TTS choice: {raw_tts!r}. Enter 1-6 or a provider name.")

    tts_api_key = ""
    if tts_in in ("elevenlabs", "openai"):
        env_var = "ELEVENLABS_API_KEY" if tts_in == "elevenlabs" else "OPENAI_API_KEY"
        if not os.environ.get(env_var):
            tts_api_key = input(f"{env_var} (optional, Enter to skip and set env var later): ").strip()

    return {
        "targets": targets,
        "custom_dir": custom_dir,
        "project_dir": project_dir,
        "scope": scope,
        "mode": mode,
        "tts": tts_in,
        "tts_api_key": tts_api_key,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="install.py",
        description="Install the mc-shorts skill for AI coding agents and set up Scene Engine.",
    )
    parser.add_argument(
        "--targets",
        nargs="+",
        metavar="TARGET",
        help=(
            "Target agent(s), space- or comma-separated: "
            + ", ".join(TARGET_CHOICES)
        ),
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Install to all standard agent skill directories.",
    )
    parser.add_argument(
        "--scope",
        choices=("global", "project"),
        default="global",
        help="Install globally in home directory or into --project-dir (default: global).",
    )
    parser.add_argument(
        "--mode",
        choices=("symlink", "copy"),
        default="symlink",
        help="Install via symlink (default, falls back to copy on Windows if needed) or copy.",
    )
    parser.add_argument(
        "--custom-dir",
        type=Path,
        help="Destination directory for --targets custom.",
    )
    parser.add_argument(
        "--project-dir",
        type=Path,
        default=None,
        help="Project root directory for project-scoped installs (default: current directory).",
    )
    parser.add_argument(
        "--tts",
        default="edge",
        help="TTS provider to configure during setup (default: edge; use 'none' to skip).",
    )
    parser.add_argument(
        "--no-shaders",
        action="store_true",
        help="Skip downloading Iris/Sodium/shaders during engine setup.",
    )
    parser.add_argument(
        "--no-whisper",
        action="store_true",
        help="Skip downloading Whisper speech-to-text during engine setup.",
    )
    parser.add_argument(
        "--skip-setup",
        action="store_true",
        help="Only install/link the skill files; skip scene.py setup and doctor.",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Uninstall mc-shorts from the selected targets.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be done without modifying files or running setup.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show full setup and doctor output instead of concise status lines.",
    )
    parser.add_argument(
        "-i",
        "--interactive",
        "--select",
        dest="interactive",
        action="store_true",
        help="Interactively choose which AI agent(s) and options to install.",
    )
    parser.add_argument(
        "-y",
        "--yes",
        "--non-interactive",
        dest="non_interactive",
        action="store_true",
        help="Run non-interactively using defaults when no targets are specified.",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    check_python_version()
    parser = build_parser()
    args = parser.parse_args(argv)

    source_dir = Path(__file__).resolve().parent
    has_target_flag = bool(args.targets or args.all or args.custom_dir)
    use_interactive = (
        args.interactive
        or (not has_target_flag and not args.non_interactive and sys.stdin.isatty())
    )

    if use_interactive:
        choices = _prompt_interactive()
        targets = choices["targets"]  # type: ignore[assignment]
        custom_dir = choices["custom_dir"]  # type: ignore[assignment]
        project_dir = choices["project_dir"]  # type: ignore[assignment]
        scope = str(choices["scope"])
        mode = str(choices["mode"])
        tts_provider = str(choices["tts"])
        tts_api_key = str(choices.get("tts_api_key") or "")
        set_tts_default = tts_provider != "none"
    else:
        targets = []
        if args.all:
            targets.extend(STANDARD_TARGETS)
            if args.custom_dir:
                targets.append("custom")
        if args.targets:
            targets.extend(args.targets)
        if args.custom_dir and "custom" not in [t.lower() for t in targets]:
            targets.append("custom")
        if not targets:
            targets = ["universal"]
        custom_dir = args.custom_dir
        project_dir = args.project_dir
        scope = args.scope
        mode = args.mode
        tts_provider = args.tts
        tts_api_key = ""
        raw_argv = argv if argv is not None else sys.argv[1:]
        set_tts_default = any(a == "--tts" or a.startswith("--tts=") for a in raw_argv) and tts_provider != "none"

    try:
        resolved = resolve_targets(
            targets=targets,
            scope=scope,
            project_dir=project_dir,
            custom_dir=custom_dir,
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if args.uninstall:
        for _name, dest in resolved:
            uninstall_target(dest, dry_run=args.dry_run)
        return 0

    installed_dirs: list[Path] = []
    for _name, dest in resolved:
        install_target(source_dir, dest, mode=mode, dry_run=args.dry_run)
        installed_dirs.append(dest)

    if args.dry_run or args.skip_setup:
        return 0

    # Deduplicate resolved paths (symlinks point back to source_dir).
    seen_real: set[Path] = set()
    final_rc = 0
    for d in installed_dirs:
        real = d.resolve()
        if real in seen_real:
            continue
        seen_real.add(real)
        rc = _run_setup_and_doctor(
            skill_dir=real,
            tts_provider=tts_provider,
            shaders=not args.no_shaders,
            whisper=not args.no_whisper,
            verbose=args.verbose,
            set_tts_default=set_tts_default,
            tts_api_key=tts_api_key,
        )
        if rc != 0:
            final_rc = rc

    if final_rc == 0:
        print("\nDone! Ask your AI agent to make a Minecraft Short (e.g. 'make me a Minecraft Short').")
    return final_rc


if __name__ == "__main__":
    raise SystemExit(main())
