#!/usr/bin/env python3
"""Cross-platform installer for the mc-shorts skill.

Two ways to install:

  Folder install (--folder, or --dir PATH): copies the skill into <folder>/mc-shorts and adds a
  pointer block to <folder>/AGENTS.md, so any AI agent working in that folder can use it.

  Global install (--global; the default when not interactive): copies the skill into the first
  chosen AI agent skill directory (e.g. ~/.agents/skills/mc-shorts) and links every other chosen
  agent to that copy (symlink, a directory junction on Windows, or a full copy as a last resort).
  Afterwards it can delete the downloaded folder it runs from (--cleanup, or asked interactively),
  but only when that is safe.

Both run `scene.py setup` and `scene.py doctor` in the installed copy.
`--mode symlink` is a developer mode that links every agent to this folder instead (never deleted).

Standard library only (Python 3.9+).
"""
from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Sequence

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

# What an installed copy contains (missing items are skipped).
COPY_ITEMS = (
    "SKILL.md",
    "mcs.py",
    "references",
    "scripts",
    "engine",
    "tts.example.json",
    "LICENSE",
    "README.md",
)

# Heavy or transient directories inside engine/ that are never copied (setup recreates them).
# On a reinstall over an existing copy they are kept, so setup doesn't download everything again.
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

# TTS providers that take an API key, and the environment variable each one reads.
TTS_KEY_ENV = {
    "elevenlabs": "ELEVENLABS_API_KEY",
    "openai": "OPENAI_API_KEY",
    "qwen3": "DASHSCOPE_API_KEY",
}

TTS_MENU = (
    ("1", "edge", "Free cloud TTS via Microsoft Edge, native word timings [Recommended]"),
    ("2", "kokoro", "Offline local neural TTS (downloads ~300 MB model)"),
    ("3", "piper", "Ultra-light offline local TTS"),
    ("4", "elevenlabs", "Cloud TTS (requires ELEVENLABS_API_KEY)"),
    ("5", "openai", "Cloud TTS (requires OPENAI_API_KEY)"),
    ("6", "qwen3", "Qwen3-TTS (Alibaba Cloud DASHSCOPE_API_KEY, or a local / OpenAI-compatible server)"),
    ("7", "none", "Skip TTS setup"),
)

AGENTS_MD_BEGIN = "<!-- mc-shorts:begin -->"
AGENTS_MD_END = "<!-- mc-shorts:end -->"
AGENTS_MD_LINES = (
    "## Minecraft videos (mc-shorts)",
    "When asked to make a Minecraft Short or Minecraft video, read `mc-shorts/SKILL.md` and follow it "
    "step by step. Run commands from inside `mc-shorts/`.",
)
_AGENTS_MD_RE = re.compile(re.escape(AGENTS_MD_BEGIN) + r".*?" + re.escape(AGENTS_MD_END), re.S)

# The one sentence to say to the AI after installing.
SAY_GLOBAL = "Make me a Minecraft Short about <your topic>"
SAY_FOLDER = "Read mc-shorts/SKILL.md and make me a Minecraft Short about <your topic>"

_IS_WINDOWS = os.name == "nt"
_PY_CMD = "python" if _IS_WINDOWS else "python3"


@dataclass
class Installed:
    """One installed location: `dest` is where the agent looks, `real_dir` where the files live."""

    name: str
    dest: Path
    how: str  # "copy", "symlink", "junction", "in-place" or "dry-run"
    real_dir: Path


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


# ---------------------------------------------------------------------------------------------
# Paths, links and removal
# ---------------------------------------------------------------------------------------------

def _abs_path(path: Path, base: Optional[Path] = None) -> Path:
    """Absolute, normalized path. Resolves the parent but not the last part, so links aren't followed."""
    p = Path(os.path.expanduser(str(path)))
    if not p.is_absolute():
        p = (Path(base) if base is not None else Path.cwd()) / p
    p = Path(os.path.normpath(str(p)))
    if p.parent == p:
        return p
    return p.parent.resolve() / p.name


def _is_within(child: Path, parent: Path) -> bool:
    """True if `child` is `parent` or inside it (both already normalized)."""
    return child == parent or parent in child.parents


def _is_junction(path: Path) -> bool:
    isjunction = getattr(os.path, "isjunction", None)  # Python 3.12+
    if isjunction is not None:
        return bool(isjunction(path))
    if not _IS_WINDOWS:
        return False
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return getattr(st, "st_reparse_tag", None) == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)


def _is_link(path: Path) -> bool:
    """True for symlinks and Windows directory junctions (even dangling ones)."""
    p = Path(path)
    return p.is_symlink() or _is_junction(p)


def _rmtree_force(path: Path) -> None:
    """shutil.rmtree that clears read-only bits (e.g. files in .git on Windows) and retries."""
    root = os.path.abspath(str(path))

    def _retry(func, failed_path, _exc) -> None:  # type: ignore[no-untyped-def]
        retry_paths = [failed_path]
        parent = os.path.dirname(failed_path)
        if parent != failed_path and (parent == root or parent.startswith(root + os.sep)):
            retry_paths.append(parent)
        for p in retry_paths:
            try:
                os.chmod(p, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            except OSError:
                pass
        func(failed_path)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_retry)
    else:
        shutil.rmtree(path, onerror=_retry)


def _remove_existing(path: Path) -> None:
    """Remove an existing file, symlink, junction, or directory. Links are removed, never followed."""
    p = Path(path)
    if _is_link(p):
        try:
            os.unlink(p)
        except OSError:
            os.rmdir(p)  # directory symlink / junction on some Windows setups
    elif p.is_file():
        try:
            p.unlink()
        except PermissionError:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
            p.unlink()
    elif p.exists():
        _rmtree_force(p)


def _create_junction(target: Path, link: Path) -> None:
    """Create a Windows directory junction `link` -> `target` (no admin rights needed)."""
    import _winapi  # type: ignore[import-not-found]  # Windows only

    _winapi.CreateJunction(str(target), str(link))


