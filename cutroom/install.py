"""cutroom setup: fill or repair the folder that holds what the repository does not ship, then link
the source folder to it.

  cutroom setup [--prefix DIR] [--dry-run]

The prefix holds the Python environment made from requirements.lock (venv/), the models
(models/), Remotion's packages with its headless Chrome (renderer/node_modules/) and the matte tool
(bin/matte). Homebrew's formula passes $(brew --prefix)/var/cutroom, which outlives an upgrade;
without --prefix it is ~/.cutroom.

A part the source folder already has from elsewhere (a folder of its own, or a link that leads
anywhere but the prefix) is kept as it is and nothing is made for it. Otherwise the part is checked
in the prefix and made there where it is missing. The source folder gets a link to it where it has
none. A model is fetched with a download that resumes where an earlier one stopped and is kept only
when its checksum matches. So a run repairs what is missing and a second run changes nothing.
--dry-run prints what a run would do and writes nothing.
"""
import argparse
import filecmp
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from cutroom.cli import ROOT, emit

LOCK = ROOT / "requirements.lock"
RENDERER = ROOT / "renderer"
HF = "https://huggingface.co"

# models/<path>, where it is fetched from, its size in bytes and its sha256
MODELS = [
    ("ggml-large-v3-turbo-q8_0.bin",
     f"{HF}/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-large-v3-turbo-q8_0.bin",
     874188075, "317eb69c11673c9de1e1f0d459b253999804ec71ac4c23c17ecf5fbe24e259a1"),
    ("ggml-silero-v5.1.2.bin",
     f"{HF}/ggml-org/whisper-vad/resolve/9ffd54a1e1ee413ddf265af9913beaf518d1639b/ggml-silero-v5.1.2.bin",
     885098, "29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf"),
    ("face_detection_yunet_2023mar.onnx",
     "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
     232589, "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    *[(f"parakeet-tdt-0.6b-v3-int8/{name}",
       f"{HF}/istupakov/parakeet-tdt-0.6b-v3-onnx/resolve/8f23f0c03c8761650bdb5b40aaf3e40d2c15f1ce/{name}", size, sha)
      for name, size, sha in [
          ("config.json", 97, "666903c76b9798caf2c210afd4f6cd60b08a8dbf9800ec8d7a3bc0d2148ac466"),
          ("vocab.txt", 93939, "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d"),
          ("nemo128.onnx", 139764, "a9fde1486ebfcc08f328d75ad4610c67835fea58c73ba57e3209a6f6cf019e9f"),
          ("decoder_joint-model.int8.onnx", 18202004, "eea7483ee3d1a30375daedc8ed83e3960c91b098812127a0d99d1c8977667a70"),
          ("encoder-model.int8.onnx", 652183999, "6139d2fa7e1b086097b277c7149725edbab89cc7c7ae64b23c741be4055aff09"),
      ]],
    *[(f"silero-vad-onnx/{name}",
       f"{HF}/istupakov/silero-vad-onnx/resolve/b3e3ee3cce4c11ceb63b1a0b229d916069c1ddf6/{name}", size, sha)
      for name, size, sha in [
          ("config.json", 30, "1094039d370c82889582ba739a3d1caac5754c8b3a17a66a534200c9f72086e2"),
          ("silero_vad.onnx", 2327524, "1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3"),
      ]],
]
RNNOISE = "rnnoise-sh.rnnn"  # ships in the repository; setup copies it beside the fetched models


class Failed(Exception):
    pass


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def sh(cmd, cwd=None):
    """Run a program; what it prints goes to stderr, so the report on stdout stays one JSON object with --json."""
    if subprocess.run([str(c) for c in cmd], cwd=cwd, stdout=sys.stderr).returncode:
        raise Failed(f"this failed: {' '.join(str(c) for c in cmd)}")


def locked_packages():
    """{name: version} from requirements.lock, names folded as pip folds them."""
    fold = lambda n: n.lower().replace("_", "-")  # noqa: E731
    return {fold(n): v for n, v in (line.split("==") for line in LOCK.read_text().splitlines()
                                     if line.strip() and not line.startswith("#"))}


