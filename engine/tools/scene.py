#!/usr/bin/env python3
"""One command for everything the Scene Engine needs. Python 3.9+, standard library only. Linux, macOS, or Windows.

  python3 tools/scene.py setup               download what's missing: a private Java 25 (into jdk/) and Flashback (into run/mods/)
  python3 tools/scene.py doctor              check everything is in place; exit 1 if something required is missing
  python3 tools/scene.py start               start the game in the background and wait until it's ready for plans
      --headless        run inside a virtual X11 display (xvfb-run) on Linux
  python3 tools/scene.py check PLAN.json ... fast offline check of the plans (no game): sizes, cameras, skins
      --format short|wide   the format of plans that set neither "format" nor an export size (default short)
  python3 tools/scene.py run PLAN.json ...   record + export each plan: out/<plan name>/ gets replay.zip, log.json,
                                             <camera>.mp4 and frames/
      --format short|wide   the format of plans that set neither "format" nor an export size (default short):
                        short = 1080x1920 (9:16 YouTube Short), wide = 1920x1080 (16:9 long-form video)
      --record          only record (replay + log), no videos
      --export          only export the cameras again from out/<name>/replay.zip (e.g. after editing cameras.json)
      --preview         framing check before the real export: every camera without shaders, quarter size, 10 fps,
                        into out/<name>/preview/ with a contact sheet per camera (<camera>_sheet.jpg). Uses the
                        recording if there is one (records first if not). Seconds per camera instead of minutes.
      --retakes N       record again up to N times if the machine was too busy and the timing drifted (default 3)
      --keep-open       leave the game running afterwards (faster next time; stop it with `stop`)
      --wait-lock MIN   if another game holds the lock, wait up to MIN minutes instead of giving up
      --headless        run inside a virtual X11 display (xvfb-run) on Linux
  python3 tools/scene.py status              is the game running, who holds the lock, what's in the inbox
  python3 tools/scene.py stop                close the game

Formats: a plan's top-level "format" ("short" or "wide", tools/formats.py) sets its export size; an explicit
"export": {"width", "height"} always wins. The size is always written into the plan the game receives
(run/scene-engine/expanded/<plan>.json), since the game alone would default to 1080x1920.

How it works: the game runs the mod in watch-folder mode. This script copies each plan into
run/scene-engine/inbox/, waits for run/scene-engine/out/<name>/status.json to say "done" or "failed", checks the
timing, and copies the results to out/<name>/. The game is started with the project's own Gradle ("dev run"): it
downloads Minecraft by itself the first time (about 1 GB with the build tools) and needs no launcher.
Never runs two games at once: it holds a lock file while the game is open (run/.game-lock, or $GAME_LOCK).
On Windows, type `python` where this says `python3`.
"""
import argparse
import hashlib
import json
import ntpath
import os
import platform
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import formats  # noqa: E402  (tools/formats.py: the video formats, standard library only)

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "run"
ENGINE = RUN / "scene-engine"
INBOX = ENGINE / "inbox"
GAME_OUT = ENGINE / "out"
GAME_LOG = ENGINE / "game.log"
JDK = ROOT / "jdk"
LOCK = Path(os.environ.get("GAME_LOCK") or RUN / ".game-lock")
FLASHBACK_TESTED = "0.43.6"          # the Flashback version this engine was tested with
UA = {"User-Agent": "scene-engine-setup"}
MARK = f"scene.home={ROOT}"          # the game process carries this (build.gradle), so we can find it
WIN = os.name == "nt"
LINUX = platform.system() == "Linux"
EXE = ".exe" if WIN else ""
PYCMD = "python" if WIN else "python3"    # what to type: Windows' Python installer makes `python`, not `python3`


def say(*a):
    print(*a, flush=True)


def _env_truthy(name):
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _linux_pkg_manager():
    """Detect the Linux package manager for accurate install hints."""
    for cmd, name in (("apt-get", "apt"), ("apt", "apt"), ("pacman", "pacman"),
                      ("dnf", "dnf"), ("zypper", "zypper"), ("nix-env", "nix"), ("nix", "nix")):
        if shutil.which(cmd):
            return name
    return None


def _linux_install_cmd(pkg):
    """Return a distro-appropriate install command for `pkg` ('ffmpeg' or 'xvfb')."""
    pm = _linux_pkg_manager()
    cmds = {
        "ffmpeg": {
            "apt": "sudo apt-get update && sudo apt-get install -y ffmpeg",
            "pacman": "sudo pacman -S --needed ffmpeg",
            "dnf": "sudo dnf install -y ffmpeg",
            "zypper": "sudo zypper install -y ffmpeg",
            "nix": "nix-env -iA nixpkgs.ffmpeg",
        },
        "xvfb": {
            "apt": "sudo apt-get update && sudo apt-get install -y xvfb",
            "pacman": "sudo pacman -S --needed xorg-server-xvfb",
            "dnf": "sudo dnf install -y xorg-x11-server-Xvfb",
            "zypper": "sudo zypper install -y xvfb-run",
            "nix": "nix-env -iA nixpkgs.xvfb-run",
        },
    }
    if pm and pkg in cmds and pm in cmds[pkg]:
        return cmds[pkg][pm]
    return f"install {pkg} using your distribution's package manager"


def _linux_dri_devices():
    dri = Path("/dev/dri")
    if not dri.is_dir():
        return []
    return sorted(list(dri.glob("renderD*")) + list(dri.glob("card*")))


def _linux_gl_renderer():
    """Return (has_glxinfo, renderer_str) when DISPLAY is set and glxinfo exists, else (False, '')."""
    if not os.environ.get("DISPLAY") or not shutil.which("glxinfo"):
        return False, ""
    try:
        r = subprocess.run(["glxinfo", "-B"], capture_output=True, text=True, timeout=5)
        for line_txt in r.stdout.splitlines():
            if "OpenGL renderer string:" in line_txt:
                return True, line_txt.split(":", 1)[1].strip()
        return r.returncode == 0, ""
    except Exception:
        return False, ""


def props():
    p = {}
    for line in (ROOT / "gradle.properties").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            p[k.strip()] = v.strip()
    return p


# ------------------------------------------------------------------ java, flashback, tools
def java_home():
    """The Java 25 to use: the private one in jdk/, else $JAVA_HOME, else system Java 25."""
    cands = [JDK / "Contents" / "Home", JDK]
    if os.environ.get("SCENE_PRIVATE_JAVA"):   # testing: ignore any Java installed on the machine
        cands = cands[:2]
    else:
        if os.environ.get("JAVA_HOME"):
            cands.append(Path(os.environ["JAVA_HOME"]))
        if platform.system() == "Darwin":
            try:
                cands.append(Path(subprocess.run(["/usr/libexec/java_home", "-v", "25"], capture_output=True, text=True).stdout.strip()))
            except OSError:
                pass
        elif LINUX:
            jbin = shutil.which("java")
            if jbin:
                cands.append(Path(jbin).resolve().parent.parent)
    for c in cands:
        java = c / "bin" / f"java{EXE}"
        if c != Path("") and java.exists() and java_version(java) >= 25:
            return c
    return None


def java_version(java):
    try:
        out = subprocess.run([str(java), "-version"], capture_output=True, text=True).stderr
        v = out.split('"')[1]
        return int(v.split(".")[0])
    except Exception:
        return 0


def flashback_jar():
    jars = sorted((RUN / "mods").glob("Flashback-*.jar")) if (RUN / "mods").is_dir() else []
    return jars[-1] if jars else None


def fetch_json(url):
    """curl, not urllib: the python.org Python on a Mac can't check HTTPS certificates until its extra
    "Install Certificates" step has been run, and macOS always has curl (so does Windows 10 and later). Without curl,
    urllib (Windows' Python checks certificates against the system's own list)."""
    if not shutil.which("curl"):
        return json.loads(_urlopen(url).read().decode("utf-8"))
    r = subprocess.run(["curl", "-sfL", "-A", UA["User-Agent"], url], capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise SystemExit(f"couldn't reach {url.split('/')[2]} (curl exit {r.returncode}): check the internet connection")
    return json.loads(r.stdout)


def _urlopen(url):
    import urllib.request
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60)
    except Exception as e:
        raise SystemExit(f"couldn't reach {url.split('/')[2]} ({e}): check the internet connection")


