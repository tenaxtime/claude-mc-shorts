"""Kokoro-ONNX local offline neural TTS provider."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import (
    MODELS_ROOT,
    TTSError,
    TTSProvider,
    TTSResult,
    download_file,
    ensure_pyenv_packages,
    import_available,
    write_pcm16_wav,
)

DEFAULT_VOICE = "af_heart"
DEFAULT_LANG = "en-us"
MODEL_FILENAME = "kokoro-v1.0.onnx"
VOICES_FILENAME = "voices-v1.0.bin"
DEFAULT_MODEL_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
)
DEFAULT_VOICES_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"
)

CATALOG_VOICES = [
    {"id": "af_heart", "name": "Heart (American Female)", "language": "en-us", "gender": "Female"},
    {"id": "af_bella", "name": "Bella (American Female)", "language": "en-us", "gender": "Female"},
    {"id": "af_nicole", "name": "Nicole (American Female)", "language": "en-us", "gender": "Female"},
    {"id": "af_sarah", "name": "Sarah (American Female)", "language": "en-us", "gender": "Female"},
    {"id": "af_sky", "name": "Sky (American Female)", "language": "en-us", "gender": "Female"},
    {"id": "am_adam", "name": "Adam (American Male)", "language": "en-us", "gender": "Male"},
    {"id": "am_michael", "name": "Michael (American Male)", "language": "en-us", "gender": "Male"},
    {"id": "am_fenrir", "name": "Fenrir (American Male)", "language": "en-us", "gender": "Male"},
    {"id": "am_onyx", "name": "Onyx (American Male)", "language": "en-us", "gender": "Male"},
    {"id": "bf_emma", "name": "Emma (British Female)", "language": "en-gb", "gender": "Female"},
    {"id": "bf_isabella", "name": "Isabella (British Female)", "language": "en-gb", "gender": "Female"},
    {"id": "bm_george", "name": "George (British Male)", "language": "en-gb", "gender": "Male"},
    {"id": "bm_lewis", "name": "Lewis (British Male)", "language": "en-gb", "gender": "Male"},
]


def _model_paths(opts: dict[str, Any] | None = None) -> tuple[Path, Path]:
    opts = opts or {}
    model_dir = Path(opts.get("model_dir") or (MODELS_ROOT / "kokoro"))
    model_path = Path(opts.get("model_path") or (model_dir / MODEL_FILENAME))
    voices_path = Path(opts.get("voices_path") or (model_dir / VOICES_FILENAME))
    return model_path, voices_path


def ensure_models(opts: dict[str, Any] | None = None) -> tuple[Path, Path]:
    """Ensure kokoro-v1.0.onnx and voices-v1.0.bin exist locally, downloading if missing."""
    opts = opts or {}
    model_path, voices_path = _model_paths(opts)
    if not model_path.exists():
        download_file(opts.get("model_url") or DEFAULT_MODEL_URL, model_path, label=MODEL_FILENAME)
    if not voices_path.exists():
        download_file(opts.get("voices_url") or DEFAULT_VOICES_URL, voices_path, label=VOICES_FILENAME)
    return model_path, voices_path


class KokoroTTSProvider(TTSProvider):
    """Offline neural TTS via kokoro-onnx."""

    name = "kokoro"
    description = "Local offline neural TTS via kokoro-onnx (models cached in engine/models/tts/kokoro/)"
    requires_packages = ("kokoro-onnx",)

    def setup(self, pyenv_python: Path | None = None, **opts: Any) -> None:
        say = opts.get("say", print)
        ensure_pyenv_packages(self.requires_packages, pyenv_python=pyenv_python, say=say)
        ensure_models(opts)

    def check_status(self, config: dict[str, Any] | None = None) -> tuple[bool, str, str]:
        cfg = config or {}
        voice = cfg.get("voice") or DEFAULT_VOICE
        if not import_available("kokoro_onnx"):
            return (
                False,
                "tts: kokoro-onnx not installed in engine/pyenv/",
                "run: python3 engine/tools/tts.py setup --provider kokoro",
            )
        model_path, voices_path = _model_paths(cfg)
        if not model_path.exists() or not voices_path.exists():
            return (
                False,
                "tts: kokoro model files missing",
                "run: python3 engine/tools/tts.py setup --provider kokoro",
            )
        return (True, f"tts: kokoro ({voice})", "")

    def synthesize(
        self,
        text: str,
        out_wav: Path,
        voice: str | None = None,
        speed: float = 1.0,
        **opts: Any,
    ) -> TTSResult:
        try:
            from kokoro_onnx import Kokoro
        except ImportError as exc:
            raise TTSError(
                "kokoro-onnx is not installed in engine/pyenv/. "
                "Run: python3 engine/tools/tts.py setup --provider kokoro"
            ) from exc

        model_path, voices_path = ensure_models(opts)
        chosen_voice = voice or DEFAULT_VOICE
        lang = opts.get("lang") or DEFAULT_LANG
        raw_wav = Path(out_wav).with_name(Path(out_wav).stem + ".kokoro.wav")

        try:
            kokoro = Kokoro(str(model_path), str(voices_path))
            samples, sample_rate = kokoro.create(
                text,
                voice=chosen_voice,
                speed=float(speed),
                lang=lang,
            )
        except Exception as exc:
            raise TTSError(f"kokoro synthesis failed: {exc}") from exc

        write_pcm16_wav(raw_wav, samples, sample_rate)
        return TTSResult(audio_path=raw_wav, words=None)

    def list_voices(self, **opts: Any) -> list[dict[str, Any]]:
        model_path, voices_path = _model_paths(opts)
        if import_available("kokoro_onnx") and model_path.exists() and voices_path.exists():
            try:
                from kokoro_onnx import Kokoro

                kokoro = Kokoro(str(model_path), str(voices_path))
                names = list(kokoro.get_voices())
                return [{"id": v, "name": v, "language": v[:2], "gender": ""} for v in sorted(names)]
            except Exception:
                pass
        return list(CATALOG_VOICES)
