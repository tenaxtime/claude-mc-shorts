"""The engine's own small Python environment (pyenv/ next to tools/, made by `scene.py setup`): numpy, Pillow, yt-dlp,
certifi, and edge-tts for the editor, smoothness check, YouTube search, and TTS. A new Mac's python3 lacks them, and
Linux/macOS externally-managed Pythons (PEP 668 / Homebrew) refuse `pip install`, so the tools re-start themselves under
pyenv/ when it exists. Nothing here touches the user's own Python.
On Windows they also re-start in Python's UTF-8 mode, so plans, logs and captions are read and written as UTF-8 and not
in Windows' older default text encoding."""
import os
import sys
from pathlib import Path

PYENV = Path(__file__).resolve().parent.parent / "pyenv"
WIN = os.name == "nt"
PY = PYENV / ("Scripts/python.exe" if WIN else "bin/python3")
PACKAGES = ["numpy", "pillow", "yt-dlp", "certifi", "edge-tts"]
_CORE_CHECKS = (
    ("numpy", "numpy"),
    ("PIL", "pillow"),
    ("yt_dlp", "yt-dlp"),
    ("certifi", "certifi"),
    ("edge_tts", "edge-tts"),
)


def inside():
    return Path(sys.prefix).resolve() == PYENV.resolve()


def reexec():
    """Run this script again under pyenv/'s python, if it exists and we aren't already in it (and on Windows, in UTF-8
    mode). os.execv doesn't replace the running process on Windows (the shell would see it end at once), so there the
    script runs as a child and its exit code is passed on."""
    py = PY if PY.exists() and not inside() and not os.environ.get("SCENE_NO_PYENV") else None
    if WIN:
        # ffmpeg from `winget install Gyan.FFmpeg` lands in WinGet's Links folder, which only terminals opened after the
        # install have on PATH: add it, so ffmpeg is found without restarting the terminal (or Claude Code)
        links = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Microsoft" / "WinGet" / "Links"
        if links.is_dir() and str(links) not in os.environ.get("PATH", ""):
            os.environ["PATH"] = os.environ.get("PATH", "") + os.pathsep + str(links)
        if py or not sys.flags.utf8_mode:
            import subprocess
            env = dict(os.environ, PYTHONUTF8="1")
            try:
                rc = subprocess.run([str(py or sys.executable), "-X", "utf8"] + sys.argv, env=env).returncode
            except KeyboardInterrupt:
                rc = 130
            sys.exit(rc)
        return
    if py:
        os.execv(str(py), [str(py)] + sys.argv)


def has_module(mod, python=None):
    """Return True if `mod` can be imported by `python` (default: pyenv/ if it exists, else sys.executable)."""
    import subprocess
    py = python or (str(PY) if PY.exists() else sys.executable)
    return subprocess.run([py, "-c", f"import {mod}"], capture_output=True).returncode == 0


def missing(python=None):
    """Which core packages the given python (default: pyenv/ if it exists, else this one) can't import."""
    py = python or (str(PY) if PY.exists() else sys.executable)
    return [pkg for mod, pkg in _CORE_CHECKS if not has_module(mod, py)]


def ensure_venv(say=print):
    """Create pyenv/ if it does not already exist."""
    import subprocess
    if not PY.exists():
        say("python packages: making the engine's own Python environment in pyenv/ ...")
        subprocess.run([sys.executable, "-m", "venv", str(PYENV)], check=True)
    return PY


def install_packages(pkgs, say=print):
    """Install optional packages strictly inside pyenv/ without polluting system Python."""
    import subprocess
    items = [pkgs] if isinstance(pkgs, str) else [p for p in pkgs if p]
    if not items:
        return True
    ensure_venv(say)
    say(f"python packages: installing {', '.join(items)} into pyenv/ ...")
    subprocess.run([str(PY), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *items], check=True)
    return True


def make(say=print):
    """Create pyenv/ and install numpy, Pillow, yt-dlp, certifi, and edge-tts into it."""
    ensure_venv(say)
    need = missing(str(PY))
    if need:
        install_packages(need, say=say)
    left = missing(str(PY))
    say("python packages: OK (numpy, Pillow, yt-dlp, certifi, edge-tts)" if not left else f"python packages: still missing {', '.join(left)}")
    return not left
