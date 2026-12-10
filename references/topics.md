# Step 1: Topics and formats

## The one rule that decides views: players have to WANT it
Measured across the biggest Minecraft explainer channels: the Shorts that do 2-5 million views are about **things
every player wants or argues about**: netherite, diamonds, emeralds, the End Portal, villager trades, Mending, XP,
the Warden, an unbeatable base, trapping a friend, escaping somewhere. The ones that stall at 100-200K are about
clever but niche mechanics (moon phases, an obscure potion, facts "hidden in the code").
**Production quality doesn't rescue a topic nobody wants.** The same creator's best-produced Short can be his
biggest miss because the topic was a real-world curiosity, not an in-game want.

So: **the topic is a want. The clever mechanic is the twist inside the video, never the topic.**

## Where good ideas come from
1. **Invent first, check second.** Start from the game's exceptions: rules with a surprising edge, numbers nobody
   would guess, two mechanics that interact in a way nobody expects. Write the idea down before you search anything.
   Once you've seen what's out there, the fresh angle is gone.
2. **The guess test.** For each idea ask: *could a normal player guess the answer?* If yes ("get an ender pearl",
   "use a totem"), drop it or find the twist past it. "Everyone knows that" kills a Short.
3. **Then check:** run `python3 scripts/yt_search.py "<query>"` (`python` on Windows) or search YouTube Shorts for the topic. If a big Short already told it the same way, either find the
   part they got wrong or left out, or drop it. Being first on a new update's feature is worth a lot; cover new
   features within days of release.

## Formats that work (pick one per Short)
- **"The perfect way to <want>"**: a step-by-step where each step is a real mechanic, ending with the result.
  Title pattern: "How To <everyday goal> Perfectly...", "The perfect way to <goal>!"
- **Escalation ladder**: you do X → "but smarter players..." counter it → you fix it → "but pro players..." →
  fix again. 4-5 rounds, each fix a small cliffhanger. Great for traps, bases, PvP, escapes.
- **"Stuck in <place> with nothing"**: a puzzle story in the second person. Each step must unlock the next through a
  **surprising** mechanic, and the stakes grow. List the place's resources and the links between them first. **If
  there aren't about 5 links that each surprise, don't write it**: it collapses into the obvious answer or a grind
  (repeating one action a hundred times is not interesting).
- **Tier list / "how every player"**: noob → average → pro → genius, each doing the same goal differently.
  Works, but viewers tire of the title; vary it.
- **Rarest / hardest / most <x>**: a ranked climb to a number nobody would guess. Put the number in sentence one.
- **A mechanic told as a mob's secret life**: a real rule framed as a story about what a mob "thinks" or "wants".
  Story framing beats a plain tip by a wide margin.
- **Myth bust**: "You think X. It actually does Y." Needs a hard number and proof on screen.
- **Experiment**: "What happens if <extreme>?" with a measurable result.

## Long-form (wide 16:9) topics
A long video needs a bigger want that holds 3-15 minutes: a full guide ("every way to get netherite, ranked"), a
challenge or a series of escalating tests. Build it from 5-10 Short-sized ideas, each a section with its own hook.
See `references/wide.md`.

## Pitch format (what to show the user)
For each of 5 pitches, one block:
```
1. <Title>  [format]
   Hook: "<the first sentence, word for word>"
   Why players want it: <one line>
   The twist nobody guesses: <one line>
   Already done? <what you found, or "nothing on-topic found">
```
Put your recommendation first and say why. If two pitches in a row get rejected, stop and say the topic family may be
the problem, rather than spinning out more of the same.

## Comment bait (use carefully)
Leaving out one obvious counter ("you forgot the totem!") makes people comment, and comments push the Short. Only
leave out things that are really counters, never something that makes the video wrong.
