#!/usr/bin/env python3
"""Modular TTS engine for mc-shorts: synthesize narration, normalize to 48 kHz stereo WAV,
trim leading silence, and emit frame-accurate word timings (words.json) for edit.py.

  python3 engine/tools/tts.py speak script.txt --out voice.wav --words words.json
  python3 engine/tools/tts.py voices --provider edge
  python3 engine/tools/tts.py test --provider edge
  python3 engine/tools/tts.py setup --provider edge
  python3 engine/tools/tts.py speak script.txt --provider qwen3 --out voice.wav --words words.json

When a provider gives no word timings, `speak --words` aligns them with Whisper (if installed).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Any, Mapping

_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from tts_providers import PROVIDER_NAMES, TTSError, get_provider  # noqa: E402
from tts_providers.base import sanitize_words  # noqa: E402

DEFAULT_PROVIDER = "edge"
TEST_TEXT = "Welcome to the scene engine. Testing voice narration."
QWEN3_BACKENDS = ("dashscope", "local", "openai")
PYCMD = "python" if os.name == "nt" else "python3"
WHISPER_SETUP_CMD = f"{PYCMD} engine/tools/scene.py setup --whisper"


def user_config_path(
    env: Mapping[str, str] | None = None,
    windows: bool | None = None,
) -> Path:
    """Return the per-user tts.json path (~/.config/mc-shorts/tts.json or %APPDATA%\\mc-shorts\\tts.json)."""
    env_map = os.environ if env is None else env
    is_win = (os.name == "nt") if windows is None else windows
    if is_win:
        base = Path(env_map.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(env_map.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "mc-shorts" / "tts.json"


def save_user_config(
    *,
    provider: str | None = None,
    voice: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    set_default: bool = False,
    user_cfg_path: Path | str | None = None,
    backend: str | None = None,
    base_url: str | None = None,
    env: Mapping[str, str] | None = None,
    windows: bool | None = None,
) -> Path:
    """Update ~/.config/mc-shorts/tts.json cleanly without clobbering other provider settings."""
    path = Path(user_cfg_path) if user_cfg_path is not None else user_config_path(env=env, windows=windows)
    data = _load_json_config(path, required=False)
    prov = (provider or data.get("provider") or DEFAULT_PROVIDER).strip().lower()
    if set_default and provider:
        data["provider"] = prov

    providers_map = data.get("providers")
    if not isinstance(providers_map, dict):
        providers_map = {}
    block = dict(providers_map.get(prov) or {})

    if voice:
        block["voice_id" if prov == "elevenlabs" else "voice"] = voice
    if model:
        block["model_id" if prov == "elevenlabs" else "model"] = model
    if api_key:
        block["api_key"] = api_key
    if backend:
        block["backend"] = backend
    if base_url:
        block["base_url"] = base_url

    if block:
        providers_map[prov] = block
        data["providers"] = providers_map

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if api_key and os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return path


def _load_json_config(path: Path, required: bool = False) -> dict[str, Any]:
    if not path.exists():
        if required:
            raise TTSError(f"TTS config file not found: {path}")
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise TTSError(f"invalid JSON in TTS config {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise TTSError(f"TTS config {path} must be a JSON object")
    return data


def _apply_provider_block(target: dict[str, Any], block: dict[str, Any], provider: str) -> None:
    """Merge a provider-scoped config block into flat resolved config."""
    for key, val in block.items():
        if val is None:
            continue
        if provider == "qwen3":
            # Namespaced so a DashScope key or server URL never reaches another provider's settings.
            if key == "api_key":
                target["qwen3_api_key"] = val
            elif key == "base_url":
                target["qwen3_base_url"] = val
            elif key == "lang":
                target["language"] = val
            else:
                target[key] = val
            continue
        if key == "api_key":
            if provider == "elevenlabs":
                target["elevenlabs_api_key"] = val
            elif provider == "openai":
                target["openai_api_key"] = val
            else:
                target["api_key"] = val
        elif key == "base_url" and provider == "openai":
            target["openai_base_url"] = val
        elif key == "voice_id" and provider == "elevenlabs":
            target["voice"] = val
        elif key == "model_id" and provider == "elevenlabs":
            target["model"] = val
        else:
            target[key] = val


def _apply_config_layer(target: dict[str, Any], layer: dict[str, Any], provider: str) -> None:
    providers_map = layer.get("providers")
    if isinstance(providers_map, dict):
        prov_block = providers_map.get(provider)
        if isinstance(prov_block, dict):
            _apply_provider_block(target, prov_block, provider)
    for key, val in layer.items():
        if key == "providers" or val is None:
            continue
        target[key] = val


def resolve_config(
    cli_overrides: Mapping[str, Any] | None = None,
    config_path: Path | str | None = None,
    cwd: Path | str | None = None,
    env: Mapping[str, str] | None = None,
    user_cfg_path: Path | str | None = None,
    windows: bool | None = None,
) -> dict[str, Any]:
    """Resolve TTS config following strict precedence:

    CLI flags > project tts.json (--config or ./tts.json) > user config
    (~/.config/mc-shorts/tts.json or %APPDATA%\\mc-shorts\\tts.json) > env vars > default "edge".

    qwen3: providers.qwen3.{backend, voice, model, language, base_url, api_key}; env DASHSCOPE_API_KEY,
    DASHSCOPE_BASE_URL (dashscope backend) and QWEN3_TTS_BASE_URL (openai backend); --lang sets its language.
    """
    env_map = os.environ if env is None else env
    cli = {k: v for k, v in (cli_overrides or {}).items() if v is not None}

    u_path = Path(user_cfg_path) if user_cfg_path is not None else user_config_path(env=env_map, windows=windows)
    user_cfg = _load_json_config(u_path, required=False)

    if config_path is not None:
        proj_cfg = _load_json_config(Path(config_path), required=True)
    else:
        proj_cfg = _load_json_config(Path(cwd or Path.cwd()) / "tts.json", required=False)

    # Determine selected provider first across all precedence layers.
    provider = DEFAULT_PROVIDER
    if env_map.get("MC_SHORTS_TTS_PROVIDER"):
        provider = str(env_map["MC_SHORTS_TTS_PROVIDER"]).strip().lower()
    if user_cfg.get("provider"):
        provider = str(user_cfg["provider"]).strip().lower()
    if proj_cfg.get("provider"):
        provider = str(proj_cfg["provider"]).strip().lower()
    if cli.get("provider"):
        provider = str(cli["provider"]).strip().lower()

    cfg: dict[str, Any] = {
        "provider": provider,
        "voice": None,
        "speed": 1.0,
        "model": None,
        "rate": None,
        "pitch": None,
        "command": None,
        "audio_file": None,
        "elevenlabs_api_key": None,
        "openai_api_key": None,
        "openai_base_url": "https://api.openai.com/v1",
    }

    # Env vars layer
    if env_map.get("MC_SHORTS_TTS_VOICE"):
        cfg["voice"] = env_map["MC_SHORTS_TTS_VOICE"].strip()
    if env_map.get("MC_SHORTS_TTS_SPEED"):
        try:
            cfg["speed"] = float(env_map["MC_SHORTS_TTS_SPEED"])
        except ValueError as exc:
            raise TTSError(f"invalid MC_SHORTS_TTS_SPEED: {env_map['MC_SHORTS_TTS_SPEED']}") from exc
    if env_map.get("MC_SHORTS_TTS_MODEL"):
        cfg["model"] = env_map["MC_SHORTS_TTS_MODEL"].strip()
    if env_map.get("MC_SHORTS_TTS_COMMAND"):
        cfg["command"] = env_map["MC_SHORTS_TTS_COMMAND"]
    if env_map.get("ELEVENLABS_API_KEY"):
        cfg["elevenlabs_api_key"] = env_map["ELEVENLABS_API_KEY"].strip()
    if env_map.get("OPENAI_API_KEY"):
        cfg["openai_api_key"] = env_map["OPENAI_API_KEY"].strip()
    if env_map.get("OPENAI_TTS_BASE_URL"):
        cfg["openai_base_url"] = env_map["OPENAI_TTS_BASE_URL"].strip()
    if env_map.get("DASHSCOPE_API_KEY"):
        cfg["dashscope_api_key"] = env_map["DASHSCOPE_API_KEY"].strip()
    if env_map.get("DASHSCOPE_BASE_URL"):
        cfg["dashscope_base_url"] = env_map["DASHSCOPE_BASE_URL"].strip()
    if env_map.get("QWEN3_TTS_BASE_URL"):
        cfg["qwen3_openai_base_url"] = env_map["QWEN3_TTS_BASE_URL"].strip()

    # User config > env vars
    _apply_config_layer(cfg, user_cfg, provider)

    # Project config > user config
    _apply_config_layer(cfg, proj_cfg, provider)

    # CLI flags > project config
    for key, val in cli.items():
        if val is not None:
            cfg[key] = val
    if provider == "qwen3" and cli.get("lang"):
        cfg["language"] = cli["lang"]

    cfg["provider"] = str(cfg.get("provider") or DEFAULT_PROVIDER).strip().lower()
    cfg["speed"] = float(cfg.get("speed") if cfg.get("speed") is not None else 1.0)
    return cfg


def wav_duration(wav_path: Path) -> float:
    """Return sample-exact duration in seconds for a PCM WAV file using stdlib wave."""
    with wave.open(str(wav_path), "rb") as wf:
        rate = wf.getframerate()
        frames = wf.getnframes()
        return frames / float(rate) if rate > 0 else 0.0


def adjust_word_timings(words: list[dict[str, Any]], offset_s: float) -> list[dict[str, Any]]:
    """Shift word timestamps by -offset_s, clamped so 0.0 <= t0 <= t1."""
    shift = float(offset_s)
    adjusted: list[dict[str, Any]] = []
    for item in words:
        word = str(item.get("w", "")).strip()
        if not word:
            continue
        t0 = max(0.0, float(item.get("t0", 0.0)) - shift)
        t1 = max(t0, float(item.get("t1", t0)) - shift)
        entry = dict(item)
        entry["w"] = word
        entry["t0"] = round(t0, 4)
        entry["t1"] = round(t1, 4)
        adjusted.append(entry)
    return adjusted


def postprocess_audio(
    raw_audio: Path,
    out_wav: Path,
    trim_silence: bool = True,
    ffmpeg_bin: str = "ffmpeg",
) -> tuple[Path, float, float, float]:
    """Convert *raw_audio* to 48 kHz stereo PCM WAV and optionally trim leading silence.

    Returns (out_wav, raw_dur, final_dur, trimmed_s).
    """
    if not shutil.which(ffmpeg_bin):
        raise TTSError("ffmpeg not found on PATH; install ffmpeg before running tts.py")

    raw_audio = Path(raw_audio)
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="mc-shorts-tts-pp-") as tmpdir:
        raw_48k = Path(tmpdir) / "raw_48k.wav"
        subprocess.run(
            [
                ffmpeg_bin,
                "-v",
                "error",
                "-y",
                "-i",
                str(raw_audio),
                "-ac",
                "2",
                "-ar",
                "48000",
                "-c:a",
                "pcm_s16le",
                str(raw_48k),
            ],
            check=True,
        )
        raw_dur = wav_duration(raw_48k)

        if trim_silence:
            subprocess.run(
                [
                    ffmpeg_bin,
                    "-v",
                    "error",
                    "-y",
                    "-i",
                    str(raw_48k),
                    "-af",
                    "silenceremove=start_periods=1:start_threshold=-45dB",
                    "-ac",
                    "2",
                    "-ar",
                    "48000",
                    "-c:a",
                    "pcm_s16le",
                    str(out_wav),
                ],
                check=True,
            )
            final_dur = wav_duration(out_wav)
            if final_dur <= 0.0 and raw_dur > 0.0:
                shutil.copyfile(raw_48k, out_wav)
                final_dur = raw_dur
            trimmed_s = max(0.0, raw_dur - final_dur)
        else:
            shutil.copyfile(raw_48k, out_wav)
            final_dur = raw_dur
            trimmed_s = 0.0

    return out_wav, raw_dur, final_dur, trimmed_s


def align_words_with_whisper(
    voice_wav: Path,
    script_text: str | None = None,
) -> tuple[list[dict[str, Any]] | None, str]:
    """Word timings for *voice_wav* from edit.py's Whisper (whisper.cpp, faster-whisper or pywhispercpp),
    respelled from *script_text* when given. Returns (words or None, note explaining a None)."""
    try:
        import edit  # lazy: only needed when a provider gives no word timings
    except (Exception, SystemExit) as exc:
        return None, f"could not load edit.py for Whisper alignment ({exc})"
    with tempfile.TemporaryDirectory(prefix="mc-shorts-tts-whisper-") as tmpdir:
        try:
            raw = edit.whisper_words(Path(voice_wav), tmpdir)
        except SystemExit:
            return None, f"no Whisper installed to align them; run: {WHISPER_SETUP_CMD}"
        except Exception as exc:
            return None, f"Whisper alignment failed ({exc}); edit.py will retry it"
    raw = list(raw or [])
    if raw and script_text and script_text.strip():
        try:
            raw = edit.fix_spelling(raw, script_text)
        except Exception:
            pass
    words = sanitize_words(raw)
    if not words:
        return None, "Whisper heard no words in the audio"
    return words, ""


def synthesize_speech(
    text: str,
    out_wav: Path,
    words_out: Path | None = None,
    trim_silence: bool = True,
    cfg: dict[str, Any] | None = None,
    align_words: bool = False,
    script_text: str | None = None,
) -> dict[str, Any]:
    """Run provider synthesis + broadcast 48 kHz stereo post-processing + timing shift.

    With *align_words* and *words_out*, a provider without word timings gets them from Whisper
    (aligned on the final, trimmed audio; respelled from *script_text*, default *text*).
    """
    config = dict(cfg or resolve_config())
    provider_name = config["provider"]
    provider = get_provider(provider_name)

    out_wav = Path(out_wav)
    opts = {k: v for k, v in config.items() if k not in {"provider", "voice", "speed"}}

    with tempfile.TemporaryDirectory(prefix="mc-shorts-tts-synth-") as tmpdir:
        synth_wav = Path(tmpdir) / "provider_out.wav"
        result = provider.synthesize(
            text=text,
            out_wav=synth_wav,
            voice=config.get("voice"),
            speed=float(config.get("speed", 1.0)),
            **opts,
        )
        final_wav, raw_dur, final_dur, trimmed_s = postprocess_audio(
            result.audio_path,
            out_wav,
            trim_silence=trim_silence,
        )

    words: list[dict[str, Any]] | None = None
    words_source: str | None = None
    words_note = ""
    if result.words:
        words = adjust_word_timings(sanitize_words(result.words), trimmed_s) or None
        words_source = "provider" if words else None
    if words is None and align_words and words_out is not None:
        if script_text is None and provider_name != "file":
            script_text = text
        words, words_note = align_words_with_whisper(final_wav, script_text)
        words_source = "whisper" if words else None
    if words_out is not None:
        words_path = Path(words_out)
        if words:
            words_path.parent.mkdir(parents=True, exist_ok=True)
            words_path.write_text(json.dumps(words, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        else:
            words_path.unlink(missing_ok=True)

    return {
        "provider": provider_name,
        "out_wav": final_wav,
        "words_path": Path(words_out) if (words_out is not None and words) else None,
        "words": words,
        "words_source": words_source,
        "words_note": words_note,
        "raw_duration": raw_dur,
        "duration": final_dur,
        "trimmed_s": trimmed_s,
    }


def doctor_info(config_path: Path | str | None = None) -> tuple[bool, str, str]:
    """Offline status check for scene.py doctor: returns (ok, summary, fix_hint)."""
    try:
        cfg = resolve_config(config_path=config_path)
        provider = get_provider(cfg["provider"])
        return provider.check_status(cfg)
    except TTSError as exc:
        return (False, f"tts: {exc}", "check tts.json or run python3 engine/tools/tts.py setup --provider edge")
    except Exception as exc:
        return (False, f"tts: error ({exc})", "run python3 engine/tools/tts.py setup --provider edge")


def summarize_script_timings(script_text: str, words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Map each non-empty line of *script_text* to its start/end seconds and 20-tps ticks from *words*."""
    lines = [ln.strip() for ln in script_text.splitlines() if ln.strip()]
    if not lines or not words:
        return []

    def _toks(s: str) -> list[str]:
        return [t for t in re.findall(r"[a-z0-9]+", s.lower()) if t]

    word_norms = [_toks(str(w.get("w", ""))) for w in words]
    # Flatten word indices -> token pairs only when needed; most words are 1 token.
    flat_tokens: list[tuple[str, int]] = []
    for wi, toks in enumerate(word_norms):
        if toks:
            for tok in toks:
                flat_tokens.append((tok, wi))
        else:
            flat_tokens.append(("", wi))

    out: list[dict[str, Any]] = []
    pos = 0
    n_tok = len(flat_tokens)
    for idx, line in enumerate(lines, 1):
        ltoks = _toks(line)
        if not ltoks:
            continue
        first_wi: int | None = None
        last_wi: int | None = None
        for lt in ltoks:
            # Look ahead slightly (up to 6 tokens) in case TTS split or merged a word/number.
            matched_pos = None
            for probe in range(pos, min(n_tok, pos + 6)):
                if flat_tokens[probe][0] == lt:
                    matched_pos = probe
                    break
            if matched_pos is not None:
                wi = flat_tokens[matched_pos][1]
                if first_wi is None:
                    first_wi = wi
                last_wi = wi
                pos = matched_pos + 1
            elif pos < n_tok:
                wi = flat_tokens[pos][1]
                if first_wi is None:
                    first_wi = wi
                last_wi = wi
                pos += 1
        if first_wi is None or last_wi is None:
            continue
        t0 = float(words[first_wi]["t0"])
        t1 = float(words[last_wi]["t1"])
        dur = max(0.0, t1 - t0)
        out.append({
            "line": idx,
            "t0": round(t0, 2),
            "t1": round(t1, 2),
            "dur": round(dur, 2),
            "ticks": max(1, round(dur * 20)),
            "text": line,
        })
    return out


