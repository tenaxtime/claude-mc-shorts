"""Tests for engine/tools/tts.py and engine/tools/tts_providers/."""
from __future__ import annotations

import base64
import importlib.util
import io
import json
import math
import os
import shutil
import struct
import sys
import tempfile
import types
import unittest
import urllib.error
import wave
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "engine" / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import tts  # noqa: E402
from tts_providers import PROVIDER_NAMES, PROVIDERS, TTSError, get_provider  # noqa: E402
from tts_providers import qwen3  # noqa: E402

# Every test runs against a throwaway user config dir and cwd, never the real ~/.config/mc-shorts/tts.json
# (or %APPDATA%\mc-shorts\tts.json) or a ./tts.json, and without the caller's TTS env vars.
_ISOLATION: dict = {}
_TTS_ENV_VARS = (
    "MC_SHORTS_TTS_PROVIDER", "MC_SHORTS_TTS_VOICE", "MC_SHORTS_TTS_SPEED", "MC_SHORTS_TTS_MODEL",
    "MC_SHORTS_TTS_COMMAND", "ELEVENLABS_API_KEY", "OPENAI_API_KEY", "OPENAI_TTS_BASE_URL",
    "DASHSCOPE_API_KEY", "DASHSCOPE_BASE_URL", "QWEN3_TTS_BASE_URL", "HF_HUB_CACHE",
)


def setUpModule() -> None:  # noqa: N802
    tmp = tempfile.TemporaryDirectory(prefix="mc-shorts-tts-tests-")
    env_patch = mock.patch.dict(os.environ)
    env_patch.start()
    for key in _TTS_ENV_VARS:
        os.environ.pop(key, None)
    os.environ["XDG_CONFIG_HOME"] = tmp.name
    os.environ["APPDATA"] = tmp.name
    _ISOLATION.update(tmp=tmp, env_patch=env_patch, cwd=os.getcwd())
    os.chdir(tmp.name)


def tearDownModule() -> None:  # noqa: N802
    os.chdir(_ISOLATION["cwd"])
    _ISOLATION["env_patch"].stop()
    _ISOLATION["tmp"].cleanup()


def _isolated_env() -> dict:
    """A cleared environment that still points the user config at the throwaway dir."""
    return {"XDG_CONFIG_HOME": _ISOLATION["tmp"].name, "APPDATA": _ISOLATION["tmp"].name}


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
    def test_all_eight_providers_registered(self) -> None:
        expected = ("edge", "kokoro", "piper", "elevenlabs", "openai", "qwen3", "custom", "file")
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
            with mock.patch.dict("os.environ", _isolated_env(), clear=True):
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



# ------------------------------------------------------------------ qwen3 provider
def _wav_bytes(n_frames: int, rate: int = 24000, value: int = 1000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(struct.pack("<h", value) * n_frames)
    return buf.getvalue()


def _write_wav(path: Path, n_frames: int, rate: int = 24000, value: int = 1000) -> Path:
    path.write_bytes(_wav_bytes(n_frames, rate, value))
    return path


def _frames(path: Path) -> tuple[int, int, int]:
    with wave.open(str(path), "rb") as wf:
        return wf.getnframes(), wf.getframerate(), wf.getnchannels()


class _Resp:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *_exc) -> bool:
        return False


def _recording_urlopen(responses: list, calls: list):
    """side_effect for urlopen_ssl: record each Request and return (or raise) the next queued response."""
    queue = list(responses)

    def fake(req, timeout=60):
        calls.append(req)
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, BaseException):
            raise item
        return _Resp(item)

    return fake


def _no_network(*_a, **_k):
    raise AssertionError("unexpected network call")


def _json_body(req) -> dict:
    return json.loads(req.data.decode("utf-8"))


def _ds_ok(audio: bytes) -> bytes:
    return json.dumps({
        "status_code": 200, "request_id": "r1", "code": "", "message": "",
        "output": {"finish_reason": "stop", "audio": {"data": base64.b64encode(audio).decode("ascii"), "url": ""}},
        "usage": {"characters": 10},
    }).encode("utf-8")