def _make_dir_link(target: Path, link: Path) -> str:
    """Link `link` -> `target`. Returns 'symlink' or 'junction'; raises OSError if neither works."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return "symlink"
    except (OSError, NotImplementedError) as exc:
        if not _IS_WINDOWS:
            raise OSError(str(exc)) from exc
        try:
            _create_junction(target, link)
            return "junction"
        except (OSError, ImportError, AttributeError) as jexc:
            raise OSError(f"{exc}; a directory junction didn't work either ({jexc})") from jexc


# ---------------------------------------------------------------------------------------------
# Targets
# ---------------------------------------------------------------------------------------------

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
    quiet: bool = False,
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
            if scope == "global" and not quiet:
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


def _dedupe_targets(resolved: Sequence[tuple[str, Path]]) -> list[tuple[str, Path]]:
    """Drop targets that point at the same directory (e.g. universal + antigravity in project scope)."""
    out: list[tuple[str, Path]] = []
    seen: set[Path] = set()
    for name, dest in resolved:
        key = _abs_path(dest)
        if key in seen:
            continue
        seen.add(key)
        out.append((name, key))
    return out


def _dest_problem(source: Path, dest: Path) -> Optional[str]:
    """Why installing to `dest` would damage the downloaded folder, or None if it's fine."""
    d = _abs_path(dest)
    if d != source and _is_within(source, d):
        return f"it contains the downloaded mc-shorts folder ({source}), which would be overwritten"
    for item in COPY_ITEMS:
        if _is_within(d, source / item):
            return f"it is inside the skill's own files ({source / item})"
    return None


# ---------------------------------------------------------------------------------------------
# Copying
# ---------------------------------------------------------------------------------------------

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


def _clear_skill_files(dest_path: Path) -> None:
    """Before refreshing an existing copy: remove the old skill files, keep engine setup downloads."""
    for item in COPY_ITEMS:
        p = dest_path / item
        if item == "engine" and p.is_dir() and not _is_link(p):
            for child in p.iterdir():
                if child.name not in ENGINE_EXCLUDED_DIRS:
                    _remove_existing(child)
        elif _is_link(p) or p.exists():
            _remove_existing(p)


def install_target(
    source_dir: Path,
    dest_path: Path,
    mode: str = "symlink",
    dry_run: bool = False,
    copy_from: Optional[Path] = None,
) -> str:
    """Install mc-shorts at dest_path.

    mode='copy': a real copy of the skill files from source_dir (an existing copy is refreshed and
    keeps its engine setup downloads).
    mode='symlink': link dest_path -> source_dir (symlink, or a directory junction on Windows); if
    linking isn't possible, falls back to a full copy from copy_from (default: source_dir).

    Returns the method used: 'copy', 'symlink', 'junction', 'in-place' or 'dry-run'.
    """
    if mode not in ("symlink", "copy"):
        raise ValueError(f"Invalid mode {mode!r}; expected 'symlink' or 'copy'.")

    src = Path(source_dir).resolve()
    copy_src = Path(copy_from).resolve() if copy_from else src
    dst = _abs_path(dest_path)

    if not _is_link(dst) and dst.exists():
        if dst in (src, copy_src):
            print(f"Already in place: {dst}")
            return "in-place"
        for protected in (src, copy_src):
            if _is_within(protected, dst):
                raise ValueError(f"Refusing to replace {dst}: it contains {protected}.")

    if dry_run:
        if mode == "copy":
            print(f"[dry-run] Would copy mc-shorts to {dst}")
        else:
            print(f"[dry-run] Would link {dst} -> {src}")
        return "dry-run"

    dst.parent.mkdir(parents=True, exist_ok=True)
    if mode == "symlink":
        if _is_link(dst) or dst.exists():
            _remove_existing(dst)
        try:
            how = _make_dir_link(src, dst)
            print(f"Installed ({how}): {dst} -> {src}")
            return how
        except OSError as exc:
            print(f"Couldn't link {dst} ({exc}); making a full copy instead.")
    elif _is_link(dst) or dst.is_file():
        _remove_existing(dst)
    elif dst.is_dir():
        _clear_skill_files(dst)

    _copy_skill_tree(copy_src, dst)
    print(f"Installed (copy): {dst}")
    return "copy"


def uninstall_target(dest_path: Path, dry_run: bool = False, protect: Optional[Path] = None) -> bool:
    """Remove mc-shorts from dest_path. Returns True if removed or would remove.

    A real directory that is (or contains) `protect` is never removed.
    """
    dst = _abs_path(dest_path)
    is_link = _is_link(dst)
    if not is_link and not dst.exists():
        print(f"Not installed (skipping): {dst}")
        return False

    if protect is not None and not is_link and _is_within(Path(protect).resolve(), dst):
        print(f"Not removing {dst}: it is the downloaded folder this installer runs from.")
        return False

    what = "link" if is_link else "folder"
    if dry_run:
        print(f"[dry-run] Would remove {what}: {dst}")
        return True

    _remove_existing(dst)
    print(f"Removed {what}: {dst}")
    return True


# ---------------------------------------------------------------------------------------------
# AGENTS.md pointer (folder installs)
# ---------------------------------------------------------------------------------------------

def _read_keep_newlines(path: Path) -> str:
    with open(path, "r", encoding="utf-8", errors="surrogateescape", newline="") as fh:
        return fh.read()


