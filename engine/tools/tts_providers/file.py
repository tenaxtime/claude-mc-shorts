"""Bring-your-own-voice audio file provider."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .base import TTSError, TTSProvider, TTSResult, sanitize_words

SUPPORTED_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".aac", ".opus"}


class FileTTSProvider(TTSProvider):
    """Validate and normalize a user-supplied WAV/MP3 narration recording."""

    name = "file"
    description = "Use an existing user-recorded WAV/MP3 audio file"
    requires_packages = ()

    def check_status(self, config: dict[str, Any] | None = None) -> tuple[bool, str, str]:
        cfg = config or {}
        audio_file = cfg.get("audio_file")
        if audio_file:
            p = Path(audio_file)
            if not p.is_file():
                return (
                    False,
                    f"tts: configured audio_file not found ({p})",
                    "pass a valid audio file path to tts.py speak or update tts.json",
                )
            return (True, f"tts: file ({p.name})", "")
        return (True, "tts: file (bring your own WAV/MP3)", "")

    def synthesize(
        self,
        text: str,
        out_wav: Path,
        voice: str | None = None,
        speed: float = 1.0,
        **opts: Any,
    ) -> TTSResult:
        raw_path = opts.get("audio_file") or opts.get("input_path") or text
        if not raw_path or not str(raw_path).strip():
            raise TTSError("file provider requires an input audio file path (<input>, --in, or config audio_file)")

        src = Path(str(raw_path).strip()).expanduser()
        if not src.is_file():
            raise TTSError(f"input audio file not found: {src}")
        if src.stat().st_size == 0:
            raise TTSError(f"input audio file is empty: {src}")
        if src.suffix.lower() and src.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise TTSError(
                f"unsupported audio extension '{src.suffix}' for {src}; "
                f"expected one of {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
            )

        words: list[dict[str, Any]] | None = None
        words_in = opts.get("words_in")
        if words_in:
            wp = Path(str(words_in))
            if wp.is_file():
                loaded = json.loads(wp.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    words = sanitize_words(loaded) or None

        return TTSResult(audio_path=src, words=words)