class TestQwen3Config(unittest.TestCase):
    def test_registry_and_cli_flags(self) -> None:
        self.assertIn("qwen3", PROVIDER_NAMES)
        prov = get_provider("qwen3")
        self.assertEqual(prov.name, "qwen3")
        args = tts.build_parser().parse_args(
            ["speak", "s.txt", "--out", "v.wav", "--provider", "qwen3", "--backend", "local", "--lang", "en"]
        )
        self.assertEqual((args.provider, args.backend, args.lang), ("qwen3", "local", "en"))
        args = tts.build_parser().parse_args(["setup", "--provider", "qwen3", "--backend", "openai", "--base-url", "http://h:1"])
        self.assertEqual((args.backend, args.base_url), ("openai", "http://h:1"))

    def test_config_resolution_precedence_and_no_key_leaks(self) -> None:
        prov = get_provider("qwen3")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            user_cfg = root / "user_tts.json"
            env = {
                "MC_SHORTS_TTS_PROVIDER": "qwen3",
                "DASHSCOPE_API_KEY": "env-key",
                "DASHSCOPE_BASE_URL": "cn",
                "QWEN3_TTS_BASE_URL": "http://env-host:8091/v1",
            }
            # env vars only
            cfg = tts.resolve_config(cwd=root, env=env, user_cfg_path=user_cfg)
            self.assertEqual(cfg["provider"], "qwen3")
            self.assertEqual(prov._backend(cfg), "dashscope")
            self.assertEqual(prov._dashscope_key(cfg), "env-key")
            self.assertEqual(prov._dashscope_endpoint(cfg), qwen3.DASHSCOPE_CN_URL)
            self.assertEqual(prov._openai_base(cfg), "http://env-host:8091/v1")

            # user config > env vars, and the qwen3 key stays namespaced
            user_cfg.write_text(json.dumps({
                "providers": {
                    "qwen3": {"backend": "openai", "voice": "aiden", "api_key": "user-key",
                              "base_url": "http://user-host:8000", "language": "Chinese"},
                    "openai": {"api_key": "oa-key"},
                },
            }), encoding="utf-8")
            cfg = tts.resolve_config(cwd=root, env=env, user_cfg_path=user_cfg)
            self.assertEqual(cfg["backend"], "openai")
            self.assertEqual(cfg["voice"], "aiden")
            self.assertEqual(cfg["language"], "Chinese")
            self.assertEqual(cfg["qwen3_api_key"], "user-key")
            self.assertEqual(prov._dashscope_key(cfg), "user-key")
            self.assertEqual(prov._openai_base(cfg), "http://user-host:8000")
            self.assertNotIn("api_key", cfg)
            self.assertIsNone(cfg["openai_api_key"])
            self.assertIsNone(cfg["elevenlabs_api_key"])

            # project tts.json > user config
            (root / "tts.json").write_text(json.dumps({
                "provider": "qwen3",
                "providers": {"qwen3": {"backend": "local", "language": "Japanese"}},
            }), encoding="utf-8")
            cfg = tts.resolve_config(cwd=root, env=env, user_cfg_path=user_cfg)
            self.assertEqual(cfg["backend"], "local")
            self.assertEqual(cfg["language"], "Japanese")

            # CLI > project; --lang sets qwen3's language
            cfg = tts.resolve_config(
                cli_overrides={"backend": "dashscope", "lang": "en"}, cwd=root, env=env, user_cfg_path=user_cfg
            )
            self.assertEqual(cfg["backend"], "dashscope")
            self.assertEqual(prov._language(cfg), "English")

            # another provider never sees the qwen3 block or key
            cfg = tts.resolve_config(cli_overrides={"provider": "openai"}, cwd=root, env=env, user_cfg_path=user_cfg)
            self.assertEqual(cfg["openai_api_key"], "oa-key")
            self.assertNotIn("qwen3_api_key", cfg)
            self.assertNotIn("backend", cfg)
            self.assertIsNone(cfg.get("api_key"))

    def test_save_user_config_and_setup_api_key_for_qwen3(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ucfg = Path(td) / "mc-shorts" / "tts.json"
            ucfg.parent.mkdir(parents=True)
            ucfg.write_text(json.dumps({"providers": {"elevenlabs": {"api_key": "el-key"}}}), encoding="utf-8")
            tts.save_user_config(
                provider="qwen3", voice="aiden", api_key="ds-key", backend="openai",
                base_url="http://localhost:8091/v1", set_default=True, user_cfg_path=ucfg,
            )
            data = json.loads(ucfg.read_text(encoding="utf-8"))
            self.assertEqual(data["provider"], "qwen3")
            self.assertEqual(data["providers"]["qwen3"], {
                "voice": "aiden", "api_key": "ds-key", "backend": "openai", "base_url": "http://localhost:8091/v1",
            })
            self.assertEqual(data["providers"]["elevenlabs"], {"api_key": "el-key"})

        # `setup --provider qwen3 --api-key` saves only providers.qwen3.api_key and makes no network call
        real_user_cfg = tts.user_config_path()
        real_user_cfg.unlink(missing_ok=True)
        try:
            out = io.StringIO()
            with mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_no_network), redirect_stdout(out):
                rc = tts.main(["setup", "--provider", "qwen3", "--api-key", "sk-ds"])
            self.assertEqual(rc, 0)
            data = json.loads(real_user_cfg.read_text(encoding="utf-8"))
            self.assertEqual(data, {"providers": {"qwen3": {"api_key": "sk-ds"}}})
            self.assertIn("setup OK", out.getvalue())

            # --backend is saved for qwen3 and refused for other providers
            with mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_no_network), redirect_stdout(io.StringIO()):
                rc = tts.main(["setup", "--provider", "qwen3", "--backend", "openai", "--base-url", "http://h:8091/v1"])
            self.assertEqual(rc, 0)
            block = json.loads(real_user_cfg.read_text(encoding="utf-8"))["providers"]["qwen3"]
            self.assertEqual(block, {"api_key": "sk-ds", "backend": "openai", "base_url": "http://h:8091/v1"})
            with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                rc = tts.main(["setup", "--provider", "edge", "--backend", "local"])
            self.assertEqual(rc, 1)
            self.assertIn("--backend only applies", err.getvalue())
        finally:
            real_user_cfg.unlink(missing_ok=True)

    def test_language_and_endpoint_normalization(self) -> None:
        for raw, want in (("en", "English"), ("en-us", "English"), ("EN_GB", "English"), ("english", "English"),
                          ("zh-CN", "Chinese"), ("ja", "Japanese"), ("auto", "Auto"), ("", "English"), (None, "English")):
            self.assertEqual(qwen3.normalize_language(raw), want, raw)
        self.assertEqual(qwen3.normalize_language("Klingon"), "Klingon")

        self.assertEqual(qwen3.dashscope_url(None), qwen3.DASHSCOPE_INTL_URL)
        self.assertEqual(
            qwen3.DASHSCOPE_INTL_URL,
            "https://dashscope-intl.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
        )
        self.assertEqual(qwen3.dashscope_url("cn"), qwen3.DASHSCOPE_CN_URL)
        self.assertEqual(qwen3.dashscope_url("https://dashscope.aliyuncs.com/api/v1/"), qwen3.DASHSCOPE_CN_URL)
        self.assertEqual(qwen3.dashscope_url("dashscope.aliyuncs.com"), qwen3.DASHSCOPE_CN_URL)
        full = "https://proxy.example/custom/generation"
        self.assertEqual(qwen3.dashscope_url(full), full)