def _cmd_speak(args: argparse.Namespace) -> int:
    cli_overrides = {
        "provider": args.provider,
        "voice": args.voice,
        "speed": args.speed,
        "rate": args.rate,
        "pitch": args.pitch,
        "model": args.model,
        "command": args.command,
        "audio_file": args.input_file,
        "lang": args.lang,
        "backend": args.backend,
    }
    cfg = resolve_config(cli_overrides=cli_overrides, config_path=args.config)
    _require_qwen3_for_backend(cfg, args.backend)
    provider_name = cfg["provider"]

    is_script_file = False
    if provider_name == "file":
        raw_input = args.input_file or args.input or cfg.get("audio_file")
        if not raw_input:
            raise TTSError("file provider requires an audio path (<input>, --in, or 'audio_file' in tts.json)")
        cfg["audio_file"] = raw_input
        text = str(raw_input)
    else:
        if not args.input:
            raise TTSError("speak requires <input> (path to script file, or raw text with --text)")
        if args.text:
            text = args.input
        else:
            in_path = Path(args.input)
            if not in_path.is_file():
                raise TTSError(f"script file not found: {in_path} (pass --text to synthesize a literal string)")
            text = in_path.read_text(encoding="utf-8").strip()
            is_script_file = True
        if not text:
            raise TTSError("input text is empty")

    info = synthesize_speech(
        text=text,
        out_wav=Path(args.out),
        words_out=Path(args.words) if args.words else None,
        trim_silence=not args.no_trim,
        cfg=cfg,
        align_words=True,
        script_text=text if provider_name != "file" else None,
    )

    msg = f"wrote {info['out_wav']} ({info['duration']:.2f}s, provider={info['provider']}, trimmed={info['trimmed_s']:.3f}s)"
    if info["words_path"] is not None:
        msg += f", words={info['words_path']} ({len(info['words'])} words)"
    elif args.words:
        note = info.get("words_note") or f"edit.py will need Whisper: {WHISPER_SETUP_CMD}"
        msg += f" [note: provider '{info['provider']}' did not emit word timings; {note}]"
    print(msg)
    if info["words_path"] is not None:
        print("words: aligned with Whisper" if info.get("words_source") == "whisper" else "words: from provider")
    if is_script_file and info["words"] and "\n" in text:
        for row in summarize_script_timings(text, info["words"]):
            preview = row["text"] if len(row["text"]) <= 72 else row["text"][:69] + "..."
            print(f"  L{row['line']:02d} [{row['t0']:5.2f}-{row['t1']:5.2f}s | {row['dur']:4.2f}s | {row['ticks']:3d}t] {preview}")
    return 0


