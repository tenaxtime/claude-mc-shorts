#!/usr/bin/env python3
"""The editor: voice + recorded scenes -> a finished video, 30 fps, -14 LUFS: a vertical Short (1080x1920, the
default) or, with "format": "wide", a 16:9 long-form video (1920x1080).

  python3 tools/edit.py edit.json [--mc-dir PATH]  -> the video, plus <out>_cuts.png (a frame at every cut, to check)
  python3 tools/edit.py edit.json --check          -> checks phrases, scenes, events, graphics, and every source's size
                                                      and length, without rendering

Everything is timed on the voice. Each shot starts on a word of the script (a phrase you quote), shows the recorded
moment you name, and lasts until the next shot starts, so every cut lands on the words and the picture always matches
what's being said.

edit.json:
{
  "format": "short",                          // "short" (1080x1920, 9:16, the default) or "wide" (1920x1080, 16:9)
  "size": [1080, 1920],                       // optional: an exact output size [w, h]; wins over "format"
  "voice": "voice.wav",                       // your recorded or generated narration
  "script": "script.txt",                     // optional: fixes the spelling of the word timings
  "words": "words.json",                      // optional: [{"w", "t0", "t1"}]; made with whisper.cpp if missing
  "out": "short.mp4",
  "scenes": "../out",                         // where scene.py put the recordings (default: out/ next to tools/)
  "shots": [
    {"at": 0, "src": "scene1/hook", "start": 8},
    {"at": "the fuse starts", "src": "scene1/pov", "start": "creeper#1.swell_start-0.3", "band": "scene1/pov"},
    {"at": "level ten", "src": "scene2/orbit", "start": "xpLevel@big_orb-1.0", "whip": true, "speed": 0.5}
  ],
  "captions": {"style": "minecraft", "keywords": {"creeper": "g", "boom": "r"}, "y": 1150, "max_words": 3},
  "sounds": [{"at": "level ten", "sound": "levelup", "vol": 0.8}, {"at": 12.4, "sound": "pop"}],
  "game_audio_db": -14
}
Shot fields:
  at      where it starts: 0, a phrase from the script ("the fuse starts"; add "#2" for its second time), or seconds
  src     "<scene>/<camera>": a camera video scene.py exported (film it in the same format as the edit)
  start   what the first frame shows: a scene tick, a logged event ("big_orb", "creeper#1.swell_start"), plus or
          minus seconds ("big_orb-0.3"), or "<column>@<event>" = the first tick after the event where that log
          column changes ("xpLevel@big_orb": the moment the level number changes)
  speed   0.5 = half-speed slow motion (export that camera at 60 fps)
  band    "<scene>/<pov camera>": the real HUD (hearts, XP bar, hotbar) from a first-person export, at the same moment.
          short: hearts, XP level and hotbar doubled in size as a strip along the bottom (y 1310); export the pov at
            1620x2880 with guiScale 5 (a pov shot of that size is cropped to its bottom-centre 1080x1920).
          wide: the whole HUD over the shot, bottom-centre, the size the game draws it at 1080p (guiScale 4), framed;
            export the pov at 1920x1080 (guiScale 4; the default 5 comes out as 4). A wide pov shot is used
            full-frame: its own HUD is already readable, so it needs no band.
  whip    a fast blurred whip into this shot, with a whoosh (use at a new place or section, about 3 per Short)
  burst   a white pixel burst over the cut into this shot, with a pop (a punchy reveal; use it once or twice)
  grade   an extra ffmpeg filter for this shot (e.g. "eq=gamma=1.2"); experimental: not used in a test edit yet
  shake   [seconds into the shot, ...]: an impact shake that dies away
  punch   [seconds into the shot, ...]: a quick zoom punch-in that eases back
  split   {"src": "<scene>/<camera>", "start": ...}: two views side by side (the middle half of each)
Sources are never stretched: each is scaled to cover the frame and centre-cropped. Before rendering (and with --check)
every source is measured: a camera whose shape differs from the video's gets a warning (it will be centre-cropped:
re-export it in this format), and a shot that needs more seconds than its video has after "start" gets a warning and
holds its last frame for the missing time, so the edit never runs short or drifts off the voice.
Captions: "y" is the top of the caption line (short: 1150, just above the HUD band, which starts at 1310; wide: 860,
  near the bottom, above the HUD). "max_words" per caption (short 3, wide 4). "style": "minecraft" (the game's own
  font, from your installed game; short scale 7, wide 5), "plain", or "none" (no captions; "captions": false does the
  same). Key words in colour:
  w white, y yellow, a aqua, r red, g green, p purple, o orange.
Graphics ("graphics": [...]), drawn in the game's own font, each with "at" and "until" (a phrase) or "dur" (seconds):
  {"kind": "text", "text": "25x", "color": "y", "size": 12, "x": 540, "y": 700}   big text that pops in and out
                                             (defaults: short size 12 at 540, 700; wide size 10 at 960, 380)
  {"kind": "death_screen", "score": 0}       the death screen; the cursor clicks Respawn (with the real click sound)
  {"kind": "chat", "text": "<Friend> bro"}   a chat line, bottom left ("y": short 1000, wide 760)
  {"kind": "iris", "x": 540, "y": 760, "radius": 260}   a spyglass iris closing on a point, then opening
                                             (defaults: short 540, 760, 260; wide 960, 480, 240)
  {"kind": "flash", "dur": 0.2}              a white flash on an impact
  Positions are pixels of the output; with a custom "size" the defaults scale with it.
Sounds: whoosh, pop, click, levelup, orb, hit, explode (from your installed game where needed), or a file path.
"""
import difflib
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import formats  # noqa: E402  (tools/formats.py: the video formats, standard library only)

ROOT = Path(__file__).resolve().parent.parent
W, H, FPS = 1080, 1920, 30   # the default (short) size; each build resolves its own (resolve_format) and uses that
CUT_LEAD = 0.08        # a cut lands just before its word
CAP_LEAD = 0.15        # captions lead their first word a little (exactly on the onset they read as late)
COL = {"w": (255, 255, 255), "y": (255, 222, 40), "a": (64, 230, 240), "r": (255, 72, 72), "g": (90, 230, 90),
       "p": (200, 110, 255), "o": (255, 160, 40)}
POV_CROP = "crop=1080:1920:270:960"   # a short's 1620x2880 first-person export -> its bottom-centre 1080x1920

# Where things go in each format, in pixels of its own size (1080x1920 / 1920x1080); a custom "size" scales them.
#   cap_*: caption top, font scale (and the smaller one for a caption wider than cap_max_w), plain font size
#   death: "You Died!" scale and y, score scale and y, the two buttons' y
LAYOUTS = {
    "short": {"base": (1080, 1920), "cap_y": 1150, "cap_scale": 7, "cap_small": 5, "cap_max_w": 1000, "cap_font": 78,
              "max_words": 3, "band_y": 1310, "band_gui": None, "text_size": 12, "text_y": 700,
              "iris_y": 760, "iris_r": 260, "iris_far": 1400, "chat_y": 1000, "chat_scale": 5, "chat_w": 640,
              "death": (9, 470, 4, 640, 860, 960)},
    "wide": {"base": (1920, 1080), "cap_y": 860, "cap_scale": 5, "cap_small": 4, "cap_max_w": 1700, "cap_font": 56,
             "max_words": 4, "band_y": None, "band_gui": 4, "text_size": 10, "text_y": 380,
             "iris_y": 480, "iris_r": 240, "iris_far": None, "chat_y": 760, "chat_scale": 4, "chat_w": 560,
             "death": (8, 240, 4, 400, 560, 656)},   # the game's own death screen at 1080p, GUI scale 4
}


def even(v):
    return max(2, int(round(float(v) / 2)) * 2)


