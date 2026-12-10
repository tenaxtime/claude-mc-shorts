#!/usr/bin/env python3
"""mcs.py: one command to drive a Minecraft video project, step by step. Standard library only, Python 3.9+.

Made so ANY AI agent (big or small) can follow it: after every step, run `next` and do exactly what it prints.

  python3 mcs.py new <name> [--format short|wide] [--dir PATH]   make a project folder (default ./<name>/)
  python3 mcs.py next [<project>]                     the step you're on: what to read, what to do, exact commands
  python3 mcs.py template plan <scene> [--length T] [--write]   a valid starting scene plan (prints, or writes it)
  python3 mcs.py template edit [--write]              a starting edit.json: one shot per script line
  python3 mcs.py doctor                               check the machine (Java, ffmpeg, TTS, ...)
  python3 mcs.py setup [scene.py setup flags]         install what's missing
  python3 mcs.py script [<project>]                   check script.txt (pace, hook, hedging)
  python3 mcs.py voice [<project>] [tts.py flags]     script.txt -> voice.wav + words.json + lines.json
  python3 mcs.py check [<project>]                    validate plans/*.json offline (milliseconds)
  python3 mcs.py preview [<project>] [scene ...]      record if needed + quick preview contact sheets; game stays open
  python3 mcs.py film [<project>] [scene ...]         the real export of every scene (records first when needed)
  python3 mcs.py edit [<project>] [--check]           edit.json -> the finished video
  python3 mcs.py qa [<project>]                       the sanity checks again on the scenes and the video
  python3 mcs.py stop                                 close the game

<project> defaults to the current folder when it holds a project.json. On Windows type `python` instead of `python3`.
Every command prints what it did and what to run next. Nothing here needs anything but Python.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT / "engine"
TOOLS = ENGINE / "tools"
REFS = ROOT / "references"
WIN = os.name == "nt"
PY = "python" if WIN else "python3"

FORMATS = {   # mirrors engine/tools/formats.py (kept here so this script never needs the engine to start)
    "short": {"width": 1080, "height": 1920, "aspect": "9:16", "wps": 4.0, "seconds": "30-70 s", "out": "short.mp4",
              "cut": "every 1.5-2 s"},
    "wide": {"width": 1920, "height": 1080, "aspect": "16:9", "wps": 2.8, "seconds": "3-15 min", "out": "video.mp4",
             "cut": "every 2.5-5 s"},
}
STEPS = ["topic", "facts", "script", "voice", "shots", "plans", "film", "edit", "review"]


# ------------------------------------------------------------------ small helpers
def q(p: Any) -> str:
    """Quote a path or word for the user's shell, so copied commands work with spaces in folder names."""
    s = str(p)
    if WIN:
        return f'"{s}"' if (" " in s or not s) else s
    return shlex.quote(s)


def cmd_line(*parts: Any) -> str:
    return " ".join([PY] + [q(p) for p in parts])


def me(*args: Any) -> str:
    """A command line that runs this script."""
    return cmd_line(ROOT / "mcs.py", *args)


def norm_format(name: Optional[str]) -> str:
    key = (name or "short").strip().lower()
    aliases = {"shorts": "short", "vertical": "short", "9:16": "short", "long": "wide", "longform": "wide",
               "long-form": "wide", "horizontal": "wide", "16:9": "wide"}
    key = aliases.get(key, key)
    if key not in FORMATS:
        raise SystemExit(f"unknown format {name!r}: use short (9:16 Shorts) or wide (16:9 long-form)")
    return key


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return s or "project"


