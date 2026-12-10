# Wide (16:9) long-form videos

Shorts (1080x1920, 9:16) are the default and the main use of this skill. Pick **wide** (1920x1080, 16:9) only when
the user asks for a normal YouTube video, or the topic needs more than a Short can hold: a full guide, a ranking, a
story in several parts, a comparison that needs time to set up. Everything else in the workflow stays the same: the
same plans, cameras, recordings, voice and edit, with `"format": "wide"` in each file.

## What changes vs a Short

| | Short | Wide |
|---|---|---|
| size | 1080x1920 (9:16) | 1920x1080 (16:9) |
| length | 30-70 s | 3-15 min (the check allows up to 30) |
| voice pace | ~4 words/s | 2.6-3.0 words/s (`check_script.py` assumes 2.8) |
| structure | one hook, one payoff | a hook in the first 15 s, then sections, each opening on a mini-hook (a question, a number, a twist) every 30-60 s |
| cuts | every 1.5-2 s | every 2.5-5 s; `whip` at section changes |
| subject in frame | big, fills the width | about 40-60 % of the frame height, on a third (rule of thirds) |
| graphics | above the subject | beside the subject: keep the left or right third free for them |
| captions | big, the Minecraft font, y 1150 | optional; smaller (scale 5) near the bottom, y 860; up to 4 words |
| first person | 1620x2880 export cropped to 1080x1920, HUD doubled in a `band` | 1920x1080 export used full-frame with the normal HUD |

## Script
- Write it in sections separated by blank lines. Each section opens on its own mini-hook and ends on a small payoff
  or a question that pulls into the next one.
- `python3 scripts/check_script.py script.txt --format wide`: 2.8 words/s, no 70 s limit, longer sentences allowed,
  hedges and a subscribe ending only warn; it warns about a section longer than ~90 s and a script under 3 minutes.
  `--wps` and `--max-seconds` still override.

## Plans
- Put `"format": "wide"` in every plan. The engine writes `"export": {"width": 1920, "height": 1080}` into the plan
  the game receives. An explicit export size always wins over the format.
- `scene.py check plans/*.json --format wide` and `scene.py run plans/*.json --format wide` make wide the default for
  plans that set neither a format nor an export size. `check` prints each plan's format and size, and warns when a
  plan's cameras mix shapes (a 9:16 camera in a wide plan gets centre-cropped in the edit).
- Framing: the field of view is vertical, so at the same distance a subject is as tall as in a Short and the picture
  is about 3x wider. Frame cameras: `"size": "wide"` puts a subject at about half the frame height (the usual wide
  shot); `"full"` fills most of the height; two subjects side by side fit easily. Use `angle` to put the subject off
  centre and leave room for a graphic.
- First person: a `"pov": true` camera exports at the plan's 1920x1080. Minecraft allows at most GUI scale 4 at 1080
  rows (the default 5 comes out as 4), which makes the HUD readable full-frame: no crop and no band needed.
  `"guiScale": 3` gives the smaller look most players use.
- Moves (`"move"`) work unchanged. On a move camera, `width` and `height` are move settings in blocks, not a size.

## Edit
- `"format": "wide"` in edit.json (optionally `"size": [w, h]` for an exact size; it wins over the format).
- Sources are never stretched: each is scaled to cover the frame and centre-cropped. `edit.py edit.json --check`
  prints the format and size and warns about any camera filmed in the other shape ("re-export the camera in the wide
  format") and about a shot that needs more seconds than its video has after `start` (its last frame is held so the
  edit stays in sync; fix the start or export the camera longer).
- Defaults follow the format: captions y 860 at scale 5 (`"captions": false` turns them off); `text` graphics size 10
  at x 960, y 380 (set `x` to 640 or 1280 to sit beside the subject); chat at y 760; iris at 960, 480; the death screen
  laid out like the game's at 1080p.
- `band` in wide lays the whole HUD (hearts, XP, hotbar) from a first-person export over a third-person shot,
  bottom-centre, at the size the game draws it, in a thin dark frame. A pov shot itself needs no band.
- The cuts sheet (`<out>_cuts.png`) uses 384x216 thumbnails.

## Worked example
`plans/creeper_wide.json`:
```json
{
  "name": "creeper_wide",
  "format": "wide",
  "length": 170,
  "stage": {"type": "natural", "seed": "scene"},
  "player": {"pos": [0, 0, -4], "face": [0, 0, 4]},
  "setup": ["gamerule mob_griefing false", "summon creeper ~ ~ ~4 {PersistenceRequired:1b,Rotation:[180f,0f]}"],
  "actions": [
    {"t": 10, "do": "walk", "to": [0, 0, -0.5], "within": 0.2, "id": "step_in"},
    {"after": "creeper.swell_start", "delay": 1, "do": "sprint", "to": [3, 0, -12], "id": "escape"}
  ],
  "watch": ["creeper"],
  "cameras": [
    {"name": "establish", "from": 0, "to": 80, "frame": {"subjects": ["player", "creeper"], "size": "wide", "angle": [30, 55], "height": 14}},
    {"name": "creeper", "from": 0, "to": 70, "fov": 50, "frame": {"subjects": ["creeper"], "size": "wide", "angle": 160, "height": 6}},
    {"name": "pov", "pov": true, "guiScale": 4}
  ]
}
```
```bash
python3 scripts/check_script.py script.txt --format wide
python3 engine/tools/scene.py check plans/creeper_wide.json
python3 engine/tools/scene.py run plans/creeper_wide.json --preview --keep-open
python3 engine/tools/scene.py run plans/creeper_wide.json
python3 engine/tools/edit.py edit.json --check
python3 engine/tools/edit.py edit.json
```
`edit.json`:
```json
{
  "format": "wide",
  "voice": "voice.wav", "script": "script.txt", "words": "words.json", "out": "video.mp4",
  "scenes": "../engine/out",
  "shots": [
    {"at": 0, "src": "creeper_wide/establish", "start": 0},
    {"at": "starts hissing", "src": "creeper_wide/creeper", "start": "creeper#1.swell_start-0.3"},
    {"at": "you have", "src": "creeper_wide/establish", "start": "creeper#1.swell_start", "band": "creeper_wide/pov"},
    {"at": "run", "src": "creeper_wide/pov", "start": "creeper#1.swell_start+1.2", "whip": true}
  ],
  "captions": {"style": "minecraft", "keywords": {"creeper": "g", "seconds": "y"}},
  "graphics": [{"kind": "text", "text": "1.5 s", "color": "y", "x": 1300, "at": "one and a half", "dur": 2.0}]
}
```
Check the cuts sheet, then watch the first 15 seconds closely and the whole video once (`references/review.md`).
