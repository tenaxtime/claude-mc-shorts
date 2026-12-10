# Steps 6-7: Scene plans and recording

Start every plan from the template, then change it: `python3 mcs.py template plan line01 --write` (it is sized from
the voice's `lines.json` and already has the project's format). Check them all with `python3 mcs.py check`.

One plan = one scene: a fresh world (flat, or real terrain), a set, a player who acts, mobs, props and effects,
recorded with Flashback; each camera is exported as an MP4 into `engine/out/<name>/` with `log.json` (where everyone
was, tick by tick, and every named moment). Full field list: `engine/README.md`. Test plans in `engine/plans/` show every feature.

## Coordinates and time
- Positions are `[x, y, z]` **relative to the stage origin** (centre of block 0,0); `y = 0` is standing on the ground,
  so `~ ~-1 ~` in a command is the block under the origin.
- Time is in **scene ticks**: 20 = 1 second, from `t = 0`.

## The parts of a plan
```json
{
  "name": "line03",
  "length": 160,
  "stage": {"type": "natural", "seed": "scene"},
  "player": {"pos": [0, 0, -4], "face": [0, 1, 0]},
  "looks": {"skin": "skins/player.png", "model": "wide"},
  "setup": ["gamerule mob_griefing false", "summon creeper ~ ~ ~4 {PersistenceRequired:1b}"],
  "events": [{"after": "creeper.swell_start", "delay": 5, "cmd": "!ring 0 0 0 3 40"}],
  "actions": [{"t": 10, "do": "walk", "to": [0, 0, -0.5], "id": "step_in"},
              {"after": "creeper.swell_start", "delay": 1, "do": "sprint", "to": [3, 0, -12]}],
  "props": [{"id": "num", "text": "3", "color": "red", "at": [0, 2.5, 4], "in": {"after": "creeper.swell_start", "anim": "pop"}}],
  "watch": ["creeper"],
  "cameras": [
    {"name": "hook", "from": 0, "to": 60, "frame": {"subjects": ["player", "creeper"], "size": "wide", "angle": [35, 60], "height": [25, 14]}},
    {"name": "face", "from": 0, "to": 50, "frame": {"subjects": ["player"], "size": "close", "angle": 0, "height": 5}}
  ]
}
```
- **stage**: superflat by default, or `"natural"` real terrain (the engine finds a flat plains spot, or give `"at"`).
  `"dimension": "nether"` or `"end"` films there: give `"at": [x, y, z]` with y under the Nether's roof, found first
  with `/locate biome` in a world with the same seed. No structures, no grass platform: the real terrain is the set.
- **slow**: `[{"from": 18, "to": 58, "rate": 4}]` records those ticks at 4 game ticks a second so a heavy burst (a
  build popping in, thousands of blocks or dozens of mobs in one tick) lands one tick per frame instead of jumping.
  The video still plays at normal speed; only the recording takes longer. Use it for every big pop-in.
- **setup**: commands run once while staging (no leading slash). Build the set; summon every mob here so nothing pops in.
- **events**: timed commands `{"t": N}` or triggered `{"after": "<event>", "delay": N}`; repeat with `"every"`/`"until"`.
  Commands starting with `!` are scene specials: crack stages, mobs walking/facing/posing/aiming/following paths, health,
  sleep, timelapse, particle rings, outlines, ghost shapes, bumps (list in `engine/README.md`).
- **actions**: the player moves like a real player (an analog stick, never teleports): `walk`, `sprint`, `stop`, `look`,
  `jump`, `sneak`, `attack`, `use`, `mine` (breaks a block the real way), `dig`, `swing`, `slot`, `gamemode`.
  Also supports high-level choreography (`tools/choreo.py`):
  - `path`: `{"t": 10, "do": "path", "points": [[0,0,-2],[3,0,-2]], "sprint": true, "id": "route"}`
  - relative `by`: `{"t": 10, "do": "walk", "by": [0, 0, 4]}`
  - `sequence`: `{"t": 10, "do": "sequence", "steps": [{"do": "walk", "to": [0,0,-2]}, {"wait": 5, "do": "attack", "entity": "creeper"}]}`
  - `target`: drive any mob (`mobs` id/type) or `people` character from `actions`: `{"t": 15, "target": "c1", "do": "walk", "to": [2,0,0]}` (also `face`, `pose`, `path`, `charge`, `aim`, `sequence`).
