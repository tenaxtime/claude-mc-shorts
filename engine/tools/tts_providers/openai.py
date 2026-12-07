"""OpenAI & OpenAI-compatible TTS provider (Kokoro-FastAPI, Speaches, Orpheus, LocalAI)."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .base import TTSError, TTSProvider, TTSResult, urlopen_ssl

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "tts-1"
DEFAULT_VOICE = "alloy"

STANDARD_VOICES = [
    {"id": "alloy", "name": "Alloy", "language": "multi", "gender": "Neutral"},
    {"id": "ash", "name": "Ash", "language": "multi", "gender": "Male"},
    {"id": "ballad", "name": "Ballad", "language": "multi", "gender": "Male"},
    {"id": "coral", "name": "Coral", "language": "multi", "gender": "Female"},
    {"id": "echo", "name": "Echo", "language": "multi", "gender": "Male"},
    {"id": "fable", "name": "Fable", "language": "multi", "gender": "Neutral"},
    {"id": "nova", "name": "Nova", "language": "multi", "gender": "Female"},
    {"id": "onyx", "name": "Onyx", "language": "multi", "gender": "Male"},
    {"id": "sage", "name": "Sage", "language": "multi", "gender": "Female"},
    {"id": "shimmer", "name": "Shimmer", "language": "multi", "gender": "Female"},
    {"id": "verse", "name": "Verse", "language": "multi", "gender": "Male"},
]


def build_openai_speech_url(base_url: str | None) -> str:
    """Resolve /v1/audio/speech cleanly whether *base_url* ends with /v1 or not."""
    base = (base_url or DEFAULT_BASE_URL).strip().rstrip("/")
    if not base:
        base = DEFAULT_BASE_URL
    if base.endswith("/v1/audio/speech") or base.endswith("/audio/speech"):
        return base
    if base.endswith("/v1"):
        return f"{base}/audio/speech"
    return f"{base}/v1/audio/speech"


def is_official_openai_url(base_url: str | None) -> bool:
    """Return True if *base_url* targets api.openai.com (which requires OPENAI_API_KEY)."""
    host = urllib.parse.urlparse(build_openai_speech_url(base_url)).netloc.lower()
    return host == "api.openai.com" or host.endswith(".openai.com")


class OpenAITTSProvider(TTSProvider):
    """OpenAI /v1/audio/speech and compatible local TTS servers (urllib.request only)."""

    name = "openai"
    description = "OpenAI & OpenAI-compatible servers (Kokoro-FastAPI, Speaches, Orpheus, LocalAI)"
    requires_packages = ()

    def _base_url(self, opts: dict[str, Any] | None = None) -> str:
        opts = opts or {}
        return str(
            opts.get("openai_base_url")
            or opts.get("base_url")
            or os.environ.get("OPENAI_TTS_BASE_URL")
            or DEFAULT_BASE_URL
        ).strip()

    def _api_key(self, opts: dict[str, Any] | None = None) -> str:
        opts = opts or {}
        return str(
            opts.get("openai_api_key")
            or opts.get("api_key")
            or os.environ.get("OPENAI_API_KEY")
            or ""
        ).strip()

    def check_status(self, config: dict[str, Any] | None = None) -> tuple[bool, str, str]:
        cfg = config or {}
        base_url = self._base_url(cfg)
        api_key = self._api_key(cfg)
        speech_url = build_openai_speech_url(base_url)
        if is_official_openai_url(base_url) and not api_key:
            return (
                False,
                "tts: openai missing OPENAI_API_KEY",
                "set OPENAI_API_KEY or OPENAI_TTS_BASE_URL for a local OpenAI-compatible server",
            )
        voice = cfg.get("voice") or DEFAULT_VOICE
        return (True, f"tts: openai ({voice} @ {speech_url})", "")

    def synthesize(
        self,
        text: str,
        out_wav: Path,
        voice: str | None = None,
        speed: float = 1.0,
        **opts: Any,
    ) -> TTSResult:
        base_url = self._base_url(opts)
        api_key = self._api_key(opts)
        speech_url = build_openai_speech_url(base_url)

        if is_official_openai_url(base_url) and not api_key:
            raise TTSError(
                "OPENAI_API_KEY is not set for api.openai.com. "
                "Set OPENAI_API_KEY, or set OPENAI_TTS_BASE_URL for a local server."
            )

        payload = {
            "model": str(opts.get("model") or DEFAULT_MODEL),
            "input": text,
            "voice": str(voice or DEFAULT_VOICE),
            "response_format": str(opts.get("response_format") or "wav"),
            "speed": float(speed),
        }

        headers = {
            "Content-Type": "application/json",
            "User-Agent": "mc-shorts-tts",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        req = urllib.request.Request(
            speech_url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )

        try:
            with urlopen_ssl(req, timeout=120) as resp:
                audio_bytes = resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise TTSError(f"OpenAI TTS API error {exc.code} at {speech_url}: {detail}") from exc
        except Exception as exc:
            raise TTSError(f"OpenAI TTS request failed at {speech_url}: {exc}") from exc

        if not audio_bytes:
            raise TTSError(f"OpenAI TTS server at {speech_url} returned empty audio")

        ext = ".wav" if audio_bytes[:4] == b"RIFF" else ".mp3"
        raw_audio = Path(out_wav).with_name(Path(out_wav).stem + f".openai{ext}")
        raw_audio.parent.mkdir(parents=True, exist_ok=True)
        raw_audio.write_bytes(audio_bytes)
        return TTSResult(audio_path=raw_audio, words=None)

    def list_voices(self, **opts: Any) -> list[dict[str, Any]]:
        base_url = self._base_url(opts)
        if not is_official_openai_url(base_url):
            voices_url = build_openai_speech_url(base_url).replace("/audio/speech", "/audio/voices")
            headers = {"User-Agent": "mc-shorts-tts"}
            api_key = self._api_key(opts)
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            try:
                req = urllib.request.Request(voices_url, headers=headers)
                with urlopen_ssl(req, timeout=10) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                items = data.get("voices") if isinstance(data, dict) else data
                if isinstance(items, list) and items:
                    return [
                        {"id": str(v), "name": str(v), "language": "", "gender": ""}
                        if isinstance(v, str)
                        else {
                            "id": str(v.get("id") or v.get("name") or ""),
                            "name": str(v.get("name") or v.get("id") or ""),
                            "language": str(v.get("language", "")),
                            "gender": str(v.get("gender", "")),
                        }
                        for v in items
                    ]
            except Exception:
                pass
        return list(STANDARD_VOICES)
