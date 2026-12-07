# mc-shorts: Cross-Platform Minecraft Shorts Generator

https://github.com/user-attachments/assets/af773bf8-a413-4a3f-98cf-fd87c382a2e7

An end-to-end AI skill that makes finished Minecraft explainer Shorts (`1080x1920`, 30 fps) on **Linux, macOS, and Windows**: topic research, in-game fact-checking, script writing, zero-key AI narration with word timestamps, **real Minecraft filming** (sets, acting player, mobs, props, cameras), and automated video editing (Minecraft-font captions, whip pans, real HUD, game audio).

Works with **any AI coding agent** — Claude Code, Gemini CLI, Antigravity, Cursor, Codex, GitHub Copilot, or any custom agent.

---

## TL;DR 2-Step Quickstart

### macOS & Linux
```bash
git clone https://github.com/MCGlitch1001/ai-mc-shorts.git
cd ai-mc-shorts && ./setup.sh
```

### Windows (PowerShell)
```powershell
winget install Python.Python.3.12 Gyan.FFmpeg
git clone https://github.com/MCGlitch1001/ai-mc-shorts.git
cd ai-mc-shorts; .\setup.ps1
```

The installer will ask which AI agent(s) you want to install into (or pass `--targets claude,gemini` / `--all` to skip the prompt).

Then open your AI agent and say:
> **"Make me a Minecraft Short about ..."** (or `/mc-shorts`)

---

## Works With Any AI

`install.py` installs `mc-shorts` into your agent's skill directory (via symlink by default, with automatic copy fallback on Windows) and runs `scene.py setup` + `scene.py doctor`.

| AI Agent | Install Command | Skill Directory |
|---|---|---|
| **Universal** | `python3 install.py --targets universal` | `~/.agents/skills/mc-shorts` |
| **Antigravity** | `python3 install.py --targets antigravity` | `~/.gemini/config/skills/mc-shorts` |
| **Claude Code** | `python3 install.py --targets claude` | `~/.claude/skills/mc-shorts` |
| **Gemini CLI** | `python3 install.py --targets gemini` | `~/.gemini/skills/mc-shorts` |
| **Cursor** | `python3 install.py --targets cursor` | `~/.cursor/skills/mc-shorts` |
| **Codex** | `python3 install.py --targets codex` | `~/.codex/skills/mc-shorts` |
| **GitHub Copilot** | `python3 install.py --targets copilot --project-dir /path/to/repo` | `<project>/.github/skills/mc-shorts` |
| **All Standard Agents** | `python3 install.py --all` | All of the above |
| **Custom Directory** | `python3 install.py --targets custom --custom-dir /path/to/skills` | `/path/to/skills/mc-shorts` |

Useful installer flags:
- `--mode copy` — copy files instead of symlinking (excludes heavy `engine/pyenv`, `engine/run`, `engine/jdk`, `engine/models`).
- `--skip-setup` — only link/copy the skill files without running `scene.py setup`.
- `--dry-run` — preview what would be installed or removed.
- `--uninstall` — remove `mc-shorts` from the selected targets.

---

## Minecraft Note (No Paid Launcher or Login Needed)

- **No bought Minecraft account or external launcher is required.** On the first scene run, Fabric Loom automatically downloads an offline Minecraft Java Edition sandbox (~1 GB) into `engine/`.
- If you already have Minecraft installed (vanilla, PrismLauncher, MultiMC, Flatpak, or TLauncher) and want to pull assets or worlds from it, `edit.py` automatically checks standard & third-party launcher paths, or you can pass `--mc-dir /path/to/.minecraft` (or set `MC_DIR`).
- While filming, a Minecraft window opens (or runs inside `xvfb-run` with `--headless`) and acts by itself. Leave it alone until it finishes.

---

## Voice & TTS Guide

`engine/tools/tts.py` supports **7 built-in TTS providers**, normalizes audio to 48 kHz stereo WAV, trims leading silence, and emits frame-accurate `words.json` timestamps.

| Provider | Type | API Key? | Word Timings | 1-Line Setup |
|---|---|---|---|---|
| **`edge`** *(default)* | Cloud (Microsoft Edge) | **No (Free)** | Native | `python3 engine/tools/tts.py setup --provider edge` |
| **`kokoro`** | Local neural | **No (Offline)** | Whisper fallback | `python3 engine/tools/tts.py setup --provider kokoro` |
| **`piper`** | Ultra-light local | **No (Offline)** | Whisper fallback | `python3 engine/tools/tts.py setup --provider piper` |
| **`elevenlabs`** | Cloud | `ELEVENLABS_API_KEY` | Native | `python3 engine/tools/tts.py setup --provider elevenlabs --api-key <KEY> --set-default` |
| **`openai`** | Cloud / OpenAI-compatible | `OPENAI_API_KEY` | Whisper fallback | `python3 engine/tools/tts.py setup --provider openai` |
| **`custom`** | Any shell command | Optional | Optional `{words_file}` | Set `"command"` in `tts.json` or `MC_SHORTS_TTS_COMMAND` |
| **`file`** | Bring your own WAV/MP3 | No | Whisper fallback | `python3 engine/tools/tts.py speak my_voice.wav --provider file --out voice.wav` |