def download(url, dest, sha512=None):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    if shutil.which("curl"):
        r = subprocess.run(["curl", "-fL", "--progress-bar", "-A", UA["User-Agent"], "-o", str(tmp), url])
        if r.returncode != 0:
            tmp.unlink(missing_ok=True)
            raise SystemExit(f"download failed: {url} (curl exit {r.returncode})")
    else:
        with _urlopen(url) as resp, open(tmp, "wb") as f:
            shutil.copyfileobj(resp, f, 1 << 20)
    if sha512:
        h = hashlib.sha512()
        with open(tmp, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        if h.hexdigest() != sha512:
            tmp.unlink()
            raise SystemExit(f"download check failed for {dest.name}: the file doesn't match its published hash")
    os.replace(tmp, dest)
    return dest


def jdk_url():
    """Temurin 25 from Adoptium for this system: a .tar.gz on the Mac (and Linux), a .zip on Windows."""
    osname = {"Darwin": "mac", "Windows": "windows", "Linux": "linux"}.get(platform.system(), platform.system().lower())
    m = platform.machine().lower()
    arch = {"arm64": "aarch64", "aarch64": "aarch64", "x86_64": "x64", "amd64": "x64"}.get(m, m)
    if osname == "windows" and arch == "aarch64":
        arch = "x64"   # Adoptium has no Java 25 for Windows on ARM; Windows 11 runs the x64 one (and Minecraft) emulated
    return arch, f"https://api.adoptium.net/v3/binary/latest/25/ga/{osname}/{arch}/jdk/hotspot/normal/eclipse"


def unpack_jdk(archive, dest):
    """Unpack a JDK archive (.zip or .tar.gz) into dest without its top folder (jdk-25.../)."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir()
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            for m in z.infolist():
                parts = Path(m.filename).parts
                if len(parts) < 2 or ".." in parts or m.is_dir():
                    continue
                target = dest.joinpath(*parts[1:])
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(m) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                mode = (m.external_attr >> 16) & 0o777
                if mode:
                    os.chmod(target, mode)
        return
    with tarfile.open(archive) as t:
        for m in t.getmembers():
            parts = Path(m.name).parts
            if len(parts) < 2 or ".." in parts:
                continue
            m.name = str(Path(*parts[1:]))
            t.extract(m, dest)


def setup(_args):
    if not WIN:
        gw = ROOT / "gradlew"
        if gw.exists() and not os.access(gw, os.X_OK):
            os.chmod(gw, gw.stat().st_mode | 0o111)
            say("gradlew: made executable (chmod +x)")
    if java_home():
        say(f"java: OK ({java_home()})")
    else:
        arch, url = jdk_url()
        say(f"java: downloading Temurin 25 for {arch} into jdk/ ...")
        with tempfile.TemporaryDirectory() as td:
            unpack_jdk(download(url, Path(td) / "jdk.archive"), JDK)
        say(f"java: OK ({java_home()})" if java_home() else "java: download finished but Java 25 still isn't usable")
    if flashback_jar():
        say(f"flashback: OK ({flashback_jar().name})")
    else:
        mc = props()["minecraft_version"]
        q = f'game_versions=["{mc}"]&loaders=["fabric"]'.replace('"', "%22").replace("[", "%5B").replace("]", "%5D")
        versions = fetch_json(f"https://api.modrinth.com/v2/project/flashback/version?{q}")
        if not versions:
            raise SystemExit(f"flashback: Modrinth has no Flashback for Minecraft {mc} yet")
        v = next((v for v in versions if v["version_number"] == FLASHBACK_TESTED), versions[0])
        if v["version_number"] != FLASHBACK_TESTED:
            say(f"flashback: {FLASHBACK_TESTED} isn't available for {mc}; using {v['version_number']} (not tested with this engine)")
        f = next(x for x in v["files"] if x["primary"])
        say(f"flashback: downloading {f['filename']} ({f['size'] // 1_000_000} MB) from Modrinth ...")
        download(f["url"], RUN / "mods" / f["filename"], f["hashes"]["sha512"])
        say(f"flashback: OK ({f['filename']})")
    if not getattr(_args, "no_shaders", False):   # the default look of every export (Iris + Sodium + Complementary)
        mc = props()["minecraft_version"]
        iris_needs = set()
        for slug, dest in (("iris", RUN / "optional-mods"), ("sodium", RUN / "optional-mods"), ("complementary-reimagined", RUN / "shaderpacks")):
            have = list(dest.glob("*")) if dest.is_dir() else []
            loaders = '["fabric"]' if slug != "complementary-reimagined" else '["iris"]'
            q = f'game_versions=["{mc}"]&loaders={loaders}'.replace('"', "%22").replace("[", "%5B").replace("]", "%5D")
            vs = fetch_json(f"https://api.modrinth.com/v2/project/{slug}/version?{q}")
            mine = next((x for x in vs for f in have if any(ff["filename"] == f.name for ff in x["files"])), None)
            if slug == "iris" and mine:
                iris_needs = {dep["version_id"] for dep in mine.get("dependencies", []) if dep.get("version_id")}
            if mine and not (slug == "sodium" and iris_needs and mine["id"] not in iris_needs):
                say(f"{slug}: OK"); continue
            for f in have:                      # a version that doesn't fit: replace it
                if slug.split("-")[0] in f.name.lower():
                    f.unlink()
            if not vs:
                raise SystemExit(f"{slug}: nothing on Modrinth for Minecraft {mc}")
            v = next((v for v in vs if v.get("version_type") == "release"), vs[0])   # a stable release over a beta
            if slug == "sodium" and iris_needs:   # the exact Sodium that this Iris was built against
                v = next((x for x in vs if x["id"] in iris_needs), v)
            f = next(x for x in v["files"] if x["primary"])
            say(f"{slug}: downloading {f['filename']} from Modrinth ...")
            download(f["url"], dest / f["filename"], f["hashes"]["sha512"])
            if slug == "iris":
                iris_needs = {dep["version_id"] for dep in v.get("dependencies", []) if dep.get("version_id")}
    sys.path.insert(0, str(ROOT / "tools"))
    import _pyenv
    try:
        _pyenv.make(say)
    except Exception as e:
        say(f"python packages: couldn't install core packages ({e}); the editor, smoothness check, and TTS need them")
    if getattr(_args, "whisper", False):
        if WIN and not whisper_cli():
            whisper_windows()
        model = ROOT / "models" / "ggml-base.en.bin"
        if model.exists():
            say("whisper model: OK")
        else:
            say("whisper model: downloading ggml-base.en.bin (about 150 MB) ...")
            download("https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin", model)
            say("whisper model: OK")
        if LINUX or not whisper_cli():
            py_exe = str(_pyenv.PY) if _pyenv.PY.exists() else None
            if _pyenv.has_module("faster_whisper", py_exe) or _pyenv.has_module("pywhispercpp", py_exe):
                say("whisper python: OK")
            else:
                installed = False
                for pkg in ("faster-whisper", "pywhispercpp"):
                    try:
                        _pyenv.install_packages([pkg], say=say)
                        installed = True
                        say(f"whisper python: OK ({pkg})")
                        break
                    except Exception as e:
                        say(f"whisper python: couldn't install {pkg} ({e})")
                if not installed:
                    say("whisper python: optional fallback unavailable (use `tts.py` words.json or install whisper-cli)")
    tts_provider = getattr(_args, "tts", "edge")
    if tts_provider and tts_provider != "none":
        tts_script = ROOT / "tools" / "tts.py"
        if tts_script.exists():
            py_bin = str(_pyenv.PY if _pyenv.PY.exists() else sys.executable)
            say(f"tts: setting up provider '{tts_provider}' ...")
            tts_cmd = [py_bin, str(tts_script), "setup", "--provider", tts_provider]
            if getattr(_args, "set_tts_default", False):
                tts_cmd.append("--set-default")
            r = subprocess.run(tts_cmd)
            if r.returncode != 0:
                raise SystemExit(f"tts: setup failed for provider '{tts_provider}' (exit {r.returncode})")
        else:
            say("tts: tools/tts.py not found; skipping TTS provider setup")
    say(f"setup done. Run `{PYCMD} tools/scene.py doctor` to check the rest.")


WHISPER_DIR = ROOT / "whisper"    # Windows: whisper.cpp's own Windows build, downloaded by `setup --whisper`


def whisper_cli():
    """whisper.cpp's command line program: on PATH, or the local build in whisper/."""
    found = shutil.which("whisper-cli")
    if found:
        return found
    for exe in (WHISPER_DIR / "Release" / "whisper-cli.exe", WHISPER_DIR / "whisper-cli"):
        if exe.exists():
            return str(exe)
    return None


def whisper_windows():
    """Windows has no Homebrew: fetch whisper.cpp's Windows build (whisper-bin-x64.zip, about 9 MB, MIT) from its GitHub
    releases into whisper/. Only the numbered builds carry the downloads, so take the newest release that has it."""
    want = "whisper-bin-win-cpu-arm64.zip" if platform.machine().lower() in ("arm64", "aarch64") else "whisper-bin-x64.zip"
    rels = fetch_json("https://api.github.com/repos/ggml-org/whisper.cpp/releases?per_page=30")
    asset = next((a for r in rels for a in r.get("assets", []) if a["name"] == want), None)
    if not asset:
        say(f"whisper.cpp: no {want} on its releases page right now; word timings need \"words\" in the edit instead")
        return
    say(f"whisper.cpp: downloading {want} ({asset['size'] // 1_000_000} MB) from GitHub ...")
    with tempfile.TemporaryDirectory() as td:
        z = download(asset["browser_download_url"], Path(td) / want)
        if WHISPER_DIR.exists():
            shutil.rmtree(WHISPER_DIR)
        with zipfile.ZipFile(z) as zf:
            for m in zf.infolist():
                parts = Path(m.filename).parts
                if ".." in parts or m.is_dir():
                    continue
                target = WHISPER_DIR.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(m) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
    say("whisper.cpp: OK" if whisper_cli() else f"whisper.cpp: downloaded, but whisper-cli.exe isn't where expected in {WHISPER_DIR}")


def shaders_installed():
    """Iris, Sodium and a shader pack (Complementary Reimagined) are in place (from `setup`)."""
    opt, sp = RUN / "optional-mods", RUN / "shaderpacks"
    return bool(opt.is_dir() and any(opt.glob("iris*.jar")) and any(opt.glob("sodium*.jar"))
                and sp.is_dir() and any(sp.glob("*.zip")))


def software_gl(headless=False):
    """The game will render without a GPU (software OpenGL): shaders there are far too slow to export."""
    if _env_truthy("LIBGL_ALWAYS_SOFTWARE"):
        return True
    if not LINUX:
        return False
    has_display = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    return bool(headless or not has_display or not _linux_dri_devices())


def default_shaders(headless=False):
    """(on, why not): shaders are the default look of every export, unless they aren't set up or there's no GPU.
    A plan's own "export": {"shaders": true/false} always wins."""
    if not shaders_installed():
        return False, f"shaders aren't set up (run `{PYCMD} tools/scene.py setup`: Iris, Sodium, Complementary Reimagined)"
    if software_gl(headless):
        return False, "this machine renders without a GPU (software OpenGL), where shaders are far too slow"
    return True, ""


def set_shaders(on):
    """Shaders (Iris + Sodium + a shader pack, from `setup`) are loaded only for exports (never for recording or
    --preview), and for every export unless its plan says "export": {"shaders": false}."""
    opt = RUN / "optional-mods"
    jars = list(opt.glob("*.jar")) if opt.is_dir() else []
    packs = sorted((RUN / "shaderpacks").glob("*.zip")) if (RUN / "shaderpacks").is_dir() else []
    if on and (not jars or not packs):
        raise SystemExit(f"this plan wants shaders: run `{PYCMD} tools/scene.py setup` first "
                         "(or set \"export\": {\"shaders\": false})")
    (RUN / "mods").mkdir(parents=True, exist_ok=True)
    names = {j.name for j in jars}
    for old in (RUN / "mods").glob("*.jar"):   # older Iris/Sodium copies left from a previous setup
        if old.name.split("-")[0] in ("iris", "sodium") and old.name not in names:
            old.unlink()
    for j in jars:
        target = RUN / "mods" / j.name
        if on and not target.exists():
            shutil.copy(j, target)
        elif not on and target.exists():
            target.unlink()
    if on:
        (RUN / "config").mkdir(parents=True, exist_ok=True)
        (RUN / "config" / "iris.properties").write_text(
            f"enableShaders=true\nshaderPack={packs[-1].name}\ndisableUpdateMessage=true\n")


def doctor(_args):
    bad = 0

    def line(ok, what, fix="", required=True):
        nonlocal bad
        tag = "OK  " if ok else ("MISSING" if required else "optional, missing")
        say(f"[{tag}] {what}" + ("" if ok or not fix else f"\n          fix: {fix}"))
        if not ok and required:
            bad += 1

    sys_name = platform.system()
    system = {"Darwin": "macOS", "Windows": "Windows", "Linux": "Linux"}.get(sys_name, sys_name)
    line(sys_name in ("Darwin", "Windows", "Linux"), f"OS: {system} ({platform.machine()})",
         "Linux, macOS, and Windows are supported", required=False)
    line(sys.version_info >= (3, 9), f"Python {platform.python_version()}", "install Python 3.9 or newer")
    j = java_home()
    line(j is not None, f"Java 25 ({j})" if j else "Java 25", f"{PYCMD} tools/scene.py setup")
    fb = flashback_jar()
    line(fb is not None, f"Flashback in run/mods ({fb.name})" if fb else "Flashback in run/mods", f"{PYCMD} tools/scene.py setup")
    if WIN:
        line((ROOT / "gradlew.bat").exists(), "gradlew.bat", "gradlew.bat is missing: download the skill again")
        ff = "winget install Gyan.FFmpeg (then open a new terminal so it's found)"
        wh = f"{PYCMD} tools/scene.py setup --whisper (only needed for word timings if not using tts.py)"
    elif LINUX:
        line(os.access(ROOT / "gradlew", os.X_OK), "gradlew is executable", f"chmod +x {ROOT / 'gradlew'}")
        ff = _linux_install_cmd("ffmpeg")
        wh = f"{PYCMD} tools/scene.py setup --whisper (installs Python whisper in pyenv/, or install whisper-cli)"
    else:
        line(os.access(ROOT / "gradlew", os.X_OK), "gradlew is executable", f"chmod +x {ROOT / 'gradlew'}")
        ff = "brew install ffmpeg"
        wh = f"brew install whisper-cpp (or {PYCMD} tools/scene.py setup --whisper)"
    for tool, fix, req in [("ffmpeg", ff, True), ("ffprobe", ff, True)]:
        line(shutil.which(tool) is not None, tool, fix, required=req)
    if LINUX:
        disp = os.environ.get("DISPLAY")
        wdisp = os.environ.get("WAYLAND_DISPLAY")
        has_display = bool(disp or wdisp)
        xvfb = shutil.which("xvfb-run")
        xvfb_fix = _linux_install_cmd("xvfb")
        line(xvfb is not None, "xvfb-run" + (f" ({xvfb})" if xvfb else " (required for headless Linux)"),
             xvfb_fix, required=not has_display)
        if has_display:
            d_parts = [p for p in (f"DISPLAY={disp}" if disp else "", f"WAYLAND_DISPLAY={wdisp}" if wdisp else "") if p]
            line(True, f"display: {', '.join(d_parts)}")
        else:
            line(xvfb is not None, "display: headless (no DISPLAY/WAYLAND_DISPLAY; will use xvfb-run)",
                 xvfb_fix, required=False)
        dri = _linux_dri_devices()
        has_glx, renderer = _linux_gl_renderer()
        sw_gl = "llvmpipe" in renderer.lower() or "softpipe" in renderer.lower()
        if dri and not sw_gl:
            gpu_msg = f"OpenGL / GPU: {', '.join(d.name for d in dri)}" + (f" ({renderer})" if renderer else "")
            line(True, gpu_msg)
        else:
            note_gl = renderer or "no /dev/dri hardware GPU detected"
            line(False, f"OpenGL / GPU: {note_gl} (will fall back to LIBGL_ALWAYS_SOFTWARE=1 + SCENE_ENCODER=libopenh264)",
                 "install GPU drivers for hardware acceleration, or run headless with software rendering", required=False)
    sys.path.insert(0, str(ROOT / "tools"))
    import _pyenv
    py_exe = str(_pyenv.PY) if _pyenv.PY.exists() else None
    cli_wh = whisper_cli()
    py_wh = _pyenv.has_module("faster_whisper", py_exe) or _pyenv.has_module("pywhispercpp", py_exe)
    if cli_wh:
        line(True, f"whisper (whisper-cli: {cli_wh})", required=False)
    elif py_wh:
        which_py = "faster-whisper" if _pyenv.has_module("faster_whisper", py_exe) else "pywhispercpp"
        line(True, f"whisper (Python {which_py} in pyenv/)", required=False)
    else:
        line(False, "whisper (only needed if not using tts.py words.json)", wh, required=False)
    miss = _pyenv.missing()
    line(not miss, "Python packages (numpy, Pillow, yt-dlp, certifi, edge-tts)" + (f": missing {', '.join(miss)}" if miss else ""),
         f"{PYCMD} tools/scene.py setup")
    try:
        import tts
        tts_ok, tts_summary, tts_fix = tts.doctor_info()
        line(tts_ok, f"TTS: {tts_summary}" if not tts_summary.lower().startswith("tts") else tts_summary,
             tts_fix, required=False)
    except ImportError:
        line(False, "TTS module (tools/tts.py not found)", "check engine/tools/tts.py", required=False)
    except Exception as e:
        line(False, f"TTS check error: {e}", "check tts.json or engine/tools/tts.py", required=False)
    opt = RUN / "optional-mods"
    shaders_ok = (opt.is_dir() and any(opt.glob("iris*.jar")) and any(opt.glob("sodium*.jar"))
                  and (RUN / "shaderpacks").is_dir() and any((RUN / "shaderpacks").glob("*.zip")))
    line(shaders_ok, "shaders (Iris, Sodium, Complementary Reimagined): the default look of every export",
         f"{PYCMD} tools/scene.py setup", required=False)
    free = shutil.disk_usage(ROOT).free / 1e9
    line(free > 5, f"disk space: {free:.0f} GB free", "free at least 5 GB (the first start downloads about 1 GB)")
    say("game: running" if game_running() else "game: not running (`run` starts it by itself)")
    if LOCK.exists():
        say(f"lock: held: {LOCK.read_text().strip()}")
    say("all required parts are in place" if bad == 0 else f"{bad} required part(s) missing")
    return 1 if bad else 0


# ------------------------------------------------------------------ looks: skins, people, custom textures
LOOKS = RUN / "resourcepacks" / "scene-engine-looks"
# The offline player's default skin is picked from its name; these names give a wide-arm and a slim-arm default
# (checked against Minecraft's DefaultPlayerSkin list), whose texture the pack then replaces with the user's skin.
USERNAMES = {"wide": ("Actor", "entity/player/wide/noor"), "slim": ("Actor4", "entity/player/slim/efe")}


def build_looks(plans):
    """Writes the looks resource pack from the plans' "looks" blocks. Returns (username, fingerprint)."""
    import hashlib
    skin, model, people, textures = None, "wide", {}, {}
    for path, _, d in plans:
        lk = d.get("looks") or {}
        base = path.parent
        if lk.get("skin"):
            skin, model = (base / lk["skin"]).resolve(), lk.get("model", "wide")
        for pid, pv in (lk.get("people") or {}).items():
            people[pid] = (base / (pv["skin"] if isinstance(pv, dict) else pv)).resolve()
        for tex, f in (lk.get("textures") or {}).items():
            textures[tex] = (base / f).resolve()
        for pe in d.get("people", []):
            if pe.get("skin", True) and pe["id"] not in people:
                raise SystemExit(f'person "{pe["id"]}" needs a skin: add it under "looks": {{"people": {{"{pe["id"]}": "skin.png"}}}}'
                                 f' (or set "skin": false for a default skin)')
    if model not in USERNAMES:
        raise SystemExit('"model" must be "wide" or "slim"')
    files = {}
    if skin:
        files[f"assets/minecraft/textures/{USERNAMES[model][1]}.png"] = skin
    for pid, f in people.items():
        files[f"assets/sceneengine/textures/entity/people/{pid}.png"] = f
    if any('"dice"' in json.dumps(d) or "sceneengine:entity/die" in json.dumps(d) for _, _, d in plans):
        import die      # the die texture is drawn from code (tools/die.py), only when a plan rolls a die
        RUN.mkdir(parents=True, exist_ok=True)
        die.write_die_png(RUN / "die.png")
        files["assets/sceneengine/textures/entity/die.png"] = RUN / "die.png"
    for tex, f in textures.items():
        ns, _, rest = tex.rpartition(":")
        files[f"assets/{ns or 'minecraft'}/textures/{rest}.png"] = f
    for dest, f in files.items():
        if not f.exists():
            raise SystemExit(f"looks: file not found: {f}"
                             + (" (run make.py in that folder first: it draws the picture)" if (f.parent.parent / "make.py").exists() else ""))
    h = hashlib.sha1()
    for dest in sorted(files):
        h.update(dest.encode()); h.update(files[dest].read_bytes())
    if LOOKS.exists():
        shutil.rmtree(LOOKS)
    (LOOKS).mkdir(parents=True)
    (LOOKS / "pack.mcmeta").write_text(json.dumps({"pack": {"description": "Scene Engine looks (made by scene.py)", "min_format": 84, "max_format": 999}}))
    for dest, f in files.items():
        (LOOKS / dest).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(f, LOOKS / dest)
    return USERNAMES[model][0], (h.hexdigest()[:12] if files else "")


# Video settings for good-looking exports (Minecraft's own options.txt keys; checked against 26.3). The rest of the
# game's defaults (smooth lighting, all particles, entity shadows, mipmaps) already look right and are left alone.
VIDEO_OPTIONS = {
    "chunkSectionFadeInTime": "0.0",   # no terrain fading in at the start of a shot
    "renderDistance": "16",            # fuller horizons in wide shots (exports only render what the camera sees)
    "entityDistanceScaling": "2.0",    # mobs stay visible in far wide / orbit shots
    "ao": "true",                      # smooth lighting
    "entityShadows": "true",
    "particles": "0",                  # all particles
}


def use_looks_pack():
    """Before the game starts: the looks pack on, and the video settings above, in the game's options.txt."""
    opt = RUN / "options.txt"
    want = {"resourcePacks": '["vanilla","file/scene-engine-looks"]', **VIDEO_OPTIONS}
    lines = opt.read_text().splitlines() if opt.exists() else []
    lines = [l for l in lines if l.split(":", 1)[0] not in want]
    RUN.mkdir(parents=True, exist_ok=True)
    opt.write_text("\n".join(lines + [f"{k}:{v}" for k, v in want.items()]) + "\n")


# ------------------------------------------------------------------ the game process
# Windows: the mod writes its own process id to run/scene-engine/game.pid (Inbox.java). That is checked with the
# Windows API (cheap enough for every 2 seconds while a scene records, unlike starting PowerShell to search command
# lines). macOS: pgrep finds the game by the scene.home=... mark that build.gradle puts on its command line.
GAME_PID = ENGINE / "game.pid"


def _win_kernel32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    k.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    k.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    k.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    return ctypes, wintypes, k


def _win_process(pid):
    """(alive, image file name, creation time as a Unix timestamp) for a Windows process id."""
    ctypes, wintypes, k = _win_kernel32()
    h = k.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ctypes.get_last_error() == 5, "", 0.0   # 5 = access denied: it exists but belongs to someone else
    try:
        code = wintypes.DWORD()
        alive = bool(k.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259   # STILL_ACTIVE
        buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        name = ntpath.basename(buf.value) if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""
        t = [wintypes.FILETIME() for _ in range(4)]
        created = 0.0
        if k.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
            created = ((t[0].dwHighDateTime << 32 | t[0].dwLowDateTime) - 116444736000000000) / 1e7
        return alive, name, created
    finally:
        k.CloseHandle(h)


def pid_alive(pid):
    if WIN:
        return _win_process(pid)[0]
    try:
        os.kill(int(pid), 0)    # (on Windows os.kill would end the process instead of testing it)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def kill(pid, tree=False, hard=False):
    """End a process. Windows: taskkill (/T = with everything it started). macOS: a signal to the process, or to its
    whole process group with tree=True (the game is started in a group of its own)."""
    if WIN:
        subprocess.run(["taskkill", "/F"] + (["/T"] if tree else []) + ["/PID", str(int(pid))], capture_output=True)
        return
    try:
        if tree:
            os.killpg(int(pid), signal.SIGTERM)
        else:
            os.kill(int(pid), signal.SIGKILL if hard else signal.SIGTERM)
    except (ProcessLookupError, PermissionError, ValueError):
        pass


def keep_awake(pid):
    """Keep the computer from sleeping while the process runs (macOS caffeinate, Linux systemd-inhibit /
    gnome-session-inhibit, Windows SetThreadExecutionState)."""
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if WIN:
        helper = ("import ctypes,sys\n"
                  "k=ctypes.WinDLL('kernel32')\n"
                  "k.SetThreadExecutionState(0x80000003)\n"   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
                  "k.OpenProcess.restype=ctypes.c_void_p\n"
                  "h=k.OpenProcess(0x00100000,False,int(sys.argv[1]))\n"   # SYNCHRONIZE
                  "k.WaitForSingleObject.argtypes=(ctypes.c_void_p,ctypes.c_uint32)\n"
                  "h and k.WaitForSingleObject(h,0xFFFFFFFF)\n")
        flags = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        subprocess.Popen([sys.executable, "-c", helper, str(pid)], creationflags=flags, **quiet)
    elif shutil.which("caffeinate"):
        subprocess.Popen(["caffeinate", "-dimsu", "-w", str(pid)], start_new_session=True, **quiet)
    elif LINUX:
        wait_cmd = [
            sys.executable, "-c",
            "import os,time,sys\n"
            "pid=int(sys.argv[1])\n"
            "while True:\n"
            " try:\n  os.kill(pid,0)\n"
            " except ProcessLookupError:\n  break\n"
            " except PermissionError:\n  pass\n"
            " time.sleep(2)",
            str(pid),
        ]
        if shutil.which("systemd-inhibit"):
            subprocess.Popen(
                ["systemd-inhibit", "--what=idle:sleep", "--who=scene-engine",
                 "--why=Recording Minecraft scenes", *wait_cmd],
                start_new_session=True, **quiet,
            )
        elif shutil.which("gnome-session-inhibit"):
            subprocess.Popen(
                ["gnome-session-inhibit", "--inhibit", "idle",
                 "--reason", "Recording Minecraft scenes", *wait_cmd],
                start_new_session=True, **quiet,
            )


def game_pids():
    if WIN:
        try:
            pid = int(GAME_PID.read_text().split()[0])
        except (OSError, ValueError, IndexError):
            return []
        alive, name, created = _win_process(pid)
        # a process id can be reused after the game is gone: it must be a java process started before the file
        ours = alive and name.lower().startswith("java") and created <= GAME_PID.stat().st_mtime + 2
        return [pid] if ours else []
    if shutil.which("pgrep"):
        r = subprocess.run(["pgrep", "-f", MARK], capture_output=True, text=True)
        pids = [int(p) for p in r.stdout.split() if p.isdigit()]
        if pids:
            return pids
    # Fallback (e.g., Linux without procps/pgrep): check run/scene-engine/game.pid + /proc/<pid>/cmdline
    try:
        pid = int(GAME_PID.read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return []
    if not pid_alive(pid):
        return []
    cmdline = Path(f"/proc/{pid}/cmdline")
    if cmdline.exists():
        try:
            cmd = cmdline.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
            if "java" not in cmd.lower() and MARK not in cmd:
                return []
        except OSError:
            return []
    return [pid]


def game_running():
    return bool(game_pids())


def lock_is_ours():
    # this process's own lock: two sessions using the same engine folder used to both pass the folder-only check,
    # run at once and kill each other's game (11-30: river Short runs + kit test runs)
    return LOCK.exists() and LOCK.read_text().startswith(f"scene-engine scene.py {ROOT} (pid {os.getpid()})")


def take_lock(wait_min=0):
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    waited = 0
    while True:
        if lock_is_ours():
            return
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"scene-engine scene.py {ROOT} (pid {os.getpid()}) since {time.strftime('%H:%M:%S')}\n".encode())
            os.close(fd)
            return
        except FileExistsError:
            holder = LOCK.read_text().strip() if LOCK.exists() else "?"
            import re
            m = re.match(r"scene-engine scene\.py .* \(pid (\d+)\)", holder)
            if m and not game_running():   # left behind by a scene.py that was killed: take it over
                if not pid_alive(int(m.group(1))):
                    say(f"removing a stale lock: {holder}")
                    LOCK.unlink(missing_ok=True)
                    continue
            if waited >= wait_min * 60:
                raise SystemExit(f"another game is running (lock {LOCK}: {holder}). Try again later, or use --wait-lock MINUTES.")
            if waited == 0:
                say(f"waiting for the game lock: {holder}")
            time.sleep(10)
            waited += 10


def release_lock():
    if lock_is_ours():
        LOCK.unlink()


def gradle_cmd():
    """The project's Gradle wrapper. Windows: gradlew.bat through cmd, run in the engine folder (cwd), so a path with
    spaces never goes through cmd's quoting. Linux/macOS: ./gradlew."""
    return ["cmd", "/c", "gradlew.bat"] if WIN else [str(ROOT / "gradlew")]


def new_group():
    """Start the game in a process group of its own, so stopping it takes Gradle and the game together."""
    return {"creationflags": 0x00000200} if WIN else {"start_new_session": True}   # CREATE_NEW_PROCESS_GROUP


def _build_launch_cmd_and_env(java_dir, username, headless=False):
    """Build (cmd, env) for launching Minecraft via Gradle, wrapping with xvfb-run on headless Linux."""
    env = dict(os.environ, JAVA_HOME=str(java_dir))
    cmd = gradle_cmd() + ["--console=plain", "runClient", f"-Pusername={username}"]
    if LINUX:
        has_display = bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))
        need_xvfb = bool(headless or not has_display)
        has_dri = bool(_linux_dri_devices())
        if need_xvfb:
            if not shutil.which("xvfb-run"):
                raise SystemExit(
                    "xvfb-run is required for headless mode on Linux. Install it with:\n"
                    f"  {_linux_install_cmd('xvfb')}"
                )
            cmd = ["xvfb-run", "-a", "-s", "-screen 0 1280x720x24", *cmd]
            env.pop("WAYLAND_DISPLAY", None)   # force GLFW to use the Xvfb X11 display
            env.setdefault("LIBGL_ALWAYS_SOFTWARE", "1")
            env.setdefault("SCENE_ENCODER", "libopenh264")
        elif not has_dri:
            env.setdefault("LIBGL_ALWAYS_SOFTWARE", "1")
            env.setdefault("SCENE_ENCODER", "libopenh264")
    return cmd, env


