"""Tests for engine/tools/tts.py and engine/tools/tts_providers/."""
from __future__ import annotations

import json
import math
import shutil
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "engine" / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import tts  # noqa: E402
from tts_providers import PROVIDER_NAMES, PROVIDERS, TTSError, get_provider  # noqa: E402


def _write_synthetic_wav(path: Path, silence_s: float = 0.5, tone_s: float = 1.0, rate: int = 22050) -> None:
    """Write a mono 16-bit PCM WAV with leading silence followed by a 440 Hz sine wave."""
    n_sil = int(silence_s * rate)
    n_tone = int(tone_s * rate)
    frames = bytearray()
    frames.extend(b"\x00\x00" * n_sil)
    for i in range(n_tone):
        sample = int(16000 * math.sin(2.0 * math.pi * 440.0 * i / rate))
        frames.extend(struct.pack("<h", sample))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(bytes(frames))


class TestProviderRegistryAndConfig(unittest.TestCase):
    def test_all_seven_providers_registered(self) -> None:
        expected = ("edge", "kokoro", "piper", "elevenlabs", "openai", "custom", "file")
        self.assertEqual(PROVIDER_NAMES, expected)
        for name in expected:
            self.assertIn(name, PROVIDERS)
            prov = get_provider(name)
            self.assertEqual(prov.name, name)

        with self.assertRaises(TTSError):
            get_provider("nonexistent-provider")

    def test_five_tier_config_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            user_cfg = root / "user_tts.json"
            proj_cfg = root / "tts.json"

            # Tier 5: default -> edge
            cfg = tts.resolve_config(cwd=root, env={}, user_cfg_path=user_cfg)
            self.assertEqual(cfg["provider"], "edge")

            # Tier 4: env vars > default
            env = {
                "MC_SHORTS_TTS_PROVIDER": "openai",
                "MC_SHORTS_TTS_VOICE": "env-voice",
                "MC_SHORTS_TTS_SPEED": "1.1",
            }
            cfg = tts.resolve_config(cwd=root, env=env, user_cfg_path=user_cfg)
            self.assertEqual(cfg["provider"], "openai")
            self.assertEqual(cfg["voice"], "env-voice")
            self.assertAlmostEqual(cfg["speed"], 1.1)

            # Tier 3: user config > env vars
            user_cfg.write_text(
                json.dumps({
                    "provider": "piper",
                    "speed": 1.25,
                    "providers": {"piper": {"voice": "user-piper-voice"}},
                }),
                encoding="utf-8",
            )
            cfg = tts.resolve_config(cwd=root, env=env, user_cfg_path=user_cfg)
            self.assertEqual(cfg["provider"], "piper")
            self.assertEqual(cfg["voice"], "user-piper-voice")
            self.assertAlmostEqual(cfg["speed"], 1.25)

            # Tier 2: project tts.json > user config
            proj_cfg.write_text(
                json.dumps({
                    "provider": "kokoro",
                    "speed": 0.9,
                    "providers": {"kokoro": {"voice": "proj-kokoro-voice"}},
                }),
                encoding="utf-8",
            )
            cfg = tts.resolve_config(cwd=root, env=env, user_cfg_path=user_cfg)
            self.assertEqual(cfg["provider"], "kokoro")
            self.assertEqual(cfg["voice"], "proj-kokoro-voice")
            self.assertAlmostEqual(cfg["speed"], 0.9)

            # Tier 1: CLI overrides > project tts.json
            cfg = tts.resolve_config(
                cli_overrides={"provider": "custom", "voice": "cli-voice", "speed": 1.4},
                cwd=root,
                env=env,
                user_cfg_path=user_cfg,
            )
            self.assertEqual(cfg["provider"], "custom")
            self.assertEqual(cfg["voice"], "cli-voice")
            self.assertAlmostEqual(cfg["speed"], 1.4)

    def test_user_config_path_platforms(self) -> None:
        p_linux = tts.user_config_path(env={"XDG_CONFIG_HOME": "/tmp/xdg"}, windows=False)
        self.assertEqual(p_linux, Path("/tmp/xdg/mc-shorts/tts.json"))
        p_win = tts.user_config_path(env={"APPDATA": "C:/Users/U/AppData/Roaming"}, windows=True)
        self.assertEqual(p_win, Path("C:/Users/U/AppData/Roaming/mc-shorts/tts.json"))


