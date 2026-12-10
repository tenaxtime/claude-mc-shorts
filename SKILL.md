---
name: mc-shorts
description: End-to-end Minecraft explainer video maker for Linux, macOS and Windows. Makes vertical Shorts (1080x1920, 30-70 s, the default) and wide 16:9 long-form videos (1920x1080) from real gameplay with an AI or recorded voiceover. Picks high-retention topics, verifies facts in-game, writes and checks scripts, makes narration with word timings, films scenes in an offline Minecraft sandbox, edits the final MP4 with Minecraft-font captions, whip pans and the real HUD, and runs automatic QA checks. Use whenever the user asks for a Minecraft Short, Minecraft video, explainer, "perfect way to", "rarest", "with nothing", trap or escape video, runs /mc-shorts, or asks for Minecraft topic ideas, scripts, shot plans or edits.
---

# Minecraft videos, end to end (`mc-shorts`)

You turn a one-line request into a finished video file. Every scene is real Minecraft: the Scene Engine builds the set,
acts the player and mobs from a plan you write, records it, and exports the cameras. A voice is generated with word
timings, and the editor cuts everything on the words.

Two formats:
- **short** (default, the main focus): 1080x1920 (9:16), 30-70 s, for YouTube Shorts / TikTok / Reels.
- **wide**: 1920x1080 (16:9), 3-15 min, for normal long-form YouTube. Use it only when the user asks for a long,
  wide, horizontal or "normal YouTube" video. Then also read `references/wide.md`.

## The loop (follow it exactly)

Run every command from this skill's folder (the folder that holds this SKILL.md). On Windows type `python` instead
of `python3`.

1. Check the machine: `python3 mcs.py doctor`. If it reports something MISSING, run `python3 mcs.py setup`, then the
   fix it printed, then `doctor` again.
2. Make the project: `python3 mcs.py new <topic-name>` (add `--format wide` for 16:9). It prints the project folder.
3. Ask what to do: `python3 mcs.py next <project folder>`. It prints the current step (1-9), the one file to read, what
   to write, and the exact commands to run.
4. Do exactly that, then run `next` again. Repeat until it prints `ALL DONE`.

Rules for the loop:
- **Copy commands from `next`; never invent one.** Start every JSON file from a template
  (`python3 mcs.py template plan <scene> --write`, `python3 mcs.py template edit --write`) and change only what the
  step needs. Never invent JSON keys: look them up in `engine/README.md` (plans) or at the top of
  `engine/tools/edit.py` (edits).
- **Read a reference file when `next` points to it**, not all of them up front.
- **When a command fails, read its last lines**: they say what is wrong. Fix that one thing and run the same command
  again. If the same error comes back 3 times, stop and tell the user what you tried.
- **QA lines are automatic checks, not crashes.** `QA FAIL` = a visible bug (a mob teleporting or jittering in place,
  something moving impossibly fast, black frames, a frozen or too-fast camera, a long pause, wrong loudness). The run
  keeps going so you can act: fix every FAIL and run the step again; look at the seconds of every WARN yourself.
- Minecraft opens a window and plays by itself while filming. Tell the user not to touch it until it finishes.

## The 9 steps `next` walks you through

| # | Step | You make (in the project folder) | Read | Main command |
|---|---|---|---|---|
| 1 | Topic | `1-topic.md` | `references/topics.md` | `python3 scripts/yt_search.py "<idea>"` |
| 2 | Facts | `2-facts.md` | `references/script.md` Part 1 | in-game tests: `scene.py run <test> --record` |
| 3 | Script | `script.txt` (one sentence per line) | `references/script.md` Parts 2-3 | `python3 mcs.py script` |
| 4 | Voice | `voice.wav`, `words.json`, `lines.json` | `references/tts.md` (only if it fails) | `python3 mcs.py voice` |
| 5 | Shot plan | `5-shots.md` | `references/shots.md` | - |
| 6 | Scene plans | `plans/<scene>.json` | `references/plans.md` | `python3 mcs.py check` |
| 7 | Film | `scenes/<scene>/*.mp4` | `references/plans.md` (Recording) | `python3 mcs.py preview`, then `film` |
| 8 | Edit | `edit.json`, the video | `references/edit.md` | `python3 mcs.py edit --check`, then `edit` |
| 9 | Review | `9-upload.md` (title, description, tags) | `references/review.md` | `python3 mcs.py qa`, `stop` |

