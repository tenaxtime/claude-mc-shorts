# Step 5: Shot plan

These rules are measured on vertical Shorts (the `short` format). For a 16:9 long-form video (`wide`), read
`references/wide.md` too: it says which numbers change (pace, cut rate, framing, captions).

## The rules that matter most
1. **The picture shows what the words say, at that moment.** Read each sentence against its shot. If the shot needs
   words the line doesn't have, drop the shot or change the line. Never show the opposite of the line to make a
   "contrast" (on "they can't hear you sneak", don't show him running).
2. **Every claim gets a visualization that SHOWS it.** Lava pools lit up, the poison made visible, the spawn rule made
   physical. A mob standing still is not a visualization. This is the most common fault, by far.
3. **Show the named action itself.** "Ghasts fire" = the mouth opens and the fireball leaves it, in frame. Show the
   throw AND the hit, the cause AND the result, with its sound.
   **Act out what the voice describes.** When a line describes something happening ("the Warden charges at you",
   "it climbs onto your boat"), cut to a quick shot of exactly that happening, even a 1-2 s one, even if it adds a
   shot. A line about an action never plays over a still or unrelated picture.
4. **An action never appears before the line that names it.**
5. **No dead time.** Every shot starts a few frames before the first motion. Nobody stands around for 3 seconds.
   Slow motion is only for the moment of action.
6. **The logic has to hold on screen.** Viewers spot items that appear from nowhere, a gap in a "sealed" box, a mob
   popping into its start position, a character teleporting. Characters walk or are cut away from; they never jump.
   Mobs never walk through blocks. Clear stuck arrows between shots.
7. **One continuous camera per action** (throw → flight → landing → reaction), with any speed change inside that
   same angle. Not three angles on one event.

## The creative bar
- **Every line is something built, transformed or happening on camera.** Never a flyover with a number pasted on top.
  "How long is it" = a tape measure shooting out along it; "the bed dries up" = the water flipping to dirt in a wave;
  "six million blocks of water" = a giant bucket tipping into it. Ask of every line: what gets built, poured, flipped,
  stacked or broken here?
- **Make it satisfying:** counters that tick as each thing lands, a burst of the block's own particles and a short rising
  pop on every block that appears, things built under or around the character. If you can imagine it, build it.
- **Every row of the shot plan names what is built, transformed or added for that line** (the Build column below).
  "Just film it" is not an entry: a prop that drops in, a build that grows, a counter, a game effect made big.
  **When the user asks for props, graphics or animations, every line gets one**, from the visuals library (changed
  to fit) or built new. A Short with an empty Build cell fails the check before showing.
- **Props must look real and premium.** A clock is a real clock face with moving hands, not the flat clock item. A
  seed reveal is the game's own Create New World screen typing it, not a page of text.

## Motion (measured on Shorts with millions of views)
- **Cut every 1.5-2 s** (a typical shot is ~1.5 s), when the idea or the subject changes, not on a timer. Lists are
  the exception: 0.6-0.8 s per item.
- **The camera either moves or is locked dead still. Never a slow drift.** A move lasts ~0.45 s with an even ease in and
  out (about `cubic-bezier(0.45, 0.05, 0.4, 1)`), then the camera locks. Most moves go toward or away from the subject
  (push in, pull back); fewer are orbits, tilts or pans. Between moves, the action is what moves.
- **Pick one camera style per Short; both reach millions:**
  - Always moving (tier lists, routes, "every level of player"): the camera moves in ~85 % of shots, and most shots
    open already moving.
  - Calm and cut (puzzles, "what if you were stuck"): the camera moves in ~30 % of shots. The subject or the graphic
    changes every 1-2 s instead.
- **The hook has the fastest camera of the Short**: a dive down a hole, a pull-back reveal, a push onto the action,
  in the first half second.
- **Motivated transitions**: a whip pan (~0.1-0.15 s of motion blur) chasing something that just left the frame, a
  camera tilt that becomes the reveal, a shape that match-cuts into the real world. About 3 whip pans per Short, at
  section changes only.
- **Transitions stay under ~10 % of cuts.** Each one has a job:
  - a white flash = time passes, or a jump to somewhere else;
  - a zoom blur (2-5 frames) = diving into a detail.

  Everything else is a hard cut; about a quarter of them land while the camera is moving on both sides.
- **Camera moves that read instantly:**
  - The F5 pull-out: the camera flies backwards out of the head into third person in ~0.25 s while an F5 key shows.
  - A dive straight down a shaft or hole into the next scene.
  - A pull-back along a striped tower, so the stripes read as height.
  - A top-down map shot for areas, radii and distances.
  - A faked fall: the character holds still while the wall scrolls past, with white speed lines.
  - An extreme close-up that fills the frame (a face, feet on an edge, the key item) as a punch.
  - A dutch tilt on a hit or a landing.
  - First person with the real HUD for using an item.
- **Following a moving thing**: match its speed to hold it, move slower to let it pull away, brake to let it go.
  In a vertical frame, arcs toward or away from the lens read better than sideways travel.
- **Frame loose.** The thing the line is about (the character or the prop) is ~30-40 % of the frame height:
  - centred left-right, its middle just above the middle of the frame;
  - the band above it (about 15-35 % down) holds the line's graphic: hearts, a label, a timer, a hotbar;
  - the caption sits below it (~60-64 % down);
  - subject, graphic and caption never overlap.

  Go big (60 %+ of the height) in only about 1 shot in 5, as a punch. A Short where most shots are big has no room
  for graphics and no contrast for its close-ups. Exception: **the hook**, where the character or the key object is
  big on frame 0, with nothing between it and the lens (no oar, fence post, leaf or arrow across it).
- **Every concept is a physical build in the world** the camera can travel along: a staircase for a doubling cost,
  a ceiling of blocks for a cap, a ring of mobs for a percentage roll, a row of items for "3 out of 4".
- **Exact rhythms**: identical events at fixed spacing, in a shape seen whole. Let the game's own timers make the
  second wave (death poofs follow kills by one second).
- **Props have weight**: arc, spin, bounce smaller, settle, THEN the label pops.
- **Small-animation timings (measured frame by frame):**

  | Animation | Timing |
  |---|---|
  | An icon or label pops in | 0 to full size in ~0.13 s, a small overshoot, settled by ~0.23 s |
  | A stamp | slams from ~140 % to 100 % in one frame, with a small shake of the picture under it |
  | An item lands in a slot; a key lights up | instant (one frame), on the word |
  | A counter rolls to its number | ~0.75 s, fast then slowing |
  | A timer runs out | ~2-3x real time, green → yellow → orange → red |
  | A hit | the character flashes red for ~0.23 s (the game's own hurt tint) |
- **Counters change on the physical event** (the block lands, the number ticks), never on their own clock.
- **The world persists**: earlier builds stay in the background of later shots.
- **Time of day, particles and game effects are free graphics**: dusk to night for "this takes forever", death
  poofs, potion swirls, hearts.

## Graphics
- **Use the game's own interface as the graphics kit**, made big. These look native; generic UI looks cheap:
  - hearts and hunger over the head, draining live;
  - a hotbar whose slots fill as each item is named;
  - the real menus (pause, Open to LAN, crafting, furnace);
  - the "You Died!" screen and the "Challenge Complete!" toast;
  - the TAB player list, a "joined the game" chat line, a settings button;
  - effect icons, the boss bar, a durability count ("130 / 131");
  - real item models, real UI sounds, the Minecraft font.
- **Drawn graphics, always in the Minecraft font:**
  - a measuring bracket with a fraction or a distance ("1/2", "+3/8", "23 blocks");
  - a counter that rolls;
  - a timer that changes colour as it runs out;
  - a key chip that lights up (F5, SHIFT);
  - a label or a light bulb or "?" over a head;
  - an "x1" badge;
  - a stamp;
  - a dashed outline for what's missing;
  - a glass bubble for hit-immunity;
  - a dashed radius ring seen from above;
  - a white void used as a diagram board.

  A graphic is on screen in roughly 60 % of seconds.
- **One colour code for captions and graphics:**

  | Colour | Means |
  |---|---|
  | Red | bad, danger, failure ("dead", "can't", "never") |
  | Yellow | items and numbers |
  | Aqua | the Nether, diamonds, mob names |
  | Green | good, success |
  | Purple | enchants and the End |
- **Never a graphic that repeats what the voice says** (a label reading "No teleport" while the voice says it).
  Captions already carry the words. Each graphic must show something the words can't, or make the moment spectacular.
- The Avoid list below is about flat overlays. It is never a reason to skip props, builds or effects in the world.
- **Avoid**:
  - generic non-Minecraft UI (web-style tooltip cards, icons from other games);
  - thick crude wireframe boxes;
  - floating damage numbers or labels that repeat the voice;
  - arrow diagrams;
  - pausing the game to explain.

  Tell it through real gameplay, slow motion and replay angles instead.
- A graphic lands **on its word or up to 0.25 s before it**, never after.
- **Captions**: small, below the subject (~60-64 % down), 1-3 words at a time, swapped instantly, Minecraft font,
  the key word in the colour code above.
- Shaders make the cinematic moments look premium. Plain vanilla does not look cheap for normal gameplay.
  Spend the visible effort on the hook, the sets and the payoff, not everywhere: over-polish everywhere reads as fake.
  (That is about stacking effects on every frame. It is never a reason to deliver a plain recording.)

## Shot plan format (`5-shots.md`)
```
| # | Words (exact) | On screen | Build (prop / graphic / effect) | Scene / camera | Effort |
| 1 | "<hook sentence, word for word>" | <the claim happening, big, moving by 0.5 s> | <what is built or added> | line01 / hook: frame, wide, orbit | ★ hook |
```
Then list the 2-3 ★ moments and what makes each one special. Group lines that share a place and an action into one
scene plan (step 6); a scene usually serves 1-3 lines.

## What the engine can show (so plan for it)
- Real gameplay acted from a plan: the player walks, sprints, looks, jumps, sneaks, hits, uses items, mines with real
  cracks, digs, sleeps; mobs walk to marks, face, pose, aim bows, follow paths; anything a command can do.
- Real terrain or a flat stage; your own sets from commands; time of day; shaders for cinematic shots.
- First person with the game's real HUD (hearts, XP bar and level, hotbar with durability), big enough for a phone.
- Props with weight: items and blocks that pop in, drop and squash, rise, grow, tilt and pour, land and become real
  blocks; numbers and labels in the game font.
- Slow motion (60 fps export), whip pans, the death screen, chat lines.
- The user's own skin and extra characters with their own skins; custom textures for any block or item.
Brackets, outlines, rings, bubbles, timers, counters, labels and chat lines are in the visuals library: use them in the
Minecraft font and the colour code above, and keep to the Avoid list.