- **mobs / player gear / set / models** (`tools/choreo.py`):
  - `player`: optional `hand`, `offhand`, `armor` (`{head, chest, legs, feet}`), `hotbar` (`[...]`).
  - `mobs`: `[{"id": "c1", "type": "creeper", "at": [0,0,4], "face": "player", "ai": true, "no_push": true}]` — auto-summons with `PersistenceRequired:1b`, tags, watch entry, and Warden `dig_cooldown`.
  - `set`: `floor`, `platform`, `wall`, `box` (`hollow`/`outline`), `block`, `pedestal` (pillar + floating item prop).
  - `models` (also in `visuals`): `assembly` (multi-part rigid model with `move`/`rot`), `hinge` (swinging door/gate/lid), `bridge` (blocks extending from `from` to `to`), `puppet` (6-part articulated figure with `motion`: `idle|wave|nod|walk`).
  - `cameras` presets: `frame` cameras accept `"preset": "hero_hook" | "two_shot" | "over_shoulder" | "orbit_reveal" | "top_down"`; `move` cameras accept `"subject": "player" | "<mob_id>"`.
- **props**: items, any block with its real model, or text in the game font that pop in, drop and squash, rise, grow,
  bob, spin, tilt on a pivot, move on keyframes, pop out, or land and become the real block. Each logs `<id>.landed` etc.
- **visuals**: 44 ready-made devices: towers with counters, bar charts, balance scales, gauges, loot walls, dice,
  wheels, timers, heatmaps, chunk outlines, paths, x-ray cutaways, pours, cranes, showcases, versus arenas... One line
  each in a plan; the list is in `engine/README.md` (Visuals). They're shortcuts, not limits: pick one only when it's
  the best way to show the idea, tweak it freely, combine them, or build something new. Every number should still
  be a physical thing that moves.
- **rules**: `freezeFluids`, `deadPlayerStays`, `orbsMerge`, ... for scenes the normal game would spoil.
- **looks / people**: the user's skin, extra characters with their own skins, your own textures for any block or item.
- **watch**: entity types logged every tick, so frame cameras can follow them and the edit can find their moments.
- **cameras**: `frame` cameras (preferred), moving `keys` cameras, fixed `pos`/`look`, or `pov` (first person with the
  real HUD: hearts, XP, hotbar). `"fps": 60` for slow motion. Every export uses shaders (Complementary Reimagined) by default; `"export": {"shaders": false}`
  for plain vanilla.

## Rules learned from real runs
- **Trigger on events, not guessed times** (`after`), so the picture happens on cue. Every named moment is in the log.
- **Hook shot**: the subject big and already moving by 0.5 s. For a mob that must move at t = 0, use `"freeze": false`,
  speed 0 in setup and back at t = 0.
- Never put the player between the camera and what the line is about. Leave room for motion.
- **Camera moves are short**: give a `move` a `from`/`to` of about 9 ticks (0.45 s), then hold the camera still. A move
  stretched over the whole plan reads as a slow drift, which the edit rules ban. Frame the subject at ~30-40 % of the
  frame height with room above its head for the line's graphic (see `shots.md`).
- Give each line's moment 2-3 cameras (wide, side, close) so the edit has choice.
- Mobs burn in daylight: record at night (`time set 18000`) and draw it as day at export (`"export": {"timeOfDay": 1000}`).
- Sleeping only works at night. Zombie loot and grass seeds fill the frame: `kill @e[type=item]` every few ticks.
- Mobs on one team with the player ignore them; use two teams with `collisionRule never` to stop pushing.
- Advancements pay XP: grant them in setup if XP matters. XP orbs only pull hard well inside 8 blocks.
- Props: things that exist when recording starts freeze in the replay, so props appear only from t = 0 on (the engine
  does this). Two subjects far apart look small in a tall frame: give each its own shot.
- Frame cameras don't see walls: on a cluttered set, pick an angle with a clear view and check the frames.