def _cmd_voices(args: argparse.Namespace) -> int:
    cfg = resolve_config(cli_overrides={"provider": args.provider, "backend": args.backend}, config_path=args.config)
    _require_qwen3_for_backend(cfg, args.backend)
    provider = get_provider(cfg["provider"])
    opts = dict(cfg)
    opts["lang"] = args.lang  # the filter comes from --lang only (avoids a duplicate "lang" from tts.json)
    voices = provider.list_voices(**opts)
    if not voices:
        print(f"No built-in voice catalog for provider '{provider.name}'.")
        return 0
    for v in voices:
        vid = v.get("id", "")
        name = v.get("name", "")
        lang = v.get("language", "")
        gender = v.get("gender", "")
        meta = ", ".join(x for x in (lang, gender) if x)
        suffix = f" ({meta})" if meta else ""
        desc = f" — {name}" if name and name != vid else ""
        print(f"{vid}{desc}{suffix}")
    return 0


def _cmd_test(args: argparse.Namespace) -> int:
    cli_overrides = {
        "provider": args.provider,
        "voice": args.voice,
        "speed": args.speed,
        "rate": args.rate,
        "pitch": args.pitch,
        "model": args.model,
        "lang": args.lang,
        "backend": args.backend,
    }
    cfg = resolve_config(cli_overrides=cli_overrides, config_path=args.config)
    _require_qwen3_for_backend(cfg, args.backend)
    if args.out:
        info = synthesize_speech(text=TEST_TEXT, out_wav=Path(args.out), trim_silence=not args.no_trim, cfg=cfg)
        print(
            f"test OK: {info['out_wav']} ({info['duration']:.2f}s, provider={info['provider']}, "
            f"trimmed={info['trimmed_s']:.3f}s, words={len(info['words'] or [])})"
        )
        return 0

    with tempfile.TemporaryDirectory(prefix="mc-shorts-tts-test-") as tmpdir:
        out_path = Path(tmpdir) / "test_voice.wav"
        info = synthesize_speech(text=TEST_TEXT, out_wav=out_path, trim_silence=not args.no_trim, cfg=cfg)
        print(
            f"test OK: provider={info['provider']}, duration={info['duration']:.2f}s, "
            f"trimmed={info['trimmed_s']:.3f}s, words={len(info['words'] or [])}"
        )
    return 0


