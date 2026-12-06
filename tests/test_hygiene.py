"""Static lint and hygiene audit tests for mc-shorts."""
from __future__ import annotations

import json
import py_compile
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestHygiene(unittest.TestCase):
    def test_skill_md_frontmatter_and_no_vendor_lockin(self) -> None:
        skill_md = REPO_ROOT / "SKILL.md"
        text = skill_md.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\n"), "SKILL.md must start with YAML frontmatter")
        parts = text.split("\n---\n", 1)
        self.assertEqual(len(parts), 2, "SKILL.md frontmatter must be closed by ---")
        frontmatter = parts[0][4:]
        self.assertRegex(frontmatter, r"(?m)^name:\s*mc-shorts\s*$")
        self.assertRegex(frontmatter, r"(?m)^description:\s*\S+")

        forbidden = re.compile(r"\b(claude|anthropic|mc-explainer)\b", re.IGNORECASE)
        files_to_check = [skill_md] + sorted((REPO_ROOT / "references").glob("*.md"))
        for path in files_to_check:
            content = path.read_text(encoding="utf-8")
            match = forbidden.search(content)
            if match is not None:
                self.fail(
                    f"Forbidden vendor/legacy reference {match.group(0)!r} found in {path.relative_to(REPO_ROOT)}"
                )

    def test_readme_no_claude_only_lockin(self) -> None:
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        stale_patterns = [
            r"a\s+claude\s+code\s+skill",
            r"only\s+for\s+claude",
            r"skill\s+for\s+claude\b",
            r"mc-explainer",
        ]
        for pat in stale_patterns:
            self.assertNotRegex(
                readme,
                re.compile(pat, re.IGNORECASE),
                f"Stale Claude-only lock-in pattern {pat!r} found in README.md",
            )

    def test_tts_example_json_valid(self) -> None:
        cfg_path = REPO_ROOT / "tts.example.json"
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        self.assertIsInstance(data, dict)
        self.assertEqual(data.get("provider"), "edge")
        providers = data.get("providers", {})
        for expected in ("edge", "kokoro", "piper", "elevenlabs", "openai", "custom", "file"):
            self.assertIn(expected, providers)

    def test_all_python_files_compile(self) -> None:
        py_files = (
            [REPO_ROOT / "install.py"]
            + sorted((REPO_ROOT / "engine" / "tools").glob("*.py"))
            + sorted((REPO_ROOT / "engine" / "tools" / "tts_providers").glob("*.py"))
            + sorted((REPO_ROOT / "scripts").glob("*.py"))
            + sorted((REPO_ROOT / "tests").glob("*.py"))
        )
        self.assertGreater(len(py_files), 10)
        for path in py_files:
            py_compile.compile(str(path), doraise=True)


if __name__ == "__main__":
    unittest.main()