def start(args=None, quiet=False, username="Actor", looks="", shaders=False, headless=False):
    use_headless = bool(headless or getattr(args, "headless", False) or _env_truthy("SCENE_HEADLESS"))
    if use_headless and not LINUX and not quiet:
        say(f"note: --headless uses xvfb-run on Linux only; opening normal window on {platform.system()}")
    state_file = ENGINE / "game.json"
    want = {"username": username, "looks": looks, "shaders": shaders, "headless": use_headless}
    if game_running():
        have = json.loads(state_file.read_text()) if state_file.exists() else {}
        if {"headless": False, **have} == want:
            if not quiet:
                say("game: already running")
            return
        say("game: restarting (skins, textures, shaders or display mode changed)")
        stop(None)
    j = java_home()
    if not j or not flashback_jar():
        raise SystemExit(f"not set up yet: run `{PYCMD} tools/scene.py setup` first")
    if not WIN:
        gw = ROOT / "gradlew"
        if gw.exists() and not os.access(gw, os.X_OK):
            os.chmod(gw, gw.stat().st_mode | 0o111)
    take_lock(getattr(args, "wait_lock", 0) or 0)
    INBOX.mkdir(parents=True, exist_ok=True)
    cmd, env = _build_launch_cmd_and_env(j, username, headless=use_headless)
    gradle_home = Path(os.environ.get("GRADLE_USER_HOME") or Path.home() / ".gradle")
    first = not (gradle_home / "caches" / "fabric-loom" / props()["minecraft_version"]).is_dir()
    mode_note = " [headless xvfb]" if (LINUX and cmd[0] == "xvfb-run") else ""
    say(f"game: starting{mode_note}" + (" (this first start downloads Minecraft and the build tools: a few minutes)" if first else "") + " ...")
    log = open(GAME_LOG, "w")
    use_looks_pack()
    set_shaders(shaders)
    ENGINE.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(want))
    GAME_PID.unlink(missing_ok=True)
    p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **new_group())
    (ENGINE / "gradle.pid").write_text(str(p.pid))
    keep_awake(p.pid)   # the computer must not sleep while the game runs
    t0 = time.time()
    while True:
        time.sleep(2)
        text = GAME_LOG.read_text(errors="ignore")
        if "SceneEngine: watching" in text:
            say(f"game: ready after {time.time() - t0:.0f} s")
            return
        fatal = next((m for m in ("BUILD FAILED", "Incompatible mods found", "Mod resolution failed", "Could not execute entrypoint",
                                  "---- Minecraft Crash Report", "Exception in thread \"main\"") if m in text), None)
        if fatal and p.poll() is None:   # the game shows an error window and would wait there forever
            for pid in game_pids():
                kill(pid, hard=True)
            kill(p.pid, tree=True)
        if p.poll() is not None or fatal:
            release_lock()
            tail = "\n".join(text.splitlines()[-25:])
            raise SystemExit(f"game: failed to start. Last lines of {GAME_LOG}:\n{tail}")
        if time.time() - t0 > 30 * 60:
            stop(None)
            raise SystemExit(f"game: not ready after 30 minutes, see {GAME_LOG}")


