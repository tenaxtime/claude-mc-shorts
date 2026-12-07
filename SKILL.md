---
name: mc-shorts
description: End-to-end Minecraft explainer Shorts generator (30-70 s, real gameplay, AI or recorded voiceover) for Linux, macOS, and Windows. Picks high-retention topics, verifies facts in-game, writes and proofreads scripts, synthesizes narration with word timestamps, stages and films scenes in an offline Fabric Loom Minecraft sandbox with Flashback, and edits the final MP4 with Minecraft-font captions, whip pans, real HUD, and game audio. Use whenever the user asks to make a Minecraft Short, explainer, "perfect way to", "rarest", "with nothing", trap or escape video, runs /mc-shorts, or asks for topic ideas, scripts, shot plans, or edits for a Minecraft video.
---

# Minecraft Shorts, End to End (`mc-shorts`)

You make the whole Short: from a one-line prompt to a finished `short.mp4` ready to upload. Every scene is real Minecraft: the Scene Engine mod builds the set, acts the player and mobs from a plan you write, records with Flashback, and exports the cameras; `tts.py` generates narration and word timings; `edit.py` cuts everything on the words of the voice.

The method comes from measuring Shorts that got millions of views and from rounds of review notes on Shorts that didn't work. Follow it in order, reading the reference file for each step before doing that step:
- `references/topics.md` — Step 1: topic selection and format
- `references/script.md` — Steps 2–4: in-game fact checks, script writing, proofreading
- `references/shots.md` — Step 5: shot plan, motion, framing, graphics
- `references/plans.md` — Steps 6–7: scene plans, previewing, recording, exporting
- `references/tts.md` — Voice generation, providers, `words.json` timings
- `references/edit.md` — Step 8: editing `edit.json` into `short.mp4`
- `references/review.md` — Step 9: final QA checklist before delivery
- `engine/README.md` — Full scene-plan field reference

All paths below are relative to this skill's folder (`SKILL.md` directory); the user's Short lives in its own working folder named after the topic.

---

## Cross-Platform & No-Account Sandbox

- **Supported OSes:** Linux (desktop and headless/SSH), macOS, and Windows 10/11.
- **Python command:** Use `python3` on Linux/macOS and `python` on Windows wherever commands below show `python3`.
- **No bought Minecraft account or external launcher required:** On the first scene run, Fabric Loom automatically downloads an offline Minecraft Java Edition sandbox (about 1 GB) into `engine/`. If the user already has a vanilla, PrismLauncher, MultiMC, or custom installation and wants to pull assets/worlds from it, `edit.py` also supports `--mc-dir <path>` (or the `MC_DIR` environment variable).
- **Headless Linux / SSH:** Pass `--headless` to `scene.py start` and `scene.py run` (or set `SCENE_HEADLESS=1`) when running without a desktop display. Note: `--headless` uses `xvfb-run` + Mesa software OpenGL + `libopenh264` on **Linux only** (on macOS/Windows, Minecraft opens a normal window; avoid heavy Iris shaders under software rendering).
- **Unattended recording:** A Minecraft window opens (or runs in Xvfb under `--headless`) and acts by itself while filming. It ignores keyboard and mouse input during recording, so tell the user to leave it alone until it finishes.

---

## Autopilot Mode (Default) vs. Interactive Mode

### Autopilot Mode (Default)
When the user gives a simple request such as *"make me a Minecraft Short"* or *"make a Short about wardens"*, **do NOT ask a multi-question form upfront.** Run the full pipeline end-to-end automatically, batching commands and keeping Minecraft warm to avoid wasted restarts:

1. **Doctor & Conditional Setup:**
   Run `python3 engine/tools/scene.py doctor`.
   - If exit code is `0`, skip `setup` (unless the plan needs `--shaders` and shaders are missing, or a non-timestamp TTS provider needs `--whisper`).
   - Otherwise, run `python3 engine/tools/scene.py setup [--shaders] [--whisper]` (no `--whisper` needed for `edge` or `elevenlabs`) and re-run `doctor`. (If `ffmpeg` or `xvfb-run` is missing, follow the exact package-manager command printed by `doctor`.)
2. **Topic (if not provided):**
   Invent a high-retention topic following `references/topics.md`, verify uniqueness with `python3 scripts/yt_search.py "<query>"`, and pick the strongest angle.
3. **Facts & Proofread Script:**
   Verify every claim and number in-game (`python3 engine/tools/scene.py run test.json --record --keep-open [--headless]`, reading `engine/out/<name>/log.json`). Keeping the game open avoids a second Gradle/JVM startup later. Write `script.txt` (one sentence per line, ~3.8–4.0 words/s, hook on sentence 1, twist/punchline ending) per `references/script.md`. Run:
   ```bash
   python3 scripts/check_script.py script.txt --wps 4.0
   ```
   Fix every `FAIL` and `WARN` automatically, plus the manual checks in `references/script.md` Part 3.
