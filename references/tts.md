# Text-to-Speech (TTS) Engine (`engine/tools/tts.py`)

`tts.py` generates broadcast-ready voiceovers (`48 kHz` stereo PCM WAV with leading silence trimmed at `-45 dB`) and frame-accurate `words.json` timings for `edit.py`.

Default provider is **`edge`** (Microsoft Edge neural voices via `edge-tts`): zero API key, free, cross-platform, and emits `words.json` directly without needing Whisper.

---

## Quick Start

```bash
# 1. Install the default provider into engine/pyenv/ (one-time)
python3 engine/tools/tts.py setup --provider edge

# 2. Generate voice.wav + words.json from script.txt
python3 engine/tools/tts.py speak script.txt --out voice.wav --words words.json

# 3. Smoke-test any provider
python3 engine/tools/tts.py test --provider edge
```

On Windows, use `python` instead of `python3`.

---

## Providers (8 Built-In)

| Provider | Type | API Key? | Word Timings? | Setup Command |
|---|---|---|---|---|
| `edge` (default) | Cloud (free) | No | Yes (`WordBoundary`) | `python3 engine/tools/tts.py setup --provider edge` |
| `kokoro` | Local neural | No | Whisper-aligned (see below) | `python3 engine/tools/tts.py setup --provider kokoro` |
| `piper` | Local ultra-light | No | Whisper-aligned (see below) | `python3 engine/tools/tts.py setup --provider piper` |
| `elevenlabs` | Cloud premium | `ELEVENLABS_API_KEY` | Yes (`/with-timestamps`) | `python3 engine/tools/tts.py setup --provider elevenlabs --api-key <KEY> --set-default` |
| `openai` | Cloud or local API | `OPENAI_API_KEY` (optional for local) | Whisper-aligned (see below) | None (stdlib `urllib.request`) |
| `qwen3` | Cloud API, local model, or server | `DASHSCOPE_API_KEY` (cloud only) | Whisper-aligned (see below) | `python3 engine/tools/tts.py setup --provider qwen3 --api-key <KEY> --set-default` |
| `custom` | Any shell CLI | No | Optional (`{words_file}`), else Whisper | None |
| `file` | Your own WAV/MP3 | No | Whisper-aligned | None |

### Provider Notes

- **`edge`**: Default voice `en-US-AndrewNeural` (or try `en-US-ChristopherNeural`, `en-US-GuyNeural`, `en-US-AriaNeural`). Supports `--speed` (e.g. `1.1`), `--rate` (e.g. `+15%`), and `--pitch` (e.g. `+0Hz`).
- **`kokoro`**: Uses `kokoro-onnx` and auto-downloads `kokoro-v1.0.onnx` + `voices-v1.0.bin` into `engine/models/tts/kokoro/`. Default voice `af_heart` (also `am_adam`, `am_michael`, `am_fenrir`).
- **`piper`**: Uses `piper-tts` and auto-downloads `<voice>.onnx` + `.onnx.json` into `engine/models/tts/piper/`. Default voice `en_US-lessac-medium`.
- **`elevenlabs`**: Uses `ELEVENLABS_API_KEY` (env var or `tts.json`). Run `python3 engine/tools/tts.py setup --provider elevenlabs --api-key <KEY> --set-default` to verify the key and save it as your default in `~/.config/mc-shorts/tts.json` (with `0600` permissions on Linux/macOS). Calls `/v1/text-to-speech/{voice_id}/with-timestamps` by default so `words.json` is generated from character alignments. Accepts either a voice ID (`JBFqnCBsd6RMkjVDRZzb`) or a voice name (`George`, `Adam`, `Josh`, `Sarah`, `Rachel`, or any voice name in your account); `speed` is clamped to ElevenLabs' `[0.7, 1.2]` range.
- **`openai`**: Works with `https://api.openai.com/v1` and any OpenAI-compatible local server (Kokoro-FastAPI, Speaches, Orpheus, LocalAI) via `OPENAI_TTS_BASE_URL` (trailing `/v1` optional; `OPENAI_API_KEY` optional for local servers).
- **`qwen3`** (Qwen3-TTS): three backends, picked with `--backend` or `"backend"` in `providers.qwen3`:
  - `dashscope` (default): Alibaba Cloud Model Studio API, model `qwen3-tts-flash`, no install. Needs `DASHSCOPE_API_KEY`. Keys are per region: the default endpoint is international (Singapore); a China (Beijing) key also needs `DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/api/v1` (or `cn`). Scripts over the 600-character request limit are split on sentences and joined back losslessly.
    `python3 engine/tools/tts.py setup --provider qwen3 --api-key <KEY> --set-default`
    `python3 engine/tools/tts.py speak script.txt --provider qwen3 --out voice.wav --words words.json`
  - `local`: the open-source `Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice` model (or `--model Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice`) through the `qwen-tts` package. Heavy: installs PyTorch into `engine/pyenv/` and caches the model in `engine/models/tts/qwen3/`; an NVIDIA GPU is strongly recommended (CPU and Apple Silicon are slow).
    `python3 engine/tools/tts.py setup --provider qwen3 --backend local --set-default`
    `python3 engine/tools/tts.py speak script.txt --provider qwen3 --backend local --out voice.wav --words words.json`
  - `openai`: any OpenAI-compatible `/v1/audio/speech` server running Qwen3-TTS (e.g. vLLM-Omni: `vllm serve Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice --omni --port 8091`). URL from `QWEN3_TTS_BASE_URL` or `base_url`; API key optional.
    `python3 engine/tools/tts.py setup --provider qwen3 --backend openai --base-url http://localhost:8091/v1 --set-default`
  - English narration voices: default `Ryan` (energetic male; all backends). Cloud: also `Jennifer` (American English female), `Aiden` (American English male), `Ethan`, `Cherry`, `Neil` (news anchor). Local/server: `Ryan` or `Aiden`. List them with `python3 engine/tools/tts.py voices --provider qwen3 [--backend local]`. `--lang` takes `English` or `en` (default English).
