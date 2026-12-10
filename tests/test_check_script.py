"""Tests for scripts/check_script.py (--format short|wide)."""
from __future__ import annotations

import importlib.util
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "check_script.py"


def load():
    spec = importlib.util.spec_from_file_location("check_script_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# 3 sections of varied sentences, ~330 words: ~83 s at a Short's 4 words/s, ~118 s at 2.8
SECTION = ("A creeper needs exactly thirty ticks to explode after it starts hissing. "
           "That gives you one and a half seconds to run away from the blast. "
           "Sprinting covers almost eight blocks in that time on flat ground. "
           "Walking backwards covers barely four blocks before the fuse runs out. "
           "Shields block the damage completely if you raise one in time. "
           "Cats scare creepers away from a distance of six blocks. "
           "Charged creepers hit twice as hard and drop mob heads. ")


class TestCheckScriptFormats(unittest.TestCase):
    def setUp(self) -> None:
        self.cs = load()
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)

    def run_main(self, text: str, *args: str) -> tuple[int, str]:
        p = Path(self.td.name) / "script.txt"
        p.write_text(text, encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = self.cs.main([str(p), *args])
        return rc, buf.getvalue()

    def test_format_defaults_come_from_formats(self) -> None:
        self.assertEqual(self.cs.format_defaults("short"), ("short", 4.0, 70.0))
        self.assertEqual(self.cs.format_defaults("wide"), ("wide", 2.8, 1800.0))
        with mock.patch.object(self.cs, "FORMATS_MOD", None):     # the engine isn't there: built-in defaults
            self.assertEqual(self.cs.format_defaults("long"), ("wide", 2.8, 1800.0))
            with self.assertRaises(SystemExit):
                self.cs.format_defaults("square")

    def test_short_fails_length_but_wide_does_not(self) -> None:
        text = "\n\n".join([SECTION * 2] * 3)
        rc, out = self.run_main(text)
        self.assertEqual(rc, 1)
        self.assertIn("over the 70 s limit", out)
        self.assertIn("at 4 words/s (short", out)

        rc, out = self.run_main(text, "--format", "wide")
        self.assertNotIn("over the", out)
        self.assertIn("at 2.8 words/s (wide, limit 1800 s)", out)
        self.assertIn("short for a long-form video", out)          # under 3 minutes
        self.assertEqual(rc, 0, out)

    def test_explicit_flags_win_over_the_format(self) -> None:
        text = SECTION
        rc, out = self.run_main(text, "--format", "wide", "--wps", "3.5", "--max-seconds", "5")
        self.assertIn("at 3.5 words/s (wide, limit 5 s)", out)
        self.assertIn("over the 5 s limit", out)
        self.assertEqual(rc, 1)

    def test_wide_relaxes_shorts_only_rules_and_checks_sections(self) -> None:
        hedged = "Nobody knows exactly why. It might be a bug from an old update.\nPlease subscribe for more."
        rc, out = self.run_main(hedged)
        self.assertIn("FAIL sentence 2 hedges", out)
        self.assertIn("asks for a subscribe", out)
        rc, out = self.run_main(hedged, "--format", "wide")
        self.assertIn("WARN sentence 2 hedges", out)
        self.assertNotIn("asks for a subscribe", out)

        one_block = SECTION * 4                                     # ~ 2 min with no blank lines
        rc, out = self.run_main(one_block, "--format", "wide")
        self.assertIn("no sections", out)


if __name__ == "__main__":
    unittest.main()
