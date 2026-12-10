"""Tests for engine/tools/formats.py (the short / wide video formats)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "engine" / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import formats  # noqa: E402


class TestFormatResolution(unittest.TestCase):
    def test_normalize_and_sizes(self) -> None:
        self.assertEqual(formats.DEFAULT_FORMAT, "short")
        self.assertEqual(formats.normalize(None), "short")
        self.assertEqual(formats.normalize(""), "short")
        self.assertEqual(formats.normalize("Wide"), "wide")
        self.assertEqual(formats.normalize("16:9"), "wide")
        self.assertEqual(formats.normalize("vertical"), "short")
        with self.assertRaises(ValueError):
            formats.normalize("square")
        self.assertEqual(formats.size("short"), (1080, 1920))
        self.assertEqual(formats.size("wide"), (1920, 1080))
        self.assertEqual(formats.info("long")["name"], "wide")

    def test_plan_format_and_size(self) -> None:
        self.assertEqual(formats.plan_size({}), (1080, 1920))
        self.assertEqual(formats.plan_size({}, "wide"), (1920, 1080))
        self.assertEqual(formats.plan_size({"format": "wide"}), (1920, 1080))
        # an explicit export size always wins over the format
        self.assertEqual(formats.plan_size({"format": "wide", "export": {"width": 1280, "height": 720}}), (1280, 720))
        self.assertEqual(formats.plan_format({"export": {"width": 1280, "height": 720}}), "wide")
        self.assertEqual(formats.plan_format({"export": {"width": 1620, "height": 2880}}, "wide"), "short")
        self.assertEqual(formats.plan_format({}, "wide"), "wide")

    def test_aspects(self) -> None:
        self.assertTrue(formats.is_wide(1920, 1080))
        self.assertEqual(formats.format_of_size(1080, 1920), "short")
        self.assertTrue(formats.aspect_close((1620, 2880), (1080, 1920)))
        self.assertFalse(formats.aspect_close((1080, 1920), (1920, 1080)))
        self.assertEqual(formats.aspect_label(1080, 1920), "9:16")
        self.assertEqual(formats.aspect_label(1920, 1080), "16:9")
        self.assertEqual(formats.aspect_label(1000, 800), "1.25:1")

    def test_gui_scale_follows_minecraft(self) -> None:
        # Minecraft keeps at least 320x240 GUI pixels: width / 320 and height / 240 both cap the HUD scale
        self.assertEqual(formats.gui_scale(1620, 2880, 5), 5)
        self.assertEqual(formats.gui_scale(1080, 1920, 5), 3)
        self.assertEqual(formats.gui_scale(1920, 1080, 5), 4)
        self.assertEqual(formats.gui_scale(1920, 1080, 6), 4)
        self.assertEqual(formats.gui_scale(1920, 1080, 3), 3)
        self.assertEqual(formats.gui_scale(1920, 1080), 4)        # auto = the largest
        self.assertEqual(formats.gui_scale(2880, 1620, 6), 6)
        for name in ("short", "wide"):
            pv = formats.FORMATS[name]["pov"]
            self.assertEqual(formats.gui_scale(pv["width"], pv["height"], pv["guiScale"]), pv["guiScale"])


if __name__ == "__main__":
    unittest.main()
