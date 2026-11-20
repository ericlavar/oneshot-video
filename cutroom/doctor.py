"""cutroom doctor: check each part cutroom runs on and print the one command that fixes each gap.

  cutroom doctor [DIR] [--json]

One line for each part: `ok`, `MISS` with the command that fixes it, or `warn` for a part that is
optional or running short. Then `ready` when no required part is missing. Exit code 0 when ready,
4 when ready with a warning, 1 when a required part is missing.

The keys are optional: one line for each key the job in DIR/brief.json would use (every key
without DIR), with the `hydra key` line that asks for a missing one (cutroom/keys.py).
"""
import argparse
import shutil
import subprocess
from pathlib import Path

from cutroom import keys
from cutroom.cli import PY, ROOT, emit

MODELS = ROOT / "models"
NODE_MODULES = ROOT / "renderer" / "node_modules"
HF_HUB = Path.home() / ".cache" / "huggingface" / "hub"
HANDY_PARAKEET = Path.home() / "Library/Application Support/com.pais.handy/models/parakeet-tdt-0.6b-v3-int8"


def runs(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def filled(path):
    return path.is_file() and path.stat().st_size > 0


def in_hf_cache(repo):
    return (HF_HUB / f"models--{repo.replace('/', '--')}").is_dir()


def ffmpeg_filter(name):
    """True when this Mac's ffmpeg has the filter `name`. Homebrew's ffmpeg has no `ass`, which burns a full edit's
    subtitles in; its `ffmpeg-full` has it."""
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return any(line.split()[1:2] == [name] for line in out.splitlines())


# What a Mac whose ffmpeg has no `ass` filter does for a full edit's subtitles (cutroom/longrender.py).
NO_ASS = ("`brew install ffmpeg-full` and put `$(brew --prefix ffmpeg-full)/bin` first on the PATH, or write "
          "`\"captions\": {\"burn\": false}` in the plan to keep the subtitles in the .srt beside the video")


# (part, is it there, the command that fixes it, required)
CHECKS = [
    ("ffmpeg", lambda: shutil.which("ffmpeg"), "brew install ffmpeg", True),
    ("ffmpeg's ass filter (a full edit's subtitles burned in)", lambda: ffmpeg_filter("ass"),
     f"a full edit cannot burn its subtitles in on this Mac: {NO_ASS}", False),
    ("whisper-cli (whisper.cpp)", lambda: shutil.which("whisper-cli"), "brew install whisper-cpp", True),
    ("node 20+", lambda: runs("node", "-e", "process.exit(parseInt(process.versions.node) >= 20 ? 0 : 1)"), "brew install node", True),
    ("Python environment", lambda: PY.exists(), "cutroom setup", True),
    ("Python packages", lambda: runs(str(PY), "-c", "import onnx_asr, cv2, soundfile, scipy, numpy"), "cutroom setup", True),
    ("Whisper large-v3-turbo model", lambda: filled(MODELS / "ggml-large-v3-turbo-q8_0.bin"), "cutroom setup", True),
    ("Silero voice detector (whisper.cpp)", lambda: filled(MODELS / "ggml-silero-v5.1.2.bin"), "cutroom setup", True),
    ("YuNet face model", lambda: filled(MODELS / "face_detection_yunet_2023mar.onnx"), "cutroom setup", True),
    ("Parakeet TDT v3", lambda: (MODELS / "parakeet-tdt-0.6b-v3-int8").is_dir() or HANDY_PARAKEET.is_dir()
     or in_hf_cache("istupakov/parakeet-tdt-0.6b-v3-onnx"), "cutroom setup", True),
    ("Silero voice detector (Parakeet)", lambda: (MODELS / "silero-vad-onnx").is_dir() or in_hf_cache("istupakov/silero-vad-onnx"),
     "cutroom setup", True),
    ("Remotion", lambda: (NODE_MODULES / "remotion").is_dir(), "cutroom setup", True),
    ("Remotion's headless Chrome", lambda: (NODE_MODULES / ".remotion" / "chrome-headless-shell").is_dir(), "cutroom setup", True),
    ("matte tool (text behind the speaker)", lambda: (ROOT / "bin" / "matte").is_file(), "cutroom setup", True),
    ("sound kit", lambda: filled(ROOT / "assets" / "sfx" / "tick.wav"), "cutroom sfx", True),
    ("pdftoppm (deck pages, optional)", lambda: shutil.which("pdftoppm"), "brew install poppler", False),
    ("yt-dlp (streams and replay graphs, optional)", lambda: shutil.which("yt-dlp"), "brew install yt-dlp", False),
]


def run(args, as_json):
    ap = argparse.ArgumentParser(prog="cutroom doctor", description=__doc__.split("\n\n")[0])
    ap.add_argument("dir", nargs="?", help="a project folder whose brief.json names the job")
    folder = ap.parse_args(args).dir
    rows = []
    for part, there, fix, required in CHECKS:
        state = "ok" if there() else ("MISS" if required else "warn")
        rows.append({"part": part, "state": state, "fix": None if state == "ok" else fix})
    for part, there, fix in keys.doctor_rows(folder):
        rows.append({"part": part, "state": "ok" if there else "warn", "fix": None if there else fix})
    free_gb = shutil.disk_usage(Path.home()).free / 1e9
    disk = {"part": f"disk: {free_gb:.0f} GB free", "state": "ok", "fix": None}
    if free_gb < 5:
        disk.update(state="MISS", fix="renders need 5 GB; free space first")
    elif free_gb < 10:
        disk.update(state="warn", fix="under 10 GB: render one format at a time")
    rows.append(disk)

    ready = not any(r["state"] == "MISS" for r in rows)
    warnings = [f"{r['part']}: {r['fix']}" for r in rows if r["state"] == "warn"]
    code = 1 if not ready else 4 if warnings else 0
    if as_json:
        emit("doctor", code, (), warnings, ready=ready, source=str(ROOT), checks=rows)
        return code
    print(f"cutroom doctor ({ROOT})")
    for r in rows:
        print(f"  {r['state']:5s} {r['part']}" + (f"  ->  {r['fix']}" if r["fix"] else ""))
    print("ready" if ready else "not ready: run the command after each MISS line")
    return code