class TestTimingMathAndDoctor(unittest.TestCase):
    def test_adjust_word_timings_clamping_and_offset(self) -> None:
        words = [
            {"w": "first", "t0": 0.2, "t1": 0.4},
            {"w": "second", "t0": 0.5, "t1": 0.9},
            {"w": "  ", "t0": 1.0, "t1": 1.1},
        ]
        shifted = tts.adjust_word_timings(words, 0.5)
        self.assertEqual(len(shifted), 2)
        self.assertEqual(shifted[0]["w"], "first")
        self.assertEqual(shifted[0]["t0"], 0.0)
        self.assertEqual(shifted[0]["t1"], 0.0)
        self.assertAlmostEqual(shifted[1]["t0"], 0.0)
        self.assertAlmostEqual(shifted[1]["t1"], 0.4)

    def test_doctor_info_offline_status(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "tts.json"
            cfg.write_text(json.dumps({"provider": "file"}), encoding="utf-8")
            ok, summary, fix = tts.doctor_info(config_path=cfg)
            self.assertTrue(ok)
            self.assertIn("file", summary)
            self.assertEqual(fix, "")

            cfg.write_text(json.dumps({"provider": "custom"}), encoding="utf-8")
            with mock.patch.dict("os.environ", {}, clear=True):
                ok2, summary2, fix2 = tts.doctor_info(config_path=cfg)
            self.assertFalse(ok2)
            self.assertIn("custom", summary2)
            self.assertTrue(bool(fix2))


class TestEndToEndCustomAndFileProviders(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg required for audio post-processing tests")
    def test_custom_provider_trim_words_shift_and_no_trim(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_wav = root / "synthetic.wav"
            _write_synthetic_wav(src_wav, silence_s=0.5, tone_s=1.0, rate=22050)

            helper_script = root / "emit_tts.py"
            helper_script.write_text(
                "import json, shutil, sys\n"
                "src, out_wav, words_file = sys.argv[1], sys.argv[2], sys.argv[3]\n"
                "shutil.copyfile(src, out_wav)\n"
                "words = [\n"
                "  {'w': 'hello', 't0': 0.50, 't1': 0.90},\n"
                "  {'w': 'world', 't0': 0.95, 't1': 1.35},\n"
                "]\n"
                "with open(words_file, 'w', encoding='utf-8') as f:\n"
                "  json.dump(words, f)\n",
                encoding="utf-8",
            )

            out_trimmed = root / "trimmed.wav"
            words_trimmed = root / "words_trimmed.json"
            cfg = {
                "provider": "custom",
                "command": [sys.executable, str(helper_script), str(src_wav), "{out_file}", "{words_file}"],
                "voice": "test",
                "speed": 1.0,
            }
            res = tts.synthesize_speech(
                text="hello world",
                out_wav=out_trimmed,
                words_out=words_trimmed,
                trim_silence=True,
                cfg=cfg,
            )
            self.assertAlmostEqual(res["trimmed_s"], 0.5, delta=0.05)
            self.assertAlmostEqual(res["duration"], 1.0, delta=0.05)
            with wave.open(str(out_trimmed), "rb") as wf:
                self.assertEqual(wf.getnchannels(), 2)
                self.assertEqual(wf.getframerate(), 48000)

            loaded_words = json.loads(words_trimmed.read_text(encoding="utf-8"))
            self.assertEqual(len(loaded_words), 2)
            self.assertAlmostEqual(loaded_words[0]["t0"], 0.5 - res["trimmed_s"], delta=0.002)
            self.assertAlmostEqual(loaded_words[1]["t0"], 0.95 - res["trimmed_s"], delta=0.002)

            # --no-trim preserves original 1.5s duration and unshifted timestamps
            out_untrimmed = root / "untrimmed.wav"
            words_untrimmed = root / "words_untrimmed.json"
            res_nt = tts.synthesize_speech(
                text="hello world",
                out_wav=out_untrimmed,
                words_out=words_untrimmed,
                trim_silence=False,
                cfg=cfg,
            )
            self.assertEqual(res_nt["trimmed_s"], 0.0)
            self.assertAlmostEqual(res_nt["duration"], 1.5, delta=0.05)
            loaded_nt = json.loads(words_untrimmed.read_text(encoding="utf-8"))
            self.assertAlmostEqual(loaded_nt[0]["t0"], 0.5, delta=0.001)
            self.assertAlmostEqual(loaded_nt[1]["t0"], 0.95, delta=0.001)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg required for audio post-processing tests")
    def test_file_provider_cleans_stale_words_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_wav = root / "recording.wav"
            _write_synthetic_wav(src_wav, silence_s=0.5, tone_s=1.0, rate=22050)

            stale_words = root / "words.json"
            stale_words.write_text('[{"w": "stale", "t0": 0.0, "t1": 0.2}]', encoding="utf-8")

            out_wav = root / "voice.wav"
            res = tts.synthesize_speech(
                text=str(src_wav),
                out_wav=out_wav,
                words_out=stale_words,
                trim_silence=True,
                cfg={"provider": "file", "audio_file": str(src_wav), "speed": 1.0},
            )
            self.assertIsNone(res["words_path"])
            self.assertFalse(stale_words.exists(), "stale words.json must be removed when provider returns no words")
            with wave.open(str(out_wav), "rb") as wf:
                self.assertEqual(wf.getnchannels(), 2)
                self.assertEqual(wf.getframerate(), 48000)


class TestElevenLabsSetupAndLineTimings(unittest.TestCase):
    def test_elevenlabs_setup_verify_and_voice_resolution(self) -> None:
        prov = get_provider("elevenlabs")
        self.assertEqual(prov.resolve_voice_id("George"), "JBFqnCBsd6RMkjVDRZzb")
        self.assertEqual(prov.resolve_voice_id("adam"), "pNInz6obpgDQGcFmaJgB")

        fake_voices_resp = mock.MagicMock()
        fake_voices_resp.read.return_value = json.dumps({
            "voices": [{"voice_id": "abc123custom456789", "name": "Narrator Pro"}]
        }).encode("utf-8")
        fake_voices_resp.__enter__.return_value = fake_voices_resp
        fake_voices_resp.__exit__.return_value = False

        with mock.patch("tts_providers.elevenlabs.urlopen_ssl", return_value=fake_voices_resp):
            self.assertEqual(prov.resolve_voice_id("Narrator Pro", api_key="sk-ok"), "abc123custom456789")
            prov.setup(elevenlabs_api_key="sk-ok", say=lambda *_a: None)

        import urllib.error
        import io
        err_401 = urllib.error.HTTPError("https://api.elevenlabs.io/v1/user", 401, "Unauthorized", {}, io.BytesIO(b'{"detail":"invalid"}'))
        with mock.patch("tts_providers.elevenlabs.urlopen_ssl", side_effect=err_401):
            with self.assertRaises(TTSError):
                prov.setup(elevenlabs_api_key="sk-bad", say=lambda *_a: None)

    def test_save_user_config_and_summarize_script_timings(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ucfg = root / "mc-shorts" / "tts.json"
            tts.save_user_config(
                provider="elevenlabs",
                voice="JBFqnCBsd6RMkjVDRZzb",
                model="eleven_multilingual_v2",
                api_key="sk-test-key",
                set_default=True,
                user_cfg_path=ucfg,
            )
            cfg = tts.resolve_config(cwd=root, env={}, user_cfg_path=ucfg)
            self.assertEqual(cfg["provider"], "elevenlabs")
            self.assertEqual(cfg["voice"], "JBFqnCBsd6RMkjVDRZzb")
            self.assertEqual(cfg["model"], "eleven_multilingual_v2")
            self.assertEqual(cfg["elevenlabs_api_key"], "sk-test-key")

        script = "Creepers fear cats.\nWait for the twist."
        words = [
            {"w": "Creepers", "t0": 0.0, "t1": 0.4},
            {"w": "fear", "t0": 0.42, "t1": 0.65},
            {"w": "cats.", "t0": 0.68, "t1": 1.0},
            {"w": "Wait", "t0": 1.1, "t1": 1.3},
            {"w": "for", "t0": 1.32, "t1": 1.45},
            {"w": "the", "t0": 1.46, "t1": 1.55},
            {"w": "twist.", "t0": 1.58, "t1": 2.0},
        ]
        summary = tts.summarize_script_timings(script, words)
        self.assertEqual(len(summary), 2)
        self.assertEqual(summary[0]["t0"], 0.0)
        self.assertEqual(summary[0]["t1"], 1.0)
        self.assertEqual(summary[0]["ticks"], 20)
        self.assertEqual(summary[1]["t0"], 1.1)
        self.assertEqual(summary[1]["t1"], 2.0)


if __name__ == "__main__":
    unittest.main()