def resolve_format(cfg):
    """(format, width, height) of an edit: "size" [w, h] wins (its shape names the format), else "format" (default
    short). Exits with a clear message on a bad value."""
    try:
        fmt = formats.normalize(cfg.get("format"))
    except ValueError as e:
        sys.exit(f'edit.json "format": {e}')
    size = cfg.get("size")
    if not size:
        w, h = formats.size(fmt)
        return fmt, w, h
    ok = isinstance(size, (list, tuple)) and len(size) == 2 and all(
        isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 16 for v in size)
    if not ok:
        sys.exit(f'edit.json "size" must be [width, height] in pixels (at least 16), e.g. [1920, 1080]; got {size!r}')
    w, h = even(size[0]), even(size[1])
    shape = formats.format_of_size(w, h)
    if cfg.get("format") and shape != fmt:
        print(f'note: "size" {w}x{h} is {shape} but "format" says {fmt}: the size wins, laid out as {shape}')
    return shape, w, h


def layout(fmt, w, h):
    """Default positions and sizes for a w x h video in this format (exactly LAYOUTS at the format's own size)."""
    base = LAYOUTS[fmt]
    k = min(w / base["base"][0], h / base["base"][1])

    def px(v):
        return None if v is None else int(round(v * k))

    def sc(v):
        return max(1, int(round(v * k)))
    ts, ty, ss, sy, b1, b2 = base["death"]
    L = {"fmt": fmt, "w": w, "h": h, "k": k,
         "cap_y": px(base["cap_y"]), "cap_scale": sc(base["cap_scale"]), "cap_small": sc(base["cap_small"]),
         "cap_max_w": px(base["cap_max_w"]), "cap_font": px(base["cap_font"]), "max_words": base["max_words"],
         "band_y": px(base["band_y"]), "band_gui": None if base["band_gui"] is None else base["band_gui"] * k,
         "text_size": sc(base["text_size"]), "text_y": px(base["text_y"]),
         "iris_y": px(base["iris_y"]), "iris_r": px(base["iris_r"]), "iris_far": px(base["iris_far"]),
         "chat_x": px(20), "chat_y": px(base["chat_y"]), "chat_scale": sc(base["chat_scale"]), "chat_w": px(base["chat_w"]),
         "death": (sc(ts), px(ty), sc(ss), px(sy), px(b1), px(b2)),
         "button_w": px(800), "button_h": px(80), "button_text": sc(4)}
    cx = w // 2
    L["pointer"] = ((cx + px(220), px(b1) + px(380)), (cx + px(60), px(b1) + px(35)))   # from below onto Respawn
    return L


def cover(w, h):
    """Scale a source to cover a w x h frame and cut the centre: never stretched, whatever shape it was filmed in."""
    return f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"


def hold(seconds):
    """Hold the last frame this many more seconds (a source that runs out before its shot ends)."""
    return f",tpad=stop_mode=clone:stop_duration={seconds:.3f}" if seconds and seconds > 0 else ""


def thumb_size(w, h):
    """Contact-sheet thumbnail size: the video's shape, 384 px on its long side (216x384 for a Short)."""
    m = max(w, h)
    return even(w * 384 / m), even(h * 384 / m)


def probe(f):
    """(width, height, seconds) of a video, or None if ffprobe can't read it."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height:format=duration", "-of", "json", str(f)],
                           capture_output=True, text=True, check=True)
        j = json.loads(r.stdout)
        st = j["streams"][0]
        return int(st["width"]), int(st["height"]), float(j["format"]["duration"])
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, IndexError, TypeError):
        return None


def hud_band(fmt, w, h, lay, src, gui=5):
    """The "band": an ffmpeg filter that cuts the HUD out of a first-person export of size *src* (filmed asking for HUD
    scale *gui*; Minecraft may allow less, formats.gui_scale) and sizes it, and where it goes: (filter, (x, y)).
      short  hearts, XP level and the left of the hotbar, doubled, as a strip across the whole width at y 1310
             (from the 1620x2880 guiScale-5 export: crop=540:210:330:2670, scaled to 1080x420)
      wide   the whole HUD (hearts, XP bar and level, hotbar, food) bottom-centre, as big as the game draws it at
             1080p with GUI scale 4, in a thin dark frame (it brings a strip of the first-person picture with it)"""
    bw, bh = int(src[0]), int(src[1])
    s = formats.gui_scale(bw, bh, gui)
    cx = (bw // s) // 2 * s          # the HUD's centre line (the game centres it on whole GUI pixels)
    bottom = (bh // s) * s
    if fmt == "short":
        cw, ch = 108 * s, 42 * s
        ow, oh = w, even(w * 210 / 540)
        return (f"crop={cw}:{ch}:{cx - 96 * s}:{bottom - ch},scale={ow}:{oh}:flags=neighbor",
                (0, lay["band_y"] if lay.get("band_y") is not None else int(round(1310 * lay["k"]))))
    t = lay.get("band_gui") or 4 * lay["k"]
    cw, ch = 186 * s, 44 * s             # the hotbar is 182 GUI px wide; hearts start 39 above the bottom
    ow, oh = even(186 * t), even(44 * t)
    return (f"crop={cw}:{ch}:{cx - 93 * s}:{bottom - ch},scale={ow}:{oh}:flags=neighbor,"
            f"drawbox=x=0:y=0:w=iw:h=ih:color=black@0.55:t={max(2, int(round(t)))}", ((w - ow) // 2, h - oh))


def run(cmd):
    subprocess.run(cmd, check=True)


def dur(f):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)]).decode())


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


# ------------------------------------------------------------------ game assets (from the user's own game, never shipped)
GRADLE = Path(os.environ.get("GRADLE_USER_HOME") or Path.home() / ".gradle")   # where the dev game's files are


def launcher_dir(windows=os.name == "nt", env=os.environ):
    """Primary standard Minecraft launcher directory (or MC_DIR if set)."""
    if env.get("MC_DIR"):
        return Path(env["MC_DIR"]).expanduser()
    if windows:
        return Path(env.get("APPDATA") or Path.home() / "AppData" / "Roaming") / ".minecraft"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/minecraft"
    return Path.home() / ".minecraft"


def launcher_dirs(windows=None, env=os.environ, mc_dir=None):
    """Ordered candidate Minecraft installation / launcher directories for this OS."""
    if windows is None:
        windows = os.name == "nt"
    dirs = []
    explicit = mc_dir or env.get("MC_DIR")
    if explicit:
        dirs.append(Path(explicit).expanduser())
    if windows:
        appdata = Path(env.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        dirs.extend([appdata / ".minecraft", appdata / "PrismLauncher"])
    elif sys.platform == "darwin":
        app_sup = Path.home() / "Library/Application Support"
        dirs.extend([app_sup / "minecraft", app_sup / "PrismLauncher"])
    else:
        home = Path.home()
        data_home = Path(env.get("XDG_DATA_HOME") or home / ".local/share")
        dirs.extend([
            home / ".minecraft",
            home / ".var/app/com.mojang.Minecraft/.minecraft",
            data_home / "PrismLauncher",
            data_home / "multimc",
            home / ".tlauncher",
        ])
    seen, out = set(), []
    for d in dirs:
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


LAUNCHER = launcher_dir()


def _mc_version():
    with open(ROOT / "gradle.properties", encoding="utf-8") as f:
        return [l.split("=", 1)[1].strip() for l in f if l.startswith("minecraft_version")][0]


def _jar_candidates(base, mc):
    """Yield candidate client JAR paths inside a Minecraft, PrismLauncher, MultiMC, or Loom directory."""
    if base.is_file() and base.suffix == ".jar":
        yield base
        return
    yield base / f"{mc}/minecraft-client.jar"
    yield base / f"versions/{mc}/{mc}.jar"
    yield base / f"libraries/com/mojang/minecraft/{mc}/minecraft-{mc}-client.jar"
    inst_root = base / "instances"
    if inst_root.is_dir():
        for inst in sorted(inst_root.iterdir()):
            if inst.is_dir():
                yield inst / ".minecraft" / f"versions/{mc}/{mc}.jar"
                yield inst / "minecraft" / f"versions/{mc}/{mc}.jar"


def _asset_dirs(base):
    """Yield candidate assets/ directories inside a Minecraft, PrismLauncher, MultiMC, or Loom directory."""
    if (base / "indexes").is_dir() and (base / "objects").is_dir():
        yield base
    yield base / "assets"
    inst_root = base / "instances"
    if inst_root.is_dir():
        for inst in sorted(inst_root.iterdir()):
            if inst.is_dir():
                yield inst / ".minecraft" / "assets"
                yield inst / "minecraft" / "assets"


def _search_roots(mc_dir=None):
    """Priority order: 1) explicit --mc-dir / MC_DIR, 2) Gradle Fabric Loom cache, 3) standard & third-party launchers."""
    explicit = mc_dir or os.environ.get("MC_DIR")
    roots = []
    if explicit:
        roots.append(Path(explicit).expanduser())
    roots.append(GRADLE / "caches/fabric-loom")
    for d in launcher_dirs(env=os.environ, mc_dir=None):
        if not explicit or d != Path(explicit).expanduser():
            roots.append(d)
    return roots


def game_jar(mc_dir=None):
    mc = _mc_version()
    for root in _search_roots(mc_dir=mc_dir):
        for p in _jar_candidates(root, mc):
            if p.exists():
                return p
    return None


def game_sound(name, tmp, mc_dir=None):
    """A vanilla sound (e.g. 'random/levelup') from the game's downloaded assets, as wav; None if not found."""
    for root in _search_roots(mc_dir=mc_dir):
        for base in _asset_dirs(root):
            if not base.is_dir():
                continue
            for idx in sorted(base.glob("indexes/*.json"), key=os.path.getmtime, reverse=True):
                with open(idx, encoding="utf-8") as f:
                    objs = json.load(f).get("objects", {})
                o = objs.get(f"minecraft/sounds/{name}.ogg")
                if o:
                    snd = base / "objects" / o["hash"][:2] / o["hash"]
                    if snd.exists():
                        out = Path(tmp) / (name.replace("/", "_") + ".wav")
                        run(["ffmpeg", "-v", "error", "-y", "-i", str(snd), "-ac", "2", "-ar", "48000", str(out)])
                        return out
    return None