## Autopilot (default) vs. interactive

- **Autopilot:** for a simple request ("make me a Minecraft Short", "make a video about wardens") don't ask a list of
  questions. Run the loop to the end, choosing the topic yourself. Never wait for an API key: the voice falls back to
  the free `edge` voice. Keep the game open between preview and film (the commands from `next` do this).
- **Interactive:** pause only when the user asked to: pick from 5 topic pitches (format in `references/topics.md`),
  approve the script or shot plan, use their own skin (ask for the PNG and slim or wide arms), record their own voice
  (`python3 engine/tools/tts.py speak my_voice.wav --provider file --out voice.wav`), or choose a voice provider
  (`python3 engine/tools/tts.py voices --provider <name>`).

## Ground rules

- **No made-up facts.** If it isn't verified in `2-facts.md`, it isn't said.
- **Never promise views or money**, and never write titles that promise viewers money.
- **Never copy another creator's video**: not their script, characters, skins, set or title wording. Never clone a
  real creator's voice.
- **Show, don't describe.** If the user is unsure between options, film a 3-second test of each and let them pick.
- **Experimental features** (marked in `engine/README.md`) haven't been filmed in a test. Prefer tested ways; if you
  use one, inspect its frames and tell the user.
- **Nothing hangs.** If a run fails, read the reason printed and the end of `engine/run/scene-engine/game.log`, fix it,
  and report what happened. Close the game when done: `python3 mcs.py stop`.

## The quality bar (each step's reference has the details)

- **Topic:** something players *want* or argue about; the answer can't be guessed from the title.
- **Facts:** every number confirmed in-game or in a named source, with edition and version.
- **Script:** the voice starts on frame 0, the hook is sentence 1, one idea per sentence, no hedging, a twist or
  physical punchline at the end. Pace: ~3.8-4.0 words/s for short, ~2.6-3.0 for wide.
- **Shots:** every line shows what its words say, with something built, transformed or happening on camera. Camera
  moves last ~0.45 s or the camera is locked still (no slow drift). Subject ~30-40 % of the frame height in short.
- **Plans:** trigger actions on logged events (`after`), never guessed ticks. Preview first, inspect every
  `*_sheet.jpg`, then film once. Never ignore a `smooth:` FAIL or a `QA FAIL`.
- **Edit:** cut on idea changes (short: every 1.5-2 s; wide: every 2.5-5 s), ~3 whip pans at section changes, `band`
  for HUD shots, Minecraft-font captions in the colour code, -14 LUFS (automatic).
- **Review:** look at the `*_cuts.png` sheet, step through the first second, no QA FAIL left, the review checklist done.

## Command reference

| Task | Command |
|---|---|
| What to do next (always) | `python3 mcs.py next <project>` |
| New project (`--format wide` for 16:9) | `python3 mcs.py new <name> [--format short\|wide]` |
| Starting plan / edit.json | `python3 mcs.py template plan <scene> --write` / `python3 mcs.py template edit --write` |
| Check / set up the machine | `python3 mcs.py doctor` / `python3 mcs.py setup [--no-shaders] [--whisper] [--tts <provider>]` |
| Script check / voice / plan check | `python3 mcs.py script` / `voice [--voice ID --speed 1.1]` / `check` |
| Preview / film / edit / QA | `python3 mcs.py preview` / `film [scene ...]` / `edit [--check]` / `qa` |
| Close the game | `python3 mcs.py stop` |
| Install the skill elsewhere | `python3 install.py` (asks: folder install or global install) |

