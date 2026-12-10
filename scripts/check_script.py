#!/usr/bin/env python3
"""Proofread a voice-over script: a Short (default) or a wide long-form video.

Usage: python3 check_script.py script.txt [--format short|wide] [--wps N] [--max-seconds N]

  --format short   a YouTube Short (default): 4.0 words/s, at most 70 s, tight Shorts rules
  --format wide    a 16:9 long-form video: 2.8 words/s, up to 30 min; the Shorts-only rules are relaxed (length,
                   longer sentences, crutch openers per length, hedges and a subscribe ending only WARN) and it
                   checks the pacing of sections (paragraphs split by blank lines): a mini-hook every 30-60 s
  --wps / --max-seconds override the format's defaults (engine/tools/formats.py).

The script is plain text. One sentence per line is best; prose is split on . ! ?
Prints FAIL / WARN lines and a summary. Exit code 1 if anything FAILs, else 0.
Standard library only.
"""
import argparse
import os
import re
import sys
from collections import Counter

# the formats' pace and length targets come from the engine (<skill>/engine/tools/formats.py); these are used only
# if it can't be found
FALLBACK_FORMATS = {"short": {"wps": 4.0, "max_seconds": 70.0}, "wide": {"wps": 2.8, "max_seconds": 1800.0}}
FALLBACK_ALIASES = {"short": "short", "shorts": "short", "vertical": "short", "9:16": "short",
                    "wide": "wide", "long": "wide", "longform": "wide", "long-form": "wide", "horizontal": "wide", "16:9": "wide"}


def _load_formats():
    tools = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "engine", "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    try:
        import formats
        formats.FORMATS["short"]["wps"], formats.FORMATS["wide"]["max_seconds"], formats.normalize
        return formats
    except Exception:
        return None


FORMATS_MOD = _load_formats()


def format_defaults(name):
    """(format, words per second, max seconds) for a format name ("short" / "wide" or an alias)."""
    if FORMATS_MOD is not None:
        try:
            fmt = FORMATS_MOD.normalize(name)
        except ValueError as e:
            raise SystemExit(str(e))
        f = FORMATS_MOD.FORMATS[fmt]
        return fmt, float(f["wps"]), float(f["max_seconds"])
    fmt = FALLBACK_ALIASES.get(str(name or "short").strip().lower())
    if fmt is None:
        raise SystemExit(f"unknown format {name!r}: use short or wide")
    f = FALLBACK_FORMATS[fmt]
    return fmt, f["wps"], f["max_seconds"]

CRUTCH = {"but", "so", "now", "secretly", "actually", "just", "really", "basically", "literally"}
HEDGES = ["might", "maybe", "perhaps", "probably", "we don't know", "i think", "i guess", "kind of", "sort of",
          "possibly", "could be"]
STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "it", "is", "you", "your", "that", "this", "for", "with",
    "at", "be", "as", "if", "its", "it's", "are", "was", "by", "from", "they", "them", "their", "he", "she", "his",
    "her", "into", "out", "up", "one", "not", "no", "can", "will", "all", "every", "then", "than", "what", "when",
    "so", "but", "do", "does", "has", "have", "get", "gets", "i", "we", "my", "me", "there", "just",
}
ROMAN = re.compile(r"\b(?:II|III|IV|V|VI|VII|VIII|IX|X)\b")
GREETING = re.compile(r"^(hey|hi|hello|what's up|welcome|today|in this video)\b", re.I)


def sentences(text):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if len(lines) > 1:
        out = []
        for l in lines:
            parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", l) if p.strip()]
            out.extend(parts)
        return out
    return [p.strip() for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p.strip()]


def words(s):
    return re.findall(r"[A-Za-z0-9][A-Za-z0-9',.%-]*", s)


def norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--format", default="short", help="short (a YouTube Short, default) or wide (a 16:9 long-form video)")
    ap.add_argument("--wps", type=float, default=None, help="voice pace in words per second (default: the format's, "
                                                             "short 4.0, wide 2.8)")
    ap.add_argument("--max-seconds", type=float, default=None, help="longest the video may be (default: the format's, "
                                                                     "short 70, wide 1800)")
    a = ap.parse_args(argv)
    fmt, wps, max_s = format_defaults(a.format)
    if a.wps is not None:
        wps = a.wps
    if a.max_seconds is not None:
        max_s = a.max_seconds
    if wps <= 0:
        raise SystemExit("--wps must be more than 0")
    wide = fmt == "wide"

    with open(a.file, encoding="utf-8") as f:
        text = f.read()
    sents = sentences(text)
    if not sents:
        print("FAIL empty script")
        return 1
    fails, warns = [], []

    total = sum(len(words(s)) for s in sents)
    secs = total / wps
    # long-form: the Shorts limits per script scale with its length
    per_len = max(1, round(len(sents) / 20)) if wide else 1

    # Hook
    hook = sents[0]
    hw = len(words(hook))
    if GREETING.search(hook):
        fails.append(f'hook opens with a greeting/intro: "{hook}"')
    if hw > (24 if wide else 16):
        warns.append(f"hook is {hw} words; the shocking part should land in the first ~12")
    spelled = r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|hundred|thousand|million|billion|half|double|twice)\b"
    if not re.search(r"\d|never|always|secretly|only|every|nobody|zero|impossible|perfect|rarest|hardest|fastest|exactly", hook, re.I) \
            and not re.search(spelled, hook, re.I):
        warns.append("hook has no number and no strong claim word; is there a curiosity gap?")

    # Openers
    openers = [norm(words(s)[0]) if words(s) else "" for s in sents]
    for i in range(1, len(sents)):
        if openers[i] and openers[i] == openers[i - 1]:
            fails.append(f'sentences {i} and {i+1} both start with "{openers[i]}"')
    crutch_counts = Counter(o for o in openers if o in CRUTCH)
    for w, n in crutch_counts.items():
        if n > 2 * per_len:
            fails.append(f'"{w}" opens {n} sentences (max {2 * per_len})')
    all_words = [norm(w) for s in sents for w in words(s)]
    for w in CRUTCH - {"but", "so", "now"}:
        n = all_words.count(w)
        if n > 2 * per_len:
            warns.append(f'crutch word "{w}" used {n} times')

    # Repeats inside a sentence, hedges, numerals, long sentences
    for i, s in enumerate(sents, 1):
        ws = [norm(w) for w in words(s)]
        c = Counter(w for w in ws if w and w not in STOP and len(w) > 2 and not w.isdigit())
        for w, n in c.items():
            if n > 1:
                warns.append(f'sentence {i} repeats "{w}": "{s}"')
        low = " " + s.lower() + " "
        for h in HEDGES:
            if re.search(r"\b" + re.escape(h) + r"\b", low):
                (warns if wide else fails).append(f'sentence {i} hedges ("{h}"): "{s}"')
        if ROMAN.search(s):
            warns.append(f'sentence {i} has a Roman numeral; spell it out for the voice ("Fortune Three"): "{s}"')
        if len(ws) > (30 if wide else 22):
            warns.append(f"sentence {i} is {len(ws)} words; split it")

    if secs > max_s:
        fails.append(f"{secs:.0f} s at {wps:g} words/s is over the {max_s:.0f} s limit")
    if wide:
        if secs < 180:
            warns.append(f"~{secs / 60:.1f} min at {wps:g} words/s is short for a long-form video (aim for 3-15 min), "
                         f"or make it a Short")
        # sections: paragraphs split by blank lines; each needs a mini-hook (a question, a number, a turn) every 30-60 s
        paras = [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
        if len(paras) == 1 and secs > 90:
            warns.append("no sections: split the script into sections with blank lines, each opening on a mini-hook, "
                         "one every 30-60 s")
        else:
            for k, p in enumerate(paras, 1):
                ps = len(words(p)) / wps
                if ps > 90:
                    warns.append(f"section {k} runs ~{ps:.0f} s without a break; add a mini-hook every 30-60 s")
    if not wide and (sents[-1].lower().rstrip(".!") in {"subscribe", "like and subscribe"}
                     or re.search(r"\bsubscribe\b", sents[-1], re.I)):
        warns.append("the ending asks for a subscribe; end on the twist or punchline instead")

    for f in fails:
        print("FAIL", f)
    for w in warns:
        print("WARN", w)
    length = f"~{secs:.1f} s" if secs < 120 else f"~{secs / 60:.1f} min"
    print(f"\n{len(sents)} sentences, {total} words, {length} at {wps:g} words/s ({fmt}, limit {max_s:.0f} s). "
          f"{len(fails)} FAIL, {len(warns)} WARN.")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