def matches_lock(python):
    """True when the environment of `python` holds every package of requirements.lock at its version."""
    if not python.exists():
        return False
    got = subprocess.run([str(python), "-c", "import importlib.metadata as m, json; print(json.dumps("
                          "{d.metadata['Name'].lower().replace('_', '-'): d.version for d in m.distributions()}))"],
                         capture_output=True, text=True)
    if got.returncode:
        return False
    have = json.loads(got.stdout)
    return all(have.get(n) == v for n, v in locked_packages().items())


class Setup:
    def __init__(self, prefix, dry, as_json):
        self.prefix, self.dry, self.as_json = prefix, dry, as_json
        self.steps, self.files = [], []
        self.fetch_bytes = 0

    def say(self, state, what):
        self.steps.append({"state": state, "what": what})
        if not self.as_json:
            print(f"  {state:6s} {what}", flush=True)

    def act(self, state, what, do, *written):
        """A change: printed, then made unless this is a dry run."""
        self.say(state, what)
        if not self.dry:
            do()
            self.files += [str(w) for w in written]

    def kept(self, name, part):
        """True when the source folder has this part from elsewhere: a folder of its own, or a link that does
        not lead to `part` in the prefix. It then stays as it is. Behind setup's own link the part is checked."""
        here = ROOT / name
        if not os.path.lexists(here) or (here.is_symlink() and Path(os.readlink(here)) == part):
            return False
        self.say("kept", f"{name} -> {os.readlink(here)}" if here.is_symlink() else f"{name} (the source folder's own)")
        return True

    def link(self, name, part):
        here = ROOT / name
        if here.is_symlink():
            self.say("have", f"{name} -> {part}")
        else:
            self.act("link", f"{name} -> {part}", lambda: (here.parent.mkdir(parents=True, exist_ok=True), here.symlink_to(part)), here)

    # ---- the parts

    def python(self):
        venv = self.prefix / "venv"
        if self.kept(".venv", venv):
            return
        python = venv / "bin" / "python"
        if matches_lock(python):
            self.say("have", f"{venv}, matching requirements.lock")
        else:
            self.act("build", f"{venv} from requirements.lock", lambda: build_venv(venv), venv)
        self.link(".venv", venv)

    def models(self):
        in_prefix = False
        for top in dict.fromkeys(rel.split("/")[0] for rel, *_ in MODELS):
            if self.kept(f"models/{top}", self.prefix / "models" / top):
                continue
            in_prefix = True
            for rel, url, size, sha in (m for m in MODELS if m[0].split("/")[0] == top):
                dest = self.prefix / "models" / rel
                if dest.is_file() and dest.stat().st_size == size:
                    self.say("have", f"{dest}")
                    continue
                self.fetch_bytes += size
                self.act("fetch", f"models/{rel}  {size / 1e6:.1f} MB  sha256 {sha}  from {url}",
                         lambda url=url, dest=dest, size=size, sha=sha: fetch(url, dest, size, sha), dest)
            self.link(f"models/{top}", self.prefix / "models" / top)
        if in_prefix:  # RNNoise sits beside the models in the prefix
            dest = self.prefix / "models" / RNNOISE
            if dest.is_file() and filecmp.cmp(dest, ROOT / "models" / RNNOISE, shallow=False):
                self.say("have", f"{dest}")
            else:
                self.act("copy", f"models/{RNNOISE} -> {dest}", lambda: shutil.copyfile(ROOT / "models" / RNNOISE, dest), dest)

    def renderer(self):
        r = self.prefix / "renderer"
        if not self.kept("renderer/node_modules", r / "node_modules"):
            lock = r / "package-lock.json"
            if (r / "node_modules" / "remotion").is_dir() and lock.is_file() and filecmp.cmp(lock, RENDERER / "package-lock.json", shallow=False):
                self.say("have", f"{r / 'node_modules'}, matching renderer/package-lock.json")
            else:
                self.act("build", f"{r / 'node_modules'} with npm ci", lambda: npm_ci(r), r / "node_modules")
            self.link("renderer/node_modules", r / "node_modules")
        chrome = RENDERER / "node_modules" / ".remotion" / "chrome-headless-shell"
        if chrome.is_dir():
            self.say("have", "Remotion's headless Chrome")
        else:
            self.act("fetch", "Remotion's headless Chrome (npx remotion browser ensure)",
                     lambda: sh(["npx", "remotion", "browser", "ensure"], cwd=RENDERER), chrome)

    def matte(self):
        if self.kept("bin", self.prefix / "bin"):
            return
        out = self.prefix / "bin" / "matte"
        source = ROOT / "cutroom" / "matte.swift"
        stamp = out.with_name("matte.swift.sha256")  # the checksum of the source the tool was compiled from
        if out.is_file() and stamp.is_file() and stamp.read_text() == sha256(source):
            self.say("have", f"{out}, compiled from this matte.swift")
        else:
            def build():
                out.parent.mkdir(parents=True, exist_ok=True)
                sh(["swiftc", "-O", source, "-o", out])
                stamp.write_text(sha256(source))
            self.act("build", f"{out} with swiftc", build, out, stamp)
        self.link("bin", self.prefix / "bin")


