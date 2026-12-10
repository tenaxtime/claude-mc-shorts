# mc-shorts: Cross-Platform Minecraft Video Generator

https://github.com/user-attachments/assets/af773bf8-a413-4a3f-98cf-fd87c382a2e7

An end-to-end AI skill that makes finished Minecraft explainer videos on **Linux, macOS, and Windows**: topic research, in-game fact-checking, script writing, AI narration with word timestamps, **real Minecraft filming** (sets, acting player, mobs, props, cameras), automated video editing (Minecraft-font captions, whip pans, real HUD, game audio), and **automatic checks** that catch broken footage.

Two video formats:

| Format | Size | Use it for |
|---|---|---|
| **`short`** *(default)* | `1080x1920` vertical 9:16, up to ~70 s | YouTube Shorts, TikTok, Reels |
| **`wide`** | `1920x1080` 16:9, any length | Long-form YouTube videos |

Works with **any AI coding agent**: Claude Code, Gemini CLI, Antigravity, Cursor, Codex, GitHub Copilot, Qwen Code, or any custom agent. It is built so that smaller models can follow it too: one helper command (`mcs.py next`) always says the single next step.

---

## Quickstart

### macOS & Linux
```bash
git clone https://github.com/MCGlitch1001/ai-mc-shorts.git
./ai-mc-shorts/setup.sh
```

### Windows (PowerShell)
```powershell
winget install Python.Python.3.12 Gyan.FFmpeg
git clone https://github.com/MCGlitch1001/ai-mc-shorts.git
& .\ai-mc-shorts\setup.ps1
```

The installer asks two things:

1. **Folder install or global install?** (see below)
2. **Which voice (TTS) provider?** The free `edge` voice is the default.

Then open your AI agent and say:
> **"Make me a Minecraft Short about ..."** (or "a long-form 16:9 Minecraft video about ...")

After a folder install, start with: **"Read mc-shorts/SKILL.md and make me a Minecraft Short about ..."**

---

## Two Ways to Install

### 1. Folder install: any AI, in one folder

Copies the skill into `<folder>/mc-shorts` and adds a short pointer to `<folder>/AGENTS.md`, so **any** AI agent working in that folder can find and use it. Nothing is written to your home directory's agent folders.

```bash
./ai-mc-shorts/setup.sh --folder              # into ./mc-shorts of the folder you run it from
./ai-mc-shorts/setup.sh --dir ~/videos        # into ~/videos/mc-shorts
```

Add `--no-agents-md` to skip the `AGENTS.md` pointer. Some agents (e.g. Claude Code, Gemini CLI) don't read `AGENTS.md` on their own, so tell them "Read mc-shorts/SKILL.md" in your first message.

### 2. Global install: into specific AI agents

Copies the skill into the first agent's skill directory and links every other chosen agent to that copy (symlink, a directory junction on Windows, or a full copy as a last resort). Then, if you agree, it **deletes the downloaded folder** so only the installed copy is left.

```bash
./ai-mc-shorts/setup.sh --global --targets claude,gemini --cleanup
./ai-mc-shorts/setup.sh --global --all --cleanup
```

| AI Agent | Target | Skill Directory |
|---|---|---|
| **Universal** | `universal` | `~/.agents/skills/mc-shorts` |
| **Antigravity** | `antigravity` | `~/.gemini/config/skills/mc-shorts` |
| **Claude Code** | `claude` | `~/.claude/skills/mc-shorts` |
| **Gemini CLI** | `gemini` | `~/.gemini/skills/mc-shorts` |
| **Cursor** | `cursor` | `~/.cursor/skills/mc-shorts` |
| **Codex** | `codex` | `~/.codex/skills/mc-shorts` |
| **GitHub Copilot** | `copilot` (with `--project-dir /path/to/repo`) | `<project>/.github/skills/mc-shorts` |
| **All standard agents** | `--all` | All of the above |
| **Custom directory** | `custom` (with `--custom-dir /path/to/skills`) | `/path/to/skills/mc-shorts` |

**The downloaded folder is only deleted when that is safe.** It is kept when you pass `--keep-source`, when engine setup fails, when it is a git checkout with uncommitted, unpushed or stashed work, when an agent links to it, or when it doesn't look like the mc-shorts download. On Windows, run `setup.ps1` from outside the downloaded folder (as in the Quickstart), because Windows can't delete a folder your terminal is in.

### Installer options

