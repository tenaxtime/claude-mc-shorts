"""Qwen3-TTS provider with three backends (config "backend"):

  dashscope (default)  Alibaba Cloud Model Studio REST API (qwen3-tts-flash), stdlib urllib only.
                       Key: DASHSCOPE_API_KEY. Endpoint: international (Singapore) by default; a China
                       (Beijing) key needs DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/api/v1 (or "cn").
  local                The open-source Qwen/Qwen3-TTS-12Hz-* models through the `qwen-tts` package, installed
                       into engine/pyenv/ by `tts.py setup --provider qwen3 --backend local` (PyTorch: heavy).
  openai               Any OpenAI-compatible /v1/audio/speech server that serves Qwen3-TTS (e.g. vLLM-Omni),
                       at QWEN3_TTS_BASE_URL or config "base_url".

Long scripts are split on sentence boundaries (DashScope takes at most 600 characters per request), the
chunks are synthesized in order and joined losslessly. Qwen3-TTS returns no word timings (words=None);
tts.py aligns them with Whisper when it is installed.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path
from typing import Any

from .base import (
    MODELS_ROOT,
    TTSError,
    TTSProvider,
    TTSResult,
    ensure_pyenv_packages,
    import_available,
    urlopen_ssl,
    write_pcm16_wav,
)
from .openai import build_openai_speech_url

PY = "python" if os.name == "nt" else "python3"
SETUP_CMD = f"{PY} engine/tools/tts.py setup --provider qwen3"

BACKENDS = ("dashscope", "local", "openai")
DEFAULT_BACKEND = "dashscope"

DASHSCOPE_PATH = "/api/v1/services/aigc/multimodal-generation/generation"
DASHSCOPE_INTL_URL = "https://dashscope-intl.aliyuncs.com" + DASHSCOPE_PATH
DASHSCOPE_CN_URL = "https://dashscope.aliyuncs.com" + DASHSCOPE_PATH
DASHSCOPE_REGION_ALIASES = {
    "intl": DASHSCOPE_INTL_URL,
    "international": DASHSCOPE_INTL_URL,
    "singapore": DASHSCOPE_INTL_URL,
    "sg": DASHSCOPE_INTL_URL,
    "cn": DASHSCOPE_CN_URL,
    "china": DASHSCOPE_CN_URL,
    "beijing": DASHSCOPE_CN_URL,
}
DASHSCOPE_MAX_CHARS = 600  # documented per-request input limit for qwen3-tts-flash
DEFAULT_MAX_CHARS = {"dashscope": 500, "local": 1000, "openai": 1000}  # margin under the limit

DEFAULT_DASHSCOPE_MODEL = "qwen3-tts-flash"
DEFAULT_LOCAL_MODEL = "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice"
DEFAULT_VOICE = "Ryan"           # an English voice in both the DashScope catalog and the open-source speakers
DEFAULT_OPENAI_VOICE = "ryan"    # vLLM-Omni lists speaker names in lower case
DEFAULT_LANGUAGE = "English"
DEFAULT_OPENAI_URL_HINT = "http://localhost:8091/v1"
PCM_SAMPLE_RATE = 24000          # Qwen3-TTS native rate; only used if an API returns headerless PCM

LANGUAGES = (
    "Auto", "Chinese", "English", "German", "Italian", "Portuguese",
    "Spanish", "Japanese", "Korean", "French", "Russian",
)
_LANG_CODES = {
    "auto": "Auto", "zh": "Chinese", "cn": "Chinese", "cmn": "Chinese", "en": "English", "de": "German",
    "it": "Italian", "pt": "Portuguese", "es": "Spanish", "ja": "Japanese", "jp": "Japanese",
    "ko": "Korean", "kr": "Korean", "fr": "French", "ru": "Russian",
}

LOCAL_WARNING = (
    "tts: qwen3 local backend is heavy: it installs qwen-tts with PyTorch and transformers into engine/pyenv/ "
    "(several GB) and downloads the model into engine/models/tts/qwen3/ (roughly 2 GB for 0.6B, 4 GB for 1.7B). "
    "An NVIDIA GPU (CUDA) is strongly recommended; CPU and Apple Silicon work but are slow. "
    "For no install at all, use the default dashscope backend (DASHSCOPE_API_KEY)."
)


def _v(vid: str, desc: str, gender: str, language: str = "multi") -> dict[str, str]:
    return {"id": vid, "name": desc, "language": language, "gender": gender}


# Alibaba Cloud Model Studio "Qwen-TTS voice list" for qwen3-tts-flash. "multi" = Chinese, English, French,
# German, Russian, Italian, Spanish, Portuguese, Japanese, Korean; dialect voices add their dialect.
DASHSCOPE_VOICES = [
    _v("Ryan", "dramatic, high-energy rhythm", "Male"),
    _v("Jennifer", "cinematic American English", "Female"),
    _v("Aiden", "young American English man", "Male"),
    _v("Ethan", "sunny, warm, energetic", "Male"),
    _v("Cherry", "cheerful, warm, natural", "Female"),
    _v("Neil", "news anchor, clear", "Male"),
    _v("Elias", "academic, explains complex topics", "Female"),
    _v("Katerina", "mature, rich rhythm", "Female"),
    _v("Serena", "gentle young voice", "Female"),
    _v("Chelsie", "anime-style girlfriend", "Female"),
    _v("Momo", "cute, playful", "Female"),
    _v("Vivian", "sassy, a bit feisty", "Female"),
    _v("Moon", "free-spirited", "Male"),
    _v("Maia", "intellectual, tender", "Female"),
    _v("Kai", "calm, soothing", "Male"),
    _v("Nofish", "designer, no retroflex sounds", "Male"),
    _v("Bella", "little girl", "Female"),
    _v("Eldric Sage", "composed, wise elder", "Male"),
    _v("Mia", "gentle, sweet", "Female"),
    _v("Mochi", "precocious child", "Male"),
    _v("Bellona", "powerful, resonant, crisp", "Female"),
    _v("Vincent", "husky, smoky", "Male"),
    _v("Bunny", "young girl, moe", "Female"),
    _v("Arthur", "old, unhurried storyteller", "Male"),
    _v("Nini", "soft, sweet", "Female"),
    _v("Seren", "soothing, sleep aid", "Female"),
    _v("Pip", "mischievous child", "Male"),
    _v("Stella", "sweet, justice-driven", "Female"),
    _v("Bodega", "warm Spanish man", "Male"),
    _v("Sonrisa", "warm, cheerful Latina woman", "Female"),
    _v("Alek", "cool, warm-hearted", "Male"),
    _v("Dolce", "laid-back Italian man", "Male"),
    _v("Sohee", "gentle, cheerful Korean woman", "Female"),
    _v("Ono Anna", "clever, playful", "Female"),
    _v("Lenn", "rational German man", "Male"),
    _v("Emilien", "romantic French man", "Male"),
    _v("Andre", "natural, steady", "Male"),
    _v("Radio Gol", "football commentator", "Male"),
    _v("Jada", "fast-talking Shanghai woman", "Female", "multi+Shanghainese"),
    _v("Dylan", "Beijing hutong man", "Male", "multi+Beijing dialect"),
    _v("Li", "patient yoga teacher", "Male", "multi+Nanjing dialect"),
    _v("Marcus", "deep, few words", "Male", "multi+Shaanxi dialect"),
    _v("Roy", "humorous Taiwanese guy", "Male", "multi+Hokkien"),
    _v("Peter", "Tianjin crosstalk comedian", "Male", "multi+Tianjin dialect"),
    _v("Sunny", "sweet Sichuan girl", "Female", "multi+Sichuan dialect"),
    _v("Eric", "lively Chengdu man", "Male", "multi+Sichuan dialect"),
    _v("Rocky", "witty, chatty", "Male", "multi+Cantonese"),
    _v("Kiki", "sweet Hong Kong girl", "Female", "multi+Cantonese"),
]

# Speakers of the open-source CustomVoice models (QwenLM/Qwen3-TTS README); every speaker can speak all
# ten languages, "language" is the speaker's native one.
LOCAL_VOICES = [
    {"id": "Ryan", "name": "dynamic male, strong rhythm", "language": "English", "gender": "Male"},
    {"id": "Aiden", "name": "sunny American male, clear midrange", "language": "English", "gender": "Male"},
    {"id": "Vivian", "name": "bright young female", "language": "Chinese", "gender": "Female"},
    {"id": "Serena", "name": "warm, gentle young female", "language": "Chinese", "gender": "Female"},
    {"id": "Uncle_Fu", "name": "seasoned male, low and mellow", "language": "Chinese", "gender": "Male"},
    {"id": "Dylan", "name": "youthful Beijing male", "language": "Chinese (Beijing dialect)", "gender": "Male"},
    {"id": "Eric", "name": "lively Chengdu male", "language": "Chinese (Sichuan dialect)", "gender": "Male"},
    {"id": "Ono_Anna", "name": "playful female", "language": "Japanese", "gender": "Female"},
    {"id": "Sohee", "name": "warm female, rich emotion", "language": "Korean", "gender": "Female"},
]


def normalize_language(value: Any) -> str:
    """Map 'en', 'en-us', 'english' ... to Qwen3-TTS language names ('English'); unknown values pass through."""
    raw = str(value or "").strip()
    if not raw:
        return DEFAULT_LANGUAGE
    low = raw.lower()
    for name in LANGUAGES:
        if low == name.lower():
            return name
    code = re.split(r"[-_]", low, maxsplit=1)[0]
    return _LANG_CODES.get(code, raw)


def dashscope_url(base_url: str | None) -> str:
    """Full DashScope generation endpoint from a region alias ('intl', 'cn'), a host, an '.../api/v1' base or a full URL."""
    raw = str(base_url or "").strip()
    if not raw:
        return DASHSCOPE_INTL_URL
    alias = DASHSCOPE_REGION_ALIASES.get(raw.lower())
    if alias:
        return alias
    if "://" not in raw:
        raw = "https://" + raw
    base = raw.rstrip("/")
    if base.endswith("/generation"):
        return base
    if base.endswith("/api/v1"):
        return base + DASHSCOPE_PATH[len("/api/v1"):]
    if urllib.parse.urlparse(base).path in ("", "/"):
        return base + DASHSCOPE_PATH
    return base


# ------------------------------------------------------------------ text chunking
_SENTENCE_END = re.compile(r"[.!?…。！？]+[\"'”’)\]]*(?=\s|$)|[。！？]+|\n+")
_CLAUSE_END = re.compile(r"(?<=[,;:—–，；：、])\s*")
_CJK_END = ("。", "！", "？", "，", "；", "：", "、")


def split_sentences(text: str) -> list[str]:
    """Split text after sentence-ending punctuation and at line breaks (pieces are stripped, none empty)."""
    out: list[str] = []
    start = 0
    for m in _SENTENCE_END.finditer(text):
        piece = text[start:m.end()].strip()
        if piece:
            out.append(piece)
        start = m.end()
    tail = text[start:].strip()
    if tail:
        out.append(tail)
    return out


def _join(a: str, b: str) -> str:
    if not a:
        return b
    return a + b if a.endswith(_CJK_END) else a + " " + b


def _pack(pieces: list[str], max_chars: int) -> list[str]:
    chunks: list[str] = []
    cur = ""
    for piece in pieces:
        cand = _join(cur, piece)
        if cur and len(cand) > max_chars:
            chunks.append(cur)
            cur = piece
        else:
            cur = cand
    if cur:
        chunks.append(cur)
    return chunks


def _split_long(sentence: str, max_chars: int) -> list[str]:
    if len(sentence) <= max_chars:
        return [sentence]
    out: list[str] = []
    for clause in _pack([c.strip() for c in _CLAUSE_END.split(sentence) if c.strip()], max_chars):
        if len(clause) <= max_chars:
            out.append(clause)
            continue
        words: list[str] = []
        for word in clause.split():
            words.extend(word[i:i + max_chars] for i in range(0, len(word), max_chars))
        out.extend(_pack(words, max_chars))
    return out


def split_text(text: str, max_chars: int = DEFAULT_MAX_CHARS["dashscope"]) -> list[str]:
    """Split *text* into chunks of at most *max_chars*, breaking on sentences, then clauses, then words."""
    limit = max(20, int(max_chars))
    pieces: list[str] = []
    for sentence in split_sentences(text or ""):
        pieces.extend(_split_long(sentence, limit))
    return _pack(pieces, limit)


# ------------------------------------------------------------------ audio helpers
def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise TTSError("ffmpeg not found on PATH; install ffmpeg before running tts.py")
    return exe


def _run_ffmpeg(args: list[str]) -> None:
    try:
        subprocess.run([_ffmpeg(), "-v", "error", "-y", *args], check=True)
    except subprocess.CalledProcessError as exc:
        raise TTSError(f"ffmpeg failed (exit {exc.returncode}) while processing qwen3 audio") from exc


def _pcm_wav_params(path: Path) -> tuple[int, int, int] | None:
    """(channels, sample width, rate) of a PCM WAV that stdlib wave can read, else None."""
    try:
        with wave.open(str(path), "rb") as wf:
            return wf.getnchannels(), wf.getsampwidth(), wf.getframerate()
    except (wave.Error, EOFError, OSError):
        return None


def audio_suffix(data: bytes) -> str:
    """Guess a file extension from the first bytes of an audio payload."""
    if data[:4] == b"RIFF":
        return ".wav"
    if data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return ".mp3"
    if data[:4] == b"fLaC":
        return ".flac"
    if data[:4] == b"OggS":
        return ".ogg"
    return ".pcm"


def write_audio_bytes(data: bytes, dest_stem: Path, pcm_rate: int = PCM_SAMPLE_RATE) -> Path:
    """Write an audio payload next to *dest_stem*; headerless PCM (16-bit mono) is wrapped in a WAV header."""
    if not data:
        raise TTSError("qwen3 returned empty audio")
    suffix = audio_suffix(data)
    dest_stem = Path(dest_stem)
    dest_stem.parent.mkdir(parents=True, exist_ok=True)
    if suffix == ".pcm":
        out = dest_stem.with_name(dest_stem.name + ".wav")
        with wave.open(str(out), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(int(pcm_rate))
            wf.writeframes(data[: len(data) - (len(data) % 2)])
        return out
    out = dest_stem.with_name(dest_stem.name + suffix)
    out.write_bytes(data)
    return out


def join_audio(parts: list[Path], out_wav: Path, gap_s: float = 0.0) -> Path:
    """Concatenate audio parts into one PCM WAV without re-encoding PCM frames.

    The first part's format wins; a part that is not a PCM WAV in that format is converted with ffmpeg first.
    """
    paths = [Path(p) for p in parts]
    if not paths:
        raise TTSError("qwen3: no audio chunks to join")
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mc-shorts-qwen3-join-") as tmpdir:
        tmp = Path(tmpdir)
        first = paths[0]
        params = _pcm_wav_params(first)
        if params is None or params[1] != 2:
            conv = tmp / "first.wav"
            _run_ffmpeg(["-i", str(first), "-c:a", "pcm_s16le", str(conv)])
            first, params = conv, _pcm_wav_params(conv)
            if params is None:
                raise TTSError(f"qwen3: could not read audio chunk {paths[0]}")
        channels, width, rate = params
        sources = [first]
        for i, p in enumerate(paths[1:], 1):
            if _pcm_wav_params(p) == params:
                sources.append(p)
                continue
            conv = tmp / f"part{i:03d}.wav"
            _run_ffmpeg(["-i", str(p), "-ac", str(channels), "-ar", str(rate), "-c:a", "pcm_s16le", str(conv)])
            sources.append(conv)
        silence = b"\x00" * (int(round(max(0.0, float(gap_s)) * rate)) * channels * width)
        with wave.open(str(out_wav), "wb") as out:
            out.setnchannels(channels)
            out.setsampwidth(width)
            out.setframerate(rate)
            for i, src in enumerate(sources):
                if i and silence:
                    out.writeframes(silence)
                with wave.open(str(src), "rb") as wf:
                    out.writeframes(wf.readframes(wf.getnframes()))
    return out_wav


def apply_speed(src: Path, dst: Path, speed: float) -> Path:
    """Time-stretch with ffmpeg atempo (pitch kept); speed is clamped to [0.25, 4.0]."""
    s = max(0.25, min(4.0, float(speed)))
    filters: list[str] = []
    while s > 2.0:
        filters.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        filters.append("atempo=0.5")
        s /= 0.5
    filters.append(f"atempo={s:.5f}")
    _run_ffmpeg(["-i", str(src), "-filter:a", ",".join(filters), "-c:a", "pcm_s16le", str(dst)])
    return Path(dst)


def _http_error_detail(exc: urllib.error.HTTPError) -> str:
    """': <code> - <message>' from a JSON error body (DashScope or OpenAI style), else the start of the body."""
    try:
        text = exc.read().decode("utf-8", errors="replace").strip()
    except Exception:
        text = ""
    try:
        data = json.loads(text) if text else None
    except ValueError:
        data = None
    if isinstance(data, dict):
        err = data["error"] if isinstance(data.get("error"), dict) else {}
        code = data.get("code") or err.get("code")
        msg = data.get("message") or data.get("detail") or err.get("message")
        parts = [str(x) for x in (code, msg) if x]
        if parts:
            return ": " + " - ".join(parts)
    return f": {text[:300]}" if text else ""


# ------------------------------------------------------------------ provider
class Qwen3TTSProvider(TTSProvider):
    """Qwen3-TTS via DashScope (default), the local open-source model, or an OpenAI-compatible server."""

    name = "qwen3"
    description = "Qwen3-TTS: Alibaba Cloud DashScope API (default), local qwen-tts model, or OpenAI-compatible server"
    requires_packages = ()
    local_packages = ("qwen-tts",)

    # ---- config
    def _backend(self, opts: dict[str, Any] | None) -> str:
        backend = str((opts or {}).get("backend") or DEFAULT_BACKEND).strip().lower()
        if backend not in BACKENDS:
            raise TTSError(f"unknown qwen3 backend '{backend}' (expected one of: {', '.join(BACKENDS)})")
        return backend

    def _dashscope_key(self, opts: dict[str, Any] | None) -> str:
        opts = opts or {}
        return str(
            opts.get("qwen3_api_key") or opts.get("dashscope_api_key") or os.environ.get("DASHSCOPE_API_KEY") or ""
        ).strip()

    def _dashscope_endpoint(self, opts: dict[str, Any] | None) -> str:
        opts = opts or {}
        return dashscope_url(
            opts.get("qwen3_base_url") or opts.get("dashscope_base_url") or os.environ.get("DASHSCOPE_BASE_URL")
        )

    def _openai_base(self, opts: dict[str, Any] | None) -> str:
        opts = opts or {}
        return str(
            opts.get("qwen3_base_url") or opts.get("qwen3_openai_base_url") or os.environ.get("QWEN3_TTS_BASE_URL") or ""
        ).strip()

    def _model(self, backend: str, opts: dict[str, Any]) -> str | None:
        model = str(opts.get("model") or "").strip()
        if model:
            return model
        return {"dashscope": DEFAULT_DASHSCOPE_MODEL, "local": DEFAULT_LOCAL_MODEL}.get(backend)

    def _voice(self, backend: str, voice: str | None) -> str:
        if voice and str(voice).strip():
            return str(voice).strip()
        return DEFAULT_OPENAI_VOICE if backend == "openai" else DEFAULT_VOICE

    def _language(self, opts: dict[str, Any]) -> str:
        return normalize_language(opts.get("language") or opts.get("lang"))

    def _max_chars(self, backend: str, opts: dict[str, Any]) -> int:
        try:
            limit = int(opts.get("max_chars") or DEFAULT_MAX_CHARS[backend])
        except (TypeError, ValueError) as exc:
            raise TTSError(f"qwen3: max_chars must be a number, got {opts.get('max_chars')!r}") from exc
        if backend == "dashscope":
            limit = min(limit, DASHSCOPE_MAX_CHARS)
        return max(20, limit)

    # ---- status / setup
    def check_status(self, config: dict[str, Any] | None = None) -> tuple[bool, str, str]:
        cfg = config or {}
        try:
            backend = self._backend(cfg)
        except TTSError as exc:
            return (False, f"tts: {exc}", f'set "backend" in providers.qwen3 of tts.json to one of: {", ".join(BACKENDS)}')
        voice = self._voice(backend, cfg.get("voice"))
        model = self._model(backend, cfg)
        if backend == "dashscope":
            if not self._dashscope_key(cfg):
                return (
                    False,
                    "tts: qwen3 (dashscope) missing DASHSCOPE_API_KEY",
                    f"export DASHSCOPE_API_KEY=<KEY> or run: {SETUP_CMD} --api-key <KEY> --set-default",
                )
            host = urllib.parse.urlparse(self._dashscope_endpoint(cfg)).netloc
            return (True, f"tts: qwen3 dashscope ({model}, {voice} @ {host})", "")
        if backend == "local":
            if not import_available("qwen_tts"):
                return (
                    False,
                    "tts: qwen3 local backend: qwen-tts not installed in engine/pyenv/",
                    f"run: {SETUP_CMD} --backend local",
                )
            return (True, f"tts: qwen3 local ({model}, {voice})", "")
        base = self._openai_base(cfg)
        if not base:
            return (
                False,
                "tts: qwen3 openai backend has no server URL",
                f"export QWEN3_TTS_BASE_URL={DEFAULT_OPENAI_URL_HINT} or run: "
                f"{SETUP_CMD} --backend openai --base-url {DEFAULT_OPENAI_URL_HINT}",
            )
        return (True, f"tts: qwen3 openai ({voice} @ {build_openai_speech_url(base)})", "")

    def setup(self, pyenv_python: Path | None = None, **opts: Any) -> None:
        say = opts.get("say", print)
        backend = self._backend(opts)
        if backend == "dashscope":
            if self._dashscope_key(opts):
                say(
                    f"tts: qwen3 (dashscope) API key found; endpoint {self._dashscope_endpoint(opts)}. "
                    f"Try it: {PY} engine/tools/tts.py test --provider qwen3"
                )
            else:
                say(
                    "tts: qwen3 (dashscope) needs an Alibaba Cloud Model Studio API key: export DASHSCOPE_API_KEY=<KEY> "
                    f"or run: {SETUP_CMD} --api-key <KEY> --set-default "
                    "(a China/Beijing key also needs DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/api/v1)"
                )
            return
        if backend == "openai":
            base = self._openai_base(opts)
            if base:
                say(f"tts: qwen3 will use the OpenAI-compatible server at {build_openai_speech_url(base)}")
            else:
                say(
                    "tts: qwen3 openai backend needs a server URL: "
                    f"{SETUP_CMD} --backend openai --base-url {DEFAULT_OPENAI_URL_HINT} "
                    f"(or export QWEN3_TTS_BASE_URL={DEFAULT_OPENAI_URL_HINT})"
                )
            return

        say(LOCAL_WARNING)
        py = ensure_pyenv_packages(self.local_packages, pyenv_python=pyenv_python, say=say)
        model = self._model("local", opts) or DEFAULT_LOCAL_MODEL
        if Path(model).expanduser().is_dir() or opts.get("skip_download"):
            return
        cache = self._model_cache(opts)
        cache.mkdir(parents=True, exist_ok=True)
        say(f"tts: downloading {model} into {cache} (one time) ...")
        code = (
            "import sys\n"
            "from huggingface_hub import snapshot_download\n"
            "snapshot_download(repo_id=sys.argv[1], cache_dir=sys.argv[2])\n"
        )
        res = subprocess.run([str(py), "-c", code, model, str(cache)], check=False)
        if res.returncode != 0:
            say(f"tts: could not pre-download {model}; it will be downloaded on first use")

    # ---- voices
    def list_voices(self, **opts: Any) -> list[dict[str, Any]]:
        try:
            backend = self._backend(opts)
        except TTSError:
            backend = DEFAULT_BACKEND
        if backend == "dashscope":
            voices = list(DASHSCOPE_VOICES)
        elif backend == "local":
            voices = list(LOCAL_VOICES)
        else:
            voices = self._fetch_server_voices(opts) or [
                dict(v, id=v["id"].lower()) for v in LOCAL_VOICES
            ]
        return _filter_voices(voices, opts.get("lang"))

    def _fetch_server_voices(self, opts: dict[str, Any]) -> list[dict[str, Any]]:
        base = self._openai_base(opts)
        if not base:
            return []
        url = build_openai_speech_url(base).replace("/audio/speech", "/audio/voices")
        headers = {"User-Agent": "mc-shorts-tts", "Accept": "application/json"}
        key = str(opts.get("qwen3_api_key") or "").strip()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        try:
            with urlopen_ssl(urllib.request.Request(url, headers=headers), timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception:
            return []
        items: list[Any] = []
        if isinstance(data, dict):
            items = list(data.get("voices") or []) + list(data.get("uploaded_voices") or [])
        elif isinstance(data, list):
            items = data
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in items:
            if isinstance(item, str):
                vid, name = item, item
            elif isinstance(item, dict):
                vid = str(item.get("id") or item.get("name") or "")
                name = str(item.get("speaker_description") or vid)
            else:
                continue
            if vid and vid not in seen:
                seen.add(vid)
                out.append({"id": vid, "name": name, "language": "", "gender": ""})
        return out

    # ---- synthesis
    def synthesize(
        self,
        text: str,
        out_wav: Path,
        voice: str | None = None,
        speed: float = 1.0,
        **opts: Any,
    ) -> TTSResult:
        backend = self._backend(opts)
        chunks = split_text(text, self._max_chars(backend, opts))
        if not chunks:
            raise TTSError("qwen3: input text is empty")
        out_wav = Path(out_wav)
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        final = out_wav.with_name(out_wav.stem + ".qwen3.wav")
        chosen_voice = self._voice(backend, voice)
        if len(chunks) > 1:
            print(f"tts: qwen3 ({backend}) synthesizing {len(chunks)} chunks in order", file=sys.stderr)

        with tempfile.TemporaryDirectory(prefix="mc-shorts-qwen3-") as tmpdir:
            work = Path(tmpdir)
            if backend == "dashscope":
                parts = self._synth_dashscope(chunks, work, chosen_voice, opts)
            elif backend == "openai":
                parts = self._synth_openai(chunks, work, chosen_voice, float(speed), opts)
            else:
                parts = self._synth_local(chunks, work, chosen_voice, opts)
            gap = float(opts.get("chunk_gap_s") or 0.0)
            # The openai backend sends speed to the server; the others time-stretch afterwards.
            if backend != "openai" and abs(float(speed) - 1.0) > 1e-3:
                joined = join_audio(parts, work / "joined.wav", gap_s=gap)
                apply_speed(joined, final, float(speed))
            else:
                join_audio(parts, final, gap_s=gap)
        return TTSResult(audio_path=final, words=None)

    # dashscope -------------------------------------------------------
    def build_dashscope_request(self, text: str, voice: str, opts: dict[str, Any]) -> urllib.request.Request:
        api_key = self._dashscope_key(opts)
        if not api_key:
            raise TTSError(
                "qwen3 (dashscope) needs DASHSCOPE_API_KEY: export DASHSCOPE_API_KEY=<KEY> "
                f"or run: {SETUP_CMD} --api-key <KEY> --set-default"
            )
        payload: dict[str, Any] = {
            "model": self._model("dashscope", opts),
            "input": {"text": text, "voice": voice, "language_type": self._language(opts)},
        }
        if opts.get("instructions"):  # qwen3-tts-instruct-flash only
            payload["input"]["instructions"] = str(opts["instructions"])
            if opts.get("optimize_instructions") is not None:
                payload["input"]["optimize_instructions"] = bool(opts["optimize_instructions"])
        return urllib.request.Request(
            self._dashscope_endpoint(opts),
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "mc-shorts-tts",
            },
            method="POST",
        )

    def _synth_dashscope(self, chunks: list[str], work: Path, voice: str, opts: dict[str, Any]) -> list[Path]:
        parts: list[Path] = []
        pcm_rate = int(opts.get("pcm_sample_rate") or PCM_SAMPLE_RATE)
        for i, chunk in enumerate(chunks):
            req = self.build_dashscope_request(chunk, voice, opts)
            body = self._dashscope_call(req)
            audio = self._dashscope_audio(body, req.full_url)
            parts.append(write_audio_bytes(audio, work / f"chunk{i:03d}", pcm_rate=pcm_rate))
        return parts

    def _dashscope_call(self, req: urllib.request.Request) -> bytes:
        url = req.full_url
        try:
            with urlopen_ssl(req, timeout=120) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            detail = _http_error_detail(exc)
            if exc.code in (401, 403):
                raise TTSError(
                    f"DashScope rejected the API key (HTTP {exc.code}{detail}). Check DASHSCOPE_API_KEY: keys are "
                    "per region, so an international (Singapore) key uses the default endpoint and a China (Beijing) "
                    "key needs DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/api/v1. "
                    f"Save a key with: {SETUP_CMD} --api-key <KEY> --set-default"
                ) from exc
            raise TTSError(f"DashScope API error {exc.code} at {url}{detail}") from exc
        except urllib.error.URLError as exc:
            raise TTSError(
                f"could not reach DashScope at {url}: {exc.reason} (check your internet connection or DASHSCOPE_BASE_URL)"
            ) from exc
        except OSError as exc:
            raise TTSError(f"DashScope request to {url} failed: {exc}") from exc

    def _dashscope_audio(self, body: bytes, url: str) -> bytes:
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise TTSError(f"DashScope returned a non-JSON response from {url}: {body[:200]!r}") from exc
        if not isinstance(data, dict):
            raise TTSError(f"DashScope returned an unexpected response from {url}: {str(data)[:200]}")
        if data.get("code"):
            raise TTSError(
                f"DashScope error {data.get('code')}: {data.get('message') or ''} (request_id {data.get('request_id') or '?'})"
            )
        audio = ((data.get("output") or {}).get("audio") or {}) if isinstance(data.get("output"), dict) else {}
        b64 = audio.get("data")
        if b64:
            try:
                return base64.b64decode(b64)
            except (ValueError, TypeError) as exc:
                raise TTSError("DashScope returned invalid base64 audio") from exc
        link = audio.get("url")
        if link:
            # A signed, short-lived storage URL: fetched without the API key.
            req = urllib.request.Request(str(link), headers={"User-Agent": "mc-shorts-tts"})
            try:
                with urlopen_ssl(req, timeout=120) as resp:
                    return resp.read()
            except Exception as exc:
                raise TTSError(f"could not download the DashScope audio from {link}: {exc}") from exc
        raise TTSError(f"DashScope response had no audio (output.audio.url and .data empty): {str(data)[:300]}")

    # openai-compatible -----------------------------------------------
    def build_openai_request(
        self, text: str, voice: str, speed: float, opts: dict[str, Any]
    ) -> urllib.request.Request:
        base = self._openai_base(opts)
        if not base:
            raise TTSError(
                "qwen3 openai backend needs the server URL: "
                f"export QWEN3_TTS_BASE_URL={DEFAULT_OPENAI_URL_HINT} or run: "
                f"{SETUP_CMD} --backend openai --base-url {DEFAULT_OPENAI_URL_HINT}"
            )
        payload: dict[str, Any] = {
            "input": text,
            "voice": voice,
            "response_format": "wav",
            "speed": float(speed),
            "language": self._language(opts),
        }
        model = self._model("openai", opts)
        if model:
            payload["model"] = model
        for key in ("task_type", "instructions", "ref_audio", "ref_text"):
            if opts.get(key):
                payload[key] = opts[key]
        headers = {"Content-Type": "application/json", "User-Agent": "mc-shorts-tts"}
        key = str(opts.get("qwen3_api_key") or "").strip()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return urllib.request.Request(
            build_openai_speech_url(base),
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )

    def _synth_openai(
        self, chunks: list[str], work: Path, voice: str, speed: float, opts: dict[str, Any]
    ) -> list[Path]:
        parts: list[Path] = []
        for i, chunk in enumerate(chunks):
            req = self.build_openai_request(chunk, voice, speed, opts)
            url = req.full_url
            try:
                with urlopen_ssl(req, timeout=300) as resp:
                    audio = resp.read()
            except urllib.error.HTTPError as exc:
                raise TTSError(f"Qwen3-TTS server error {exc.code} at {url}{_http_error_detail(exc)}") from exc
            except urllib.error.URLError as exc:
                raise TTSError(
                    f"could not reach the Qwen3-TTS server at {url}: {exc.reason} "
                    "(is it running? check QWEN3_TTS_BASE_URL or providers.qwen3.base_url)"
                ) from exc
            except OSError as exc:
                raise TTSError(f"Qwen3-TTS server request to {url} failed: {exc}") from exc
            parts.append(write_audio_bytes(audio, work / f"chunk{i:03d}"))
        return parts

    # local -------------------------------------------------------------
    def _model_cache(self, opts: dict[str, Any]) -> Path:
        return Path(opts.get("model_dir") or (MODELS_ROOT / "qwen3"))

    def _local_model_ref(self, opts: dict[str, Any]) -> str:
        model = self._model("local", opts) or DEFAULT_LOCAL_MODEL
        path = Path(model).expanduser()
        if path.is_dir():
            return str(path)
        if "/" not in model:
            raise TTSError(
                f"qwen3 local backend: model '{model}' is not a Hugging Face id (like {DEFAULT_LOCAL_MODEL}) "
                "or a local folder; DashScope model names only work with backend dashscope"
            )
        cache = self._model_cache(opts)
        try:
            from huggingface_hub import snapshot_download
        except ImportError:
            return model
        try:
            return str(snapshot_download(repo_id=model, cache_dir=str(cache)))
        except Exception as exc:
            raise TTSError(f"qwen3 local: could not download {model} into {cache}: {exc}") from exc

    def _synth_local(self, chunks: list[str], work: Path, voice: str, opts: dict[str, Any]) -> list[Path]:
        # Keep every Hugging Face download (the model and anything it pulls in) under engine/models/tts/qwen3/.
        os.environ.setdefault("HF_HUB_CACHE", str(self._model_cache(opts)))
        try:
            import numpy as np
            import torch
            from qwen_tts import Qwen3TTSModel
        except ImportError as exc:
            raise TTSError(
                f"the qwen3 local backend needs the qwen-tts package in engine/pyenv/. Run: {SETUP_CMD} --backend local"
            ) from exc

        model_ref = self._local_model_ref(opts)
        device = str(opts.get("device") or "auto").strip().lower()
        if device == "auto":
            if torch.cuda.is_available():
                device = "cuda:0"
            elif getattr(getattr(torch, "backends", None), "mps", None) is not None and torch.backends.mps.is_available():
                device = "mps"
            else:
                device = "cpu"
        dtype_name = str(opts.get("dtype") or ("bfloat16" if device.startswith("cuda") else "float32"))
        kwargs: dict[str, Any] = {"device_map": device, "dtype": getattr(torch, dtype_name, None) or dtype_name}
        if device.startswith("cuda") and import_available("flash_attn"):
            kwargs["attn_implementation"] = "flash_attention_2"
        try:
            model = Qwen3TTSModel.from_pretrained(model_ref, **kwargs)
        except Exception as exc:
            raise TTSError(f"qwen3 local: could not load {model_ref} on {device}: {exc}") from exc

        language = self._language(opts)
        instruct = str(opts.get("instructions") or "").strip()
        task = str(opts.get("task_type") or "").strip()
        if not task:
            low = str(self._model("local", opts)).lower()
            task = "VoiceDesign" if "voicedesign" in low else "Base" if low.rstrip("/").endswith("-base") else "CustomVoice"

        if task == "VoiceDesign" and not instruct:
            raise TTSError('qwen3 VoiceDesign models need "instructions" (a description of the voice) in providers.qwen3')
        clone_prompt = None
        if task == "Base":
            ref_audio = opts.get("ref_audio")
            if not ref_audio:
                raise TTSError('qwen3 Base (voice clone) models need "ref_audio" (and ideally "ref_text") in providers.qwen3')
            ref_text = opts.get("ref_text") or None
            clone_kwargs: dict[str, Any] = {"ref_audio": ref_audio, "ref_text": ref_text}
            if not ref_text:
                clone_kwargs["x_vector_only_mode"] = True
            if hasattr(model, "create_voice_clone_prompt"):
                clone_prompt = model.create_voice_clone_prompt(**clone_kwargs)
        speaker = self._match_speaker(model, voice) if task == "CustomVoice" else voice

        parts: list[Path] = []
        for i, chunk in enumerate(chunks):
            try:
                if task == "VoiceDesign":
                    wavs, sr = model.generate_voice_design(text=chunk, language=language, instruct=instruct)
                elif task == "Base":
                    if clone_prompt is not None:
                        wavs, sr = model.generate_voice_clone(text=chunk, language=language, voice_clone_prompt=clone_prompt)
                    else:
                        wavs, sr = model.generate_voice_clone(text=chunk, language=language, **clone_kwargs)
                else:
                    extra = {"instruct": instruct} if instruct else {}
                    wavs, sr = model.generate_custom_voice(text=chunk, language=language, speaker=speaker, **extra)
            except Exception as exc:
                raise TTSError(f"qwen3 local synthesis failed on chunk {i + 1}/{len(chunks)}: {exc}") from exc
            wav = wavs[0] if isinstance(wavs, (list, tuple)) else wavs
            if hasattr(wav, "detach"):
                wav = wav.detach().float().cpu().numpy()
            parts.append(write_pcm16_wav(work / f"chunk{i:03d}.wav", np.squeeze(np.asarray(wav, dtype=np.float32)), int(sr)))
        return parts

    @staticmethod
    def _match_speaker(model: Any, voice: str) -> str:
        """Use the model's own spelling of a speaker name ('ryan' -> 'Ryan') when it can list them."""
        try:
            supported = list(model.get_supported_speakers() or [])
        except Exception:
            return voice
        low = voice.strip().lower().replace(" ", "_")
        for name in supported:
            if str(name).lower() == low:
                return str(name)
        if supported:
            raise TTSError(f"qwen3 local: speaker '{voice}' not in this model (speakers: {', '.join(map(str, supported))})")
        return voice


def _filter_voices(voices: list[dict[str, Any]], lang: Any) -> list[dict[str, Any]]:
    if not lang:
        return voices
    want = normalize_language(lang).lower()
    raw = str(lang).strip().lower()
    standard = {x.lower() for x in LANGUAGES}
    out = []
    for v in voices:
        vl = str(v.get("language") or "").lower()
        if (not vl) or (vl.startswith("multi") and want in standard) or (want in vl) or (raw in vl):
            out.append(v)
    return out
