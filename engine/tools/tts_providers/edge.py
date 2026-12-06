"""Edge TTS provider (zero API key, free, cross-platform, native WordBoundary timings)."""
from __future__ import annotations

import asyncio
import inspect
from pathlib import Path
from typing import Any

from .base import (
    TTSError,
    TTSProvider,
    TTSResult,
    ensure_pyenv_packages,
    import_available,
    sanitize_words,
)

DEFAULT_VOICE = "en-US-AndrewNeural"

RECOMMENDED_VOICES = [
    {"id": "en-US-AndrewNeural", "name": "Andrew (US, energetic)", "language": "en-US", "gender": "Male"},
    {"id": "en-US-ChristopherNeural", "name": "Christopher (US, crisp)", "language": "en-US", "gender": "Male"},
    {"id": "en-US-GuyNeural", "name": "Guy (US, narrator)", "language": "en-US", "gender": "Male"},
    {"id": "en-US-AriaNeural", "name": "Aria (US, expressive)", "language": "en-US", "gender": "Female"},
    {"id": "en-US-JennyNeural", "name": "Jenny (US, clear)", "language": "en-US", "gender": "Female"},
    {"id": "en-GB-RyanNeural", "name": "Ryan (UK)", "language": "en-GB", "gender": "Male"},
    {"id": "en-GB-SoniaNeural", "name": "Sonia (UK)", "language": "en-GB", "gender": "Female"},
    {"id": "en-AU-WilliamNeural", "name": "William (AU)", "language": "en-AU", "gender": "Male"},
]


def format_rate(speed: float = 1.0, rate: str | None = None) -> str:
    """Convert numeric speed or explicit rate string to edge-tts rate format (e.g. '+15%')."""
    if rate is not None and str(rate).strip():
        r = str(rate).strip()
        if not r.endswith("%"):
            r = f"{r}%"
        if not r.startswith(("+", "-")):
            r = f"+{r}"
        return r
    pct = round((float(speed) - 1.0) * 100)
    return f"{pct:+d}%"


def format_pitch(pitch: str | None = None) -> str:
    """Normalize pitch option to edge-tts Hz format (e.g. '+0Hz')."""
    if pitch is None or not str(pitch).strip():
        return "+0Hz"
    p = str(pitch).strip()
    if p.lower().endswith("hz"):
        p = p[:-2] + "Hz"
    else:
        p = f"{p}Hz"
    if not p.startswith(("+", "-")):
        p = f"+{p}"
    return p


def _create_communicate(edge_tts: Any, text: str, voice: str, rate: str, pitch: str) -> Any:
    """Create edge_tts.Communicate compatible with both edge-tts 6.x and 7.x."""
    kwargs: dict[str, Any] = {"rate": rate, "pitch": pitch}
    try:
        sig = inspect.signature(edge_tts.Communicate.__init__)
        if "boundary" in sig.parameters:
            kwargs["boundary"] = "WordBoundary"
    except (TypeError, ValueError):
        pass
    try:
        return edge_tts.Communicate(text, voice, **kwargs)
    except TypeError:
        kwargs.pop("boundary", None)
        return edge_tts.Communicate(text, voice, **kwargs)


class EdgeTTSProvider(TTSProvider):
    """Microsoft Edge neural TTS via edge-tts (default zero-key provider)."""

    name = "edge"
    description = "Free cloud neural voices via edge-tts with native word timings (no API key required)"
    requires_packages = ("edge-tts",)

    def setup(self, pyenv_python: Path | None = None, **opts: Any) -> None:
        say = opts.get("say", print)
        ensure_pyenv_packages(self.requires_packages, pyenv_python=pyenv_python, say=say)

    def check_status(self, config: dict[str, Any] | None = None) -> tuple[bool, str, str]:
        voice = (config or {}).get("voice") or DEFAULT_VOICE
        if not import_available("edge_tts"):
            return (
                False,
                "tts: edge-tts not installed in engine/pyenv/",
                "run: python3 engine/tools/tts.py setup --provider edge",
            )
        return (True, f"tts: edge ({voice})", "")

    def synthesize(
        self,
        text: str,
        out_wav: Path,
        voice: str | None = None,
        speed: float = 1.0,
        **opts: Any,
    ) -> TTSResult:
        try:
            import edge_tts
        except ImportError as exc:
            raise TTSError(
                "edge-tts is not installed in engine/pyenv/. "
                "Run: python3 engine/tools/tts.py setup --provider edge"
            ) from exc

        chosen_voice = voice or DEFAULT_VOICE
        rate_str = format_rate(speed=speed, rate=opts.get("rate"))
        pitch_str = format_pitch(opts.get("pitch"))
        raw_mp3 = Path(out_wav).with_name(Path(out_wav).stem + ".edge.mp3")
        raw_mp3.parent.mkdir(parents=True, exist_ok=True)

        async def _run() -> tuple[bytes, list[dict[str, Any]]]:
            comm = _create_communicate(edge_tts, text, chosen_voice, rate_str, pitch_str)
            audio_buf = bytearray()
            words: list[dict[str, Any]] = []
            async for chunk in comm.stream():
                ctype = chunk.get("type")
                if ctype == "audio":
                    audio_buf.extend(chunk["data"])
                elif ctype == "WordBoundary":
                    offset_s = float(chunk.get("offset", 0)) / 10_000_000.0
                    dur_s = float(chunk.get("duration", 0)) / 10_000_000.0
                    word_txt = str(chunk.get("text", "")).strip()
                    if word_txt:
                        words.append(
                            {
                                "w": word_txt,
                                "t0": offset_s,
                                "t1": max(offset_s, offset_s + dur_s),
                            }
                        )
            return bytes(audio_buf), words

        try:
            audio_bytes, raw_words = asyncio.run(_run())
        except Exception as exc:
            raise TTSError(f"edge-tts synthesis failed: {exc}") from exc

        if not audio_bytes:
            raise TTSError("edge-tts returned no audio bytes (check text and internet connection)")

        raw_mp3.write_bytes(audio_bytes)
        words = sanitize_words(raw_words) if raw_words else None
        return TTSResult(audio_path=raw_mp3, words=words)

    def list_voices(self, **opts: Any) -> list[dict[str, Any]]:
        lang = (opts.get("lang") or "").strip().lower()
        try:
            import edge_tts

            raw = asyncio.run(edge_tts.list_voices())
            voices = [
                {
                    "id": v.get("ShortName", ""),
                    "name": v.get("FriendlyName", v.get("ShortName", "")),
                    "language": v.get("Locale", ""),
                    "gender": v.get("Gender", ""),
                }
                for v in raw
            ]
        except Exception:
            voices = list(RECOMMENDED_VOICES)

        if lang:
            voices = [v for v in voices if v.get("language", "").lower().startswith(lang)]
        return voices
