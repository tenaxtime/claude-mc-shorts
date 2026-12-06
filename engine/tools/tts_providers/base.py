"""Base classes and shared helpers for mc-shorts TTS providers."""
from __future__ import annotations

import importlib.util
import os
import shutil
import ssl
import subprocess
import sys
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ENGINE_ROOT = Path(__file__).resolve().parent.parent.parent
TOOLS_DIR = ENGINE_ROOT / "tools"
MODELS_ROOT = ENGINE_ROOT / "models" / "tts"


class TTSError(RuntimeError):
    """Raised when a TTS provider fails with an actionable error."""


@dataclass
class TTSResult:
    """Result returned by TTSProvider.synthesize()."""

    audio_path: Path
    words: list[dict[str, Any]] | None = None
    words_path: Path | None = None

    def __post_init__(self) -> None:
        self.audio_path = Path(self.audio_path)
        if self.words_path is not None:
            self.words_path = Path(self.words_path)


class TTSProvider:
    """Abstract base interface for pluggable TTS providers."""

    name: str = ""
    description: str = ""
    requires_packages: tuple[str, ...] = ()

    def synthesize(
        self,
        text: str,
        out_wav: Path,
        voice: str | None = None,
        speed: float = 1.0,
        **opts: Any,
    ) -> TTSResult:
        raise NotImplementedError

    def list_voices(self, **opts: Any) -> list[dict[str, Any]]:
        return []

    def setup(self, pyenv_python: Path | None = None, **opts: Any) -> None:
        return None

    def check_status(self, config: dict[str, Any] | None = None) -> tuple[bool, str, str]:
        return (True, f"tts: {self.name}", "")


def import_available(module_name: str) -> bool:
    """Return True if *module_name* can be imported in the active Python environment."""
    return importlib.util.find_spec(module_name) is not None


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def urlopen_ssl(url_or_req: str | urllib.request.Request, timeout: int = 60):
    """Open a URL with certifi CA bundle when available."""
    return urllib.request.urlopen(url_or_req, timeout=timeout, context=_ssl_context())


def download_file(url: str, dest: Path, label: str = "", timeout: int = 300) -> Path:
    """Download *url* to *dest* atomically via a .part temporary file."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    name = label or dest.name
    print(f"downloading {name} from {url} ...", flush=True)
    try:
        if shutil.which("curl"):
            res = subprocess.run(
                ["curl", "-fL", "--progress-bar", "-A", "mc-shorts-tts", "-o", str(tmp), url],
                check=False,
            )
            if res.returncode != 0:
                raise TTSError(f"failed to download {name} from {url} (curl exit {res.returncode})")
        else:
            req = urllib.request.Request(url, headers={"User-Agent": "mc-shorts-tts"})
            with urlopen_ssl(req, timeout=timeout) as resp, open(tmp, "wb") as fh:
                shutil.copyfileobj(resp, fh, 1 << 20)
        os.replace(tmp, dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return dest


_PACKAGE_MODULES = {
    "edge-tts": "edge_tts",
    "kokoro-onnx": "kokoro_onnx",
    "piper-tts": "piper",
}


def _module_importable(pyenv_python: Path, mod_name: str, pyenv_mod: Any) -> bool:
    if hasattr(pyenv_mod, "has_module"):
        try:
            return bool(pyenv_mod.has_module(mod_name, python=str(pyenv_python)))
        except TypeError:
            return bool(pyenv_mod.has_module(mod_name))
    return subprocess.run([str(pyenv_python), "-c", f"import {mod_name}"], capture_output=True).returncode == 0


def ensure_pyenv_packages(
    packages: tuple[str, ...] | list[str],
    pyenv_python: Path | None = None,
    say=print,
) -> Path:
    """Install *packages* strictly into engine/pyenv/, never touching system Python."""
    if not packages:
        return pyenv_python or Path(sys.executable)

    tools_str = str(TOOLS_DIR)
    if tools_str not in sys.path:
        sys.path.insert(0, tools_str)
    import _pyenv

    if pyenv_python is None:
        if not _pyenv.PY.exists():
            _pyenv.make(say)
        pyenv_python = _pyenv.PY

    missing_pkgs: list[str] = []
    for pkg in packages:
        mod_name = _PACKAGE_MODULES.get(pkg, pkg.replace("-", "_"))
        if not _module_importable(pyenv_python, mod_name, _pyenv):
            missing_pkgs.append(pkg)

    if not missing_pkgs:
        return pyenv_python

    if hasattr(_pyenv, "install_packages") and pyenv_python == _pyenv.PY:
        _pyenv.install_packages(missing_pkgs, say=say)
        return pyenv_python

    say(f"tts setup: installing {', '.join(missing_pkgs)} into {pyenv_python.parent.parent} ...")
    subprocess.run(
        [str(pyenv_python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *missing_pkgs],
        check=True,
    )
    return pyenv_python


def write_pcm16_wav(path: Path, samples: Any, sample_rate: int) -> Path:
    """Write float32 [-1, 1] or int16 mono/stereo samples to a PCM 16-bit WAV file."""
    import numpy as np

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(samples)
    if arr.ndim == 1:
        channels = 1
    elif arr.ndim == 2:
        channels = arr.shape[1]
    else:
        raise TTSError(f"unsupported audio array shape: {arr.shape}")

    if np.issubdtype(arr.dtype, np.floating):
        arr = np.clip(arr, -1.0, 1.0)
        pcm = (arr * 32767.0).astype("<i2")
    else:
        pcm = arr.astype("<i2")

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm.tobytes())
    return path


def sanitize_words(raw_words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize word dicts to [{'w': str, 't0': float, 't1': float}] with non-empty words."""
    out: list[dict[str, Any]] = []
    for item in raw_words:
        word = str(item.get("w", "")).strip()
        if not word:
            continue
        t0 = max(0.0, float(item.get("t0", 0.0)))
        t1 = max(t0, float(item.get("t1", t0)))
        out.append({"w": word, "t0": round(t0, 4), "t1": round(t1, 4)})
    return out