def font_sheet(mc_dir=None):
    jar = game_jar(mc_dir=mc_dir)
    if not jar:
        return None
    from PIL import Image
    import io
    with zipfile.ZipFile(jar) as z:
        return Image.open(io.BytesIO(z.read("assets/minecraft/textures/font/ascii.png"))).convert("RGBA")


# ------------------------------------------------------------------ word timings
def _whisper_cli_path():
    found = shutil.which("whisper-cli")
    if found:
        return found
    for p in (ROOT / "whisper" / "Release" / "whisper-cli.exe", ROOT / "whisper" / "whisper-cli"):
        if p.exists():
            return str(p)
    return None


def whisper_words(voice, tmp):
    model = Path(os.environ.get("SCENE_WHISPER_MODEL", ROOT / "models" / "ggml-base.en.bin"))
    cli = _whisper_cli_path()
    w16 = Path(tmp) / "a16.wav"
    converted = False

    def ensure_w16():
        nonlocal converted
        if not converted:
            run(["ffmpeg", "-v", "error", "-y", "-i", str(voice), "-ar", "16000", "-ac", "1", str(w16)])
            converted = True

    if cli and model.exists():
        ensure_w16()
        base = Path(tmp) / "wh"
        subprocess.run([cli, "-m", str(model), "-f", str(w16), "-ml", "1", "-oj", "-of", str(base), "-l", "en", "-np"],
                       capture_output=True, check=True)
        out = []
        with open(str(base) + ".json", encoding="utf-8") as f:
            data = json.load(f)
        for s in data["transcription"]:
            raw = s["text"]
            if not raw.strip() or raw.strip().startswith("["):
                continue
            t0, t1 = s["offsets"]["from"] / 1000, s["offsets"]["to"] / 1000
            if raw.startswith(" ") or not out:
                out.append({"w": raw.strip(), "t0": t0, "t1": t1})
            else:
                out[-1]["w"] += raw.strip()
                out[-1]["t1"] = max(out[-1]["t1"], t1)
        return out

    # Pure-Python fallback in pyenv/: faster-whisper, then pywhispercpp
    try:
        from faster_whisper import WhisperModel
        ensure_w16()
        fw_model = os.environ.get("SCENE_FASTER_WHISPER_MODEL", "base.en")
        wm = WhisperModel(fw_model, device="cpu", compute_type="int8")
        segments, _ = wm.transcribe(str(w16), language="en", word_timestamps=True)
        out = []
        for seg in segments:
            for wd in (getattr(seg, "words", None) or []):
                txt = (wd.word or "").strip()
                if not txt:
                    continue
                out.append({"w": txt, "t0": round(float(wd.start), 3), "t1": round(float(wd.end), 3)})
        return out
    except ImportError:
        pass

    try:
        from pywhispercpp.model import Model as WhisperCppModel
        ensure_w16()
        m = WhisperCppModel(str(model) if model.exists() else "base.en", print_realtime=False, print_progress=False)
        segs = m.transcribe(str(w16), max_len=1, token_timestamps=True)
        out = []
        for seg in segs:
            raw = getattr(seg, "text", "") or ""
            if not raw.strip() or raw.strip().startswith("["):
                continue
            t0 = round(float(getattr(seg, "t0", 0)) / 100.0, 3)
            t1 = round(float(getattr(seg, "t1", 0)) / 100.0, 3)
            parts = raw.strip().split()
            if len(parts) > 1:
                dt = (t1 - t0) / len(parts)
                for i, pw in enumerate(parts):
                    out.append({"w": pw, "t0": round(t0 + i * dt, 3), "t1": round(t0 + (i + 1) * dt, 3)})
            elif raw.startswith(" ") or not out:
                out.append({"w": raw.strip(), "t0": t0, "t1": t1})
            else:
                out[-1]["w"] += raw.strip()
                out[-1]["t1"] = max(out[-1]["t1"], t1)
        return out
    except ImportError:
        pass

    pycmd = "python" if os.name == "nt" else "python3"
    sys.exit(f'no word timings: provide "words" (e.g. from tts.py), or run `{pycmd} tools/scene.py setup --whisper`')


def fix_spelling(words, script):
    """Give the timed words the script's spelling ("10" -> "ten", "Gasts" -> "Ghasts"), keeping the times."""
    toks = script.split()
    a, b = [norm(w["w"]) for w in words], [norm(t) for t in toks]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    out = []
    for op, i0, i1, j0, j1 in sm.get_opcodes():
        if op == "equal" or (i1 - i0) == (j1 - j0):
            for k in range(i1 - i0):
                out.append({**words[i0 + k], "w": toks[j0 + k]})
        elif j1 > j0 and i1 > i0:      # a different split: spread the script words over the whisper span
            t0, t1 = words[i0]["t0"], words[i1 - 1]["t1"]
            for k in range(j1 - j0):
                out.append({"w": toks[j0 + k], "t0": t0 + (t1 - t0) * k / (j1 - j0), "t1": t0 + (t1 - t0) * (k + 1) / (j1 - j0)})
        elif j1 > j0:                  # script words whisper missed: squeeze in at the previous word's end
            t = out[-1]["t1"] if out else 0.0
            for k in range(j1 - j0):
                out.append({"w": toks[j0 + k], "t0": t, "t1": t})
    return out


