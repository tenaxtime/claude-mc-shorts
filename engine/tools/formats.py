"""Video formats shared by scene.py, edit.py, qa.py and mcs.py. Standard library only.

  short   1080x1920, 9:16 vertical: YouTube Shorts, TikTok, Reels (the default and the main focus)
  wide    1920x1080, 16:9 horizontal: normal long-form YouTube videos

A plan or an edit.json picks one with "format": "short" | "wide". An explicit size ("export": {"width", "height"} in a
plan, "size": [w, h] in an edit) always wins over the format.

First person ("pov": true cameras): Minecraft sizes its HUD by the GUI scale, and caps that scale so at least
320x240 GUI pixels fit the frame (gui_scale() below). FORMATS[...]["pov"] is the export each format wants:
  short   1620x2880, guiScale 5: edit.py crops the bottom-centre 1080x1920 for the shot and the HUD for the "band"
  wide    1920x1080, guiScale 4 (the most 1080 rows allow; the default 5 comes out as 4): used full-frame, the
          HUD already readable; the "band" lays that HUD over another shot, bottom-centre, the size the game draws it
"""
from __future__ import annotations

from typing import Any, Mapping

DEFAULT_FORMAT = "short"

FORMATS: dict[str, dict[str, Any]] = {
    "short": {
        "width": 1080,
        "height": 1920,
        "aspect": "9:16",
        "label": "vertical Short (9:16)",
        "wps": 4.0,              # voice pace target, words per second
        "max_seconds": 70.0,     # longest Short worth making
        "cut_every": (1.5, 2.0), # seconds between cuts
        "pov": {"width": 1620, "height": 2880, "guiScale": 5},   # first-person export (see the top of this file)
    },
    "wide": {
        "width": 1920,
        "height": 1080,
        "aspect": "16:9",
        "label": "wide long-form video (16:9)",
        "wps": 2.8,
        "max_seconds": 1800.0,
        "cut_every": (2.5, 5.0),
        "pov": {"width": 1920, "height": 1080, "guiScale": 4},
    },
}

ALIASES = {
    "short": "short", "shorts": "short", "vertical": "short", "portrait": "short", "9:16": "short", "9x16": "short",
    "wide": "wide", "long": "wide", "longform": "wide", "long-form": "wide", "horizontal": "wide",
    "landscape": "wide", "16:9": "wide", "16x9": "wide",
}


def normalize(name: Any) -> str:
    """'short' or 'wide' from any accepted spelling; raises ValueError for anything else."""
    if name is None or name == "":
        return DEFAULT_FORMAT
    key = str(name).strip().lower()
    if key not in ALIASES:
        raise ValueError(f"unknown format {name!r}: use \"short\" (9:16, 1080x1920) or \"wide\" (16:9, 1920x1080)")
    return ALIASES[key]


def size(name: Any) -> tuple[int, int]:
    """(width, height) of a format."""
    f = FORMATS[normalize(name)]
    return int(f["width"]), int(f["height"])


def info(name: Any) -> dict[str, Any]:
    return dict(FORMATS[normalize(name)], name=normalize(name))


def is_wide(width: float, height: float) -> bool:
    return float(width) > float(height)


def format_of_size(width: float, height: float) -> str:
    """The format whose shape a width x height frame has."""
    return "wide" if is_wide(width, height) else "short"


def plan_format(plan: Mapping[str, Any], default: Any = None) -> str:
    """The format a scene plan is filmed in: its "format", else the shape of its export size, else *default*."""
    if plan.get("format"):
        return normalize(plan["format"])
    x = plan.get("export") or {}
    if x.get("width") and x.get("height"):
        return format_of_size(x["width"], x["height"])
    return normalize(default)


def plan_size(plan: Mapping[str, Any], default: Any = None) -> tuple[int, int]:
    """Export (width, height) of a plan: an explicit export size wins, else its format's size."""
    x = plan.get("export") or {}
    fw, fh = size(plan_format(plan, default))
    return int(x.get("width") or fw), int(x.get("height") or fh)


def aspect_close(a: tuple[float, float], b: tuple[float, float], tol: float = 0.02) -> bool:
    """True if two (width, height) frames have the same shape within *tol* (2 %)."""
    ra, rb = a[0] / a[1], b[0] / b[1]
    return abs(ra - rb) / rb <= tol


_NAMED_ASPECTS = [((9, 16), "9:16"), ((16, 9), "16:9"), ((1, 1), "1:1"), ((4, 5), "4:5"), ((3, 4), "3:4"), ((4, 3), "4:3"),
                  ((21, 9), "21:9")]


def aspect_label(width: float, height: float) -> str:
    """'9:16', '16:9', '1:1', ... for a frame size (or '1.25:1' when it has no common name)."""
    for ab, name in _NAMED_ASPECTS:
        if aspect_close((width, height), ab):
            return name
    return f"{float(width) / float(height):.2f}:1"


def gui_scale(width: int, height: int, requested: Any = None) -> int:
    """The HUD scale Minecraft really uses in a width x height frame when asked for *requested* (None or 0 = auto,
    the largest). Its rule (Window.calculateScale): grow while at least 320x240 GUI pixels still fit."""
    want = int(requested or 0)
    w, h = int(width), int(height)
    i = 1
    while i != want and i < w and i < h and w // (i + 1) >= 320 and h // (i + 1) >= 240:
        i += 1
    return i
