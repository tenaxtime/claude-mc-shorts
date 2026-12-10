# Step 8: Voice and edit

## The voice
- **Autopilot default (configured provider or free zero-key `edge`):** generate `voice.wav` and `words.json` directly from `script.txt` using `tts.py` (see `references/tts.md` for all providers and options). Omit `--provider` so user defaults (e.g. ElevenLabs in `tts.json`) are respected:
  ```bash
  python3 engine/tools/tts.py speak script.txt --out voice.wav --words words.json
  ```
  (Use `python` on Windows.)
- **Other TTS providers & user recordings:** `tts.py speak` supports `--provider edge|kokoro|piper|elevenlabs|openai|custom|file` (`--voice ...`, `--speed ...`). List voices with `python3 engine/tools/tts.py voices --provider <name>` or install an optional provider with `python3 engine/tools/tts.py setup --provider <name>`.
- **Word timings (`words.json`):** UTF-8 JSON array `[{"w": "word", "t0": 0.12, "t1": 0.45}, ...]`, produced automatically by `tts.py speak` (e.g. via `edge-tts` WordBoundary events or ElevenLabs timestamps) or via Whisper fallback in `edit.py` when using a recorded WAV/MP3 (`--provider file`). If a phrase isn't found, open `words.json` and use the words as they were heard.
- Voice on frame 0: trim any leading silence at the start of the file before editing (`tts.py` trims automatically unless disabled).

## edit.json
Start from `python3 mcs.py template edit --write` (one shot per script line, the project's format, the right paths),
then pick each shot's camera and start event. `"format": "wide"` makes a 1920x1080 video (see `references/wide.md`);
the default is `"short"` (1080x1920).
```json
{
  "format": "short",
  "voice": "voice.wav", "script": "script.txt", "words": "words.json", "out": "short.mp4",
  "scenes": "../engine/out",
  "shots": [
    {"at": 0, "src": "line01/hook", "start": 8},
    {"at": "the fuse starts", "src": "line02/pov", "start": "creeper#1.swell_start-0.3", "band": "line02/pov"},
    {"at": "level ten", "src": "line03/orbit", "start": "xpLevel@big_orb-1.0", "whip": true}
  ],
  "captions": {"style": "minecraft", "keywords": {"creeper": "g", "boom": "r"}},
  "graphics": [{"kind": "text", "text": "3 BLOCKS", "color": "y", "at": "three blocks", "dur": 1.8}],
  "sounds": [{"at": "level ten", "sound": "levelup", "vol": 0.6}]
}
```
Run `python3 mcs.py edit <project> --check`, fix what it reports, then `python3 mcs.py edit <project>` (the same as
`python3 engine/tools/edit.py edit.json [--mc-dir <path>]` (use `python` on Windows; `--mc-dir` or `MC_DIR` is optional if you want assets from an existing Minecraft launcher folder). ). It writes the video, `<out>_cuts.png` (a frame just after every cut) and `<out>_qa.json`, and prints `QA` lines
at the end (black frames, a too-fast camera, long pauses in the voice, shots that are too short or too long, loudness).
Sources that don't match the format are centre-cropped (never stretched) with a warning; a camera that runs out
before its shot ends is held on its last frame with a warning: re-export it longer.
All fields are explained at the top of `engine/tools/edit.py`.

## Rules
- **Each shot starts on the phrase that names what it shows**, and shows it at that moment (`start` on the logged event,
  a few tenths of a second early so the action lands on the word). One shot per idea; cut every 1.5-2 s.
- The first shot: the subject big and moving, the voice from frame 0.
- `whip`: about 3 per Short, only where the place or section changes.
- `band`: the real HUD from a first-person export along the bottom, for anything about XP, durability, hearts or hotbar.
- Captions: 1-3 words at a time, the Minecraft font, one coloured key word per idea, in the same colour code as the
  graphics:

  | Code | Colour | Means |
  |---|---|---|
  | `r` | red | danger, failure |
  | `y` | yellow | items, numbers |
  | `a` | aqua | Nether, diamonds, mob names |
  | `g` | green | good |
  | `p` | purple | enchants, the End |

  They sit below the subject and above the HUD band.
- Graphics only where they show something the words can't (a big number popping as it happens, the death screen at a
  death). Never a label that repeats the words.
- Game sound stays under the voice (`game_audio_db`, default -14). Add the real sound for any key action the game
  audio doesn't carry clearly (`levelup`, `click`, `orb`, `hit`, `explode`, `pop`, `whoosh`).
- One short sound on each graphic pop (a key press, a stamp, a counter starting, an item landing), the same sound for
  the same kind of pop every time.
- Loudness ends at -14 LUFS automatically.

## Check before showing
Look at the cuts sheet, then watch the first 2 seconds frame by frame and the whole thing once at full speed.
The checklist is in `references/review.md`.