The `mcs.py` commands take the project folder as their first argument, or use the current folder when it holds a
`project.json`. Underneath they call the engine tools, which you can also run directly:
`engine/tools/scene.py` (setup, doctor, check, run --preview/--record/--export, stop; `--format`, `--out`,
`--headless`), `engine/tools/tts.py` (speak, voices, setup, test), `engine/tools/edit.py <edit.json> [--check]`,
`engine/tools/qa.py <scene folder | video | edit.json>`, `engine/tools/check_smooth.py <video>`,
`scripts/check_script.py <script.txt> [--format wide]`, `scripts/yt_search.py "<query>"`.

Voices (`references/tts.md`): `edge` (free, default), `kokoro`, `piper` (offline), `elevenlabs`, `openai` (or any
OpenAI-compatible server), `qwen3` (Qwen3-TTS: Alibaba Cloud key or a local/OpenAI-compatible server), `custom`,
`file` (the user's own recording). Word timings come from the provider or, automatically, from Whisper.

## Platform notes

- Linux (desktop or headless/SSH), macOS and Windows 10/11. No Minecraft account or launcher is needed: the first
  film downloads an offline Minecraft sandbox (~1 GB). `--mc-dir <path>` (or `MC_DIR`) lets the editor take the font
  and sounds from an existing Minecraft install.
- Headless Linux: add `--headless` to `preview`/`film` (or set `SCENE_HEADLESS=1`); it uses `xvfb-run` and software
  OpenGL, so exports there skip shaders unless a plan forces them (far too slow without a GPU).
- Shaders (Complementary Reimagined) are on by default for every export; `--preview` and recording never use them.
  Only set `"export": {"shaders": false}` for a deliberately plain vanilla look.

## Fast-path schemas (look up anything else in `engine/README.md`)

- **Scene plan** (`plans/<scene>.json`): `20 ticks = 1 s`; positions `[x, y, z]` relative to the stage origin
  (`y = 0` is the ground). Keys: `name`, `format` (`"short"` or `"wide"`), `length` (ticks), `stage`
  (`{"type": "natural", "seed": "s", "dimension": "overworld|nether|end"}`, omit for superflat), `player`
  (`{"pos", "face", "hand", "offhand", "armor", "hotbar"}`), `mobs` (`[{"id": "c1", "type": "creeper", "at": [0, 0, 4],
  "face": "player", "ai": true}]`), `set` (`floor`, `platform`, `wall`, `box`, `block`, `pedestal`), `models`
  (`assembly`, `hinge`, `bridge`, `puppet`), `actions` (`walk`, `sprint`, `look`, `jump`, `attack`, `use`, `mine`,
  `path`, `sequence`, relative `by`, `"target": "<mob id>"`), `setup`, `watch`, `events`, `props`, `visuals`,
  `cameras` (`frame` + optional `"preset": "hero_hook|two_shot|over_shoulder|orbit_reveal|top_down"`, `move` +
  `"subject"`, `keys`, `pos` + `look`, or `pov`), `export` (`{"width", "height", "fps": 30, "shaders": true,
  "timeOfDay": 1000}`; the size comes from `format` and shaders default on when left out).
- **Edit** (`edit.json`): `format`, `voice`, `script`, `words`, `out`, `scenes` (`"scenes"` in a project), `shots`
  (`[{"at": 0 | "phrase[#N]", "src": "scene/camera", "start": 0 | "event[+-sec]" | "column@event", "band", "whip",
  "burst", "speed", "shake", "punch", "split"}]`), `captions` (`{"style": "minecraft", "keywords": {"word": "g"}}`),
  `graphics` (`text`, `death_screen`, `chat`, `iris`, `flash`), `sounds` (`whoosh`, `pop`, `click`, `levelup`, `orb`,
  `hit`, `explode`).
- **Colour code** (captions and graphics): `r` red = danger/bad, `y` yellow = items/numbers, `a` aqua =
  Nether/diamonds/mobs, `g` green = good, `p` purple = enchants/End.