def _cmd_setup(args: argparse.Namespace) -> int:
    cli_overrides: dict[str, Any] = {
        "provider": args.provider,
        "voice": args.voice,
        "model": args.model,
        "backend": args.backend,
    }
    cfg = resolve_config(
        cli_overrides=cli_overrides,
        config_path=args.config,
    )
    _require_qwen3_for_backend(cfg, args.backend)
    base_url = (args.base_url or "").strip() or None
    if base_url:
        if cfg["provider"] == "qwen3":
            cfg["qwen3_base_url"] = base_url
        elif cfg["provider"] == "openai":
            cfg["openai_base_url"] = base_url
        else:
            raise TTSError("--base-url only applies to --provider openai or --provider qwen3")
    if args.api_key:
        if cfg["provider"] == "elevenlabs":
            cfg["elevenlabs_api_key"] = args.api_key.strip()
        elif cfg["provider"] == "openai":
            cfg["openai_api_key"] = args.api_key.strip()
        elif cfg["provider"] == "qwen3":
            cfg["qwen3_api_key"] = args.api_key.strip()
        else:
            cfg["api_key"] = args.api_key.strip()

    provider = get_provider(cfg["provider"])
    provider.setup(**cfg)

    if args.set_default or args.api_key or args.backend or base_url:
        saved_path = save_user_config(
            provider=cfg["provider"],
            voice=args.voice,
            model=args.model,
            api_key=args.api_key.strip() if args.api_key else None,
            set_default=bool(args.set_default),
            backend=args.backend,
            base_url=base_url,
        )
        print(f"saved TTS config: {saved_path}")

    ok, summary, hint = provider.check_status(cfg)
    if ok:
        print(f"setup OK: {summary}")
        return 0
    print(f"setup note: {summary}" + (f" ({hint})" if hint else ""))
    return 0