| Option | What it does |
|---|---|
| `--folder` / `--global` | Pick the install type without the menu (`--dir PATH` implies `--folder`) |
| `--targets a,b` / `--all` | Global: which agents |
| `--scope`, `--project-dir`, `--custom-dir` | Global: per-user or per-project agent folders |
| `--cleanup` / `--keep-source` | Delete / keep the downloaded folder after a successful install |
| `--mode symlink` | Developer mode: link agents to this folder instead of copying (never deletes it) |
| `--tts <provider>` | Voice provider to set up (`edge`, `kokoro`, `piper`, `elevenlabs`, `openai`, `qwen3`, ...) |
| `--skip-setup`, `--no-shaders`, `--no-whisper` | Skip all or part of the engine setup (shaders are on by default) |
| `--dry-run` | Show what would be installed, linked or deleted |
| `--uninstall` | Remove mc-shorts from the chosen folder or agents |
| `-y` | Accept the defaults without asking |

The installed copy doesn't include `install.py`. To update or uninstall later, download again and run `install.py` (or `setup.sh` / `setup.ps1`) from the new download. Reinstalling keeps the engine's large setup downloads (Java, Minecraft, Python env), so an update is quick.

---

## How the AI Makes a Video

The skill is a 9-step loop. Each video gets its own project folder, and one helper script checks the folder and prints the exact next step, with the command to run and the file to read. That keeps smaller models (Qwen, Llama, small GPT/Gemini models) on track.

```bash
python3 mc-shorts/mcs.py new creeper-facts                 # vertical Short
python3 mc-shorts/mcs.py new redstone-guide --format wide   # 16:9 long-form
python3 mc-shorts/mcs.py next creeper-facts                 # "NEXT = STEP 3: write script.txt ..."
```

| # | Step | Made in the project folder |
|---|---|---|
| 1 | Topic | `1-topic.md` |
| 2 | Facts (checked in-game) | `2-facts.md` |
| 3 | Script | `script.txt` |
| 4 | Voice | `voice.wav`, `words.json`, `lines.json` |
| 5 | Shot plan | `5-shots.md` |
| 6 | Scene plans | `plans/*.json` (start from `mcs.py template plan`) |
| 7 | Film | `scenes/<scene>/*.mp4` |
| 8 | Edit | `edit.json` (start from `mcs.py template edit`), `short.mp4` / `video.mp4` |
| 9 | Review | `9-upload.md` |

Other helpers: `mcs.py script`, `voice`, `check`, `preview`, `film`, `edit`, `qa`, `doctor`, `setup`. Run `python3 mcs.py --help` for all of them.

---

## Automatic Checks (QA)

After every filmed scene and every finished edit, the engine runs basic sanity checks and prints a short report. **It never stops the pipeline:** it tells the agent what looks wrong, where and when, and how to fix it, then carries on so the agent can decide what to do.

| Checked | Examples |
|---|---|
| Movement in the scene log | an entity or the player **teleports**, moves **too fast**, **jitters / bugs** back and forth, the view whips around, something falls through the floor, the recording ran unevenly |
| Every camera video | wrong size or shape, black or single-colour picture, flicker, frozen frames, a camera moving too fast, too short |
| The finished edit | voice cut off or starting late, long pauses, flash cuts and over-long shots, loudness |

Lines are `FAIL` (a viewer will see something broken), `WARN` (probably wrong, look at those seconds) or `INFO`. Reports are saved as `scenes/<scene>/qa.json` and `<video>_qa.json`, and `mcs.py next` won't call a project done while a `FAIL` is open. Run them by hand with:

```bash
python3 mc-shorts/engine/tools/qa.py <scene folder | video.mp4 | edit.json> [--json] [--strict]
```

---

## Minecraft Note (No Paid Launcher or Login Needed)