### Configuration (`tts.json`)
Copy `tts.example.json` to `tts.json` in your project folder (or `~/.config/mc-shorts/tts.json` on Linux/macOS, `%APPDATA%\mc-shorts\tts.json` on Windows):

```json
{
  "provider": "edge",
  "speed": 1.0,
  "providers": {
    "edge": { "voice": "en-US-AndrewNeural" },
    "kokoro": { "voice": "af_heart", "lang": "en-us" },
    "piper": { "voice": "en_US-lessac-medium" }
  }
}
```

Precedence order: **CLI flags > project `tts.json` > user `tts.json` > environment variables > default (`edge`)**.

---

## Linux & Headless Server Guide

Linux is a first-class supported platform, both on desktop (X11/Wayland) and on headless SSH/VPS servers.

### Distro Prerequisites
- **Debian / Ubuntu:** `sudo apt-get update && sudo apt-get install -y ffmpeg xvfb`
- **Arch Linux:** `sudo pacman -S --needed ffmpeg xorg-server-xvfb`
- **Fedora:** `sudo dnf install -y ffmpeg xorg-x11-server-Xvfb`
- **openSUSE:** `sudo zypper install -y ffmpeg xvfb-run`
- **Nix:** `nix-env -iA nixpkgs.ffmpeg nixpkgs.xvfb-run`

### Headless & Wayland Notes
- **Headless / SSH:** Pass `--headless` to `scene.py start` or `scene.py run` (or set `SCENE_HEADLESS=1`). On Linux, `scene.py` automatically wraps Gradle/Minecraft in `xvfb-run`, unsets `WAYLAND_DISPLAY`, and enables `LIBGL_ALWAYS_SOFTWARE=1` + `SCENE_ENCODER=libopenh264` when headless or when no hardware GPU (`/dev/dri/renderD*` or `/dev/dri/card*`) is detected. (On macOS/Windows, Minecraft always opens a desktop window.)
- **Wayland:** Works out of the box; if you run into GLFW window issues, use `--headless` to force Xvfb X11.

---

## Troubleshooting / FAQ

- **Run `doctor` first:**
  ```bash
  python3 engine/tools/scene.py doctor
  ```
  It checks Python, Java 25, Flashback, `ffmpeg`/`ffprobe`, `xvfb-run` (Linux), GPU/OpenGL, Whisper, `engine/pyenv/`, TTS config, shaders, and disk space, and prints exact fix commands.
- **Missing `ffmpeg`:** Install via `brew install ffmpeg` (macOS), `winget install Gyan.FFmpeg` (Windows, then open a new terminal), or your Linux package manager above.
- **Disk space & first-run time:** Keep at least **5 GB** free. The first run downloads ~1 GB (private Java 25, Fabric, Flashback, and the offline Minecraft sandbox) and takes a few minutes.
- **Switching voices:** List available voices with `python3 engine/tools/tts.py voices --provider edge` (or `kokoro` / `piper`) and pass `--voice <id>` or set it in `tts.json`.
- **Custom player skins:** Pass a skin PNG path and arm style (`wide` or `slim`) in your scene plan (`"skin"` field), or ask your AI agent to use your skin.

---

## What's Inside

| Folder / File | What it is |
|---|---|
| `SKILL.md`, `references/` | End-to-end Shorts workflow: topics, in-game fact checks, scripts, shots, plans, TTS, editing, and QA review |
| `engine/` | The Scene Engine: Fabric mod that stages, acts, and records scenes from a plan file, plus `tools/scene.py`, `tools/tts.py`, `tools/edit.py`, and `tools/frame_cameras.py` |
| `scripts/check_script.py` | Script pace, hook, repeated-opener, and hedging checker |
| `install.py`, `setup.sh`, `setup.ps1` | Cross-platform installer and setup wrappers |
| `tts.example.json` | Example configuration for all 7 TTS providers |
| `tests/` | Automated `unittest` suite (`python3 -m unittest discover -s tests -v`) |

Nothing from Mojang or Flashback is included: Minecraft's art, font, and sounds come from your own installed game (or the Fabric Loom sandbox), and Flashback, Iris, Sodium, and the shader pack are downloaded from their own pages on Modrinth.

---

## Licence

Free to use and change for your own videos. Don't sell it, and don't republish it or a modified copy outside GitHub (forking on GitHub is fine). The videos you make are yours. © the Scene Engine authors. Full text: [`LICENSE`](LICENSE).
