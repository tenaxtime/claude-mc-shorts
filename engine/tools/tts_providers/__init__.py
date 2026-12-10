"""Pluggable TTS provider registry for mc-shorts."""
from __future__ import annotations

from .base import TTSError, TTSProvider, TTSResult
from .custom import CustomTTSProvider
from .edge import EdgeTTSProvider
from .elevenlabs import ElevenLabsTTSProvider
from .file import FileTTSProvider
from .kokoro import KokoroTTSProvider
from .openai import OpenAITTSProvider
from .piper import PiperTTSProvider
from .qwen3 import Qwen3TTSProvider

PROVIDERS: dict[str, type[TTSProvider]] = {
    "edge": EdgeTTSProvider,
    "kokoro": KokoroTTSProvider,
    "piper": PiperTTSProvider,
    "elevenlabs": ElevenLabsTTSProvider,
    "openai": OpenAITTSProvider,
    "qwen3": Qwen3TTSProvider,
    "custom": CustomTTSProvider,
    "file": FileTTSProvider,
}

PROVIDER_NAMES: tuple[str, ...] = tuple(PROVIDERS.keys())


def get_provider(name: str) -> TTSProvider:
    """Instantiate a registered TTSProvider by name."""
    key = (name or "edge").strip().lower()
    cls = PROVIDERS.get(key)
    if cls is None:
        valid = ", ".join(PROVIDER_NAMES)
        raise TTSError(f"unknown TTS provider '{name}' (expected one of: {valid})")
    return cls()


__all__ = [
    "PROVIDERS",
    "PROVIDER_NAMES",
    "TTSError",
    "TTSProvider",
    "TTSResult",
    "get_provider",
]