def phrase_time(words, phrase):
    """Start time of a quoted phrase ("the fuse starts", "level ten#2" = its second time)."""
    n = 1
    if "#" in phrase:
        phrase, n = phrase.rsplit("#", 1)
        n = int(n)
    want = [norm(x) for x in phrase.split() if norm(x)]
    seen = 0
    for i in range(len(words) - len(want) + 1):
        if [norm(words[i + k]["w"]) for k in range(len(want))] == want:
            seen += 1
            if seen == n:
                return words[i]["t0"]
    sys.exit(f'phrase not found in the voice: "{phrase}"' + (f" (time {n})" if n > 1 else ""))


# ------------------------------------------------------------------ finding moments in the recordings
class Scene:
    def __init__(self, folder):
        self.dir = folder
        self.log = json.load(open(folder / "log.json"))
        plan = folder / "plan.json"
        self.plan = json.load(open(plan)) if plan.exists() else find_plan(folder.name)
        used = folder / "cameras_used.json"
        self.cams = {c["name"]: c for c in (json.load(open(used)) if used.exists() else self.plan.get("cameras", []))}
        self.rows = self.log["player"]["rows"]
        self.cols = self.log["player"]["columns"]

    def rec_at(self, anchor):
        """Replay tick for a start anchor, plus an offset in seconds."""
        off = 0.0
        if isinstance(anchor, (int, float)):
            return next((r[1] for r in self.rows if r[0] >= anchor), self.rows[-1][1]), 0.0
        m = re.match(r"^(.*?)([+-][\d.]+)?$", anchor)
        name, off = m.group(1), float(m.group(2) or 0)
        col = None
        if "@" in name:
            col, name = name.split("@", 1)
        ev = next((e for e in self.log["events"] if e["name"] == name), None)
        if ev is None:
            sys.exit(f'event "{name}" not in {self.dir.name}/log.json (logged: {", ".join(sorted({e["name"] for e in self.log["events"]}))})')
        rec = ev["rec"]
        if col:
            if col not in self.cols:
                sys.exit(f'"{col}" isn\'t a log column (columns: {", ".join(self.cols)})')
            c = self.cols.index(col)
            after = [r for r in self.rows if r[0] >= ev["t"]]
            rec = next((b[1] for a, b in zip(after, after[1:]) if b[c] != a[c]), rec)
        return rec, off

    def video_start(self, cam):
        """Replay tick of the first frame of this camera's video."""
        c = self.cams.get(cam, {})
        if "from" in c:
            f = c["from"]
            first = self.rows[0]
            return next((r[1] for r in self.rows if r[0] == f), first[1] - (first[0] - f))
        return max(0, self.log["lead"] - 10)

    def seconds(self, cam, anchor):
        rec, off = self.rec_at(anchor)
        return (rec - self.video_start(cam)) / 20 + 0.1 + off


def find_plan(name):
    for p in glob.glob(str(ROOT / "plans" / "**" / "*.json"), recursive=True):
        try:
            d = json.load(open(p))
        except Exception:
            continue
        if isinstance(d, dict) and d.get("name") == name:
            return d
    return {}