def stop(_args=None):
    if game_running():
        INBOX.mkdir(parents=True, exist_ok=True)
        (INBOX / "QUIT").write_text("")
        t0 = time.time()
        while game_running() and time.time() - t0 < 60:
            time.sleep(2)
        if game_running():
            for pid in game_pids():
                kill(pid)
            time.sleep(3)
        (INBOX / "QUIT").unlink(missing_ok=True)
    gp = ENGINE / "gradle.pid"
    if gp.exists():
        try:
            pid = int(gp.read_text())
        except ValueError:
            pid = None
        if pid and (not WIN or pid_alive(pid)):   # Windows: a dead id may already belong to something else
            kill(pid, tree=True)
        gp.unlink()
    GAME_PID.unlink(missing_ok=True)
    release_lock()
    say("game: stopped")


def status(_args):
    say("game: running" if game_running() else "game: not running")
    say(f"lock: {LOCK.read_text().strip()}" if LOCK.exists() else "lock: free")
    waiting = sorted(p.name for p in INBOX.glob("*.json")) if INBOX.is_dir() else []
    say(f"inbox: {', '.join(waiting) if waiting else 'empty'}")
    for st in sorted(GAME_OUT.glob("*/status.json")) if GAME_OUT.is_dir() else []:
        s = json.loads(st.read_text())
        say(f"  {s['plan']}: {s['state']}" + (f" ({s.get('error') or s.get('note')})" if s.get("error") or s.get("note") else ""))