class TestQwen3ChunkingAndJoining(unittest.TestCase):
    def test_split_respects_limit_and_keeps_every_word(self) -> None:
        text = "\n".join(f"Sentence {i} explains how creepers sneak up on players!" for i in range(40))
        chunks = qwen3.split_text(text, 200)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 200 for c in chunks))
        self.assertTrue(all(c.endswith("!") for c in chunks), "chunks should end on sentence boundaries")
        self.assertEqual(" ".join(chunks).split(), text.split())
        # within the documented DashScope limit, a short script is a single request
        self.assertEqual(qwen3.split_text("One. Two? Three!", 600), ["One. Two? Three!"])
        self.assertEqual(qwen3.split_text("  \n  ", 600), [])

    def test_split_long_sentence_and_long_word(self) -> None:
        sentence = ", ".join(["redstone dust"] * 30)  # no sentence end at all
        chunks = qwen3.split_text(sentence, 50)
        self.assertTrue(all(len(c) <= 50 for c in chunks))
        self.assertEqual(" ".join(chunks).split(), sentence.split())
        giant = "x" * 130
        chunks = qwen3.split_text(giant, 50)
        self.assertTrue(all(len(c) <= 50 for c in chunks))
        self.assertEqual("".join(chunks), giant)
        cjk = "苦力怕会爆炸。" * 10
        chunks = qwen3.split_text(cjk, 30)
        self.assertTrue(all(len(c) <= 30 for c in chunks))
        self.assertEqual("".join(chunks), cjk)

    def test_join_audio_is_lossless_and_ordered(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            parts = [_write_wav(root / f"p{i}.wav", 1000 * (i + 1), value=100 * (i + 1)) for i in range(3)]
            out = qwen3.join_audio(parts, root / "joined.wav")
            n, rate, ch = _frames(out)
            self.assertEqual((n, rate, ch), (6000, 24000, 1))
            with wave.open(str(out), "rb") as wf:
                data = wf.readframes(n)
            expected = b"".join(struct.pack("<h", 100 * (i + 1)) * (1000 * (i + 1)) for i in range(3))
            self.assertEqual(data, expected)
            out_gap = qwen3.join_audio(parts, root / "gap.wav", gap_s=0.1)
            self.assertEqual(_frames(out_gap)[0], 6000 + 2 * 2400)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg required to convert mismatched chunks")
    def test_join_audio_converts_mismatched_chunk(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            a = _write_wav(root / "a.wav", 24000, rate=24000)
            b = _write_wav(root / "b.wav", 22050, rate=22050)
            out = qwen3.join_audio([a, b], root / "joined.wav")
            n, rate, _ch = _frames(out)
            self.assertEqual(rate, 24000)
            self.assertAlmostEqual(n / rate, 2.0, delta=0.02)

    def test_write_audio_bytes_wraps_headerless_pcm(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pcm = struct.pack("<h", 500) * 4800
            out = qwen3.write_audio_bytes(pcm, Path(td) / "chunk")
            self.assertEqual(out.suffix, ".wav")
            self.assertEqual(_frames(out), (4800, 24000, 1))
            wav_out = qwen3.write_audio_bytes(_wav_bytes(10), Path(td) / "chunk2")
            self.assertEqual(wav_out.name, "chunk2.wav")


class TestQwen3DashScope(unittest.TestCase):
    def test_request_building_and_url_response(self) -> None:
        prov = get_provider("qwen3")
        calls: list = []
        responses = [
            json.dumps({"code": "", "output": {"audio": {"data": "", "url": "https://oss.example/x.wav"}}}).encode(),
            _wav_bytes(2400),
        ]
        with tempfile.TemporaryDirectory() as td, \
                mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_recording_urlopen(responses, calls)):
            res = prov.synthesize("Hello there. Second sentence.", Path(td) / "out.wav", dashscope_api_key="k1")
            self.assertEqual(_frames(res.audio_path), (2400, 24000, 1))
        self.assertIsNone(res.words)
        self.assertEqual(len(calls), 2)
        req = calls[0]
        self.assertEqual(req.full_url, qwen3.DASHSCOPE_INTL_URL)
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.get_header("Authorization"), "Bearer k1")
        self.assertEqual(_json_body(req), {
            "model": "qwen3-tts-flash",
            "input": {"text": "Hello there. Second sentence.", "voice": "Ryan", "language_type": "English"},
        })
        # the audio URL is fetched without the API key
        self.assertEqual(calls[1].full_url, "https://oss.example/x.wav")
        self.assertIsNone(calls[1].get_header("Authorization"))

    def test_base64_chunks_in_order_with_config_key_and_region(self) -> None:
        prov = get_provider("qwen3")
        text = " ".join(f"Fact {i}: the ender dragon respawns when you place crystals." for i in range(30))
        expected_chunks = qwen3.split_text(text, 120)
        self.assertGreater(len(expected_chunks), 3)
        calls: list = []
        with tempfile.TemporaryDirectory() as td, \
                mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_recording_urlopen([_ds_ok(_wav_bytes(1200))], calls)):
            res = prov.synthesize(
                text, Path(td) / "out.wav", voice="Jennifer", lang="en", max_chars=120,
                qwen3_api_key="cfg-key", dashscope_api_key="env-key", qwen3_base_url="cn",
            )
            self.assertEqual(_frames(res.audio_path)[0], 1200 * len(expected_chunks))
        self.assertEqual(len(calls), len(expected_chunks))
        sent = [_json_body(c)["input"]["text"] for c in calls]
        self.assertEqual(sent, expected_chunks)
        self.assertEqual(" ".join(sent).split(), text.split())
        for c in calls:
            self.assertEqual(c.full_url, qwen3.DASHSCOPE_CN_URL)
            self.assertEqual(c.get_header("Authorization"), "Bearer cfg-key")
            self.assertEqual(_json_body(c)["input"]["voice"], "Jennifer")
            self.assertLessEqual(len(_json_body(c)["input"]["text"]), qwen3.DASHSCOPE_MAX_CHARS)

    def test_error_mapping(self) -> None:
        prov = get_provider("qwen3")

        def http_err(code: int, body: dict) -> urllib.error.HTTPError:
            return urllib.error.HTTPError(qwen3.DASHSCOPE_INTL_URL, code, "err", {}, io.BytesIO(json.dumps(body).encode()))

        cases = [
            (http_err(401, {"code": "InvalidApiKey", "message": "Invalid API-key provided."}),
             ["DASHSCOPE_API_KEY", "InvalidApiKey", "tts.py setup --provider qwen3 --api-key"]),
            (http_err(403, {"code": "AccessDenied", "message": "denied"}), ["DASHSCOPE_API_KEY", "HTTP 403"]),
            (http_err(400, {"code": "InvalidParameter", "message": "voice not found"}),
             ["400", "InvalidParameter", "voice not found"]),
            (urllib.error.URLError("Name or service not known"), ["could not reach DashScope"]),
            (json.dumps({"code": "DataInspectionFailed", "message": "bad text", "request_id": "q"}).encode(),
             ["DataInspectionFailed", "bad text"]),
            (json.dumps({"code": "", "output": {"audio": {"data": "", "url": ""}}}).encode(), ["no audio"]),
            (b"<html>gateway</html>", ["non-JSON"]),
        ]
        for response, needles in cases:
            with self.subTest(needles=needles), tempfile.TemporaryDirectory() as td, \
                    mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_recording_urlopen([response], [])):
                with self.assertRaises(TTSError) as ctx:
                    prov.synthesize("Hi.", Path(td) / "o.wav", dashscope_api_key="k")
                for needle in needles:
                    self.assertIn(needle, str(ctx.exception))

        with tempfile.TemporaryDirectory() as td, mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_no_network):
            with self.assertRaises(TTSError) as ctx:
                prov.synthesize("Hi.", Path(td) / "o.wav")
            self.assertIn("DASHSCOPE_API_KEY", str(ctx.exception))
            self.assertIn("setup --provider qwen3 --api-key", str(ctx.exception))
            with self.assertRaises(TTSError):
                prov.synthesize("Hi.", Path(td) / "o.wav", backend="gpu")

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg required for speed time-stretch")
    def test_speed_time_stretches_dashscope_audio(self) -> None:
        prov = get_provider("qwen3")
        with tempfile.TemporaryDirectory() as td, \
                mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_recording_urlopen([_ds_ok(_wav_bytes(48000))], [])):
            res = prov.synthesize("Hi.", Path(td) / "o.wav", speed=2.0, dashscope_api_key="k")
            n, rate, _ = _frames(res.audio_path)
        self.assertAlmostEqual(n / rate, 1.0, delta=0.05)


