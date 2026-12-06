"""ElevenLabs cloud TTS provider using Python stdlib urllib.request."""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .base import TTSError, TTSProvider, TTSResult, sanitize_words, urlopen_ssl

DEFAULT_VOICE = "JBFqnCBsd6RMkjVDRZzb"  # George
DEFAULT_MODEL = "eleven_multilingual_v2"
API_BASE = "https://api.elevenlabs.io/v1"

POPULAR_VOICES = [
    {"id": "JBFqnCBsd6RMkjVDRZzb", "name": "George (warm storyteller)", "language": "en", "gender": "Male"},
    {"id": "pNInz6obpgDQGcFmaJgB", "name": "Adam (deep narration)", "language": "en", "gender": "Male"},
    {"id": "TxGEqnHWrfWFTfGW9XjX", "name": "Josh (young energetic)", "language": "en", "gender": "Male"},
    {"id": "EXAVITQu4vr4xnSDxMaL", "name": "Sarah (soft expressive)", "language": "en", "gender": "Female"},
    {"id": "21m00Tcm4TlvDq8ikWAM", "name": "Rachel (calm clear)", "language": "en", "gender": "Female"},
]


def words_from_elevenlabs_alignment(alignment: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Convert ElevenLabs character-level alignment dict into [{'w', 't0', 't1'}] word timings."""
    if not alignment:
        return []
    chars = alignment.get("characters") or []
    starts = alignment.get("character_start_times_seconds") or []
    ends = alignment.get("character_end_times_seconds") or []
    n = min(len(chars), len(starts), len(ends))

    words: list[dict[str, Any]] = []
    cur_chars: list[str] = []
    cur_t0: float | None = None
    cur_t1: float = 0.0

    for i in range(n):
        ch = str(chars[i])
        t0 = float(starts[i])
        t1 = float(ends[i])
        if ch.isspace():
            if cur_chars and cur_t0 is not None:
                words.append({"w": "".join(cur_chars), "t0": cur_t0, "t1": max(cur_t0, cur_t1)})
                cur_chars = []
                cur_t0 = None
        else:
            if cur_t0 is None:
                cur_t0 = t0
            cur_chars.append(ch)
            cur_t1 = max(cur_t0, t1)

    if cur_chars and cur_t0 is not None:
        words.append({"w": "".join(cur_chars), "t0": cur_t0, "t1": max(cur_t0, cur_t1)})

    return sanitize_words(words)


class ElevenLabsTTSProvider(TTSProvider):
    """Cloud premium TTS via ElevenLabs REST API (zero external Python dependencies)."""

    name = "elevenlabs"
    description = "ElevenLabs REST API with optional /with-timestamps word alignments (requires ELEVENLABS_API_KEY)"
    requires_packages = ()

    def _api_key(self, opts: dict[str, Any] | None = None) -> str:
        opts = opts or {}
        return str(
            opts.get("elevenlabs_api_key")
            or opts.get("api_key")
            or os.environ.get("ELEVENLABS_API_KEY")
            or ""
        ).strip()

    def check_status(self, config: dict[str, Any] | None = None) -> tuple[bool, str, str]:
        cfg = config or {}
        if not self._api_key(cfg):
            return (
                False,
                "tts: elevenlabs missing ELEVENLABS_API_KEY",
                "set ELEVENLABS_API_KEY or switch provider (e.g. 'edge') in tts.json",
            )
        voice = cfg.get("voice") or cfg.get("voice_id") or DEFAULT_VOICE
        return (True, f"tts: elevenlabs ({voice})", "")

    def synthesize(
        self,
        text: str,
        out_wav: Path,
        voice: str | None = None,
        speed: float = 1.0,
        **opts: Any,
    ) -> TTSResult:
        api_key = self._api_key(opts)
        if not api_key:
            raise TTSError(
                "ELEVENLABS_API_KEY is not set. Export ELEVENLABS_API_KEY or configure it in tts.json."
            )

        voice_id = str(voice or opts.get("voice_id") or DEFAULT_VOICE).strip()
        model_id = str(opts.get("model") or opts.get("model_id") or DEFAULT_MODEL).strip()
        with_timestamps = opts.get("with_timestamps", True)

        payload: dict[str, Any] = {
            "text": text,
            "model_id": model_id,
        }
        voice_settings: dict[str, Any] = dict(opts.get("voice_settings") or {})
        if abs(float(speed) - 1.0) > 1e-3:
            voice_settings.setdefault("speed", float(speed))
        if voice_settings:
            payload["voice_settings"] = voice_settings

        endpoint = f"{API_BASE}/text-to-speech/{voice_id}"
        if with_timestamps:
            endpoint += "/with-timestamps"

        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "xi-api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "application/json" if with_timestamps else "audio/mpeg",
                "User-Agent": "mc-shorts-tts",
            },
            method="POST",
        )

        raw_mp3 = Path(out_wav).with_name(Path(out_wav).stem + ".elevenlabs.mp3")
        raw_mp3.parent.mkdir(parents=True, exist_ok=True)

        try:
            with urlopen_ssl(req, timeout=120) as resp:
                body = resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise TTSError(f"ElevenLabs API error {exc.code}: {detail}") from exc
        except Exception as exc:
            raise TTSError(f"ElevenLabs request failed: {exc}") from exc

        words: list[dict[str, Any]] | None = None
        if with_timestamps:
            data = json.loads(body.decode("utf-8"))
            audio_b64 = data.get("audio_base64")
            if not audio_b64:
                raise TTSError("ElevenLabs /with-timestamps response missing audio_base64")
            raw_mp3.write_bytes(base64.b64decode(audio_b64))
            alignment = data.get("alignment") or data.get("normalized_alignment")
            parsed_words = words_from_elevenlabs_alignment(alignment)
            words = parsed_words or None
        else:
            raw_mp3.write_bytes(body)

        return TTSResult(audio_path=raw_mp3, words=words)

    def list_voices(self, **opts: Any) -> list[dict[str, Any]]:
        api_key = self._api_key(opts)
        if not api_key:
            return list(POPULAR_VOICES)

        req = urllib.request.Request(
            f"{API_BASE}/voices",
            headers={"xi-api-key": api_key, "Accept": "application/json", "User-Agent": "mc-shorts-tts"},
        )
        try:
            with urlopen_ssl(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return [
                {
                    "id": v.get("voice_id", ""),
                    "name": v.get("name", ""),
                    "language": (v.get("labels") or {}).get("accent", ""),
                    "gender": (v.get("labels") or {}).get("gender", ""),
                }
                for v in data.get("voices", [])
            ]
        except Exception:
            return list(POPULAR_VOICES)