# ------------------------------------------------------------------ running plans
def run_step(plan_file, name, step, limit_s):
    """Copy the plan into the inbox as <name>.<step>.json and wait for its status. Returns (ok, error)."""
    st = GAME_OUT / name / "status.json"
    st.unlink(missing_ok=True)
    dropped = INBOX / f"{name}.{step}.json"
    for old in (ENGINE / "failed" / dropped.name, ENGINE / "done" / dropped.name):
        old.unlink(missing_ok=True)
    shutil.copy(plan_file, dropped)
    last, last_change = None, time.time()
    while True:
        time.sleep(2)
        if not game_running():
            return False, "the game closed unexpectedly (see run/scene-engine/game.log)"
        if st.exists():
            try:
                s = json.loads(st.read_text())
            except json.JSONDecodeError:
                continue
            if s["state"] != last:
                last, last_change = s["state"], time.time()
                say(f"  {name}: {s['state']}")
            if s["state"] == "done":
                return True, None
            if s["state"] == "failed":
                return False, s.get("error", "failed")
        failed_copy = ENGINE / "failed" / dropped.name
        if failed_copy.exists() and not st.exists():   # the game rejected it before writing a status (e.g. a bad plan)
            return False, f"the game rejected the plan (see {GAME_LOG})"
        if last is None and not dropped.exists() and time.time() - last_change > 60:
            return False, "the plan left the inbox but no status appeared within a minute"
        if time.time() - last_change > limit_s:
            return False, f"stuck for {limit_s // 60} minutes at '{last or 'waiting in the inbox'}'"