## Recording
```bash
python3 mcs.py check   <project>     # validate every plan (milliseconds, no Minecraft)
python3 mcs.py preview <project>     # record if needed + quarter-size preview sheets; the game stays open
python3 mcs.py film    <project>     # the real export (records again only the plans that changed)
```
(Use `python` on Windows. No bought Minecraft account or external launcher is required—Fabric Loom auto-downloads an
offline Minecraft sandbox on first run.) These call `engine/tools/scene.py run <plans> --preview|--export
--format <short|wide> --out <project>/scenes`, so recordings live in the project's `scenes/` folder and no shell
wildcard is needed (PowerShell doesn't expand `plans/*.json`). Add `--headless` on Linux without a display.
- **Format:** every plan films in its `"format"` (`"short"` 1080x1920 or `"wide"` 1920x1080); an explicit
  `"export": {"width", "height"}` wins. Keep all plans of one video in the same format.
- `check` validates plan JSON, `visuals`, `watch`/`frame` subjects, camera definitions, and `looks` files in milliseconds before starting Minecraft.
- Batch all plans together and pass `--keep-open` during `--preview` (and `--record` fact checks) so Gradle/Minecraft starts once instead of restarting per plan. Omit `--keep-open` on the final `--export` (or call `scene.py stop`) to close the game cleanly.
- Runs every plan: record, timing check (retakes if the machine was too busy), camera export, frames. A few minutes per scene.
- `--headless`: runs Minecraft inside a virtual display (`xvfb-run` on Linux) when there is no desktop display (headless Linux / SSH). Also supported on `python3 engine/tools/scene.py start [--wait-lock N] [--headless]`.
- `--preview` = the framing check before any real export: no shaders, quarter size, 10 fps, into `out/<name>/preview/`
  with `<camera>_sheet.jpg` contact sheets; reuses the recording if there is one. Preview until every sheet is right,
  then `--export` once.
- `--record` records only (for fact tests), `--export` re-exports the cameras from the saved replay (after changing
  cameras or `out/<name>/cameras.json`), `--keep-open` keeps the game for the next run, `stop` closes it.
- It stops by itself with a reason if anything goes wrong; read the end of `engine/run/scene-engine/game.log` for more.
- **Automatic QA** after every export (`QA ...` lines, saved to `<scene>/qa.json`): teleports, mobs or the player
  jittering in place ("bugging"), impossible speeds, very fast turns, falling through the floor, black or flat frames,
  flicker, a camera moving too fast, wrong video size. The run continues either way. Fix every `QA FAIL` (change the
  plan, then film that scene again: `python3 mcs.py film <project> <scene>`); watch the seconds of every `QA WARN`.
- **Check the frames** (`<scene>/frames/` and each MP4) before editing. Re-run only what's wrong.

## More rules learned from real runs (mobs, triggers, first person)
- **Check framing before any shader render** with `--preview` (contact sheets, no shaders). Placing cameras and props by working out angles cost a dozen
  re-renders: props above the frame, a lantern or tree in the lens, particles flying into a low camera.
- **Every re-record is a new take**: mob AI never repeats exactly. Anchor every cut to a logged event, not a tick:
  `"start": "marker#1.appear-0.66"`.
- **Trigger on real game state**: an `every: 1` event runs `execute ... unless entity @e[type=marker] run summon marker ~ ~ ~`
  when the condition is true (e.g. a Warden standing on a boat: `if block ~ ~-0.2 ~ air if entity @e[type=oak_boat,distance=..1.6]`;
  a mob seated: `execute as @e[type=zombie] on vehicle ...` summoning an `interaction`; a death: a `health` scoreboard
  objective and `@a[scores={hpw=..0}]`). Watch `marker` / `interaction`: the engine logs `marker#1.appear` and props
  pop on it with `"after": "marker#1.appear"`. A second marker with a tag gives a second event.
- **Live labels**: a `stat` visual's text can hold `{hp}` (also `{x}` `{y}` `{z}`): "{hp} HP" over a mob, read from the
  game. Size about 0.5 riding a mob; tick/cross verdicts about 1.0-1.2.
- **Wardens**: a summoned Warden digs back down within seconds unless it spawns with
  `Brain:{memories:{"minecraft:dig_cooldown":{value:{},ttl:24000L}}}`. Setting its anger NBT did nothing; it targets the
  player only after hearing footsteps within ~16 blocks, and attacks only while the footsteps keep coming (normal
  walking legs; tiny shuffles make no step sounds).
- **`!walkmob` sets positions on the ground**, so a mob walks through entities (boats). Use real AI when an entity
  interaction is the point.
- **Mobs walk around a boat on open ground**: funnel them (a 2-wide lane, boat in the middle) to make them meet it.
- **First person**: a `pov` export plus `band` shows the HUD twice (small original under the big band). Use a
  log-keyed camera instead (`keys` from the player's logged position, looking at the target) + `band` from the pov.
  At eye height a mob 1-2 blocks away is just a dark slab; offset it over the shoulder (1 back, 0.55 right, +0.25 up).
- **A burst of props + particles in one tick hitches the recording** (frozen frames): put a `slow` window over it.
- **Particles near a low camera fill the lens with big squares**: keep `poof` and wide spreads away from cameras.