class TestQwen3OpenAIAndLocalBackends(unittest.TestCase):
    def test_openai_backend_request(self) -> None:
        prov = get_provider("qwen3")
        calls: list = []
        with tempfile.TemporaryDirectory() as td, \
                mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_recording_urlopen([_wav_bytes(2400)], calls)):
            res = prov.synthesize(
                "Hello there.", Path(td) / "o.wav", backend="openai", qwen3_base_url="http://localhost:8091",
                dashscope_api_key="must-not-be-sent",
            )
            self.assertEqual(_frames(res.audio_path)[0], 2400)
            prov.synthesize(
                "Hello there.", Path(td) / "o2.wav", speed=1.2, backend="openai", qwen3_openai_base_url="http://srv/v1",
                qwen3_api_key="srv-key", model="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice", instructions="calm",
            )
        self.assertEqual(calls[0].full_url, "http://localhost:8091/v1/audio/speech")
        self.assertIsNone(calls[0].get_header("Authorization"))
        self.assertEqual(_json_body(calls[0]), {
            "input": "Hello there.", "voice": "ryan", "response_format": "wav", "speed": 1.0, "language": "English",
        })
        self.assertEqual(calls[1].full_url, "http://srv/v1/audio/speech")
        self.assertEqual(calls[1].get_header("Authorization"), "Bearer srv-key")
        body = _json_body(calls[1])
        self.assertEqual((body["model"], body["speed"], body["instructions"]),
                         ("Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice", 1.2, "calm"))

        with tempfile.TemporaryDirectory() as td, mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_no_network):
            with self.assertRaises(TTSError) as ctx:
                prov.synthesize("Hi.", Path(td) / "o.wav", backend="openai")
            self.assertIn("QWEN3_TTS_BASE_URL", str(ctx.exception))
        refused = urllib.error.URLError("Connection refused")
        with tempfile.TemporaryDirectory() as td, \
                mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_recording_urlopen([refused], [])):
            with self.assertRaises(TTSError) as ctx:
                prov.synthesize("Hi.", Path(td) / "o.wav", backend="openai", qwen3_base_url="http://localhost:8091")
            self.assertIn("could not reach the Qwen3-TTS server", str(ctx.exception))

    def test_check_status_each_backend_offline(self) -> None:
        prov = get_provider("qwen3")
        with mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_no_network):
            ok, summary, fix = prov.check_status({})
            self.assertFalse(ok)
            self.assertIn("DASHSCOPE_API_KEY", summary)
            self.assertIn("engine/tools/tts.py setup --provider qwen3 --api-key <KEY> --set-default", fix)
            ok, summary, fix = prov.check_status({"dashscope_api_key": "k"})
            self.assertTrue(ok)
            self.assertIn("dashscope", summary)
            self.assertEqual(fix, "")

            with mock.patch("tts_providers.qwen3.import_available", return_value=False):
                ok, summary, fix = prov.check_status({"backend": "local"})
            self.assertFalse(ok)
            self.assertIn("qwen-tts", summary)
            self.assertIn("engine/tools/tts.py setup --provider qwen3 --backend local", fix)
            with mock.patch("tts_providers.qwen3.import_available", return_value=True):
                ok, summary, _fix = prov.check_status({"backend": "local"})
            self.assertTrue(ok)
            self.assertIn("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", summary)

            ok, _summary, fix = prov.check_status({"backend": "openai"})
            self.assertFalse(ok)
            self.assertIn("QWEN3_TTS_BASE_URL", fix)
            self.assertIn("setup --provider qwen3 --backend openai --base-url", fix)
            ok, summary, _fix = prov.check_status({"backend": "openai", "qwen3_openai_base_url": "http://h:8091/v1"})
            self.assertTrue(ok)
            self.assertIn("http://h:8091/v1/audio/speech", summary)

            ok, summary, _fix = prov.check_status({"backend": "gpu"})
            self.assertFalse(ok)
            self.assertIn("gpu", summary)

    def test_doctor_info_for_qwen3(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "tts.json"
            cfg.write_text(json.dumps({"provider": "qwen3"}), encoding="utf-8")
            ok, summary, fix = tts.doctor_info(config_path=cfg)
            self.assertFalse(ok)
            self.assertIn("qwen3", summary)
            self.assertIn("--api-key", fix)
            with mock.patch.dict(os.environ, {"DASHSCOPE_API_KEY": "k"}):
                ok, _summary, _fix = tts.doctor_info(config_path=cfg)
            self.assertTrue(ok)

    def test_list_voices_catalogs_and_server_fallback(self) -> None:
        prov = get_provider("qwen3")
        with mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_no_network):
            ds = prov.list_voices()
            ids = [v["id"] for v in ds]
            self.assertEqual(len(ids), 48)
            for name in ("Ryan", "Cherry", "Jennifer", "Ethan", "Aiden"):
                self.assertIn(name, ids)
            self.assertEqual(len(prov.list_voices(lang="en")), 48)  # every DashScope voice speaks English
            self.assertEqual({v["id"] for v in prov.list_voices(lang="cantonese")}, {"Rocky", "Kiki"})
            local = prov.list_voices(backend="local")
            self.assertEqual(len(local), 9)
            self.assertEqual({v["id"] for v in prov.list_voices(backend="local", lang="en")}, {"Ryan", "Aiden"})
            fallback = prov.list_voices(backend="openai")  # no server URL: catalog, no network
            self.assertIn("ryan", [v["id"] for v in fallback])
            for v in ds + local:
                self.assertTrue(set(v) >= {"id", "name", "language", "gender"})

        calls: list = []
        server = json.dumps({
            "voices": ["aiden", "ryan", "narrator"],
            "uploaded_voices": [{"name": "narrator", "speaker_description": "warm narrator"}],
        }).encode()
        with mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_recording_urlopen([server], calls)):
            voices = prov.list_voices(backend="openai", qwen3_base_url="http://localhost:8091/v1")
        self.assertEqual([v["id"] for v in voices], ["aiden", "ryan", "narrator"])
        self.assertEqual(calls[0].full_url, "http://localhost:8091/v1/audio/voices")

        down = urllib.error.URLError("Connection refused")
        with mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_recording_urlopen([down], [])):
            voices = prov.list_voices(backend="openai", qwen3_base_url="http://localhost:8091/v1")
        self.assertIn("ryan", [v["id"] for v in voices])

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy required (installed in engine/pyenv/)")
    def test_local_backend_with_fake_package(self) -> None:
        import numpy as np

        loads: list = []
        gens: list = []

        class FakeModel:
            @classmethod
            def from_pretrained(cls, ref, **kwargs):
                loads.append((ref, kwargs))
                return cls()

            def get_supported_speakers(self):
                return ["Vivian", "Ryan", "Aiden"]

            def generate_custom_voice(self, text, language, speaker, **kwargs):
                gens.append({"text": text, "language": language, "speaker": speaker, **kwargs})
                return [np.full(2400, 0.25, dtype=np.float32)], 24000

        fake_torch = types.ModuleType("torch")
        fake_torch.cuda = types.SimpleNamespace(is_available=lambda: False)
        fake_torch.backends = types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda: False))
        fake_torch.float32 = "float32-dtype"
        fake_qwen = types.ModuleType("qwen_tts")
        fake_qwen.Qwen3TTSModel = FakeModel

        prov = get_provider("qwen3")
        text = "Creepers hate cats. They run away from ocelots too. Now you know why."
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(sys.modules, {"torch": fake_torch, "qwen_tts": fake_qwen}), \
                mock.patch.dict(os.environ):
            model_dir = Path(td) / "my-qwen3-model"
            model_dir.mkdir()
            res = prov.synthesize(
                text, Path(td) / "o.wav", voice="ryan", backend="local", model=str(model_dir),
                model_dir=str(Path(td) / "cache"), lang="en", max_chars=40,
            )
            n_chunks = len(qwen3.split_text(text, 40))
            self.assertEqual(_frames(res.audio_path), (2400 * n_chunks, 24000, 1))
            self.assertEqual(os.environ.get("HF_HUB_CACHE"), str(Path(td) / "cache"))
        self.assertIsNone(res.words)
        self.assertEqual(loads, [(str(model_dir), {"device_map": "cpu", "dtype": "float32-dtype"})])
        self.assertEqual([g["text"] for g in gens], qwen3.split_text(text, 40))
        self.assertTrue(all(g["speaker"] == "Ryan" and g["language"] == "English" for g in gens))

        with tempfile.TemporaryDirectory() as td, mock.patch.dict(sys.modules, {"qwen_tts": None}):
            with self.assertRaises(TTSError) as ctx:
                prov.synthesize("Hi.", Path(td) / "o.wav", backend="local")
            self.assertIn("setup --provider qwen3 --backend local", str(ctx.exception))

    def test_setup_local_installs_into_pyenv_only_and_dashscope_setup_is_offline(self) -> None:
        prov = get_provider("qwen3")
        msgs: list = []
        with tempfile.TemporaryDirectory() as td, \
                mock.patch("tts_providers.qwen3.ensure_pyenv_packages", return_value=Path("/fake/pyenv/bin/python3")) as ens, \
                mock.patch("tts_providers.qwen3.subprocess.run",
                           return_value=mock.Mock(returncode=0)) as run:
            prov.setup(backend="local", say=msgs.append, model_dir=td)
        ens.assert_called_once()
        self.assertEqual(tuple(ens.call_args[0][0]), ("qwen-tts",))
        argv = run.call_args[0][0]
        self.assertEqual(argv[0], "/fake/pyenv/bin/python3")
        self.assertEqual(argv[-2:], [qwen3.DEFAULT_LOCAL_MODEL, td])
        self.assertIn("GPU", msgs[0])
        self.assertIn("PyTorch", msgs[0])

        msgs.clear()
        with mock.patch("tts_providers.qwen3.urlopen_ssl", side_effect=_no_network), \
                mock.patch("tts_providers.qwen3.ensure_pyenv_packages", side_effect=AssertionError("no install")):
            prov.setup(say=msgs.append)
            prov.setup(backend="openai", say=msgs.append)
        self.assertIn("DASHSCOPE_API_KEY", msgs[0])
        self.assertIn("--base-url", msgs[1])


