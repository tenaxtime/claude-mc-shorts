"""Universal custom shell-hook TTS provider."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .base import TTSError, TTSProvider, TTSResult, sanitize_words

_SHELL_META = ("|", "&&", "||", ";", ">", "<", "$(", "`")


def _render_template(template: str, values: dict[str, str], quote_values: bool = False) -> str:
    rendered = template
    for key, val in values.items():
        token = "{" + key + "}"
        if token in rendered:
            rep = shlex.quote(val) if quote_values else val
            rendered = rendered.replace(token, rep)
    return rendered


class CustomTTSProvider(TTSProvider):
    """Execute a user-defined command template to synthesize narration audio."""

    name = "custom"
    description = "Universal shell hook via command template ({text_file}, {text}, {out_file}, {voice}, {speed}, {words_file})"
    requires_packages = ()

    def _command(self, opts: dict[str, Any] | None = None) -> str | list[str] | None:
        opts = opts or {}
        return opts.get("command") or os.environ.get("MC_SHORTS_TTS_COMMAND")

    def check_status(self, config: dict[str, Any] | None = None) -> tuple[bool, str, str]:
        cmd = self._command(config)
        if not cmd:
            return (
                False,
                "tts: custom provider has no command configured",
                "set MC_SHORTS_TTS_COMMAND or 'command' in tts.json",
            )
        return (True, "tts: custom command configured", "")

    def synthesize(
        self,
        text: str,
        out_wav: Path,
        voice: str | None = None,
        speed: float = 1.0,
        **opts: Any,
    ) -> TTSResult:
        cmd_template = self._command(opts)
        if not cmd_template:
            raise TTSError(
                "custom provider requires a command template (--command, tts.json 'command', or MC_SHORTS_TTS_COMMAND)"
            )

        out_wav = Path(out_wav)
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        raw_out = out_wav.with_name(out_wav.stem + ".custom.wav")
        raw_out.unlink(missing_ok=True)

        with tempfile.TemporaryDirectory(prefix="mc-shorts-tts-custom-") as tmpdir:
            tmp = Path(tmpdir)
            text_file = tmp / "input.txt"
            words_file = tmp / "words.json"
            text_file.write_text(text, encoding="utf-8")

            values = {
                "text_file": str(text_file),
                "text": text,
                "out_file": str(raw_out),
                "voice": str(voice or ""),
                "speed": str(speed),
                "words_file": str(words_file),
            }

            try:
                if isinstance(cmd_template, list):
                    argv = [_render_template(str(arg), values, quote_values=False) for arg in cmd_template]
                    subprocess.run(argv, check=True)
                elif any(m in cmd_template for m in _SHELL_META) or os.name == "nt":
                    cmdline = _render_template(cmd_template, values, quote_values=(os.name != "nt"))
                    subprocess.run(cmdline, shell=True, check=True)
                else:
                    tokens = shlex.split(cmd_template)
                    argv = [_render_template(tok, values, quote_values=False) for tok in tokens]
                    subprocess.run(argv, check=True)
            except subprocess.CalledProcessError as exc:
                raise TTSError(f"custom TTS command failed with exit code {exc.returncode}") from exc
            except OSError as exc:
                raise TTSError(f"custom TTS command could not be executed: {exc}") from exc

            if not raw_out.is_file() or raw_out.stat().st_size == 0:
                raise TTSError(
                    f"custom TTS command finished without creating a non-empty output file at {raw_out}"
                )

            words: list[dict[str, Any]] | None = None
            if words_file.is_file() and words_file.stat().st_size > 0:
                try:
                    loaded = json.loads(words_file.read_text(encoding="utf-8"))
                    if isinstance(loaded, list):
                        words = sanitize_words(loaded) or None
                except Exception as exc:
                    raise TTSError(f"custom TTS wrote invalid words JSON at {words_file}: {exc}") from exc

        return TTSResult(audio_path=raw_out, words=words)