def _write_keep_newlines(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
        fh.write(text)


def _agents_md_block(nl: str = "\n") -> str:
    return nl.join((AGENTS_MD_BEGIN, *AGENTS_MD_LINES, AGENTS_MD_END))


def update_agents_md(folder: Path, dry_run: bool = False) -> str:
    """Create or update the mc-shorts block in <folder>/AGENTS.md.

    Returns 'created', 'updated', 'added' (appended to an existing file) or 'unchanged'.
    """
    path = Path(folder) / "AGENTS.md"
    if path.is_file():
        text = _read_keep_newlines(path)
        nl = "\r\n" if "\r\n" in text else "\n"
        block = _agents_md_block(nl)
        if _AGENTS_MD_RE.search(text):
            new_text = _AGENTS_MD_RE.sub(lambda _m: block, text, count=1)
            action = "unchanged" if new_text == text else "updated"
        else:
            sep = ""
            if text.strip():
                sep = nl if text.endswith("\n") else nl + nl
            new_text = (text if text.strip() else "") + sep + block + nl
            action = "added"
    else:
        new_text = _agents_md_block() + "\n"
        action = "created"

    if dry_run:
        if action != "unchanged":
            verb = {"created": "create", "updated": "update the mc-shorts block in", "added": "add an mc-shorts block to"}[action]
            print(f"[dry-run] Would {verb} {path}")
        return action

    if action != "unchanged":
        _write_keep_newlines(path, new_text)
    label = {
        "created": "Created",
        "updated": "Updated the mc-shorts block in",
        "added": "Added an mc-shorts block to",
        "unchanged": "Already up to date:",
    }[action]
    print(f"{label} {path}")
    return action


def remove_agents_md_block(folder: Path, dry_run: bool = False) -> str:
    """Remove the mc-shorts block from <folder>/AGENTS.md; delete the file if nothing else is left.

    Returns 'removed', 'deleted' or 'absent'.
    """
    path = Path(folder) / "AGENTS.md"
    if not path.is_file():
        return "absent"
    text = _read_keep_newlines(path)
    match = _AGENTS_MD_RE.search(text)
    if not match:
        return "absent"

    nl = "\r\n" if "\r\n" in text else "\n"
    before = text[: match.start()].rstrip("\r\n")
    after = text[match.end():].lstrip("\r\n")
    before = before if before.strip() else ""
    after = after if after.strip() else ""

    if not before and not after:
        if dry_run:
            print(f"[dry-run] Would delete {path} (it only held the mc-shorts block)")
        else:
            path.unlink()
            print(f"Deleted {path} (it only held the mc-shorts block)")
        return "deleted"

    new_text = before + (nl + nl if before and after else "") + after
    if not new_text.endswith("\n"):
        new_text += nl
    if dry_run:
        print(f"[dry-run] Would remove the mc-shorts block from {path}")
    else:
        _write_keep_newlines(path, new_text)
        print(f"Removed the mc-shorts block from {path}")
    return "removed"


# ---------------------------------------------------------------------------------------------
# Deleting the downloaded folder (global installs)
# ---------------------------------------------------------------------------------------------

def _frontmatter_name(text: str) -> Optional[str]:
    lines = text.lstrip("﻿").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        if sep and key.strip() == "name":
            return value.strip().strip("\"'")
    return None


def _download_problem(source: Path) -> Optional[str]:
    """None if `source` looks like the downloaded mc-shorts folder, else what's off."""
    if not (source / "install.py").is_file():
        return "it has no install.py"
    try:
        text = (source / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "it has no SKILL.md"
    if _frontmatter_name(text) != SKILL_NAME:
        return f"its SKILL.md is not the {SKILL_NAME} skill"
    return None


def _git_blocker(source: Path) -> Optional[str]:
    """If `source` is a git repo, why deleting it could lose work (None when it's all pushed)."""
    if not (source / ".git").exists():
        return None
    git = shutil.which("git")
    if git is None:
        return "it is a git repository and git isn't installed, so unsaved work can't be checked"

    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [git, "-C", str(source), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )

    try:
        status = run("status", "--porcelain")
        if status.returncode != 0:
            detail = (status.stderr or "").strip().splitlines()
            return f"`git status` failed there ({detail[-1] if detail else 'exit ' + str(status.returncode)})"
        changed = [ln for ln in status.stdout.splitlines() if ln.strip()]
        if changed:
            return f"it has uncommitted changes ({len(changed)} path(s) listed by `git status`)"
        upstream = run("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
        up_name = upstream.stdout.strip()
        if upstream.returncode != 0 or not up_name:
            return "its git branch has no upstream configured, so its commits may not be pushed anywhere"
        ahead = run("rev-list", "--count", "@{u}..HEAD")
        if ahead.returncode != 0:
            return f"git couldn't compare it with {up_name}"
        count = int(ahead.stdout.strip() or "0")
        if count > 0:
            return f"it has {count} commit(s) not pushed to {up_name}"
        stash = run("stash", "list")
        if stash.returncode == 0 and stash.stdout.strip():
            return "it has stashed changes (`git stash list`)"
    except (OSError, ValueError) as exc:
        return f"git couldn't check it ({exc})"
    return None


def cleanup_blocker(
    source_dir: Path,
    dests: Iterable[Path] = (),
    mode: str = "copy",
    home_dir: Optional[Path] = None,
) -> Optional[str]:
    """Return why the downloaded folder must be kept, or None if it is safe to delete."""
    source = Path(source_dir).resolve()
    home = Path(home_dir).expanduser().resolve() if home_dir else Path.home().resolve()

    if mode == "symlink":
        return "developer mode (--mode symlink) links your agents to this folder"
    if source.parent == source:
        return "it is a filesystem root"
    if _is_within(home, source):
        return "it is (or contains) your home directory"
    problem = _download_problem(source)
    if problem:
        return f"it doesn't look like the mc-shorts download ({problem})"
    for dest in dests:
        d = _abs_path(dest)
        if _is_within(d, source):
            return f"mc-shorts is installed inside it ({d})"
        if _is_within(source, d):
            return f"it is inside an install location ({d})"
        if _is_link(d):
            try:
                target = d.resolve()
            except OSError:
                continue
            if _is_within(target, source):
                return f"{d} is a link to it"
    return _git_blocker(source)


def delete_source(source_dir: Path) -> bool:
    """Delete the downloaded folder. Never raises: prints what to do if it can't be deleted."""
    source = Path(source_dir).resolve()
    try:
        if _is_within(Path.cwd().resolve(), source):
            os.chdir(source.parent)  # Windows can't delete a folder that is a process's working dir
    except OSError:
        pass
    try:
        _rmtree_force(source)
    except OSError as exc:
        print(f"\nCouldn't fully delete the downloaded folder {source}: {exc}")
        if _IS_WINDOWS:
            print(
                "Windows can't delete a folder that a terminal or program still has open. "
                "Run `cd ..` (or close that window), then delete the folder yourself; mc-shorts no longer needs it."
            )
        else:
            print("You can delete it yourself; mc-shorts no longer needs it.")
        return False
    print(f"\nDeleted the downloaded folder: {source}")
    return True


# ---------------------------------------------------------------------------------------------
# Engine setup + doctor
# ---------------------------------------------------------------------------------------------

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
    """Persist an API key entered during setup into the user TTS config (~/.config/mc-shorts/tts.json)."""
    tools_dir = skill_dir / "engine" / "tools"
    if not (tools_dir / "tts.py").is_file():
        return
    if str(tools_dir) not in sys.path:
        sys.path.insert(0, str(tools_dir))
    import tts  # type: ignore[import-not-found]

    saved = tts.save_user_config(provider=provider, api_key=api_key, set_default=set_default)
    print(f"Saved {provider} config to {saved}")


def _tts_child_env(tts_provider: str, tts_api_key: str) -> Optional[dict[str, str]]:
    """Environment for setup/doctor with the provider's API key set, or None to inherit as-is."""
    env_var = TTS_KEY_ENV.get(tts_provider)
    if tts_api_key and env_var:
        return dict(os.environ, **{env_var: tts_api_key})
    return None


def _run_engine_setup(
    skill_dir: Path,
    tts_provider: str,
    shaders: bool,
    whisper: bool,
    verbose: bool = False,
    set_tts_default: bool = False,
    tts_api_key: str = "",
) -> int:
    """Run `scene.py setup` in skill_dir. Returns its exit code."""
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
    if not shaders:   # setup downloads Iris, Sodium and Complementary Reimagined by default
        setup_cmd.append("--no-shaders")
    if tts_provider:
        setup_cmd.extend(["--tts", tts_provider])
        if set_tts_default and tts_provider != "none":
            setup_cmd.append("--set-tts-default")
    child_env = _tts_child_env(tts_provider, tts_api_key)
    save_key = bool(tts_api_key) and tts_provider in TTS_KEY_ENV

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
        if save_key:
            _save_tts_api_key(skill_dir, tts_provider, tts_api_key, set_default=set_tts_default)
        return 0

    tts_note = f" (TTS: {tts_provider})" if tts_provider and tts_provider != "none" else ""
    print(f"\nSetting up Scene Engine{tts_note}...")
    popen_kwargs: dict[str, object] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
    }
    if child_env is not None:
        popen_kwargs["env"] = child_env
    proc = subprocess.Popen(setup_cmd, **popen_kwargs)  # type: ignore[call-overload]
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
    if save_key:
        _save_tts_api_key(skill_dir, tts_provider, tts_api_key, set_default=set_tts_default)
    print("Scene Engine setup: OK")
    return 0


def _run_doctor(skill_dir: Path, tts_provider: str = "", verbose: bool = False, tts_api_key: str = "") -> int:
    """Run `scene.py doctor` in skill_dir. Returns its exit code."""
    scene_py = skill_dir / "engine" / "tools" / "scene.py"
    if not scene_py.exists():
        return 0
    doctor_cmd = [sys.executable, str(scene_py), "doctor"]
    child_env = _tts_child_env(tts_provider, tts_api_key)

    if verbose:
        print(f"\nRunning environment check: {' '.join(doctor_cmd)}")
        doc_rc = subprocess.call(doctor_cmd, env=child_env)
        if doc_rc != 0:
            print(
                "\nSome checks reported missing items above. Follow the fix hints printed by doctor,\n"
                "then re-run: " + " ".join(doctor_cmd),
                file=sys.stderr,
            )
        return doc_rc

    print("Verifying environment...")
    run_kwargs: dict[str, object] = {"capture_output": True, "text": True}
    if child_env is not None:
        run_kwargs["env"] = child_env
    doc_res = subprocess.run(doctor_cmd, **run_kwargs)  # type: ignore[call-overload]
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


def _run_setup_and_doctor(
    skill_dir: Path,
    tts_provider: str,
    shaders: bool,
    whisper: bool,
    verbose: bool = False,
    set_tts_default: bool = False,
    tts_api_key: str = "",
) -> int:
    """Run engine setup, then doctor. Returns setup's exit code if it failed, else doctor's."""
    rc = _run_engine_setup(
        skill_dir, tts_provider, shaders, whisper,
        verbose=verbose, set_tts_default=set_tts_default, tts_api_key=tts_api_key,
    )
    if rc != 0:
        return rc
    return _run_doctor(skill_dir, tts_provider, verbose=verbose, tts_api_key=tts_api_key)


# ---------------------------------------------------------------------------------------------
# Interactive menu
# ---------------------------------------------------------------------------------------------

def _ask_install_type(uninstall: bool) -> str:
    if uninstall:
        print("Which mc-shorts install do you want to remove?")
        print("  1) Folder install  - mc-shorts copied into a folder")
        print("  2) Global install  - mc-shorts installed into AI agents' skill folders")
    else:
        print("How do you want to install mc-shorts?")
        print("  1) Folder install  - copy mc-shorts into a folder; any AI that works in that folder can use it")
        print(
            "  2) Global install  - install into specific AI agents (Claude Code, Gemini CLI, Cursor, Codex, ...) "
            "and delete the downloaded files afterwards [Recommended]"
        )
    while True:
        raw = input("Install type [2]: ").strip().lower() or "2"
        if raw in ("1", "folder", "f"):
            return "folder"
        if raw in ("2", "global", "g"):
            return "global"
        print(f"Invalid choice: {raw!r}. Enter 1 (folder) or 2 (global).")


def _ask_folder(source: Path, here: Path, uninstall: bool, default_folder: Optional[Path]) -> Path:
    if default_folder is None:
        default_folder = source.parent if _is_within(here, source) else here
    question = "Folder to remove mc-shorts from" if uninstall else "Folder to install mc-shorts into"
    while True:
        raw = input(f"\n{question} [{default_folder}]: ").strip().strip("\"'")
        folder = _abs_path(Path(raw), base=here) if raw else _abs_path(default_folder, base=here)
        if folder.exists() and not folder.is_dir():
            print(f"{folder} is a file, not a folder. Try again.")
            continue
        if not uninstall and _is_within(folder, source):
            print(
                f"{folder} is the downloaded mc-shorts folder (or inside it). "
                f"Pick your own project folder instead, e.g. {source.parent}"
            )
            default_folder = source.parent
            continue
        return folder


def _ask_targets() -> list[str]:
    print("\nSelect target AI agent skill directories:")
    print("  1) universal    (~/.agents/skills/mc-shorts) [Recommended]")
    print("  2) claude       (~/.claude/skills/mc-shorts)")
    print("  3) gemini       (~/.gemini/skills/mc-shorts)")
    print("  4) cursor       (~/.cursor/skills/mc-shorts)")
    print("  5) codex        (~/.codex/skills/mc-shorts)")
    print("  6) copilot      (<project>/.github/skills/mc-shorts)")
    print("  7) antigravity  (~/.gemini/config/skills/mc-shorts)")
    print("  8) all          (all standard targets above)")
    print("  9) custom       (specify a directory)")
    print("\nEnter one or more numbers or names (comma- or space-separated, e.g. 1,2 or claude,gemini).")
    print("The first one gets the files; the others link to it.")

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
    return targets


def _ask_tts() -> tuple[str, str]:
    print("\nSelect default TTS module:")
    for num, name, desc in TTS_MENU:
        print(f"  {num}) {name:<11} {desc}")

    tts_by_num = {num: name for num, name, _ in TTS_MENU}
    tts_valid = {name for _, name, _ in TTS_MENU} | {"custom", "file"}
    tts_in = ""
    while not tts_in:
        raw_tts = input("TTS module [1]: ").strip().lower() or "1"
        if raw_tts in tts_by_num:
            tts_in = tts_by_num[raw_tts]
        elif raw_tts in tts_valid:
            tts_in = raw_tts
        else:
            print(f"Invalid TTS choice: {raw_tts!r}. Enter 1-{len(TTS_MENU)} or a provider name.")

    tts_api_key = ""
    env_var = TTS_KEY_ENV.get(tts_in)
    if env_var and not os.environ.get(env_var):
        tts_api_key = input(f"{env_var} (optional, Enter to skip and set env var later): ").strip()
    return tts_in, tts_api_key


def _prompt_interactive(
    source_dir: Optional[Path] = None,
    cwd: Optional[Path] = None,
    home_dir: Optional[Path] = None,
    uninstall: bool = False,
    preset_mode: Optional[str] = None,
    default_folder: Optional[Path] = None,
    cleanup_preset: Optional[bool] = None,
    global_mode: str = "copy",
) -> dict[str, object]:
    """Ask how to install.

    `cleanup_preset` (from --cleanup / --keep-source) skips the cleanup question; `global_mode` is the
    global install mode ('copy', or 'symlink' for developer links, which never deletes the download).
    """
    source = Path(source_dir).resolve() if source_dir else Path(__file__).resolve().parent
    here = Path(cwd).resolve() if cwd else Path.cwd().resolve()
    home = Path(home_dir).expanduser().resolve() if home_dir else Path.home().resolve()

    print("\n=== mc-shorts Installer ===\n")
    install_mode = preset_mode or _ask_install_type(uninstall)

    choices: dict[str, object] = {
        "install_mode": install_mode,
        "folder": None,
        "targets": [],
        "custom_dir": None,
        "project_dir": None,
        "scope": "global",
        "mode": "copy" if install_mode == "folder" else global_mode,
        "cleanup": bool(cleanup_preset),
        "tts": "none",
        "tts_api_key": "",
    }

    if install_mode == "folder":
        choices["folder"] = _ask_folder(source, here, uninstall, default_folder)
    else:
        targets = _ask_targets()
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

        choices.update(targets=targets, custom_dir=custom_dir, project_dir=project_dir, scope=scope)

        if not uninstall and cleanup_preset is None:
            reason = cleanup_blocker(source, mode=global_mode, home_dir=home)
            if reason:
                print(f"\nThe downloaded folder {source} will be kept: {reason}.")
                choices["cleanup"] = False
            else:
                ans = input(f"\nAfter installing, delete the downloaded folder {source}? [Y/n]: ").strip().lower()
                choices["cleanup"] = ans in ("", "y", "yes")

    if not uninstall:
        tts_in, tts_api_key = _ask_tts()
        choices.update(tts=tts_in, tts_api_key=tts_api_key)

    return choices


# ---------------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------------

_DESCRIPTION = """\
Install the mc-shorts skill for AI agents and set up its Scene Engine.
Run it with no options for an interactive menu. Two install types:

  folder  Copy mc-shorts into <folder>/mc-shorts and add a pointer to <folder>/AGENTS.md,
          so any AI agent working in that folder can use it. Default folder: the current
          directory (--dir PATH for another one).
  global  Install into specific AI agents' skill folders: the first target gets the files,
          the others link to it. With --cleanup (asked in the menu) the downloaded folder is
          deleted afterwards, but only when that is safe (never a git checkout with
          uncommitted or unpushed work, never in --mode symlink).

Both run `scene.py setup` and `scene.py doctor` in the installed copy."""

_EPILOG = """\
examples:
  python3 install.py                                   interactive menu
  python3 install.py --folder                          copy into ./mc-shorts (+ AGENTS.md)
  python3 install.py --dir ~/videos                    copy into ~/videos/mc-shorts
  python3 install.py --global --targets claude,gemini --cleanup
                                                       Claude Code + Gemini CLI, then delete this download
  python3 install.py --global --all --mode symlink     developer: link every agent to this folder
  python3 install.py --uninstall --dir ~/videos        remove a folder install
  python3 install.py --uninstall --global --all        remove global installs

On Windows type `python` instead of `python3` (or use setup.ps1)."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="install.py",
        description=_DESCRIPTION,
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    kind = parser.add_argument_group("install type (default without the menu: --global)")
    kind_ex = kind.add_mutually_exclusive_group()
    kind_ex.add_argument(
        "--folder",
        action="store_true",
        help="Folder install into the current directory (or --dir).",
    )
    kind_ex.add_argument(
        "--global",
        dest="global_install",
        action="store_true",
        help="Global install into AI agent skill directories (--targets, default: universal).",
    )

    folder = parser.add_argument_group("folder install")
    folder.add_argument(
        "--dir",
        type=Path,
        metavar="PATH",
        help="Folder to install into, as <PATH>/mc-shorts (implies --folder; default: current directory).",
    )
    folder.add_argument(
        "--no-agents-md",
        action="store_true",
        help="Don't create or update the mc-shorts block in <folder>/AGENTS.md.",
    )

    glob = parser.add_argument_group("global install")
    glob.add_argument(
        "--targets",
        nargs="+",
        metavar="TARGET",
        help=(
            "Target agent(s), space- or comma-separated: "
            + ", ".join(TARGET_CHOICES)
            + ". The first gets the files, the others link to it."
        ),
    )
    glob.add_argument(
        "--all",
        action="store_true",
        help="Install to all standard agent skill directories.",
    )
    glob.add_argument(
        "--scope",
        choices=("global", "project"),
        default="global",
        help="Install into your home directory or into --project-dir (default: global).",
    )
    glob.add_argument(
        "--mode",
        choices=("copy", "symlink"),
        default=None,
        help=(
            "copy (default): the first target gets a real copy, the others link to it. "
            "symlink: developer mode, link every target to this folder (it is never deleted)."
        ),
    )
    glob.add_argument(
        "--custom-dir",
        type=Path,
        help="Destination directory for --targets custom.",
    )
    glob.add_argument(
        "--project-dir",
        type=Path,
        default=None,
        help="Project root directory for project-scoped installs (default: current directory).",
    )
    cleanup = glob.add_mutually_exclusive_group()
    cleanup.add_argument(
        "--cleanup",
        action="store_true",
        help=(
            "After a successful install, delete the downloaded folder this installer runs from "
            "(only when safe; it says why when it keeps it)."
        ),
    )
    cleanup.add_argument(
        "--keep-source",
        action="store_true",
        help="Never delete the downloaded folder (also skips that question in the menu).",
    )

    setup = parser.add_argument_group("engine setup")
    setup.add_argument(
        "--tts",
        default="edge",
        help=(
            "TTS provider to set up: edge (default), kokoro, piper, elevenlabs, openai, qwen3, "
            "custom, file, or none to skip. API keys are read from "
            + ", ".join(f"{v} ({k})" for k, v in TTS_KEY_ENV.items())
            + "."
        ),
    )
    setup.add_argument(
        "--no-shaders",
        action="store_true",
        help="Skip downloading Iris/Sodium/shaders during engine setup.",
    )
    setup.add_argument(
        "--no-whisper",
        action="store_true",
        help="Skip downloading Whisper speech-to-text during engine setup.",
    )
    setup.add_argument(
        "--skip-setup",
        action="store_true",
        help="Only install the skill files; skip scene.py setup and doctor.",
    )
    setup.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show full setup and doctor output instead of concise status lines.",
    )

    other = parser.add_argument_group("other")
    other.add_argument(
        "--uninstall",
        action="store_true",
        help=(
            "Remove mc-shorts: with --folder/--dir, <folder>/mc-shorts and its AGENTS.md block; "
            "otherwise the selected global targets (links first)."
        ),
    )
    other.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be done (including cleanup) without changing anything or running setup.",
    )
    other.add_argument(
        "-i",
        "--interactive",
        "--select",
        dest="interactive",
        action="store_true",
        help="Use the interactive menu even when other options are given.",
    )
    other.add_argument(
        "-y",
        "--yes",
        "--non-interactive",
        dest="non_interactive",
        action="store_true",
        help="Never ask questions; use the options given (default: --global --targets universal).",
    )
    return parser


def _stdin_is_tty() -> bool:
    try:
        return sys.stdin is not None and sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def _install_folder(source: Path, folder: Path, agents_md: bool, dry_run: bool) -> Optional[list[Installed]]:
    dest = folder / SKILL_NAME
    problem = _dest_problem(source, dest)
    if problem:
        print(f"Error: can't install into {dest}: {problem}.", file=sys.stderr)
        return None
    print(f"Installing mc-shorts into {folder}")
    if not dry_run:
        folder.mkdir(parents=True, exist_ok=True)
    how = install_target(source, dest, mode="copy", dry_run=dry_run)
    if agents_md:
        update_agents_md(folder, dry_run=dry_run)
    return [Installed("folder", _abs_path(dest), how, source if how == "in-place" else _abs_path(dest))]


def _install_global(
    source: Path, resolved: Sequence[tuple[str, Path]], mode: str, dry_run: bool
) -> Optional[list[Installed]]:
    pairs = _dedupe_targets(resolved)
    for _name, dest in pairs:
        problem = _dest_problem(source, dest)
        if problem:
            print(f"Error: can't install into {dest}: {problem}.", file=sys.stderr)
            return None

    results: list[Installed] = []
    first_real: Optional[Path] = None
    for name, dest in pairs:
        if dest == source and not _is_link(dest):
            print(f"Already in place (this is the downloaded folder itself): {dest}")
            results.append(Installed(name, dest, "in-place", source))
            first_real = first_real or source
            continue
        if mode == "symlink":
            how = install_target(source, dest, mode="symlink", dry_run=dry_run)
            real = dest if how == "copy" else source
        elif first_real is None:
            how = install_target(source, dest, mode="copy", dry_run=dry_run)
            real = source if how == "in-place" else dest
            first_real = real
        else:
            how = install_target(first_real, dest, mode="symlink", dry_run=dry_run, copy_from=source)
            real = dest if how == "copy" else first_real
        results.append(Installed(name, dest, how, real))
    return results


def _setup_installed(
    installed: Sequence[Installed],
    tts_provider: str,
    tts_api_key: str,
    set_tts_default: bool,
    shaders: bool,
    whisper: bool,
    verbose: bool,
) -> tuple[int, bool]:
    """Run setup + doctor once per real directory. Returns (exit code, whether every setup succeeded)."""
    real_dirs: list[Path] = []
    for item in installed:
        real = item.real_dir.resolve()
        if real not in real_dirs:
            real_dirs.append(real)

    final_rc = 0
    setup_ok = True
    for real in real_dirs:
        if len(real_dirs) > 1:
            print(f"\n--- {real} ---")
        rc = _run_engine_setup(
            real, tts_provider, shaders, whisper,
            verbose=verbose, set_tts_default=set_tts_default, tts_api_key=tts_api_key,
        )
        if rc != 0:
            setup_ok = False
            final_rc = final_rc or rc
            continue
        doc_rc = _run_doctor(real, tts_provider, verbose=verbose, tts_api_key=tts_api_key)
        if doc_rc != 0:
            final_rc = final_rc or doc_rc
    return final_rc, setup_ok


def _dry_run_cleanup(
    source: Path, dests: Sequence[Path], mode: str, home: Path, install_mode: str, requested: bool, keep: bool
) -> None:
    if install_mode == "folder" and not requested:
        return
    if keep:
        print(f"[dry-run] Would keep the downloaded folder (--keep-source): {source}")
        return
    reason = cleanup_blocker(source, dests, mode, home)
    if not requested:
        print(f"[dry-run] Would keep the downloaded folder (cleanup not requested): {source}")
        if reason:
            print(f"[dry-run] (--cleanup would be refused: {reason})")
        return
    if reason:
        print(f"[dry-run] Would keep the downloaded folder {source}: cleanup refused because {reason}.")
    else:
        print(f"[dry-run] Would delete the downloaded folder after a successful install: {source}")


def _finish_cleanup(
    source: Path,
    dests: Sequence[Path],
    mode: str,
    home: Path,
    install_mode: str,
    requested: bool,
    keep: bool,
    setup_ok: bool,
) -> bool:
    """Delete the downloaded folder if asked and safe. Returns True if it was deleted."""
    if keep:
        print(f"\nKept the downloaded folder (--keep-source): {source}")
        return False
    if not requested:
        if install_mode == "global" and mode != "symlink":
            print(f"\nKept the downloaded folder: {source}")
        return False
    if not setup_ok:
        print(
            f"\nKept the downloaded folder {source} because engine setup did not finish. "
            "Fix the problem above, then run the installer from that folder again."
        )
        return False
    reason = cleanup_blocker(source, dests, mode, home)
    if reason:
        print(f"\nKept the downloaded folder {source}: {reason}.")
        return False
    return delete_source(source)


def _print_summary(
    install_mode: str,
    installed: Sequence[Installed],
    folder: Optional[Path],
    agents_md: bool,
    final_rc: int,
    skipped_setup: bool,
) -> None:
    print()
    if final_rc == 0:
        print("Done! mc-shorts is installed at:")
    else:
        print("mc-shorts is installed at the path(s) below, but some setup checks need attention (see above):")
    for item in installed:
        label = "" if install_mode == "folder" else f"{item.name:<12} "
        if item.how in ("symlink", "junction"):
            print(f"  {label}{item.dest}  (link to {item.real_dir})")
        else:
            print(f"  {label}{item.dest}")
    if install_mode == "folder" and folder is not None and agents_md:
        print(f"  {folder / 'AGENTS.md'}  (points AI agents in this folder to mc-shorts)")
    if skipped_setup and installed:
        scene_py = installed[0].real_dir / "engine" / "tools" / "scene.py"
        print(f"\nEngine setup was skipped. Run it later with: {_PY_CMD} \"{scene_py}\" setup")

    if install_mode == "folder" and folder is not None:
        print(f"\nOpen your AI agent in {folder} and say:")
        print(f'  "{SAY_FOLDER}"')
    else:
        print("\nStart a new chat with your AI agent and say:")
        print(f'  "{SAY_GLOBAL}"')


def _uninstall_global(
    source: Path,
    resolved: Sequence[tuple[str, Path]],
    home: Path,
    project_dir: Path,
    dry_run: bool,
) -> int:
    pairs = _dedupe_targets(resolved)
    removing = {dest for _name, dest in pairs}
    links = [(n, d) for n, d in pairs if _is_link(d)]
    others = [(n, d) for n, d in pairs if not _is_link(d)]

    watchers: list[tuple[str, Path]] = []
    for scope in ("global", "project"):
        for name, dest in resolve_targets(STANDARD_TARGETS, scope, project_dir, home_dir=home, quiet=True):
            dest = _abs_path(dest)
            if dest not in removing and all(dest != w for _n, w in watchers):
                watchers.append((name, dest))

    for _name, dest in links:
        uninstall_target(dest, dry_run=dry_run)
    for _name, dest in others:
        if dest.exists():
            real = dest.resolve()
            for other_name, other in watchers:
                if not _is_link(other):
                    continue
                try:
                    if other.resolve() != real:
                        continue
                except OSError:
                    continue
                print(
                    f"Warning: {other} ({other_name}) links to {dest}, which is being removed, so it will "
                    f"stop working. Remove it too with: install.py --uninstall --global --targets {other_name}"
                )
        uninstall_target(dest, dry_run=dry_run, protect=source)
    return 0


def main(
    argv: Optional[list[str]] = None,
    *,
    source_dir: Optional[Path] = None,
    home_dir: Optional[Path] = None,
    cwd: Optional[Path] = None,
) -> int:
    """Run the installer. source_dir/home_dir/cwd default to this folder, your home and the current dir."""
    check_python_version()
    parser = build_parser()
    args = parser.parse_args(argv)
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    source = Path(source_dir).resolve() if source_dir is not None else Path(__file__).resolve().parent
    home = Path(home_dir).expanduser().resolve() if home_dir is not None else Path.home().resolve()
    here = Path(cwd).resolve() if cwd is not None else Path.cwd().resolve()

    preset_mode: Optional[str] = None
    if args.folder or args.dir is not None:
        if args.global_install:
            parser.error("--dir is for folder installs; it can't be combined with --global")
        if args.targets or args.all or args.custom_dir:
            parser.error("--targets, --all and --custom-dir are for global installs; use --global instead")
        if args.mode == "symlink":
            parser.error("--mode symlink is for global installs; folder installs always copy")
        preset_mode = "folder"
    elif args.global_install:
        preset_mode = "global"

    has_selection = bool(args.targets or args.all or args.custom_dir or preset_mode)
    use_interactive = args.interactive or (
        not has_selection and not args.non_interactive and _stdin_is_tty()
    )
    cleanup_preset: Optional[bool] = True if args.cleanup else (False if args.keep_source else None)

    folder: Optional[Path] = None
    if use_interactive:
        try:
            choices = _prompt_interactive(
                source_dir=source,
                cwd=here,
                home_dir=home,
                uninstall=args.uninstall,
                preset_mode=preset_mode,
                default_folder=_abs_path(args.dir, base=here) if args.dir is not None else None,
                cleanup_preset=cleanup_preset,
                global_mode=args.mode or "copy",
            )
        except (EOFError, KeyboardInterrupt):
            print("\nCancelled; nothing was changed.")
            return 1
        install_mode = str(choices["install_mode"])
        folder = choices["folder"]  # type: ignore[assignment]
        targets: list[str] = list(choices["targets"])  # type: ignore[call-overload]
        custom_dir = choices["custom_dir"]  # type: ignore[assignment]
        project_dir = choices["project_dir"]  # type: ignore[assignment]
        scope = str(choices["scope"])
        mode = str(choices["mode"])
        cleanup = bool(choices["cleanup"])
        tts_provider = str(choices["tts"])
        tts_api_key = str(choices.get("tts_api_key") or "")
        set_tts_default = tts_provider != "none"
    else:
        install_mode = preset_mode or "global"
        if install_mode == "folder":
            folder = _abs_path(args.dir, base=here) if args.dir is not None else here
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
        mode = args.mode or "copy"
        cleanup = bool(args.cleanup)
        tts_provider = args.tts
        tts_api_key = ""
        set_tts_default = any(a == "--tts" or a.startswith("--tts=") for a in raw_argv) and tts_provider != "none"

    if install_mode == "folder":
        mode = "copy"
        assert folder is not None
        if args.uninstall:
            uninstall_target(folder / SKILL_NAME, dry_run=args.dry_run, protect=source)
            remove_agents_md_block(folder, dry_run=args.dry_run)
            return 0
        if _is_within(folder, source):
            print(
                f"Error: {folder} is the downloaded mc-shorts folder (or inside it), so mc-shorts can't be "
                "installed there.\nRun the installer from your own project folder:\n"
                f"  cd /path/to/your/project && {_PY_CMD} \"{source / 'install.py'}\" --folder\n"
                f"or pass the folder: {_PY_CMD} install.py --dir /path/to/your/project",
                file=sys.stderr,
            )
            return 2
        installed = _install_folder(source, folder, agents_md=not args.no_agents_md, dry_run=args.dry_run)
        if installed is None:
            return 2
    else:
        try:
            resolved = resolve_targets(
                targets=targets,
                scope=scope,
                project_dir=_abs_path(project_dir, base=here) if project_dir else here,
                custom_dir=_abs_path(custom_dir, base=here) if custom_dir else None,
                home_dir=home,
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2

        if args.uninstall:
            proj = _abs_path(project_dir, base=here) if project_dir else here
            return _uninstall_global(source, resolved, home, proj, dry_run=args.dry_run)

        print(f"Installing mc-shorts ({'developer symlinks' if mode == 'symlink' else 'global'})")
        try:
            installed_or_none = _install_global(source, resolved, mode, dry_run=args.dry_run)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        if installed_or_none is None:
            return 2
        installed = installed_or_none

    dests = [item.dest for item in installed]
    keep = bool(args.keep_source)
    if args.dry_run:
        _dry_run_cleanup(source, dests, mode, home, install_mode, cleanup, keep)
        return 0

    final_rc, setup_ok = 0, True
    if not args.skip_setup:
        final_rc, setup_ok = _setup_installed(
            installed,
            tts_provider=tts_provider,
            tts_api_key=tts_api_key,
            set_tts_default=set_tts_default,
            shaders=not args.no_shaders,
            whisper=not args.no_whisper,
            verbose=args.verbose,
        )

    deleted = _finish_cleanup(source, dests, mode, home, install_mode, cleanup, keep, setup_ok)
    _print_summary(install_mode, installed, folder, not args.no_agents_md, final_rc, args.skip_setup)
    if deleted and _is_within(here, source):
        print(
            "\nYour terminal is still inside the folder that was just deleted: "
            "run `cd ..` (or open a new terminal) before your next command."
        )
    return final_rc


if __name__ == "__main__":
    raise SystemExit(main())