def sync(src, dst, skip=()):
    dst.mkdir(parents=True, exist_ok=True)
    for f in src.iterdir():
        if f.is_file() and f.name not in skip:
            shutil.copy2(f, dst / f.name)


def restart():
    say("  restarting the game ...")
    have = json.loads((ENGINE / "game.json").read_text()) if (ENGINE / "game.json").exists() else {}
    stop(None)
    start(None, quiet=True, username=have.get("username", "Actor"), looks=have.get("looks", ""),
          shaders=have.get("shaders", False), headless=have.get("headless", False))


PREVIEW_SCALE, PREVIEW_FPS = 4, 10


def small(c):
    """a camera (or the plan's export block) at preview size: a quarter of the width and height, 10 fps"""
    c = dict(c)
    for k in ("width", "height"):
        if c.get(k):
            c[k] = max(16, int(c[k]) // PREVIEW_SCALE // 2 * 2)
    if c.get("fps"):
        c["fps"] = PREVIEW_FPS
    return c


def preview_plan(path, d):
    """the same plan with a light export: no shaders, quarter size (of the plan's real size), 10 fps"""
    p = json.loads(json.dumps(d))
    x = p.get("export", {})
    w, h = formats.plan_size(p)
    p["export"] = {**x, "shaders": False, "width": max(16, int(w) // PREVIEW_SCALE // 2 * 2),
                   "height": max(16, int(h) // PREVIEW_SCALE // 2 * 2), "fps": PREVIEW_FPS}
    p["cameras"] = [small(c) for c in p.get("cameras", [])]
    dest = ENGINE / "expanded" / f"{path.stem}.preview.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(p, indent=1))
    return dest


def contact_sheets(gout, dest, d):
    """move the preview videos to out/<name>/preview/ and lay 8 evenly spaced frames of each side by side"""
    import re
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    pw, ph = formats.plan_size(d)
    for c in d.get("cameras", []):
        src = gout / f"{c['name']}.mp4"
        if not src.exists():
            continue
        mp4 = dest / src.name
        shutil.move(str(src), mp4)
        info = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(mp4)], capture_output=True, text=True).stderr
        m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
        dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0
        if dur <= 0:
            continue
        sheet = dest / f"{c['name']}_sheet.jpg"
        # tall frames 270 px wide, wide frames 270 px tall: the same size of picture either way
        thumb = "scale=-2:270" if formats.is_wide(c.get("width") or pw, c.get("height") or ph) else "scale=270:-2"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(mp4), "-vf", f"fps=8/{dur:.3f},{thumb},tile=8x1",
                        "-frames:v", "1", "-q:v", "3", str(sheet)], capture_output=True)
        times = ", ".join(f"{dur * (k + 0.5) / 8:.1f}" for k in range(8))
        say(f"  preview {c['name']}: {sheet}  (frames at {times} s)")
    say("  look at every sheet: subject in frame, nothing blocking the view (trees, walls, the player's back), props where "
        "they should be. Fix cameras in out/<name>/cameras.json and --preview again; real export only once they're right.")


def apply_format(d, default=None):
    """Writes the plan's format and export size into *d* (in place): "format" from the plan, else the shape of its
    export size, else *default* (scene.py --format), else short; "export" width/height from that format wherever the
    plan doesn't set them (an explicit size always wins). The game reads only export.width/height and would default
    to 1080x1920, so the plan it gets must carry them. Returns True if anything was added or changed."""
    before = json.dumps({"format": d.get("format"), "export": d.get("export")}, sort_keys=True)
    x = d.get("export")
    if x is None:
        x = {}
    if not isinstance(x, dict):
        raise ValueError('"export" must be an object, e.g. {"width": 1920, "height": 1080, "fps": 30}')
    fmt = formats.plan_format(d, default)          # ValueError on an unknown format
    fw, fh = formats.size(fmt)
    x = dict(x)
    if x.get("width") is None:
        x["width"] = fw
    if x.get("height") is None:
        x["height"] = fh
    d["export"] = x
    d["format"] = fmt
    return json.dumps({"format": d.get("format"), "export": d.get("export")}, sort_keys=True) != before


def load_plans(plan_paths, write_expanded=True, default_format=None, default_shaders=None):
    """Read and expand a list of plan JSON paths into [(path, name, dict), ...].

    Every plan comes out with its "format" and export size filled in (apply_format; *default_format* is the
    format of plans that set neither). A plan that had anything added (visuals, moves, sugar, its size) is written
    to run/scene-engine/expanded/<file> (with write_expanded) and that copy is the path returned, so the file the
    game reads carries the size too. *default_shaders* (True/False) fills in "export": {"shaders"} where a plan
    doesn't set it (None leaves it out)."""
    plans = []
    sys.path.insert(0, str(ROOT / "tools"))
    import visuals
    if default_format is not None:
        try:
            default_format = formats.normalize(default_format)
        except ValueError as e:
            raise SystemExit(f"--format: {e}")
    for p in plan_paths:
        orig_path = Path(p).resolve()
        try:
            d = json.loads(orig_path.read_text(encoding="utf-8"))
        except Exception as e:
            raise SystemExit(f"can't read plan {p}: {e}")
        if not isinstance(d, dict):
            raise SystemExit(f"plan {p} must be a JSON object")
        path = orig_path
        changed = False
        if visuals.needs_expand(d):
            try:
                d = visuals.expand(d)
            except Exception as e:
                raise SystemExit(f"plan {p}: failed expanding visuals/moves: {e}")
            changed = True
        try:
            changed = apply_format(d, default_format) or changed
        except ValueError as e:
            raise SystemExit(f"plan {p}: {e}")
        if default_shaders is not None and "shaders" not in d["export"]:   # the default look: shaders on
            d["export"] = {**d["export"], "shaders": bool(default_shaders)}
            changed = True
        if changed:
            # looks paths stay relative to the original plan's folder
            if d.get("looks"):
                lk = dict(d["looks"])
                for key in ("skin",):
                    if lk.get(key):
                        lk[key] = str((orig_path.parent / lk[key]).resolve())
                if lk.get("people"):
                    lk["people"] = {k: ((({**v, "skin": str((orig_path.parent / v["skin"]).resolve())} if v.get("skin") else v)
                                         if isinstance(v, dict) else str((orig_path.parent / v).resolve())))
                                    for k, v in lk["people"].items()}
                if lk.get("textures"):
                    lk["textures"] = {k: str((orig_path.parent / v).resolve()) for k, v in lk["textures"].items()}
                d["looks"] = lk
            if write_expanded:
                exp = ENGINE / "expanded"
                exp.mkdir(parents=True, exist_ok=True)
                path = exp / orig_path.name
                path.write_text(json.dumps(d, indent=1), encoding="utf-8")
        plans.append((path, d.get("name") or orig_path.stem, d))
    return plans