def _require_qwen3_for_backend(cfg: Mapping[str, Any], backend: str | None) -> None:
    if backend and cfg.get("provider") != "qwen3":
        raise TTSError(f"--backend only applies to --provider qwen3 (provider is '{cfg.get('provider')}')")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="mc-shorts pluggable TTS engine (broadcast 48 kHz stereo WAV + word timings)"
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("speak", help="synthesize script/text or normalize an audio file")
    sp.add_argument("input", nargs="?", help="script file path, raw text (--text), or audio file (file provider)")
    sp.add_argument("--in", dest="input_file", help="input audio file path (alternative to positional input for file provider)")
    sp.add_argument("--out", required=True, help="output 48 kHz stereo WAV path (e.g. voice.wav)")
    sp.add_argument("--words", help="optional output words.json path")
    sp.add_argument("--provider", choices=PROVIDER_NAMES, help="TTS provider")
    sp.add_argument("--voice", help="provider voice name or ID")
    sp.add_argument("--speed", type=float, help="speaking speed multiplier (e.g. 1.0, 1.15)")
    sp.add_argument("--rate", help="explicit Edge TTS rate string (e.g. +15%%)")
    sp.add_argument("--pitch", help="explicit Edge TTS pitch string (e.g. +0Hz)")
    sp.add_argument("--model", help="provider model ID (elevenlabs/openai/qwen3)")
    sp.add_argument("--command", help="command template for custom provider")
    sp.add_argument("--lang", help="language (kokoro: en-us; qwen3: English or en)")
    sp.add_argument("--backend", choices=QWEN3_BACKENDS, help="qwen3 backend: dashscope (API, default), local, openai (server)")
    sp.add_argument("--config", help="path to tts.json config file")
    sp.add_argument("--text", action="store_true", help="treat <input> as literal text instead of a file path")
    sp.add_argument("--no-trim", action="store_true", help="keep leading silence instead of trimming at -45dB")

    vp = sub.add_parser("voices", help="list available voices for a provider")
    vp.add_argument("--provider", choices=PROVIDER_NAMES, help="TTS provider")
    vp.add_argument("--lang", help="filter voices by language/locale prefix")
    vp.add_argument("--backend", choices=QWEN3_BACKENDS, help="qwen3 backend whose voices to list")
    vp.add_argument("--config", help="path to tts.json config file")

    tp = sub.add_parser("test", help="run a quick synthesis + post-processing smoke test")
    tp.add_argument("--provider", choices=PROVIDER_NAMES, help="TTS provider")
    tp.add_argument("--out", help="optional path to keep generated test WAV")
    tp.add_argument("--voice", help="provider voice name or ID")
    tp.add_argument("--speed", type=float, help="speaking speed multiplier")
    tp.add_argument("--rate", help="explicit Edge TTS rate string")
    tp.add_argument("--pitch", help="explicit Edge TTS pitch string")
    tp.add_argument("--model", help="provider model ID")
    tp.add_argument("--lang", help="language (kokoro: en-us; qwen3: English or en)")
    tp.add_argument("--backend", choices=QWEN3_BACKENDS, help="qwen3 backend: dashscope (API, default), local, openai (server)")
    tp.add_argument("--config", help="path to tts.json config file")
    tp.add_argument("--no-trim", action="store_true", help="skip leading silence trim")

    stp = sub.add_parser("setup", help="install provider Python deps into engine/pyenv/, verify API keys, and optionally save default config")
    stp.add_argument("--provider", choices=PROVIDER_NAMES, help="TTS provider to set up (default: edge)")
    stp.add_argument("--voice", help="optional voice name or ID to pre-download or save as default")
    stp.add_argument("--model", help="optional model ID to save in user tts.json (e.g. eleven_multilingual_v2)")
    stp.add_argument("--api-key", help="optional API key to verify and save in user tts.json (elevenlabs/openai/qwen3)")
    stp.add_argument("--backend", choices=QWEN3_BACKENDS, help="qwen3 backend to set up and save: dashscope (default), local (installs qwen-tts + PyTorch), openai")
    stp.add_argument("--base-url", help="server URL to save (qwen3 openai backend, a DashScope region endpoint, or openai)")
    stp.add_argument("--set-default", action="store_true", help="set this provider as the default in ~/.config/mc-shorts/tts.json")
    stp.add_argument("--config", help="path to tts.json config file")

    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    handlers = {
        "speak": _cmd_speak,
        "voices": _cmd_voices,
        "test": _cmd_test,
        "setup": _cmd_setup,
    }
    try:
        return handlers[args.cmd](args)
    except TTSError as exc:
        print(f"tts error: {exc}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(f"tts error: command failed (exit {exc.returncode})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _pyenv

    _pyenv.reexec()
    sys.exit(main())
