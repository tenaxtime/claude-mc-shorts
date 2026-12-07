"""Piper local ultra-light offline TTS provider."""
from __future__ import annotations

import inspect
import wave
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
)

DEFAULT_VOICE = "en_US-lessac-medium"
HF_BASE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main"

CATALOG_VOICES = [
    {"id": "en_US-lessac-medium", "name": "Lessac Medium (US)", "language": "en_US", "gender": "Female"},
    {"id": "en_US-lessac-high", "name": "Lessac High (US)", "language": "en_US", "gender": "Female"},
    {"id": "en_US-ryan-medium", "name": "Ryan Medium (US)", "language": "en_US", "gender": "Male"},
    {"id": "en_US-ryan-high", "name": "Ryan High (US)", "language": "en_US", "gender": "Male"},
    {"id": "en_US-amy-medium", "name": "Amy Medium (US)", "language": "en_US", "gender": "Female"},
    {"id": "en_US-arctic-medium", "name": "Arctic Medium (US)", "language": "en_US", "gender": "Multi"},
    {"id": "en_GB-alan-medium", "name": "Alan Medium (UK)", "language": "en_GB", "gender": "Male"},
    {"id": "en_GB-alba-medium", "name": "Alba Medium (UK)", "language": "en_GB", "gender": "Female"},
]


def resolve_piper_voice_urls(voice: str) -> tuple[str, str]:
    """Build Hugging Face rhasspy/piper-voices URLs for '<lang_region>-<speaker>-<quality>'."""
    if "-" not in voice:
        raise TTSError(
            f"invalid piper voice name '{voice}' (expected format like 'en_US-lessac-medium')"
        )
    rest, quality = voice.rsplit("-", 1)
    if "-" not in rest:
        raise TTSError(
            f"invalid piper voice name '{voice}' (expected format like 'en_US-lessac-medium')"
        )
    lang_region, speaker = rest.split("-", 1)
    lang_family = lang_region.split("_", 1)[0]
    base = f"{HF_BASE_URL}/{lang_family}/{lang_region}/{speaker}/{quality}/{voice}"
    return f"{base}.onnx", f"{base}.onnx.json"


def _voice_paths(voice: str, opts: dict[str, Any] | None = None) -> tuple[Path, Path]:
    opts = opts or {}
    if voice.endswith(".onnx") or Path(voice).exists():
        onnx_path = Path(voice)
        json_path = Path(str(onnx_path) + ".json")
        return onnx_path, json_path
    model_dir = Path(opts.get("model_dir") or (MODELS_ROOT / "piper"))
    return model_dir / f"{voice}.onnx", model_dir / f"{voice}.onnx.json"


def ensure_voice_files(voice: str, opts: dict[str, Any] | None = None) -> tuple[Path, Path]:
    """Ensure the selected Piper ONNX voice and .onnx.json exist locally."""
    onnx_path, json_path = _voice_paths(voice, opts)
    if not onnx_path.exists() or not json_path.exists():
        if voice.endswith(".onnx"):
            raise TTSError(f"piper model file not found: {onnx_path}")
        onnx_url, json_url = resolve_piper_voice_urls(voice)
        if not onnx_path.exists():
            download_file(onnx_url, onnx_path, label=onnx_path.name)
        if not json_path.exists():
            download_file(json_url, json_path, label=json_path.name)
    return onnx_path, json_path


class PiperTTSProvider(TTSProvider):
    """Ultra-light offline TTS via piper-tts."""

    name = "piper"
    description = "Ultra-light local offline TTS via piper-tts (voices cached in engine/models/tts/piper/)"
    requires_packages = ("piper-tts",)

    def setup(self, pyenv_python: Path | None = None, **opts: Any) -> None:
        say = opts.get("say", print)
        ensure_pyenv_packages(self.requires_packages, pyenv_python=pyenv_python, say=say)
        voice = opts.get("voice") or DEFAULT_VOICE
        ensure_voice_files(voice, opts)

    def check_status(self, config: dict[str, Any] | None = None) -> tuple[bool, str, str]:
        cfg = config or {}
        voice = cfg.get("voice") or DEFAULT_VOICE
        if not import_available("piper"):
            return (
                False,
                "tts: piper-tts not installed in engine/pyenv/",
                "run: python3 engine/tools/tts.py setup --provider piper",
            )
        onnx_path, json_path = _voice_paths(voice, cfg)
        if not onnx_path.exists() or not json_path.exists():
            return (
                False,
                f"tts: piper voice '{voice}' not downloaded yet",
                "run: python3 engine/tools/tts.py setup --provider piper",
            )
        return (True, f"tts: piper ({voice})", "")

    def synthesize(
        self,
        text: str,
        out_wav: Path,
        voice: str | None = None,
        speed: float = 1.0,
        **opts: Any,
    ) -> TTSResult:
        try:
            try:
                from piper.voice import PiperVoice
            except ImportError:
                from piper import PiperVoice
        except ImportError as exc:
            raise TTSError(
                "piper-tts is not installed in engine/pyenv/. "
                "Run: python3 engine/tools/tts.py setup --provider piper"
            ) from exc

        chosen_voice = voice or DEFAULT_VOICE
        onnx_path, json_path = ensure_voice_files(chosen_voice, opts)
        raw_wav = Path(out_wav).with_name(Path(out_wav).stem + ".piper.wav")
        raw_wav.parent.mkdir(parents=True, exist_ok=True)
        length_scale = 1.0 / max(0.25, float(speed))

        try:
            pv = PiperVoice.load(str(onnx_path), config_path=str(json_path))
            with wave.open(str(raw_wav), "wb") as wf:
                if hasattr(pv, "synthesize_wav"):
                    # piper-tts 1.3+ API
                    try:
                        from piper.config import SynthesisConfig

                        syn_cfg = SynthesisConfig(length_scale=length_scale)
                        pv.synthesize_wav(text, wf, syn_config=syn_cfg)
                    except ImportError:
                        pv.synthesize_wav(text, wf)
                else:
                    # piper-tts 1.2.x API
                    sig = inspect.signature(pv.synthesize)
                    kwargs = {"length_scale": length_scale} if "length_scale" in sig.parameters else {}
                    pv.synthesize(text, wf, **kwargs)
        except Exception as exc:
            raise TTSError(f"piper synthesis failed: {exc}") from exc

        return TTSResult(audio_path=raw_wav, words=None)

    def list_voices(self, **opts: Any) -> list[dict[str, Any]]:
        model_dir = Path(opts.get("model_dir") or (MODELS_ROOT / "piper"))
        voices = list(CATALOG_VOICES)
        seen = {v["id"] for v in voices}
        if model_dir.is_dir():
            for p in sorted(model_dir.glob("*.onnx")):
                vid = p.stem
                if vid not in seen:
                    voices.insert(0, {"id": vid, "name": f"{vid} (local)", "language": "", "gender": ""})
        return voices