def _pixels(v):
    """True for a usable frame size: a positive whole number of pixels."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 and float(v) == int(v)


def _size_txt(w, h):
    return f"{int(w)}x{int(h)} ({formats.aspect_label(w, h)})"


def validate_plans(plans):
    """Fast pre-flight validation of expanded plans before starting Minecraft. Fails (SystemExit) on errors; prints
    warnings ("WARN ...") and returns them as a list."""
    errors, warns = [], []
    for path, name, d in plans:
        label = f"{name} ({path.name})"
        length = d.get("length")
        if not isinstance(length, (int, float)) or length <= 0:
            errors.append(f"{label}: 'length' must be a positive number of ticks")
        # the frame size: the export's, and any camera's own
        x = d.get("export") if isinstance(d.get("export"), dict) else {}
        pw, ph = x.get("width"), x.get("height")
        plan_ok = _pixels(pw) and _pixels(ph)
        if not plan_ok:
            errors.append(f"{label}: export width/height must be positive whole numbers of pixels (got {pw!r} x {ph!r})")
        else:
            if int(pw) % 2 or int(ph) % 2:
                warns.append(f"{label}: export size {int(pw)}x{int(ph)} is odd; video encoders want even sizes")
            if d.get("format"):
                try:
                    fw, fh = formats.size(d["format"])
                    if not formats.aspect_close((pw, ph), (fw, fh)):
                        warns.append(f"{label}: \"format\": \"{d['format']}\" is {_size_txt(fw, fh)} but \"export\" says "
                                     f"{_size_txt(pw, ph)}: the explicit export size wins")
                except ValueError as e:
                    errors.append(f"{label}: {e}")
        watch_set = {str(w).replace("minecraft:", "") for w in (d.get("watch") or [])}
        cams = d.get("cameras") or []
        if not isinstance(cams, list):
            errors.append(f"{label}: 'cameras' must be a list")
            cams = []
        seen_cams = set()
        cam_sizes = {}
        for idx, c in enumerate(cams):
            if not isinstance(c, dict):
                errors.append(f"{label}: camera #{idx + 1} must be an object")
                continue
            cname = c.get("name")
            cw, ch = c.get("width", pw), c.get("height", ph)
            if ("width" in c or "height" in c) and not (_pixels(cw) and _pixels(ch)):
                errors.append(f"{label}: camera '{cname or idx + 1}' width/height must be positive whole numbers of pixels "
                              f"(got {cw!r} x {ch!r})")
            elif _pixels(cw) and _pixels(ch):
                cam_sizes[cname or f"#{idx + 1}"] = (int(cw), int(ch))
                if c.get("pov") and plan_ok and formats.plan_format(d) == "short" and (int(cw), int(ch)) != (1620, 2880):
                    pv = formats.FORMATS["short"]["pov"]
                    warns.append(f"{label}: pov camera '{cname or idx + 1}' exports at {int(cw)}x{int(ch)}: in a Short give it "
                                 f"\"width\": {pv['width']}, \"height\": {pv['height']}, \"guiScale\": {pv['guiScale']} "
                                 f"(a big HUD; edit.py crops the shot back to 1080x1920 and its \"band\" expects that size)")
            if not cname or not isinstance(cname, str):
                errors.append(f"{label}: camera #{idx + 1} is missing 'name'")
            elif cname in seen_cams:
                errors.append(f"{label}: duplicate camera name '{cname}'")
            else:
                seen_cams.add(cname)
            if "from" in c and "to" in c and c["from"] >= c["to"]:
                errors.append(f"{label}: camera '{cname or idx + 1}' has from ({c['from']}) >= to ({c['to']})")
            has_spec = any(k in c for k in ("frame", "move", "keys", "pov")) or ("pos" in c and "look" in c)
            if not has_spec:
                errors.append(f"{label}: camera '{cname or idx + 1}' needs frame, move, keys, pov, or pos+look")
            if "frame" in c and isinstance(c["frame"], dict):
                for subj in c["frame"].get("subjects") or []:
                    if isinstance(subj, str) and subj != "player":
                        base = subj.split("#", 1)[0].replace("minecraft:", "")
                        if base not in watch_set:
                            errors.append(
                                f"{label}: camera '{cname or idx + 1}' frames '{subj}' which is not in \"watch\""
                            )
        if plan_ok:
            other = {n: wh for n, wh in cam_sizes.items() if not formats.aspect_close(wh, (pw, ph))}
            if other:
                warns.append(f"{label}: cameras mix aspects: the plan exports {_size_txt(pw, ph)} but "
                             + ", ".join(f"'{n}' is {_size_txt(*wh)}" for n, wh in other.items())
                             + "; the edit centre-crops any camera whose shape differs from the video's")
        lk = d.get("looks") or {}
        base = path.parent
        if lk.get("skin") and not (base / lk["skin"]).resolve().exists():
            errors.append(f"{label}: looks.skin not found: {lk['skin']}")
        for pid, pv in (lk.get("people") or {}).items():
            pfile = pv["skin"] if isinstance(pv, dict) else pv
            if not (base / pfile).resolve().exists():
                errors.append(f"{label}: looks.people['{pid}'] skin not found: {pfile}")
        for tex, f in (lk.get("textures") or {}).items():
            if not (base / f).resolve().exists():
                errors.append(f"{label}: looks.textures['{tex}'] not found: {f}")
    for w in warns:
        say(f"WARN {w}")
    if errors:
        raise SystemExit("plan validation failed:\n  " + "\n  ".join(errors))
    return warns


def check(args):
    on, why = default_shaders(bool(getattr(args, "headless", False) or _env_truthy("SCENE_HEADLESS")))
    plans = load_plans(args.plans, write_expanded=False, default_format=getattr(args, "format", None),
                       default_shaders=on)
    validate_plans(plans)
    if not on:
        say(f"note: plans that don't set \"shaders\" will export without them: {why}")
    for path, name, d in plans:
        cams = d.get("cameras") or []
        w, h = formats.plan_size(d)
        say(f"OK {name}: {d.get('format')} {_size_txt(w, h)}, shaders {'on' if d['export'].get('shaders') else 'off'}, "
            f"length={d.get('length')}t ({d.get('length', 0) / 20:.1f}s), "
            f"cameras={len(cams)}, watch={d.get('watch') or []}")
        for c in cams:
            if isinstance(c, dict) and c.get("pov"):
                cw, ch = int(c.get("width", w)), int(c.get("height", h))
                ask = int(c.get("guiScale", 5))     # Exporter.java's default
                got = formats.gui_scale(cw, ch, ask)
                say(f"   pov '{c.get('name')}': {cw}x{ch}, HUD at guiScale {got}"
                    + (f" (asked {ask}; Minecraft allows at most {got} at this size)" if got < ask else ""))
    return 0


def run(args):
    use_headless = bool(getattr(args, "headless", False) or _env_truthy("SCENE_HEADLESS"))
    on, why = default_shaders(use_headless)
    plans = load_plans(args.plans, write_expanded=True, default_format=getattr(args, "format", None),
                       default_shaders=on)
    validate_plans(plans)
    if not on and not args.record:
        say(f"note: plans that don't set \"shaders\" export without them: {why}")
    out_root = Path(args.out).resolve() if args.out else ROOT / "out"
    started_here = not game_running()
    username, looks = build_looks(plans)
    start(args, quiet=True, username=username, looks=looks, headless=use_headless)
    failed = []
    qa_reports = []
    try:
        for path, name, d in plans:
            say(f"== {name} ({path.name})")
            out, gout = out_root / name, GAME_OUT / name
            out.mkdir(parents=True, exist_ok=True)
            ticks = d.get("warmup", 60) + d.get("lead", 20) + d.get("length", 0) + d.get("tail", 20)
            slow = d.get("slow", [])   # "slow" windows take (20 / rate) times longer in real time
            for w in ([slow] if isinstance(slow, dict) else slow):
                ticks += int((w["to"] - w["from"]) * (20 / w.get("rate", 4) - 1))
            preview = getattr(args, "preview", False)
            if not args.export and not (preview and (out / "replay.zip").exists() and (out / "log.json").exists()):
                start(None, quiet=True, username=username, looks=looks, shaders=False, headless=use_headless)   # record without shaders (lighter)
                ok = False
                for take in range(1, args.retakes + 1):
                    ok, err = run_step(path, name, "record", 300 + ticks // 20 * 4)
                    if not ok:
                        say(f"  record failed: {err}")
                        if "stuck" in (err or "") or "closed" in (err or ""):
                            restart()
                            continue
                        break
                    t = subprocess.run([sys.executable, str(ROOT / "tools" / "check_timing.py"), str(gout / "log.json")],
                                       capture_output=True, text=True)
                    say("  " + t.stdout.strip())
                    if t.returncode == 0:
                        break
                    ok = False
                    if take < args.retakes:
                        say("  retake: the machine was too busy and the game ran unevenly")
                if not ok:
                    failed.append(name)
                    continue
                for f in ("replay.zip", "log.json"):
                    shutil.copy2(gout / f, out / f)
            if not args.record:
                if preview:
                    path = preview_plan(path, d)
                start(None, quiet=True, username=username, looks=looks,
                      shaders=False if preview else bool(d.get("export", {}).get("shaders")), headless=use_headless)
                gout.mkdir(parents=True, exist_ok=True)
                for f in ("replay.zip", "log.json"):        # export only: bring the recording to the game side
                    if not (gout / f).exists() and (out / f).exists():
                        shutil.copy2(out / f, gout / f)
                override = out / "cameras.json"               # camera overrides go in out/<name>/cameras.json
                cams = json.loads(override.read_text()) if override.exists() else d.get("cameras", [])
                if any("frame" in c for c in cams):           # "frame" cameras: worked out from where things really were
                    fc = subprocess.run([sys.executable, str(ROOT / "tools" / "frame_cameras.py"), str(path),
                                         str(gout / "log.json"), str(gout / "cameras.json")]
                                        + (["--base", str(override)] if override.exists() else []),
                                        capture_output=True, text=True)
                    say("  " + (fc.stdout.strip() or fc.stderr.strip()[-400:]))
                    if fc.returncode != 0:
                        failed.append(name)
                        continue
                elif override.exists():
                    shutil.copy2(override, gout / "cameras.json")
                else:
                    (gout / "cameras.json").unlink(missing_ok=True)
                if preview and (gout / "cameras.json").exists():
                    (gout / "cameras.json").write_text(json.dumps([small(c) for c in json.loads((gout / "cameras.json").read_text())], indent=1))
                for c in d.get("cameras", []):
                    for folder in ((gout,) if preview else (out, gout)):   # a preview never touches the real videos
                        (folder / f"{c['name']}.mp4").unlink(missing_ok=True)
                ok, err = run_step(path, name, "export", 600 + 180 * len(d.get("cameras", [])))
                if not ok:
                    say(f"  export failed: {err}")
                    if "stuck" in (err or "") or "closed" in (err or ""):
                        restart()
                    failed.append(name)
                    continue
                if preview:
                    contact_sheets(gout, out / "preview", d)
                    continue
                sync(gout, out, skip=("replay.zip", "log.json", "cameras.json"))
                # what the editor needs to find moments in the videos: the plan and the cameras as exported
                shutil.copy2(path, out / "plan.json")
                used = json.loads((gout / "cameras.json").read_text()) if (gout / "cameras.json").exists() else d.get("cameras", [])
                (out / "cameras_used.json").write_text(json.dumps(used, indent=1))
                shutil.rmtree(out / "frames", ignore_errors=True)
                subprocess.run([sys.executable, str(ROOT / "tools" / "frames.py"), str(out)], capture_output=True)
                # every export gets the smoothness check (frozen frames, backward steps, camera lurches): out/<name>/smooth.json
                new = [str(out / f"{c['name']}.mp4") for c in used if (out / f"{c['name']}.mp4").exists()]
                if new:
                    sm = subprocess.run([sys.executable, str(ROOT / "tools" / "check_smooth.py"), "--json"] + new,
                                        capture_output=True, text=True)
                    try:
                        res = json.loads(sm.stdout)
                        (out / "smooth.json").write_text(json.dumps(res, indent=1))
                        sys.path.insert(0, str(ROOT / "tools"))
                        import check_smooth
                        for r in res:
                            say("  smooth: " + check_smooth.line(r).replace(str(out) + os.sep, ""))
                        if any(r["verdict"] == "FAIL" for r in res):
                            say("  smooth: FAIL above = jumpy or laggy motion a viewer will see. Fix it before editing "
                                "(camera keys too far apart or uneven, a prop or entity jumping), then --export again.")
                    except Exception:
                        say("  smooth: check failed to run: " + (sm.stderr.strip()[-300:] or "no output"))
            try:   # QA: teleports, jitter, too-fast motion, black/flat/flickering video ... (informs, never stops the run)
                sys.path.insert(0, str(ROOT / "tools"))
                import qa
                rep = qa.check_scene(out)
                qa.print_report(rep, say=lambda s: say("  " + s))
                qa_reports.append(rep)
            except Exception as e:
                say(f"  QA: check couldn't run ({e})")
            log = json.loads((out / "log.json").read_text())
            for e in log.get("events", []):
                say(f"    t={e.get('t')} {e.get('name')}")
            vids = sorted(f.name for f in out.glob("*.mp4"))
            say(f"  done: {out}" + (f"  videos: {', '.join(vids)}" if vids else ""))
    finally:
        if started_here and not args.keep_open:
            stop(None)
    if qa_reports:
        try:
            import qa
            say(qa.summarize(qa_reports))
        except Exception as e:
            say(f"QA: summary couldn't run ({e})")
    if failed:
        say(f"FAILED: {', '.join(failed)}")
        return 1
    return 0


FORMAT_HELP = ("short (1080x1920, 9:16 YouTube Short) or wide (1920x1080, 16:9 long-form video): the format of plans "
               "that set neither \"format\" nor an export size (default short)")


def _format_arg(v):
    try:
        return formats.normalize(v)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e))


def main():
    sys.path.insert(0, str(ROOT / "tools"))
    import _pyenv
    _pyenv.reexec()   # run under the engine's own Python (pyenv/, numpy + Pillow) once setup has made it
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    su = sub.add_parser("setup")
    su.add_argument("--no-shaders", action="store_true",
                    help="skip Iris, Sodium and the Complementary Reimagined shader pack (downloaded by default: "
                         "every export uses them unless its plan says \"export\": {\"shaders\": false})")
    su.add_argument("--shaders", action="store_true", help=argparse.SUPPRESS)   # the default now; kept for old scripts
    su.add_argument("--whisper", action="store_true", help="also download the speech-to-text model for word timings")
    su.add_argument("--tts", default="edge", help="TTS provider to set up (default: edge; 'none' to skip)")
    su.add_argument("--set-tts-default", action="store_true", help="save --tts provider as default in user tts.json")
    sub.add_parser("doctor")
    ck = sub.add_parser("check", help="fast offline validation of plan JSONs before launching Minecraft")
    ck.add_argument("plans", nargs="+")
    ck.add_argument("--format", type=_format_arg, help=FORMAT_HELP)
    s = sub.add_parser("start")
    s.add_argument("--wait-lock", type=int, default=0)
    s.add_argument("--headless", action="store_true", help="run in a virtual X11 display (xvfb-run) on Linux")
    sub.add_parser("stop")
    sub.add_parser("status")
    r = sub.add_parser("run")
    r.add_argument("plans", nargs="+")
    g = r.add_mutually_exclusive_group()
    g.add_argument("--record", action="store_true")
    g.add_argument("--export", action="store_true")
    g.add_argument("--preview", action="store_true", help="quick framing check: no shaders, quarter size, 10 fps, out/<name>/preview/")
    r.add_argument("--retakes", type=int, default=3)
    r.add_argument("--keep-open", action="store_true")
    r.add_argument("--wait-lock", type=int, default=0)
    r.add_argument("--out", help="where results go (default: out/ in this project)")
    r.add_argument("--headless", action="store_true", help="run in a virtual X11 display (xvfb-run) on Linux")
    r.add_argument("--format", type=_format_arg, help=FORMAT_HELP)
    a = ap.parse_args()
    rc = {"setup": setup, "doctor": doctor, "check": check, "start": start, "stop": stop, "status": status, "run": run}[a.cmd](a)
    sys.exit(rc or 0)


if __name__ == "__main__":
    main()