- **No bought Minecraft account or external launcher is required.** On the first scene run, Fabric Loom automatically downloads an offline Minecraft Java Edition sandbox (~1 GB) into `engine/`.
- If you already have Minecraft installed (vanilla, PrismLauncher, MultiMC, Flatpak, or TLauncher) and want to pull assets or worlds from it, `edit.py` automatically checks standard & third-party launcher paths, or you can pass `--mc-dir /path/to/.minecraft` (or set `MC_DIR`).
- **Every video uses shaders by default:** setup downloads Iris, Sodium and the Complementary Reimagined shader pack from Modrinth, and every export renders with them (quick previews and the recording pass don't, to stay fast). Pass `--no-shaders` to the installer to skip them, or put `"export": {"shaders": false}` in a plan for plain vanilla. Machines without a GPU (headless Linux with software OpenGL) export without shaders automatically.
- While filming, a Minecraft window opens (or runs inside `xvfb-run` with `--headless`) and acts by itself. Leave it alone until it finishes.

---

## Voice & TTS Guide

`engine/tools/tts.py` supports **8 built-in TTS providers**, normalizes audio to 48 kHz stereo WAV, trims leading silence, and emits frame-accurate `words.json` timestamps. When a provider gives no word timings, `speak --words` aligns them with Whisper.

| Provider | Type | API Key? | Word Timings | 1-Line Setup |
|---|---|---|---|---|
| **`edge`** *(default)* | Cloud (Microsoft Edge) | **No (Free)** | Native | `python3 engine/tools/tts.py setup --provider edge` |
| **`kokoro`** | Local neural | **No (Offline)** | Whisper | `python3 engine/tools/tts.py setup --provider kokoro` |
| **`piper`** | Ultra-light local | **No (Offline)** | Whisper | `python3 engine/tools/tts.py setup --provider piper` |
| **`elevenlabs`** | Cloud | `ELEVENLABS_API_KEY` | Native | `python3 engine/tools/tts.py setup --provider elevenlabs --api-key <KEY> --set-default` |
| **`openai`** | Cloud / OpenAI-compatible | `OPENAI_API_KEY` | Whisper | `python3 engine/tools/tts.py setup --provider openai` |
| **`qwen3`** | Qwen3-TTS: Alibaba Cloud, local model, or your own server | `DASHSCOPE_API_KEY` (cloud only) | Whisper | see below |
| **`custom`** | Any shell command | Optional | Optional `{words_file}` | Set `"command"` in `tts.json` or `MC_SHORTS_TTS_COMMAND` |
| **`file`** | Bring your own WAV/MP3 | No | Whisper | `python3 engine/tools/tts.py speak my_voice.wav --provider file --out voice.wav` |

### Qwen3-TTS

Three ways to run it (`backend`):

```bash
# Alibaba Cloud Model Studio (DashScope); international endpoint by default
python3 engine/tools/tts.py setup --provider qwen3 --api-key <DASHSCOPE_KEY> --set-default

# The open-source model on your own machine (large download, a GPU is strongly recommended)
python3 engine/tools/tts.py setup --provider qwen3 --backend local --set-default

# Your own OpenAI-compatible server (e.g. vLLM-Omni)
python3 engine/tools/tts.py setup --provider qwen3 --backend openai --base-url http://localhost:8091/v1 --set-default
```

A China (Beijing) region key also needs `DASHSCOPE_BASE_URL=cn`. List voices with `python3 engine/tools/tts.py voices --provider qwen3` (the default voice is `Ryan`).

### Configuration (`tts.json`)
Copy `tts.example.json` to `tts.json` in your project folder (or `~/.config/mc-shorts/tts.json` on Linux/macOS, `%APPDATA%\mc-shorts\tts.json` on Windows):

```json
{
  "provider": "edge",
  "speed": 1.0,
  "providers": {
    "edge": { "voice": "en-US-AndrewNeural" },
    "kokoro": { "voice": "af_heart", "lang": "en-us" },
    "qwen3": { "backend": "dashscope", "voice": "Ryan", "language": "English" }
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
- **Switching voices:** List available voices with `python3 engine/tools/tts.py voices --provider edge` (or `kokoro` / `piper` / `qwen3`) and pass `--voice <id>` or set it in `tts.json`.
- **A QA line says something teleports or moves too fast:** look at that scene at the seconds it names (`mcs.py preview`), then fix the plan (slower `walk`, fewer `tp` commands, `"ai": false` on mobs that should stand still) and film it again.
- **Custom player skins:** Pass a skin PNG path and arm style (`wide` or `slim`) in your scene plan (`"skin"` field), or ask your AI agent to use your skin.

---

## What's Inside

| Folder / File | What it is |
|---|---|
| `SKILL.md`, `references/` | The workflow the AI follows: topics, in-game fact checks, scripts, shots, plans, TTS, editing, wide format, and review |
| `mcs.py` | Project helper: `new`, `next` (the single next step), templates, and short wrappers for every tool |
| `engine/` | The Scene Engine: Fabric mod that stages, acts, and records scenes from a plan file, plus `tools/scene.py`, `tools/tts.py`, `tools/edit.py`, `tools/qa.py`, `tools/formats.py`, and `tools/frame_cameras.py` |
| `scripts/check_script.py` | Script pace, hook, repeated-opener, and hedging checker (`--format short` or `--format wide`) |
| `install.py`, `setup.sh`, `setup.ps1` | Cross-platform installer (folder or global install) and its wrappers |
| `tts.example.json` | Example configuration for all 8 TTS providers |
| `tests/` | Automated `unittest` suite (`python3 -m unittest discover -s tests -v`) |

Nothing from Mojang or Flashback is included: Minecraft's art, font, and sounds come from your own installed game (or the Fabric Loom sandbox), and Flashback, Iris, Sodium, and the shader pack are downloaded from their own pages on Modrinth.

---

## Licence

Free to use and change for your own videos. Don't sell it, and don't republish it or a modified copy outside GitHub (forking on GitHub is fine). The videos you make are yours. © the Scene Engine authors. Full text: [`LICENSE`](LICENSE).