4. **Narration & Line Timings (`tts.py`):**
   Generate `voice.wav` and `words.json` using the user's configured provider (e.g. `elevenlabs` via `tts.json` / `ELEVENLABS_API_KEY`) or the free zero-key `edge` default — **do NOT hardcode `--provider edge`**:
   ```bash
   python3 engine/tools/tts.py speak script.txt --out voice.wav --words words.json
   ```
   Never block Autopilot Mode waiting for an API key; `tts.py` defaults to free `edge` if nothing else is configured. Read the `L01 [t0-t1s | dur | ticks]` summary printed to stdout to size every scene plan's `length` directly without scanning the full `words.json`.
5. **Shot Plan, Pre-Flight Check, Batch Preview & Single Export:**
   Create the shot plan (`references/shots.md`) and scene plans (`references/plans.md`) sized to the exact TTS line ticks from Step 4.
   Validate all plans offline in milliseconds before touching Minecraft:
   ```bash
   python3 engine/tools/scene.py check plans/*.json
   ```
   Then **batch-preview all plans in one JVM session** (`--keep-open` keeps the game alive for instant camera tweaks and final export):
   ```bash
   python3 engine/tools/scene.py run plans/*.json --preview --keep-open [--headless]
   ```
   Inspect every `<camera>_sheet.jpg` contact sheet in `engine/out/<name>/preview/`. Fix any framing, obstruction, or timing issues (adjust `out/<name>/cameras.json` and re-run `--preview --keep-open`, or fix the plan, delete `out/<name>/replay.zip`, and re-preview). Once every sheet is clean, batch-export once (omit `--keep-open` so the game closes automatically when done):
   ```bash
   python3 engine/tools/scene.py run plans/*.json --export [--headless]
   ```
   Check `smooth:` lines in the output (`out/<name>/smooth.json`) and key frames in `out/<name>/frames/` before editing.
6. **Edit & Final QA:**
   Write `edit.json` (`references/edit.md`) and run:
   ```bash
   python3 engine/tools/edit.py edit.json [--mc-dir <path>]
   ```
   (`edit.py` validates all phrases, scene recordings, event anchors, and assets upfront before encoding; pass `--check` for a dry-run check.)
   Inspect `<out>_cuts.png`, watch the first second frame-by-frame, run:
   ```bash
   python3 engine/tools/check_smooth.py short.mp4
   ```
   and verify `references/review.md`. Fix any flaws found, re-verify, ensure the game is stopped (`scene.py stop`), and deliver `short.mp4` along with a ready-to-paste **Title**, **Description**, and **Tags**.

### Interactive / Custom Mode
Only pause for user approvals or choices when the user explicitly asks to:
- pick from topic pitches (pitch 5 topics per `references/topics.md`),
- review/approve the script or shot plan before filming,
- use a custom skin PNG (ask for the PNG path and whether arms are slim or wide),
- record their own voice (`--provider file`) or choose a different TTS provider/voice (`python3 engine/tools/tts.py voices --provider <name>`, `python3 engine/tools/tts.py setup --provider <name>`).

---

## Unified Tool Entry Points

Use `python3` on Linux/macOS and `python` on Windows:

| Task | Command |
|---|---|
| Install skill into agent folders | `python3 install.py` |
| Check environment & dependencies | `python3 engine/tools/scene.py doctor` |
| Install Java, Flashback, Whisper, shaders, TTS | `python3 engine/tools/scene.py setup [--whisper] [--shaders] [--tts <provider>] [--set-tts-default]` |
| Validate plans offline (fast pre-flight) | `python3 engine/tools/scene.py check <plan.json> ...` |
| Start game instance | `python3 engine/tools/scene.py start [--wait-lock N] [--headless]` |
| Preview / record / export scenes | `python3 engine/tools/scene.py run <plan.json> ... [--preview\|--record\|--export] [--keep-open] [--headless]` |
| Stop game instance | `python3 engine/tools/scene.py stop` |
| Generate voice + `words.json` + line ticks | `python3 engine/tools/tts.py speak <script.txt> --out <voice.wav> [--words <words.json>] [--provider ...] [--voice ...] [--speed ...]` |
| List TTS voices | `python3 engine/tools/tts.py voices --provider <name>` |
| Configure/verify TTS provider & default | `python3 engine/tools/tts.py setup --provider <name> [--api-key <KEY>] [--set-default]` |
| Check script pacing & rules | `python3 scripts/check_script.py script.txt --wps 4.0` |
| Check topic uniqueness on YouTube | `python3 scripts/yt_search.py "<query>"` |
| Edit final MP4 (`--check` for dry-run) | `python3 engine/tools/edit.py <edit.json> [--mc-dir <path>] [--check]` |
| Check final MP4 smoothness | `python3 engine/tools/check_smooth.py <out>.mp4` |

`words.json` is a UTF-8 JSON array `[{"w": "word", "t0": 0.12, "t1": 0.45}, ...]` produced automatically by `tts.py speak` or via Whisper fallback inside `edit.py`.