# ------------------------------------------------------------------ automatic Whisper word alignment
_WHISPER_WORDS = [
    {"w": "Creepers", "t0": 0.0, "t1": 0.1},
    {"w": "fear", "t0": 0.12, "t1": 0.2},
    {"w": "cat's", "t0": 0.22, "t1": 0.4},
    {"w": "Wait", "t0": 0.5, "t1": 0.6},
    {"w": "for", "t0": 0.62, "t1": 0.7},
    {"w": "the", "t0": 0.72, "t1": 0.8},
    {"w": "twist", "t0": 0.82, "t1": 0.95},
]
_SCRIPT = "Creepers fear cats.\nWait for the twist."


class TestAutoWhisperWords(unittest.TestCase):
    def test_align_respells_from_script(self) -> None:
        import edit

        with mock.patch.object(edit, "whisper_words", return_value=[dict(w) for w in _WHISPER_WORDS]) as ww:
            words, note = tts.align_words_with_whisper(Path("voice.wav"), _SCRIPT)
        ww.assert_called_once()
        self.assertEqual(note, "")
        self.assertEqual([w["w"] for w in words], ["Creepers", "fear", "cats.", "Wait", "for", "the", "twist."])
        self.assertEqual(words[2]["t0"], 0.22)

    def test_align_falls_back_when_no_whisper(self) -> None:
        import edit

        with mock.patch.object(edit, "whisper_words", side_effect=SystemExit("no word timings")):
            words, note = tts.align_words_with_whisper(Path("voice.wav"), _SCRIPT)
        self.assertIsNone(words)
        self.assertIn("engine/tools/scene.py setup --whisper", note)
        self.assertIn(tts.WHISPER_SETUP_CMD, note)

    def _speak(self, root: Path, emit_words: bool) -> tuple[int, str, Path]:
        src = root / "synthetic.wav"
        _write_synthetic_wav(src, silence_s=0.3, tone_s=1.0)
        helper = root / "emit.py"
        helper.write_text(
            "import json, shutil, sys\n"
            "shutil.copyfile(sys.argv[1], sys.argv[2])\n"
            + ("json.dump([{'w': 'Creepers', 't0': 0.3, 't1': 0.5}], open(sys.argv[3], 'w'))\n" if emit_words else ""),
            encoding="utf-8",
        )
        cfg = root / "tts.json"
        cfg.write_text(json.dumps({
            "provider": "custom",
            "command": [sys.executable, str(helper), str(src), "{out_file}", "{words_file}"],
        }), encoding="utf-8")
        script = root / "script.txt"
        script.write_text(_SCRIPT + "\n", encoding="utf-8")
        words = root / "words.json"
        out = io.StringIO()
        with redirect_stdout(out):
            rc = tts.main(["speak", str(script), "--out", str(root / "voice.wav"), "--words", str(words), "--config", str(cfg)])
        return rc, out.getvalue(), words

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg required for audio post-processing tests")
    def test_speak_aligns_words_when_provider_has_none(self) -> None:
        import edit

        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(edit, "whisper_words", return_value=[dict(w) for w in _WHISPER_WORDS]) as ww:
            root = Path(td)
            rc, out, words = self._speak(root, emit_words=False)
            self.assertEqual(rc, 0, out)
            self.assertEqual(Path(ww.call_args[0][0]), root / "voice.wav")
            self.assertIn("words: aligned with Whisper", out)
            self.assertIn("L01 [", out)
            self.assertIn("L02 [", out)
            loaded = json.loads(words.read_text(encoding="utf-8"))
            self.assertEqual([w["w"] for w in loaded][:3], ["Creepers", "fear", "cats."])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg required for audio post-processing tests")
    def test_speak_names_whisper_setup_when_missing(self) -> None:
        import edit

        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(edit, "whisper_words", side_effect=SystemExit("no word timings")):
            rc, out, words = self._speak(Path(td), emit_words=False)
            self.assertEqual(rc, 0, out)
            self.assertFalse(words.exists())
        self.assertIn("did not emit word timings", out)
        self.assertIn(tts.WHISPER_SETUP_CMD, out)
        self.assertNotIn("words: ", out)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg required for audio post-processing tests")
    def test_speak_prefers_provider_words(self) -> None:
        import edit

        with tempfile.TemporaryDirectory() as td, mock.patch.object(edit, "whisper_words") as ww:
            rc, out, words = self._speak(Path(td), emit_words=True)
            self.assertEqual(rc, 0, out)
            self.assertTrue(words.exists())
        ww.assert_not_called()
        self.assertIn("words: from provider", out)


if __name__ == "__main__":
    unittest.main()