- **`custom`**: Runs a command template using `{text_file}`, `{text}`, `{out_file}`, `{voice}`, `{speed}`, and `{words_file}`.
- **`file`**: Validates and normalizes a user-recorded WAV/MP3 (`tts.py speak recording.mp3 --provider file --out voice.wav`).

---

## CLI Reference

```bash
# Synthesize from script file
python3 engine/tools/tts.py speak script.txt --out voice.wav --words words.json

# Synthesize from literal string
python3 engine/tools/tts.py speak "Did you know creepers fear cats?" --text --out voice.wav

# Normalize a user-recorded audio file
python3 engine/tools/tts.py speak my_voice.mp3 --provider file --out voice.wav

# List voices for a provider
python3 engine/tools/tts.py voices --provider edge --lang en

# Test provider output
python3 engine/tools/tts.py test --provider kokoro --out test.wav
```

Flags for `speak`:
- `--out <path>`: Output `48 kHz` stereo PCM WAV path (required).
- `--words <path>`: Output UTF-8 `words.json` path (`[{"w": "word", "t0": 0.12, "t1": 0.45}]`).
- `--provider <name>`: `edge | kokoro | piper | elevenlabs | openai | qwen3 | custom | file`.
- `--backend <name>`: qwen3 only: `dashscope` (default) | `local` | `openai` (also on `test`, `voices`, `setup`).
- `--voice <id>`, `--speed <float>`, `--rate <str>`, `--pitch <str>`, `--model <id>`, `--command <tpl>`, `--lang <code>`.
- `--config <tts.json>`: Explicit config file path.
- `--text`: Treat `<input>` as raw text rather than a file path.
- `--no-trim`: Skip leading silence trimming (`silenceremove`).

---

## Configuration Precedence

`tts.py` resolves settings in strict order (highest wins):

1. **CLI flags** (`--provider`, `--voice`, `--speed`, etc.)
2. **Project config** (`--config <path>` or `./tts.json`)
3. **User config**:
   - Linux/macOS: `~/.config/mc-shorts/tts.json`
   - Windows: `%APPDATA%\mc-shorts\tts.json`
4. **Environment variables**:
   - `MC_SHORTS_TTS_PROVIDER`, `MC_SHORTS_TTS_VOICE`, `MC_SHORTS_TTS_SPEED`, `MC_SHORTS_TTS_MODEL`, `MC_SHORTS_TTS_COMMAND`
   - `ELEVENLABS_API_KEY`, `OPENAI_API_KEY`, `OPENAI_TTS_BASE_URL`
   - `DASHSCOPE_API_KEY`, `DASHSCOPE_BASE_URL` (qwen3 cloud), `QWEN3_TTS_BASE_URL` (qwen3 `openai` backend)
5. **Default**: `"edge"`

Copy `tts.example.json` to `tts.json` (project) or `~/.config/mc-shorts/tts.json` (user) to customize defaults. Keep API keys in environment variables rather than committing them to git.

---

## Broadcast Post-Processing & Timing Alignment

Every provider's audio runs through the same normalization pipeline:
1. Convert to `48 kHz` stereo 16-bit PCM (`raw_48k.wav`) and measure exact duration via `wave`.
2. Trim leading silence with `ffmpeg -af silenceremove=start_periods=1:start_threshold=-45dB` (unless `--no-trim`).
3. Measure final duration via `wave` and compute `trimmed_s = max(0.0, raw_dur - final_dur)`.
4. Shift all `words.json` timestamps by `-trimmed_s` (clamped `0.0 <= t0 <= t1`) so frame-0 narration and `edit.py` captions stay locked together.

---

## Word Timings Are Always Made When Possible

`speak --words words.json` always tries to write `words.json` and print the per-line summary (`L01 [t0-t1s | dur | ticks]`) used to size scene plans:

- Providers with native timings (`edge`, `elevenlabs`, `custom` with `{words_file}`) are used as-is; the output says `words: from provider`.
- All others (`kokoro`, `piper`, `openai`, `qwen3`, `file`) are aligned automatically with Whisper on the final trimmed audio, respelled from the script; the output says `words: aligned with Whisper`.
- If no Whisper is installed, `voice.wav` is still written and the note names the fix: `python3 engine/tools/scene.py setup --whisper` (`python` on Windows).