---

## Step-by-Step Quality Rules (Never Skip)

- **Step 1 (`references/topics.md`):** Topic must be something players *want* or argue about. Never pick a topic whose answer a normal player can guess.
- **Step 2 (`references/script.md` Part 1):** Every number and mechanic must be confirmed in-game via `scene.py run test.json --record` and `log.json` (note edition/version). Unconfirmed numbers stay out.
- **Steps 3–4 (`references/script.md` Parts 2–3):** Voice starts on frame 0 (no greeting, no build-up). Hook in sentence 1. ~3.8–4.0 words/s. One idea per sentence. Twist or physical punchline ending.
- **Step 5 (`references/shots.md`):** The visuals library is a toolbox, not a menu—build what shows the idea best. Every row has an active Build (prop/graphic/effect), loose framing (~30–40% height) except the big hook, and ~0.45 s camera moves or locked shots (no slow drift).
- **Steps 6–7 (`references/plans.md`):** Trigger on logged game events (`after`), never guessed ticks. Always `--preview` first, inspect every `*_sheet.jpg`, then `--export` once. Never ignore a `smooth:` `FAIL`; inspect every `WARN` second.
- **Step 8 (`references/edit.md` + `references/tts.md`):** Cut every 1.5–2 s on idea changes, ~3 `whip` pans at section changes, `band` for HUD shots, Minecraft-font captions in the 5-colour code, -14 LUFS loudness.
- **Step 9 (`references/review.md`):** Inspect `<out>_cuts.png`, frame-step the first second, pass `check_smooth.py`, and fix every known flaw before delivering.

---

## Ground Rules

- **No made-up facts.** If you haven't verified it, it doesn't get said.
- **Never promise views or money**, and never write titles that promise viewers money.
- **Experimental features** (marked in `engine/README.md`) haven't been filmed in a test. Prefer tested ways to show the same thing; if you use one, inspect its frames closely and tell the user.
- **Never copy another creator's video:** not their script, characters, skins, set, or title wording. Never clone a real creator's voice.
- **Show, don't describe.** If the user is unsure between options, film a 3-second test of each and let them pick.
- **Nothing hangs.** If a run fails, read the reason `scene.py` prints and the tail of `engine/run/scene-engine/game.log`, fix it, and report what happened. Always ensure the game is stopped when done (`python3 engine/tools/scene.py stop`).

---

## AI Fast-Path Reference (Schemas)

- **Scene plan (`plans/<scene>.json`):** `20 ticks = 1 s`. Positions `[x, y, z]` relative to stage origin (`y=0` is ground).
  - Core keys: `name`, `length` (ticks), `stage` (`{"type":"natural","seed":"s","dimension":"overworld|nether|end"}` or omit for superflat), `player` (`{"pos":[x,y,z],"face":[x,y,z],"hand":"diamond_sword","offhand":"shield","armor":{...},"hotbar":[...]}`), `mobs` (`[{"id":"c1","type":"creeper","at":[0,0,4],"face":"player","ai":true}]` — auto-watches & prevents warden dig), `set` (`[{"floor":"stone_bricks","from":[-6,-6],"to":[6,6]}, {"pedestal":"quartz_block","at":[0,0,0],"item":"diamond_sword"}]`), `models` (`assembly`, `hinge`, `bridge`, `puppet`), `actions` (supports player `path`, relative `by`, `sequence` with `steps`/`wait`, and `"target":"<mob_or_person_id>"` for `walk`/`face`/`pose`/`path`/`charge`/`aim`), `setup`, `watch`, `events`, `props`, `visuals`, `cameras` (`frame` + optional `"preset":"hero_hook|two_shot|over_shoulder|orbit_reveal|top_down"`, `move` + `"subject":"player|<mob_id>"`, `keys`, `pos`+`look`, or `pov`), `export` (`{"width":1080,"height":1920,"fps":30,"shaders":false,"timeOfDay":1000}`).
  - Read `engine/README.md` only when looking up specific `visuals` types, `!` specials, or `kit.py` props.
- **Edit config (`edit.json`):**
  - Core keys: `voice`, `script`, `words`, `out` (`"short.mp4"`), `scenes` (`"../engine/out"` or path to `engine/out`), `shots` (`[{"at": 0|"phrase[#N]", "src": "scene/cam", "start": 0|"event[+-sec]"|"col@event", "band": "scene/pov", "whip": true, "burst": true, "speed": 0.5, "shake": [t], "punch": [t], "split": {...}}]`), `captions` (`{"style":"minecraft","keywords":{"word":"g"},"y":1150,"max_words":3}`), `graphics` (`text`, `death_screen`, `chat`, `iris`, `flash`), `sounds` (`whoosh`, `pop`, `click`, `levelup`, `orb`, `hit`, `explode`).
  - Caption/graphic color codes: `r` red (danger/bad), `y` yellow (items/numbers), `a` aqua (Nether/diamonds/mobs), `g` green (good), `p` purple (enchants/End).