def build_venv(venv):
    """The Python environment from requirements.lock, with uv where it is installed, else with python3.12 and pip."""
    python = venv / "bin" / "python"
    uv = shutil.which("uv")
    if not python.exists():
        venv.parent.mkdir(parents=True, exist_ok=True)
        sh([uv, "venv", "--python", "3.12", venv] if uv else [shutil.which("python3.12") or "python3.12", "-m", "venv", venv])
    sh([uv, "pip", "install", "--python", python, "-r", LOCK] if uv else [python, "-m", "pip", "install", "-r", LOCK])


def fetch(url, dest, size, sha):
    """Download url to dest through dest.part, resuming a part an earlier run left; keep it only when its checksum matches."""
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not (part.is_file() and part.stat().st_size == size):
        sh(["curl", "-L", "--fail", "--retry", "3", "--progress-bar", "-C", "-", "-o", part, url])
    if sha256(part) != sha:
        part.unlink()
        raise Failed(f"{dest.name} did not match its checksum and was removed; run `cutroom setup` again")
    part.rename(dest)


def npm_ci(r):
    r.mkdir(parents=True, exist_ok=True)
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(RENDERER / name, r / name)
    sh(["npm", "ci", "--no-audit", "--no-fund"], cwd=r)


def run(args, as_json):
    ap = argparse.ArgumentParser(prog="cutroom setup", description=__doc__.split("\n\n")[0].replace("\n", " "))
    ap.add_argument("--prefix", default="~/.cutroom", help="the folder that holds the parts (default ~/.cutroom)")
    ap.add_argument("--dry-run", action="store_true", help="print what a run would do and write nothing")
    a = ap.parse_args(args)
    s = Setup(Path(a.prefix).expanduser().absolute(), a.dry_run, as_json)
    if not as_json:
        print(f"cutroom setup: source {ROOT}, prefix {s.prefix}" + (" (dry run: nothing is written)" if s.dry else ""), flush=True)
    code, error = 0, None
    try:
        s.python()
        s.models()
        s.renderer()
        s.matte()
    except Failed as e:
        code, error = 1, str(e)
    changes = sum(st["state"] not in ("kept", "have") for st in s.steps)
    summary = (error or ("nothing to change" if not changes else
                         f"{changes} change{'s' if changes > 1 else ''}" + (" to make" if s.dry else " made")
                         + (f", {s.fetch_bytes / 1e9:.2f} GB to fetch" if s.dry and s.fetch_bytes else "")))
    if as_json:
        emit("setup", code, s.files, [], prefix=str(s.prefix), dry_run=s.dry, steps=s.steps, changes=changes, summary=summary)
    else:
        print(summary, file=sys.stderr if code else sys.stdout)
    return code