# ------------------------------------------------------------------ captions
def mc_caption(sheet, words, scale):
    from PIL import Image, ImageFilter

    def glyph(ch):
        o = ord(ch) if ord(ch) < 256 else ord("?")
        x, y = (o % 16) * 8, (o // 16) * 8
        g = sheet.crop((x, y, x + 8, y + 8))
        cols = [i for i in range(8) if any(g.getpixel((i, j))[3] > 0 for j in range(8))]
        return g.crop((0, 0, (max(cols) + 1) if cols else 3, 8))
    gs = []
    for i, (w, c) in enumerate(words):
        if i:
            gs.append((None, None))
        for ch in w:
            gs.append((glyph(ch), COL.get(c, COL["w"])))
    img = Image.new("RGBA", (sum((g.width + 1) if g else 4 for g, _ in gs) + 1, 9))
    for layer in (0, 1):                     # the game's own drop shadow, then the letters
        x = 0
        for g, c in gs:
            if g is None:
                x += 4
                continue
            col = tuple(v // 4 for v in c) if layer == 0 else c
            img.paste(Image.new("RGBA", g.size, (*col, 255)), (x + 1 - layer, 1 - layer), g)
            x += g.width + 1
    out = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
    soft = 3
    halo = Image.new("RGBA", (out.width + 4 * soft, out.height + 4 * soft))
    halo.paste(Image.new("RGBA", out.size, (0, 0, 0, 180)), (2 * soft, 2 * soft), out.split()[3])
    halo = halo.filter(ImageFilter.GaussianBlur(soft))
    halo.alpha_composite(out, (2 * soft, 2 * soft))
    return halo


def plain_caption(words, font_size=78):
    from PIL import Image, ImageDraw, ImageFont
    fonts = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/Library/Fonts/Arial Bold.ttf",
        str(Path(os.environ.get("WINDIR") or "C:/Windows") / "Fonts" / "arialbd.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf",
        "/usr/share/fonts/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/google-noto/NotoSans-Bold.ttf",
    ]
    if shutil.which("fc-match"):
        try:
            r = subprocess.run(["fc-match", "-f", "%{file}", "sans-serif:bold"], capture_output=True, text=True, timeout=3)
            fc = r.stdout.strip()
            if r.returncode == 0 and fc:
                fonts.append(fc)
        except Exception:
            pass
    f = None
    for p in fonts:
        if os.path.exists(p):
            try:
                f = ImageFont.truetype(p, font_size)
                break
            except OSError:
                continue
    if f is None:
        f = ImageFont.load_default(font_size)
    text = " ".join(w for w, _ in words)
    d0 = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    bw = int(d0.textlength(text, font=f)) + 40
    img = Image.new("RGBA", (bw, font_size + 40))
    d = ImageDraw.Draw(img)
    x = 20
    for i, (w, c) in enumerate(words):
        d.text((x, 10), w, font=f, fill=(*COL.get(c, COL["w"]), 255), stroke_width=7, stroke_fill=(0, 0, 0, 255))
        x += int(d.textlength(w + " ", font=f))
    return img


# ------------------------------------------------------------------ graphics
def pixel_burst(folder, frames=10, size=None):
    """A white blocky burst (big square pixels flying out from the middle and fading) as a see-through video of the
    video's size (default the short 1080x1920), laid over a cut: the punchy reveal the best Minecraft explainers use."""
    import math
    import random
    from PIL import Image
    vw, vh = size or (W, H)
    k = min(vw, vh) / 1080            # 1 for both formats' own sizes
    folder.mkdir(parents=True, exist_ok=True)
    rnd, B = random.Random(1), max(8, int(round(60 * k)))
    cx, cy = vw / 2, vh / 2
    cells = [(x, y) for x in range(0, vw, B) for y in range(0, vh, B)]
    keep = {c: rnd.random() for c in cells}
    for f in range(frames):
        u = f / (frames - 1)
        r_out, alpha = (160 + 1100 * u ** 0.7) * k, int(255 * (1 - u) ** 0.9)
        r_in = r_out * (0.1 + 0.8 * u)
        im = Image.new("RGBA", (vw, vh), (0, 0, 0, 0))
        px = im.load()
        for (x, y) in cells:
            d = math.hypot(x + B / 2 - cx, y + B / 2 - cy)
            if r_in <= d <= r_out and keep[(x, y)] < 0.9 - 0.5 * u:
                for yy in range(y, min(vh, y + B)):
                    for xx in range(x, min(vw, x + B)):
                        px[xx, yy] = (255, 255, 255, alpha)
        im.save(folder / f"b{f:02d}.png")
    mov = folder / "burst.mov"
    run(["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", str(folder / "b%02d.png"), "-c:v", "png", str(mov)])
    return mov


def ease_out_back(u, k=1.9):
    u = min(1.0, max(0.0, u))
    return 1 + (k + 1) * (u - 1) ** 3 + k * (u - 1) ** 2


def mc_line(sheet, words, scale):
    """Words [(text, colour)] in the game font at an integer scale, with its drop shadow (no halo)."""
    from PIL import Image
    im = mc_caption(sheet, words, 1)
    return im.resize((im.width * scale, im.height * scale), Image.NEAREST)


def button(sheet, label, w, hover, pressed, h=80, text=4):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((4, 4, w - 5, h - 5), fill=(90, 90, 90, 255) if pressed else (120, 120, 120, 255))
    d.rectangle((4, 4, w - 5, 9), fill=(170, 170, 170, 255))
    d.rectangle((4, h - 10, w - 5, h - 5), fill=(70, 70, 70, 255))
    if hover:
        d.rectangle((0, 0, w - 1, h - 1), outline=(255, 255, 255, 255), width=4)
    t = mc_caption(sheet, [(label, "w")], text)
    im.alpha_composite(t, ((w - t.width) // 2, (h - t.height) // 2 + 2))
    return im


POINTER = ["X..........", "XX.........", "XWX........", "XWWX.......", "XWWWX......", "XWWWWX.....", "XWWWWWX....", "XWWWWWWX...",
           "XWWWWWWWX..", "XWWWWWWWWX.", "XWWWWWXXXXX", "XWWXWWX....", "XWX.XWWX...", "XX..XWWX...", "X....XWWX..", ".....XWWX..", "......XX..."]


def pointer():
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (11 * 6, 17 * 6))
    d = ImageDraw.Draw(im)
    for y, row in enumerate(POINTER):
        for x, ch in enumerate(row):
            if ch != ".":
                d.rectangle((x * 6, y * 6, x * 6 + 5, y * 6 + 5), fill=(0, 0, 0, 255) if ch == "X" else (255, 255, 255, 255))
    return im


def render_graphic(g, sheet, length, folder, size=None, lay=None):
    """Draws a graphic frame by frame (30 fps, transparent, the video's size: default the short 1080x1920) and returns
    a .mov with alpha. *lay* is the video's layout() (default positions); made from *size* if not given."""
    import math
    from PIL import Image
    vw, vh = size or (W, H)
    L = lay or layout(formats.format_of_size(vw, vh), vw, vh)
    folder.mkdir(parents=True, exist_ok=True)
    kind = g.get("kind", "text")
    n = max(1, int(round(length * FPS)))
    for f in range(n):
        u = f / FPS
        fr = Image.new("RGBA", (vw, vh))
        if kind == "text":            # big text that pops in with an overshoot and pops out at the end
            scale = int(g.get("size", L["text_size"]))
            img = mc_caption(sheet, [(str(g["text"]), g.get("color", "y"))], scale)
            k = ease_out_back(u / 0.22) if u < 0.22 else (max(0.0, 1 - (u - (length - 0.15)) / 0.15) if u > length - 0.15 else 1.0)
            if k > 0.02:
                im = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.NEAREST)
                cx, cy = g.get("x", vw // 2), g.get("y", L["text_y"])
                fr.alpha_composite(im, (int(cx - im.width / 2), int(cy - im.height / 2)))
        elif kind == "death_screen":  # the game's death screen: red fade, "You Died!", the cursor clicks Respawn
            ts, ty, ss, sy, by1, by2 = L["death"]
            bw, bh, bt = L["button_w"], L["button_h"], L["button_text"]
            k = min(1.0, u / 0.18)
            grad = Image.new("RGBA", (1, 256))
            for y in range(256):
                q = y / 255
                grad.putpixel((0, y), (int(80 + 48 * q), int(48 * q), int(48 * q), int((96 + 64 * q) * k)))
            fr.alpha_composite(grad.resize((vw, vh)))
            if u >= 0.12:
                t = mc_caption(sheet, [(g.get("text", "You Died!"), "w")], ts)
                fr.alpha_composite(t, ((vw - t.width) // 2, ty))
                sc = mc_caption(sheet, [("Score:", "w"), (str(g.get("score", 0)), "y")], ss)
                fr.alpha_composite(sc, ((vw - sc.width) // 2, sy))
                fr.alpha_composite(button(sheet, "Respawn", bw, u >= 0.47, 0.58 <= u < 0.7, bh, bt), ((vw - bw) // 2, by1))
                fr.alpha_composite(button(sheet, "Title Screen", bw, False, False, bh, bt), ((vw - bw) // 2, by2))
                if g.get("click", True) and u >= 0.22:
                    m = min(1.0, (u - 0.22) / 0.25)
                    m = m * m * (3 - 2 * m)
                    (x0, y0), (x1, y1) = L["pointer"]
                    fr.alpha_composite(pointer(), (int(x0 + (x1 - x0) * m), int(y0 + (y1 - y0) * m)))
        elif kind == "iris":          # a spyglass-style iris: black closes to a circle on the subject, holds, opens
            from PIL import ImageDraw
            cx, cy, r_end = g.get("x", vw // 2), g.get("y", L["iris_y"]), g.get("radius", L["iris_r"])
            # it starts wide open: past the frame's farthest corner (a fixed 1400 in a short)
            far = L["iris_far"] or int(math.hypot(max(cx, vw - cx), max(cy, vh - cy))) + 20
            close, opn = 0.35, 0.25
            k = min(1.0, u / close) if u < length - opn else max(0.0, (length - u) / opn)
            k = k * k * (3 - 2 * k)
            r = int(r_end + (far - r_end) * (1 - k))
            fr = Image.new("RGBA", (vw, vh), (0, 0, 0, 255))
            ImageDraw.Draw(fr).ellipse((cx - r, cy - r, cx + r, cy + r), fill=(0, 0, 0, 0))
        elif kind == "flash":         # a white flash on an impact, fading out
            a = int(255 * max(0.0, 1 - u / max(0.05, length)) * g.get("strength", 0.85))
            fr = Image.new("RGBA", (vw, vh), (255, 255, 255, a))
        elif kind == "chat":          # a chat line, bottom left, the way the game shows it
            t = mc_caption(sheet, [(str(g["text"]), "w")], L["chat_scale"])
            bar = Image.new("RGBA", (max(t.width + 20, L["chat_w"]), t.height + 6), (0, 0, 0, 128))
            bar.alpha_composite(t, (10, 3))
            fr.alpha_composite(bar, (L["chat_x"], g.get("y", L["chat_y"])))
        fr.save(folder / f"{f:04d}.png")
    mov = folder.with_suffix(".mov")
    run(["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", str(folder / "%04d.png"), "-c:v", "qtrle", "-pix_fmt", "argb", str(mov)])
    return mov


def shot_graph(s, r, whip_out, size, lay):
    """ffmpeg inputs and filter graph for one shot: (inputs, filter_complex) with outputs [vo] and [ao].
    s: the shot from edit.json; r: its sources as resolved before rendering (build's pre-flight): d (seconds on
    screen), speed, src, ss, pov_crop, hold, and optional split / band; whip_out: the next shot whips in."""
    vw, vh = size
    d, speed = r["d"], r["speed"]
    cov = cover(vw, vh)
    ins = ["-ss", f"{r['ss']:.3f}", "-t", f"{d * speed + 0.2:.3f}", "-i", str(r["src"])]
    top = (POV_CROP + "," if r.get("pov_crop") else "") + f"{cov},setpts=(PTS-STARTPTS)/{speed},fps={FPS}" + hold(r.get("hold"))
    if s.get("whip"):        # the incoming half of the whip: 2 frames of heavy motion blur on the game picture
        top += ",gblur=sigma=55:sigmaV=1.5:enable='lt(t,0.067)'"
    if whip_out:
        top += f",gblur=sigma=55:sigmaV=1.5:enable='gt(t,{d - 0.067:.3f})'"
    fc = f"[0:v]{top}[top]"
    last = "top"
    if r.get("split"):   # two views side by side: the middle half of each
        sp = r["split"]
        ins += ["-ss", f"{sp['ss']:.3f}", "-t", f"{d * speed + 0.2:.3f}", "-i", str(sp["src"])]
        ni = ins.count("-i") - 1
        half = f"crop={vw // 2}:{vh}:{vw // 4}:0"
        fc += (f";[top]{half}[ta];[{ni}:v]{cov},setpts=(PTS-STARTPTS)/{speed},fps={FPS}{hold(sp.get('hold'))},{half}[tb]"
               f";[ta][tb]hstack=2,drawbox=x={vw // 2 - 2}:y=0:w=4:h={vh}:color=white@0.9:t=fill[split]")
        last = "split"
    if r.get("band"):    # the real HUD from a first-person export (hud_band: a strip in a short, bottom-centre in wide)
        b = r["band"]
        ins += ["-ss", f"{b['ss']:.3f}", "-t", f"{d * speed + 0.2:.3f}", "-i", str(b["src"])]
        bi = ins.count("-i") - 1
        hud, (bx, by) = b["hud"]
        fc += (f";[{bi}:v]{hud},setpts=(PTS-STARTPTS)/{speed}" + (f",fps={FPS}{hold(b['hold'])}" if b.get("hold") else "")
               + f"[band];[{last}][band]overlay={bx}:{by}:shortest=1[vb]")
        last = "vb"
    post = [f"fps={FPS}"]
    # impact shake and zoom punch (seconds into this shot), done as one per-frame zoom/pan
    shakes, punches = [float(x) for x in s.get("shake", [])], [float(x) for x in s.get("punch", [])]
    if shakes or punches:
        amp = f"{26 * lay['k']:g}"
        z = "1.05" if shakes else "1"
        for pt in punches:
            z += f"+if(gte(in_time,{pt:.3f}),0.12*exp(-(in_time-{pt:.3f})*9),0)"
        sx = "".join(f"+if(gte(in_time,{st:.3f}),{amp}*sin(in_time*61)*exp(-(in_time-{st:.3f})*7),0)" for st in shakes)
        sy = "".join(f"+if(gte(in_time,{st:.3f}),{amp}*cos(in_time*53)*exp(-(in_time-{st:.3f})*7),0)" for st in shakes)
        post.append(f"zoompan=z='{z}':x='iw/2-(iw/zoom/2){sx}':y='ih/2-(ih/zoom/2){sy}':d=1:s={vw}x{vh}:fps={FPS}")
    if s.get("grade"):
        post.append(s["grade"])
    fc += f";[{last}]{','.join(post)}[vo];[0:a]atempo={max(0.5, speed)},aresample=48000,apad[ao]"
    return ins, fc


# ------------------------------------------------------------------ main
def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("edit_json", help="path to edit.json")
    ap.add_argument("--mc-dir", help="path to a Minecraft installation directory (overrides MC_DIR)")
    ap.add_argument("--check", action="store_true", help="validate phrases, scenes, events and assets without rendering")
    args = ap.parse_args()
    if args.mc_dir:
        os.environ["MC_DIR"] = str(Path(args.mc_dir).expanduser().resolve())
    cfg_path = Path(args.edit_json).resolve()
    with open(cfg_path, encoding="utf-8") as f:
        cfg = json.load(f)
    here = cfg_path.parent
    voice = here / cfg["voice"]
    out = here / cfg.get("out", "short.mp4")
    scenes_dir = (here / cfg["scenes"]) if cfg.get("scenes") else ROOT / "out"
    tmp = tempfile.mkdtemp(prefix="edit-")
    try:
        build(cfg, here, voice, out, scenes_dir, tmp, check_only=args.check)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def build(cfg, here, voice, out, scenes_dir, tmp, check_only=False):
    from PIL import Image
    fmt, W, H = resolve_format(cfg)   # this edit's own size (the module's W, H stay the short default)
    L = layout(fmt, W, H)
    # words
    if isinstance(cfg.get("words"), list):
        words = cfg["words"]
    elif cfg.get("words") and (here / cfg["words"]).exists():
        with open(here / cfg["words"], encoding="utf-8") as wf:
            words = json.load(wf)
    else:
        words = whisper_words(voice, tmp)
        if cfg.get("script"):
            words = fix_spelling(words, (here / cfg["script"]).read_text(encoding="utf-8"))
        with open(here / (cfg.get("words") or "words.json"), "w", encoding="utf-8") as wf:
            json.dump(words, wf, indent=0, ensure_ascii=False)
    total = dur(voice) + float(cfg.get("tail", 0.35))

    # shots on the voice clock
    shots = []
    for k, s in enumerate(cfg["shots"]):
        at = s.get("at", 0)
        t = 0.0 if k == 0 else (float(at) if isinstance(at, (int, float)) else phrase_time(words, at) - CUT_LEAD)
        shots.append({**s, "t": max(0.0, t)})
    for a, b in zip(shots, shots[1:]):
        if b["t"] <= a["t"] + 0.2:
            sys.exit(f'shot at "{b.get("at")}" starts before or right on the previous one ({b["t"]:.2f} s vs {a["t"]:.2f} s)')
    scenes = {}

    def scene(name):
        if name not in scenes:
            f = scenes_dir / name
            if not (f / "log.json").exists():
                sys.exit(f"no recording for scene {name} in {scenes_dir} (run scene.py first)")
            scenes[name] = Scene(f)
        return scenes[name]

    # Pre-flight validation: resolve every scene, camera MP4, event anchor, graphic, and sound BEFORE encoding, and
    # measure every source (ffprobe): its shape against the video's, and whether it lasts as long as its shot
    warns, probed, mismatched = [], {}, {}

    def video(path):
        if path not in probed:
            probed[path] = probe(path)
        return probed[path]

    def fit(label, path, ss, need, speed):
        """(start, seconds of the shot its video can't fill) for reading *need* seconds of *path* from *ss*: warns if
        the video runs out (that time is then filled by holding its last frame: hold())"""
        p = video(path)
        if p is None:
            return ss, 0.0
        length = p[2]
        if ss > length - 0.1:
            new = max(0.0, length - 0.5)
            warns.append(f'{label} starts at {ss:.2f} s but the video is only {length:.2f} s long: it shows from {new:.2f} s '
                         f'instead (fix "start", or export the camera longer)')
            ss = new
        missing = ss + need - length
        if missing > 0.02:
            warns.append(f"{label} needs {need:.2f} s of video from {ss:.2f} s but only {length - ss:.2f} s is left: "
                         f"{missing:.2f} s missing, so its last frame is held for {missing / speed:.2f} s (start earlier, "
                         f"or export the camera longer)")
            return ss, missing / speed
        return ss, 0.0

    def shape(label, k, wh):
        if wh and not formats.aspect_close(wh, (W, H)):
            mismatched.setdefault(label, [wh, []])[1].append(k + 1)

    def source(spec, what):
        sc_name, cam = spec.split("/", 1)
        sc = scene(sc_name)
        f = sc.dir / f"{cam}.mp4"
        if not f.exists():
            sys.exit(f"no video {f} (was the camera exported?)" + (f" ({what})" if what else ""))
        return sc, cam, f

    resolved_shots = []
    for k, s in enumerate(shots):
        d = (shots[k + 1]["t"] if k + 1 < len(shots) else total) - s["t"]
        speed = float(s.get("speed", 1.0))
        sc, cam, src = source(s["src"], "")
        c = sc.cams.get(cam, {})
        pov_crop = fmt == "short" and bool(c.get("pov", False)) and c.get("width") == 1620
        ss, held = fit(f"shot {k + 1} ({s['src']})", src, max(0.0, sc.seconds(cam, s.get("start", 0))), d * speed, speed)
        # hold: seconds of last frame added (a little more than missing; the shot is cut to length anyway)
        r = {"d": d, "speed": speed, "sc": sc, "cam": cam, "src": src, "ss": ss, "held": held,
             "hold": held + 0.25 if held else 0.0, "pov_crop": pov_crop}
        p = video(src)
        if p:
            shape(s["src"], k, (1080, 1920) if pov_crop else p[:2])
        if s.get("split"):
            sp = s["split"]
            ssc, scam, split_src = source(sp["src"], f"split of shot {k + 1}")
            sss, sheld = fit(f"shot {k + 1} split ({sp['src']})", split_src,
                             max(0.0, ssc.seconds(scam, sp.get("start", s.get("start", 0)))), d * speed, speed)
            r["split"] = {"src": split_src, "ss": sss, "hold": sheld + 0.25 if sheld else 0.0}
            p = video(split_src)
            if p:
                shape(sp["src"], k, p[:2])
        if s.get("band"):
            bsc, bcam, band_src = source(s["band"], f"band of shot {k + 1}")
            bss, bheld = fit(f"shot {k + 1} band ({s['band']})", band_src,
                             max(0.0, bsc.seconds(bcam, s.get("start", 0))), d * speed, speed)
            bc = bsc.cams.get(bcam, {})
            p = video(band_src)
            if p:
                bsize = p[:2]
            elif bc.get("width") and bc.get("height"):
                bsize = (int(bc["width"]), int(bc["height"]))
            else:
                pv = formats.FORMATS[fmt]["pov"]
                bsize = (pv["width"], pv["height"])
            r["band"] = {"src": band_src, "ss": bss, "hold": bheld + 0.25 if bheld else 0.0, "hud": hud_band(fmt, W, H, L, bsize, bc.get("guiScale", 5))}
        resolved_shots.append(r)
    there = "the " + fmt + " format" if formats.aspect_close((W, H), formats.size(fmt)) else f"{W}x{H}"
    for label, (wh, nums) in mismatched.items():
        warns.append(f"{'shot' if len(nums) == 1 else 'shots'} {', '.join(map(str, nums))}: {label} is {wh[0]}x{wh[1]} "
                     f"({formats.aspect_label(*wh)}) but this edit is {fmt} ({formats.aspect_label(W, H)}): it will be "
                     f"centre-cropped; re-export the camera in {there}")

    cc = cfg.get("captions", {})
    if cc is False or cc is None:
        cc = {"style": "none"}
    style = cc.get("style", "minecraft")
    gfx = cfg.get("graphics", [])
    sheet = font_sheet() if (style == "minecraft" or gfx) else None
    if gfx and sheet is None:
        sys.exit("graphics require the Minecraft font (start the game once or pass --mc-dir)")
    resolved_gfx = []
    for g in gfx:
        t0 = float(g["at"]) if isinstance(g["at"], (int, float)) else phrase_time(words, g["at"]) + float(g.get("offset", 0))
        if "until" in g:
            t1 = float(g["until"]) if isinstance(g["until"], (int, float)) else phrase_time(words, g["until"]) - CUT_LEAD
        else:
            t1 = t0 + float(g.get("dur", 2.0))
        if t1 <= t0:
            sys.exit(f"graphic '{g.get('kind', 'text')}' has end ({t1:.2f}s) <= start ({t0:.2f}s)")
        resolved_gfx.append((g, t0, t1))

    resolved_sounds = []
    for sd in cfg.get("sounds", []):
        at = sd["at"]
        t = float(at) if isinstance(at, (int, float)) else phrase_time(words, at)
        resolved_sounds.append((sd, t))

    for w in warns:
        print(f"WARN {w}")
    if check_only:
        print(f"edit check OK: {fmt} {W}x{H} ({formats.aspect_label(W, H)}), {len(shots)} shots, {len(resolved_gfx)} graphics, "
              f"{len(resolved_sounds)} sounds, {total:.2f} s" + (f", {len(warns)} warnings" if warns else ""))
        return

    parts = []
    for k, s in enumerate(shots):
        r = resolved_shots[k]
        ins, fc = shot_graph(s, r, k + 1 < len(shots) and bool(shots[k + 1].get("whip")), (W, H), L)
        p = Path(tmp) / f"s{k:02d}.mp4"
        run(["ffmpeg", "-v", "error", "-y", *ins, "-filter_complex", fc, "-map", "[vo]", "-map", "[ao]", "-t", f"{r['d']:.3f}",
             "-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(p)])
        parts.append(p)
        speed = r["speed"]
        print(f"shot {k + 1}: {s['t']:6.2f}-{s['t'] + r['d']:6.2f} s  {s['src']} from {r['ss']:.2f} s"
              + (f" + HUD {s['band']}" if s.get('band') else "") + (" whip" if s.get('whip') else "") + (f" x{speed}" if speed != 1 else "")
              + (f" (last frame held {r['held']:.2f} s)" if r.get("held") else ""))
    lst = Path(tmp) / "list.txt"
    # forward slashes (ffmpeg takes them on Windows too) and ' escaped, so any folder name works in the list
    lst.write_text("".join("file '" + p.as_posix().replace("'", "'\\''") + "'\n" for p in parts), encoding="utf-8")
    joined = Path(tmp) / "joined.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)])
    bursts = [s["t"] for s in shots if s.get("burst")]
    if bursts:   # white pixel bursts over those cuts (drawn once, laid over each)
        bmov = pixel_burst(Path(tmp) / "burst", size=(W, H))
        for bi, bt in enumerate(bursts):
            o = Path(tmp) / f"burst{bi}.mp4"
            run(["ffmpeg", "-v", "error", "-y", "-i", str(joined), "-itsoffset", f"{max(0.0, bt - 2 / FPS):.3f}", "-i", str(bmov),
                 "-filter_complex", "[0:v][1:v]overlay=0:0:eof_action=pass[v]", "-map", "[v]", "-map", "0:a?", "-c:v", "libx264",
                 "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p", "-c:a", "copy", str(o)])
            joined = o

    # captions
    keys, ycap, maxw = {norm(k): v for k, v in cc.get("keywords", {}).items()}, cc.get("y", L["cap_y"]), cc.get("max_words", L["max_words"])
    if style == "minecraft" and sheet is None:
        print("note: Minecraft font not found (start the game once or pass --mc-dir); using plain captions")
        style = "plain"
    chunks, cur = [], []
    for i, w in enumerate(words if style != "none" else []):
        cur.append(i)
        if (w.get("w") and w["w"][-1] in ".,:;?!") or len(cur) == maxw or i == len(words) - 1:
            chunks.append(cur)
            cur = []
    ovl = []
    for ci, ch in enumerate(chunks):
        t0 = 0.0 if ci == 0 else max(0.0, words[ch[0]]["t0"] - CAP_LEAD)
        t1 = words[chunks[ci + 1][0]]["t0"] - CAP_LEAD if ci + 1 < len(chunks) else min(total, words[ch[-1]]["t1"] + 0.6)
        ws = [(re.sub(r"[.,:;?!\"]+$", "", re.sub(r"^[\"']+", "", words[i]["w"])).upper(), keys.get(norm(words[i]["w"]), "w")) for i in ch]
        if style == "minecraft":
            im = mc_caption(sheet, ws, L["cap_scale"])
            if im.width > L["cap_max_w"]:
                im = mc_caption(sheet, ws, L["cap_small"])
        else:
            im = plain_caption(ws, L["cap_font"])
        p = Path(tmp) / f"c{ci:03d}.png"
        im.save(p)
        ovl.append((t0, t1, p))
    cur_v = joined
    for b0 in range(0, len(ovl), 25):
        batch = ovl[b0:b0 + 25]
        ins, fl, last = ["-i", str(cur_v)], [], "0:v"
        for k, (t0, t1, p) in enumerate(batch):
            ins += ["-i", str(p)]
            fl.append(f"[{last}][{k + 1}:v]overlay=x=(W-w)/2:y={ycap}:enable='between(t,{t0:.3f},{t1:.3f})'[v{k}]")
            last = f"v{k}"
        o = Path(tmp) / f"ov{b0}.mp4"
        run(["ffmpeg", "-v", "error", "-y", *ins, "-filter_complex", ";".join(fl), "-map", f"[{last}]", "-map", "0:a?",
             "-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p", "-c:a", "copy", str(o)])
        cur_v = o

    # graphics: big pop-in text, the death screen, chat lines (drawn in the game's own font)
    gfx = cfg.get("graphics", [])
    # where the edit moves the picture on purpose (cuts, whips, bursts, shakes, punches, iris/flash): written next to
    # the Short as <out>_fx.json so tools/check_smooth.py doesn't report those as jumpy motion
    fx_windows = []
    for k, s in enumerate(shots):
        if k:
            fx_windows.append([round(s["t"] - 0.15, 3), round(s["t"] + 0.15, 3), "whip" if s.get("whip") else "cut"])
        if s.get("burst"):
            fx_windows.append([round(s["t"], 3), round(s["t"] + 0.5, 3), "burst"])
        for st in s.get("shake", []):
            fx_windows.append([round(s["t"] + float(st), 3), round(s["t"] + float(st) + 0.9, 3), "shake"])
        for pt in s.get("punch", []):
            fx_windows.append([round(s["t"] + float(pt), 3), round(s["t"] + float(pt) + 0.6, 3), "punch"])
    if resolved_gfx:
        for gi, (g, t0, t1) in enumerate(resolved_gfx):
            mov = render_graphic(g, sheet, t1 - t0, Path(tmp) / f"g{gi}", size=(W, H), lay=L)
            o = Path(tmp) / f"gv{gi}.mp4"
            run(["ffmpeg", "-v", "error", "-y", "-i", str(cur_v), "-itsoffset", f"{t0:.3f}", "-i", str(mov), "-filter_complex",
                 "[0:v][1:v]overlay=0:0:eof_action=pass[v]", "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-crf", "16", "-preset", "fast",
                 "-pix_fmt", "yuv420p", "-c:a", "copy", str(o)])
            cur_v = o
            if g.get("kind") == "death_screen" and g.get("click", True):
                resolved_sounds.append(({"at": t0 + 0.58, "sound": "click", "vol": 0.9}, t0 + 0.58))
            if g.get("kind") in ("iris", "flash", "death_screen"):   # whole-picture effects: the smoothness check skips them
                fx_windows.append([round(t0, 3), round(t1, 3), g["kind"]])
            print(f"graphic {gi + 1}: {g.get('kind', 'text')} {t0:.2f}-{t1:.2f} s")

    # sound: game audio under the voice, whooshes on whips, placed sounds, then loudness
    fx = []

    def place(src, t, vol=1.0):
        w = Path(tmp) / f"fx{len(fx)}.wav"
        ms = int(max(0, t) * 1000)
        run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-af", f"volume={vol},adelay={ms}|{ms}", "-ac", "2", "-ar", "48000", str(w)])
        fx.append(w)
    whoosh = Path(tmp) / "whoosh.wav"
    run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=d=0.45:c=pink:a=0.5", "-af",
         "highpass=f=300,lowpass=f=5000,afade=t=in:d=0.15:curve=exp,afade=t=out:st=0.18:d=0.25,volume=0.8", "-ac", "2", "-ar", "48000", str(whoosh)])
    pop = Path(tmp) / "pop.wav"
    run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=520:d=0.09", "-af", "volume=0.4,afade=t=in:d=0.004,afade=t=out:st=0.02:d=0.07",
         "-ac", "2", "-ar", "48000", str(pop)])
    for s in shots:
        if s.get("whip"):
            place(whoosh, s["t"] - 0.22, 0.9)
        if s.get("burst"):
            place(pop, s["t"] - 0.02, 1.2)
    named = {"whoosh": lambda: whoosh, "pop": lambda: pop, "click": lambda: game_sound("random/click", tmp),
             "levelup": lambda: game_sound("random/levelup", tmp), "orb": lambda: game_sound("random/orb", tmp),
             "hit": lambda: game_sound("damage/hit1", tmp), "explode": lambda: game_sound("random/explode1", tmp)}
    for sd, t in resolved_sounds:
        src = named[sd["sound"]]() if sd["sound"] in named else here / sd["sound"]
        if src is None or not Path(src).exists():
            print(f"note: sound {sd['sound']} not found, skipped")
            continue
        place(src, t + float(sd.get("offset", 0)), float(sd.get("vol", 1.0)))
    gdb = float(cfg.get("game_audio_db", -14))
    ins = ["-i", str(cur_v), "-i", str(voice)] + sum((["-i", str(p)] for p in fx), [])
    n = 2 + len(fx)
    fl = [f"[0:a]aresample=48000:async=1:first_pts=0,volume={gdb}dB[g]", "[1:a]aresample=48000[vo]"] + [f"[{i}:a]anull[x{i}]" for i in range(2, n)]
    fl.append("[g][vo]" + "".join(f"[x{i}]" for i in range(2, n)) + f"amix=inputs={n}:normalize=0,asetpts=N/SR/TB,apad=whole_dur={total:.3f},"
              f"atrim=0:{total:.3f},loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]")   # loudnorm runs at 192 kHz: resample back
    run(["ffmpeg", "-v", "error", "-y", *ins, "-filter_complex", ";".join(fl), "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
         "-ar", "48000", "-b:a", "192k", "-t", f"{total:.3f}", "-movflags", "+faststart", str(out)])

    # a frame just after every cut, to check before anyone watches it (thumbnails in the video's own shape)
    tw, th = thumb_size(W, H)
    ims = []
    for k, s in enumerate(shots):
        p = Path(tmp) / f"k{k}.png"
        run(["ffmpeg", "-v", "error", "-y", "-ss", f"{min(total - 0.05, s['t'] + 0.3):.3f}", "-i", str(out), "-frames:v", "1", "-vf", f"scale={tw}:{th}", str(p)])
        ims.append(Image.open(p).convert("RGB"))
    cols = min(8, len(ims))
    sheet_img = Image.new("RGB", (tw * cols, th * ((len(ims) + cols - 1) // cols)))
    for i, im in enumerate(ims):
        sheet_img.paste(im, ((i % cols) * tw, (i // cols) * th))
    sheet_path = out.with_name(out.stem + "_cuts.png")
    out.with_name(out.stem + "_fx.json").write_text(json.dumps({"skip": fx_windows}, indent=0))
    sheet_img.save(sheet_path)
    lufs = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(out), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True).stderr
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", lufs)
    print(f"wrote {out} ({fmt} {W}x{H}): {dur(out):.2f} s, {len(shots)} shots, {m[-1] if m else '?'} LUFS; frames at each cut: {sheet_path}")
    try:   # QA on the finished video: voice cut off, long pauses, flash cuts, loudness ... (informs, never stops the edit)
        import qa
        qa.print_report(qa.check_edit(out, {**cfg, "format": fmt, "size": [W, H]}, words=words, shots=shots,
                                      here=here, total=total))
    except Exception as e:
        print(f"QA: check couldn't run ({e})")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _pyenv
    _pyenv.reexec()   # the engine's own Python (pyenv/: numpy + Pillow), made by `scene.py setup`
    main()