def text_of(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def filled(p: Path, min_chars: int = 20) -> bool:
    return len(text_of(p)) >= min_chars


def mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def run_tool(args: list[Any], capture: bool = False) -> subprocess.CompletedProcess:
    full = [sys.executable] + [str(a) for a in args]
    if capture:
        return subprocess.run(full, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return subprocess.run(full)


# ------------------------------------------------------------------ the project folder
class Project:
    def __init__(self, folder: Path):
        self.dir = folder.resolve()
        self.meta = json.loads(text_of(self.dir / "project.json") or "{}")
        self.format = norm_format(self.meta.get("format"))
        self.fmt = FORMATS[self.format]
        self.name = self.meta.get("name") or self.dir.name

    # files
    def f(self, name: str) -> Path:
        return self.dir / name

    @property
    def scenes(self) -> Path:
        return self.dir / "scenes"

    def plan_files(self) -> list[Path]:
        return sorted((self.dir / "plans").glob("*.json")) if (self.dir / "plans").is_dir() else []

    def plans(self) -> list[tuple[Path, str, dict]]:
        out = []
        for p in self.plan_files():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                d = {}
            name = d.get("name") if isinstance(d, dict) else None
            out.append((p, str(name or p.stem), d if isinstance(d, dict) else {}))
        return out

    def edit_cfg(self) -> dict:
        try:
            return json.loads(self.f("edit.json").read_text(encoding="utf-8"))
        except Exception:
            return {}

    def video(self) -> Path:
        return self.dir / (self.edit_cfg().get("out") or self.meta.get("out") or self.fmt["out"])

    def lines(self) -> list[dict]:
        try:
            return json.loads(self.f("lines.json").read_text(encoding="utf-8"))
        except Exception:
            return []


def find_project(arg: Optional[str]) -> Project:
    folder = Path(arg).expanduser() if arg else Path.cwd()
    if (folder / "project.json").is_file():
        return Project(folder)
    if arg and not folder.exists():
        raise SystemExit(f"no project folder {folder}. Make one first: {me('new', folder.name)}")
    raise SystemExit(
        f"{folder.resolve()} is not an mc-shorts project (no project.json).\n"
        f"Make one with: {me('new', '<short-topic-name>')}   (add --format wide for a 16:9 long-form video)\n"
        f"or pass the project folder: {me('next', '<project folder>')}"
    )


def default_parent() -> Path:
    """Where `new` puts projects: the current folder, but never inside the skill itself."""
    cwd = Path.cwd().resolve()
    try:
        cwd.relative_to(ROOT)
    except ValueError:
        return cwd
    parent = ROOT.parent
    return parent if parent.name != "skills" else Path.home() / "mc-shorts-projects"


# ------------------------------------------------------------------ new
STEPS_MD = """# {name}

A Minecraft {label} made with mc-shorts. Format: **{format}** ({width}x{height}, {aspect}).

Do the steps in order. After each one run:

    {next_cmd}

It checks this folder and prints exactly what to do next.

| # | Step | You make | Read first |
|---|---|---|---|
| 1 | Topic | `1-topic.md` | `references/topics.md` |
| 2 | Facts | `2-facts.md` | `references/script.md` Part 1 |
| 3 | Script | `script.txt` | `references/script.md` Parts 2-3 |
| 4 | Voice | `voice.wav`, `words.json`, `lines.json` | `references/tts.md` |
| 5 | Shot plan | `5-shots.md` | `references/shots.md` |
| 6 | Scene plans | `plans/*.json` | `references/plans.md` |
| 7 | Film | `scenes/<scene>/*.mp4` | `references/plans.md` (Recording) |
| 8 | Edit | `edit.json`, `{out}` | `references/edit.md` |
| 9 | Review | `9-upload.md` | `references/review.md` |
"""


def cmd_new(a: argparse.Namespace) -> int:
    fmt = norm_format(a.format)
    parent = Path(a.dir).expanduser().resolve() if a.dir else default_parent()
    folder = parent / slug(a.name)
    if (folder / "project.json").exists() and not a.force:
        print(f"project already exists: {folder}")
        print(f"next: {me('next', folder)}")
        return 0
    (folder / "plans").mkdir(parents=True, exist_ok=True)
    info = FORMATS[fmt]
    meta = {"name": a.name, "slug": slug(a.name), "format": fmt, "out": info["out"],
            "created": _dt.date.today().isoformat(), "skill": str(ROOT)}
    (folder / "project.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    (folder / "STEPS.md").write_text(STEPS_MD.format(
        name=a.name, label="Short" if fmt == "short" else "long-form video", format=fmt, width=info["width"],
        height=info["height"], aspect=info["aspect"], out=info["out"], next_cmd=me("next", folder)), encoding="utf-8")
    print(f"made project {folder}  ({fmt}: {info['width']}x{info['height']}, {info['aspect']})")
    print(f"next: {me('next', folder)}")
    return 0


# ------------------------------------------------------------------ templates
def plan_template(scene: str, fmt: str, length: int, prefix: str = "") -> dict:
    """A small plan that passes `scene.py check` and films something real: a player, a mob, a floor, 3 cameras."""
    w, h = FORMATS[fmt]["width"], FORMATS[fmt]["height"]
    end = max(20, int(length))
    return {
        "name": f"{prefix}{scene}",
        "format": fmt,
        "length": end,
        "player": {"pos": [0, 0, -3], "face": [0, 1, 3], "hand": "diamond_sword"},
        "set": [{"floor": "grass_block", "from": [-8, -8], "to": [8, 8]}],
        "setup": ["gamerule mob_griefing false"],
        "mobs": [{"id": "c1", "type": "creeper", "at": [0, 0, 3], "face": "player", "ai": False}],
        "actions": [{"t": 10, "do": "walk", "to": [0, 0, -1], "id": "step_in"}],
        "cameras": [
            {"name": "hook", "from": 0, "to": end, "preset": "hero_hook", "frame": {"subjects": ["player", "creeper"]}},
            {"name": "wide", "from": 0, "to": end, "frame": {"subjects": ["player", "creeper"], "size": "wide",
                                                             "angle": [30, 50], "height": 15}},
            {"name": "close", "from": 0, "to": end, "frame": {"subjects": ["creeper"], "size": "close", "angle": 0,
                                                              "height": 5}},
        ],
        "export": {"width": w, "height": h, "fps": 30},
    }


def _norm_word(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _line_phrases(p: Project) -> list[str]:
    """The first words of every script line, as heard in words.json when it exists (edit.py matches those)."""
    lines = [ln.strip() for ln in text_of(p.f("script.txt")).splitlines() if ln.strip()]
    if not lines:
        return []
    words: list[dict] = []
    try:
        words = json.loads(p.f("words.json").read_text(encoding="utf-8"))
    except Exception:
        words = []
    seq = [_norm_word(str(w.get("w", ""))) for w in words] if words else []
    starts: list[int] = []
    if seq:
        timings = p.lines()
        for row in timings:
            t0 = float(row.get("t0", -1))
            i = next((k for k, w in enumerate(words) if abs(float(w.get("t0", -9)) - t0) < 0.006), None)
            if i is not None:
                starts.append(i)
    if not seq or len(starts) != len(lines):   # fall back on the script's own words
        seq, starts = [], []
        for ln in lines:
            toks = [t for t in (_norm_word(x) for x in ln.split()) if t]
            starts.append(len(seq))
            seq.extend(toks)
    out = []
    for i in starts:
        want = [w for w in seq[i:i + 3] if w]
        if not want:
            out.append("")
            continue
        n = sum(1 for j in range(0, i + 1) if seq[j:j + len(want)] == want)
        out.append(" ".join(want) + (f"#{n}" if n > 1 else ""))
    return out


def edit_template(p: Project) -> dict:
    phrases = _line_phrases(p)
    plans = p.plans()
    srcs = []
    for _path, name, d in plans:
        cams = [c.get("name") for c in d.get("cameras", []) if isinstance(c, dict) and c.get("name")]
        srcs.append(f"{name}/{cams[0] if cams else 'hook'}")
    if not srcs:
        srcs = ["line01/hook"]
    shots = []
    for i, ph in enumerate(phrases or [""]):
        src = srcs[min(i, len(srcs) - 1)]
        shots.append({"at": 0 if i == 0 else ph, "src": src, "start": 0})
    cfg: dict[str, Any] = {
        "format": p.format,
        "voice": "voice.wav", "script": "script.txt", "words": "words.json",
        "out": p.meta.get("out") or p.fmt["out"],
        "scenes": "scenes",
        "shots": shots,
        "captions": {"style": "minecraft", "keywords": {}},
        "graphics": [],
        "sounds": [],
    }
    return cfg


def cmd_template(a: argparse.Namespace) -> int:
    if a.to:
        a.write = True
    proj: Optional[Project] = None
    try:
        proj = find_project(a.project)
    except SystemExit:
        if a.kind == "edit" or a.write:
            raise
    if a.kind == "plan":
        if not a.scene:
            raise SystemExit("give the scene name: " + me("template", "plan", "line01", "--length", "100"))
        fmt = norm_format(a.format or (proj.format if proj else "short"))
        length = a.length
        if length is None and proj is not None:   # size the scene from the voice when the line is known
            m = re.match(r"^line(\d+)$", a.scene)
            rows = proj.lines()
            if m and rows and 0 < int(m.group(1)) <= len(rows):
                length = int(rows[int(m.group(1)) - 1]["ticks"]) + 20
        prefix = f"{proj.meta.get('slug') or slug(proj.name)}-" if proj is not None else ""
        data = plan_template(a.scene, fmt, length or 100, prefix=prefix)
        dest = proj.dir / "plans" / f"{a.scene}.json" if proj is not None else None
        if a.to and proj is not None:
            dest = (proj.dir / a.to).resolve()
    else:
        assert proj is not None
        data = edit_template(proj)
        dest = proj.f("edit.json")
    text = json.dumps(data, indent=2) + "\n"
    if a.write:
        assert dest is not None
        if dest.exists() and not a.force:
            raise SystemExit(f"{dest} already exists (add --force to replace it)")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
        print(f"wrote {dest}")
        if a.kind == "plan":
            print("now change it to show this scene's idea (keep keys you don't understand as they are), then: "
                  + me("check", proj.dir))
        else:
            print("now set each shot's \"src\" camera and \"start\" event from 5-shots.md, then: "
                  + me("edit", proj.dir, "--check"))
    else:
        sys.stdout.write(text)
    return 0


# ------------------------------------------------------------------ the step machine
def _script_check(p: Project) -> tuple[bool, str]:
    if not filled(p.f("script.txt"), 10):
        return False, ""
    r = run_tool([ROOT / "scripts" / "check_script.py", p.f("script.txt"), "--format", p.format], capture=True)
    if r.returncode != 0 and "unrecognized arguments: --format" in (r.stderr or ""):
        r = run_tool([ROOT / "scripts" / "check_script.py", p.f("script.txt"), "--wps", str(p.fmt["wps"])], capture=True)
    return r.returncode == 0, (r.stdout or "") + (r.stderr or "")


def _plans_check(p: Project) -> tuple[bool, str]:
    files = p.plan_files()
    if not files:
        return False, ""
    r = run_tool([TOOLS / "scene.py", "check", *files, "--format", p.format], capture=True)
    if r.returncode != 0 and "unrecognized arguments" in (r.stderr or ""):
        r = run_tool([TOOLS / "scene.py", "check", *files], capture=True)
    return r.returncode == 0, ((r.stdout or "") + (r.stderr or "")).strip()


def _scene_state(p: Project) -> tuple[list[str], list[str], list[str]]:
    """(filmed and fresh, needs filming, qa notes) per plan."""
    ok, todo, notes = [], [], []
    for path, name, _d in p.plans():
        out = p.scenes / name
        used = out / "cameras_used.json"
        cams: list[str] = []
        try:
            cams = [c["name"] for c in json.loads(used.read_text(encoding="utf-8"))]
        except Exception:
            cams = []
        fresh = bool(cams) and all((out / f"{c}.mp4").exists() for c in cams) and mtime(out / "plan.json") >= mtime(path)
        (ok if fresh else todo).append(name)
        qa = out / "qa.json"
        if fresh and qa.exists():
            try:
                rep = json.loads(qa.read_text(encoding="utf-8"))
                levels = [i.get("level") for i in rep.get("issues", [])]
                nf, nw = levels.count("FAIL"), levels.count("WARN")
                if nf or nw:
                    notes.append(f"{name}: {nf} FAIL, {nw} WARN (see {qa})")
            except Exception:
                pass
    return ok, todo, notes


def _video_qa(p: Project) -> tuple[int, int, Path]:
    v = p.video()
    qa = v.with_name(v.stem + "_qa.json")
    try:
        rep = json.loads(qa.read_text(encoding="utf-8"))
        levels = [i.get("level") for i in rep.get("issues", [])]
        return levels.count("FAIL"), levels.count("WARN"), qa
    except Exception:
        return 0, 0, qa


def status(p: Project) -> tuple[list[bool], dict]:
    """Which of the 9 steps are done, plus what the checks found."""
    found: dict[str, Any] = {}
    done = [False] * 9
    done[0] = filled(p.f("1-topic.md"))
    done[1] = filled(p.f("2-facts.md"))
    sc_ok, sc_out = _script_check(p)
    found["script"] = sc_out
    done[2] = sc_ok
    done[3] = (p.f("voice.wav").exists() and p.f("words.json").exists()
               and mtime(p.f("voice.wav")) >= mtime(p.f("script.txt")))
    if done[3] and mtime(p.f("lines.json")) < mtime(p.f("words.json")):
        write_lines(p, quiet=True)   # the voice was made with tts.py directly: add the line timings
    done[4] = filled(p.f("5-shots.md"))
    pl_ok, pl_out = _plans_check(p)
    found["plans"] = pl_out
    done[5] = pl_ok
    filmed, todo, notes = _scene_state(p)
    found["filmed"], found["todo"], found["scene_qa"] = filmed, todo, notes
    done[6] = bool(filmed) and not todo
    v = p.video()
    scene_mp4s = [mtime(x) for x in p.scenes.glob("*/*.mp4")] if p.scenes.is_dir() else []
    newest_input = max([mtime(p.f("edit.json")), mtime(p.f("voice.wav"))] + scene_mp4s)
    done[7] = p.f("edit.json").exists() and v.exists() and mtime(v) >= newest_input
    nf, nw, qa = _video_qa(p)
    found["video_qa"] = (nf, nw, qa)
    done[8] = done[7] and filled(p.f("9-upload.md")) and nf == 0
    # a step only counts when every step before it is done (a stale voice makes the plans stale too)
    for i in range(1, 9):
        if not done[i - 1]:
            done[i] = False
    return done, found


def ref(name: str, extra: str = "") -> str:
    return q(REFS / name) + (f" ({extra})" if extra else "")


def step_text(i: int, p: Project, found: dict) -> list[str]:
    fmt, d = p.format, p.dir
    wide = fmt == "wide"
    wide_ref = [f"Also read: {ref('wide.md')} (what changes for 16:9 long-form)"] if wide else []
    words_target = "350-2500 words (3-15 min)" if wide else "115-250 words (30-70 s)"
    if i == 0:
        return [f"Read: {ref('topics.md')}"] + wide_ref + [
            "Do:",
            "  1. Invent 3-5 topic ideas players WANT (netherite, diamonds, traps, escapes, the Warden...).",
            f"  2. Check each is not already done: {cmd_line(ROOT / 'scripts' / 'yt_search.py', '<idea in a few words>')}",
            "  3. Pick the best one. In autopilot pick it yourself; only ask the user if they asked to choose.",
            f"  4. Write {q(d / '1-topic.md')} with 5 lines: Title, Format, Hook (sentence one, word for word),",
            "     Why players want it, The twist nobody guesses.",
            "Done when: 1-topic.md exists with those 5 lines.",
        ]
    if i == 1:
        return [f"Read: {ref('script.md', 'Part 1: Facts')}", "Do:",
                "  1. List every number and every 'this happens' claim the video will say.",
                "  2. For each one write its source: a Minecraft Wiki section, or an in-game test you ran.",
                f"     A test: {me('template', 'plan', 'fact01', '--length', '200', '--to', 'facts/fact01.json')}",
                "     then change it to set up the claim, and record it (no video, just the log):",
                f"     {cmd_line(TOOLS / 'scene.py', 'run', d / 'facts' / 'fact01.json', '--record', '--keep-open', '--out', d / 'facts')}",
                "     The numbers are in facts/<scene>/log.json (events, and positions/XP/health per tick).",
                "  3. Mark anything you could not confirm as UNCONFIRMED. It must NOT be said in the video.",
                f"  4. Write all of it to {q(d / '2-facts.md')} (claim | source | edition/version).",
                "Done when: 2-facts.md lists every claim with a source."]
    if i == 2:
        lines = [f"Read: {ref('script.md', 'Parts 2 and 3')}"] + wide_ref + ["Do:",
                 f"  1. Write {q(d / 'script.txt')}: plain text, ONE sentence per line, {words_target}.",
                 "  2. Line 1 is the hook: the surprising number or question. No greeting, no 'hey guys'.",
                 "  3. Only facts from 2-facts.md. No 'maybe', 'might', 'I think'. End on a twist, no outro.",
                 f"  4. Run the check and fix every FAIL and WARN, then run it again:",
                 f"     {me('script', d)}"]
        out = (found.get("script") or "").strip()
        if out:
            lines += ["Last check said:"] + ["  " + ln for ln in out.splitlines()[-12:]]
        lines.append("Done when: the check prints no FAIL.")
        return lines
    if i == 3:
        return [f"Read: {ref('tts.md')} only if this fails.", "Do: make the voice and the word timings:",
                f"  {me('voice', d)}",
                "  It uses the voice the user configured (or the free 'edge' voice). Don't pick a provider unless the",
                "  user asked for one. It writes voice.wav, words.json and lines.json (each line's start, end and",
                "  length in ticks: 20 ticks = 1 second).",
                "Done when: voice.wav, words.json and lines.json exist."]
    if i == 4:
        rows = p.lines()
        lines = [f"Read: {ref('shots.md')}"] + wide_ref + ["Do:",
                 f"  1. Write {q(d / '5-shots.md')}: a table with one row per script line:",
                 "     | # | Words (exact) | On screen | Build (prop / graphic / effect) | Scene / camera |",
                 "  2. Every row shows what its words say, at that moment, with something built or happening.",
                 f"  3. Group lines that happen in the same place into one scene (line01, line02, ...). Cut {p.fmt['cut']}."]
        if rows:
            lines.append("Line lengths from the voice (use them to size each scene's \"length\" in ticks):")
            for r in rows[:40]:
                lines.append(f"  L{int(r['line']):02d} {float(r['t0']):6.2f}-{float(r['t1']):6.2f}s  {int(r['ticks']):4d} ticks  {r.get('text', '')[:60]}")
        lines.append("Done when: 5-shots.md has a row for every line.")
        return lines
    if i == 5:
        lines = [f"Read: {ref('plans.md')}"] + wide_ref + [
                 f"Field reference (look up only what you need): {q(ENGINE / 'README.md')}", "Do:",
                 "  1. For each scene in 5-shots.md, start from a working template (it sizes the length from lines.json):",
                 f"     {me('template', 'plan', 'line01', '--write')}",
                 "  2. Change the set, player, mobs, actions and cameras to show that scene. Keep every scene's",
                 "     \"format\" as it is. Keep the name prefix (it keeps scenes of different projects apart).",
                 "  3. Validate all plans (fast, Minecraft not needed) and fix every error it prints:",
                 f"     {me('check', d)}"]
        out = (found.get("plans") or "").strip()
        if out:
            lines += ["Last check said:"] + ["  " + ln for ln in out.splitlines()[-12:]]
        lines.append("Done when: the check prints OK for every plan.")
        return lines
    if i == 6:
        todo = found.get("todo") or []
        lines = [f"Read: {ref('plans.md', 'Recording')}",
                 "A Minecraft window opens and acts by itself. Tell the user not to touch it until it's done.", "Do:",
                 "  1. Preview (records first if needed; quarter size; the game stays open):",
                 f"     {me('preview', d)}",
                 "  2. Open every *_sheet.jpg it prints. Subject in frame? Nothing blocking the view? If not, fix the",
                 "     plan (or scenes/<scene>/cameras.json) and preview again.",
                 "  3. Film the real export once the sheets look right:",
                 f"     {me('film', d)}",
                 "  4. Read every 'QA' and 'smooth:' line it prints. Fix FAIL items (they're visible bugs: teleports,",
                 "     jitter, black frames...) and film again. Look at WARN seconds in the video yourself."]
        if todo:
            lines.append(f"Scenes still to film: {', '.join(todo)}")
        for n in found.get("scene_qa") or []:
            lines.append(f"QA found: {n}")
        lines.append("Done when: every scene is exported (scenes/<scene>/*.mp4) after its last plan change.")
        return lines
    if i == 7:
        return [f"Read: {ref('edit.md')}"] + wide_ref + ["Do:",
                f"  1. Make a starting edit.json (one shot per script line): {me('template', 'edit', '--write')}",
                "  2. Pick each shot's camera from 5-shots.md: \"src\": \"<scene>/<camera>\". Set \"start\" to the logged",
                "     event that shows the action (the film step printed each scene's events, e.g. \"creeper#1.swell_start-0.3\").",
                "  3. Add caption colours (\"keywords\"), graphics and sounds only where 5-shots.md asks for them.",
                f"  4. Dry-run, fix every error, then render: {me('edit', d, '--check')}  then  {me('edit', d)}",
                "  5. Read the QA lines it prints at the end and open the *_cuts.png sheet it writes.",
                "Done when: the video exists and is newer than edit.json, the voice and the scenes."]
    nf, nw, qa = found.get("video_qa") or (0, 0, Path("?"))
    lines = [f"Read: {ref('review.md')}", "Do:",
             f"  1. Fix every QA FAIL ({nf} now) in {q(qa)}; look at every WARN second ({nw} now). Re-run "
             f"{me('qa', d)} after fixing.",
             "  2. Go through the review.md checklist. List the 3 worst problems and fix them.",
             f"  3. Write {q(d / '9-upload.md')}: Title, Description (say if a shot is a recreation), Tags.",
             f"  4. Close the game: {me('stop')}"]
    lines.append("Done when: no QA FAIL and 9-upload.md exists. Then give the user the video and 9-upload.md.")
    return lines


def cmd_next(a: argparse.Namespace) -> int:
    p = find_project(a.project)
    done, found = status(p)
    names = ["topic", "facts", "script", "voice", "shots", "plans", "film", "edit", "review"]
    print(f"mc-shorts project: {p.name}  [{p.format}: {p.fmt['width']}x{p.fmt['height']}, {p.fmt['aspect']}, "
          f"{p.fmt['seconds']}]")
    print(f"folder: {p.dir}")
    print("progress: " + "  ".join(f"[{'x' if ok else ' '}] {k + 1} {n}" for k, (ok, n) in enumerate(zip(done, names))))
    if all(done):
        print(f"\nALL DONE. Deliver {p.video()} and {p.f('9-upload.md')} to the user. (Game closed? {me('stop')})")
        return 0
    i = done.index(False)
    print(f"\nNEXT = STEP {i + 1} of 9: {names[i].upper()}")
    for ln in step_text(i, p, found):
        print(ln)
    print(f"\nWhen that's done, run: {me('next', p.dir)}")
    return 0


# ------------------------------------------------------------------ wrappers around the engine tools
def _select_plans(p: Project, names: list[str]) -> list[tuple[Path, str, dict]]:
    plans = p.plans()
    if not plans:
        raise SystemExit(f"no plans in {p.dir / 'plans'}. Start one with: {me('template', 'plan', 'line01', '--write')}")
    if not names:
        return plans
    pick = [x for x in plans if x[1] in names or x[0].stem in names]
    missing = [n for n in names if not any(n in (x[1], x[0].stem) for x in plans)]
    if missing:
        raise SystemExit(f"no plan named {', '.join(missing)} (plans: {', '.join(x[0].stem for x in plans)})")
    return pick


def cmd_script(a: argparse.Namespace) -> int:
    p = find_project(a.project)
    if not p.f("script.txt").exists():
        raise SystemExit(f"write {p.f('script.txt')} first (one sentence per line)")
    ok, out = _script_check(p)
    print(out.rstrip())
    print("script: OK" if ok else "script: fix every FAIL above, then run this again")
    return 0 if ok else 1


def cmd_voice(a: argparse.Namespace, extra: list[str]) -> int:
    p = find_project(a.project)
    if not filled(p.f("script.txt"), 10):
        raise SystemExit(f"write {p.f('script.txt')} first")
    r = run_tool([TOOLS / "tts.py", "speak", p.f("script.txt"), "--out", p.f("voice.wav"), "--words", p.f("words.json"),
                  *extra])
    if r.returncode != 0:
        print(f"voice: failed (see above). Providers and fixes: {REFS / 'tts.md'}")
        return r.returncode
    write_lines(p)
    return 0


def write_lines(p: Project, quiet: bool = False) -> None:
    """lines.json: each script line's start, end, length and ticks, kept next to the script for sizing plans."""
    say = (lambda *_a: None) if quiet else print
    try:
        words = json.loads(p.f("words.json").read_text(encoding="utf-8"))
    except Exception:
        say("voice: no words.json (this voice gave no word timings and Whisper isn't installed). Add word timings with "
              f"{cmd_line(TOOLS / 'scene.py', 'setup', '--whisper')} and run the voice step again.")
        return
    sys.path.insert(0, str(TOOLS))
    try:
        import tts  # type: ignore[import-not-found]
        rows = tts.summarize_script_timings(text_of(p.f("script.txt")), words)
    except Exception as e:   # the timing summary is a convenience: never fail the voice step over it
        say(f"voice: couldn't work out line timings ({e})")
        return
    p.f("lines.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    total = max((float(w.get("t1", 0)) for w in words), default=0.0)
    say(f"lines: {p.f('lines.json')} ({len(rows)} lines, voice {total:.1f} s = {round(total * 20)} ticks)")


def cmd_check(a: argparse.Namespace) -> int:
    p = find_project(a.project)
    files = [x[0] for x in _select_plans(p, [])]
    r = run_tool([TOOLS / "scene.py", "check", *files, "--format", p.format])
    return r.returncode


def cmd_preview(a: argparse.Namespace) -> int:
    p = find_project(a.project)
    files = [x[0] for x in _select_plans(p, a.scenes)]
    args = [TOOLS / "scene.py", "run", *files, "--preview", "--keep-open", "--out", p.scenes, "--format", p.format]
    if a.headless:
        args.append("--headless")
    rc = run_tool(args).returncode
    print(f"\npreview sheets: {p.scenes}/<scene>/preview/*_sheet.jpg. Look at every one, then: {me('film', p.dir)}")
    return rc


def cmd_film(a: argparse.Namespace) -> int:
    p = find_project(a.project)
    chosen = _select_plans(p, a.scenes)
    have = [x[0] for x in chosen if mtime(p.scenes / x[1] / "replay.zip") >= mtime(x[0]) > 0
            and (p.scenes / x[1] / "log.json").exists()]
    fresh = [x[0] for x in chosen if x[0] not in have]
    rc = 0
    common = ["--out", p.scenes, "--format", p.format, "--keep-open"] + (["--headless"] if a.headless else [])
    if fresh:   # never recorded, or the plan changed since: record + export
        rc |= run_tool([TOOLS / "scene.py", "run", *fresh, *common]).returncode
    if have:    # recorded with the current plan: export the cameras again from the saved replay
        rc |= run_tool([TOOLS / "scene.py", "run", *have, "--export", *common]).returncode
    print(f"\nfilm: {'done' if rc == 0 else 'some scenes FAILED (see above)'}. The game is still open for quick re-films; "
          f"close it with {me('stop')} when you're finished. Next: {me('next', p.dir)}")
    return rc


def cmd_edit(a: argparse.Namespace) -> int:
    p = find_project(a.project)
    if not p.f("edit.json").exists():
        raise SystemExit(f"no edit.json yet. Make a starting one: {me('template', 'edit', '--write')}")
    args = [TOOLS / "edit.py", p.f("edit.json")] + (["--check"] if a.check else [])
    if a.mc_dir:
        args += ["--mc-dir", a.mc_dir]
    return run_tool(args).returncode


def cmd_qa(a: argparse.Namespace) -> int:
    p = find_project(a.project)
    targets: list[Any] = [p.scenes / name for _path, name, _d in p.plans() if (p.scenes / name / "log.json").exists()]
    if p.video().exists() and p.f("edit.json").exists():
        targets.append(p.f("edit.json"))
    if not targets:
        print("qa: nothing filmed or edited yet")
        return 0
    return run_tool([TOOLS / "qa.py", *targets]).returncode


def passthrough(tool: str, sub: str, extra: list[str]) -> int:
    return run_tool([TOOLS / tool, sub, *extra]).returncode


# ------------------------------------------------------------------ main
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="mcs.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new", help="make a project folder")
    n.add_argument("name")
    n.add_argument("--format", default="short", help="short (9:16 Shorts, default) or wide (16:9 long-form)")
    n.add_argument("--dir", help="parent folder (default: the current folder)")
    n.add_argument("--force", action="store_true")
    x = sub.add_parser("next", help="what to do now")
    x.add_argument("project", nargs="?")
    t = sub.add_parser("template", help="print or write a starting plan or edit.json")
    t.add_argument("kind", choices=("plan", "edit"))
    t.add_argument("scene", nargs="?", help="scene name for a plan (line01, line02, ...)")
    t.add_argument("--length", type=int, help="plan length in ticks (default: from lines.json, else 100)")
    t.add_argument("--format", help="short or wide (default: the project's)")
    t.add_argument("--project", help="project folder (default: the current folder)")
    t.add_argument("--write", action="store_true", help="write it into the project instead of printing it")
    t.add_argument("--to", help="write it to this path inside the project (e.g. facts/fact01.json); implies --write")
    t.add_argument("--force", action="store_true", help="replace an existing file")
    for name in ("script", "voice", "check", "qa"):
        s = sub.add_parser(name)
        s.add_argument("project", nargs="?")
    for name in ("preview", "film"):
        s = sub.add_parser(name)
        s.add_argument("project", nargs="?")
        s.add_argument("scenes", nargs="*", help="only these scenes (default: all)")
        s.add_argument("--headless", action="store_true", help="Linux without a display: run in xvfb")
    e = sub.add_parser("edit")
    e.add_argument("project", nargs="?")
    e.add_argument("--check", action="store_true", help="validate without rendering")
    e.add_argument("--mc-dir", help="a Minecraft install to take the font and sounds from")
    for name in ("doctor", "setup", "stop", "status"):
        sub.add_parser(name)
    return ap


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("doctor", "setup", "stop", "status"):
        return passthrough("scene.py", argv[0], argv[1:])
    ap = build_parser()
    if argv and argv[0] == "voice":   # everything but the project goes to tts.py speak (e.g. --voice, --speed)
        rest = argv[1:]
        project = None
        if rest and not rest[0].startswith("-") and (Path(rest[0]).expanduser() / "project.json").is_file():
            project, rest = rest[0], rest[1:]
        return cmd_voice(argparse.Namespace(project=project), rest)
    a = ap.parse_args(argv)
    if a.cmd in ("preview", "film") and a.project and not (Path(a.project) / "project.json").exists() \
            and (Path.cwd() / "project.json").exists():
        a.scenes, a.project = [a.project] + list(a.scenes), None   # `film line02` inside a project folder
    handlers = {"new": cmd_new, "next": cmd_next, "template": cmd_template, "script": cmd_script, "check": cmd_check,
                "preview": cmd_preview, "film": cmd_film, "edit": cmd_edit, "qa": cmd_qa}
    return handlers[a.cmd](a) or 0


if __name__ == "__main__":
    sys.exit(main())
