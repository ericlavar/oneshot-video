"""The keys cutroom reads (DESIGN-2.md 6.5) and `cutroom keys`.

  cutroom keys [DIR] [--json]

A key is read from the environment, else from ~/.config/cutroom/keys.env (NAME=value lines) where
that file exists; cutroom never writes the file. Hydra hands keys to one command without showing
them: `hydra vault run PEXELS_API_KEY -- cutroom stock search ...`. A verb that lacks a key it needs
ends with exit code 3 and prints the `hydra key` line that asks for it on Hydra's page.

`cutroom keys` prints the keys the job in DIR/brief.json would use (every key without DIR), where
this Mac has each (the environment, the file, Hydra's vault) and the prefix to run each verb with.
Hydra's vault is read with `hydra vault list`, which lists names and never values, in DIR (or the
current folder), which Hydra reads as a company's folder. No value is ever printed.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Key:
    service: str            # the name `hydra key` takes
    verbs: tuple            # the verbs that read it
    page: str | None        # where the service makes it; None where Hydra's registry already knows the page
    kind: str | None        # which kind of key to make there


# Until Hydra's registry has entries for Pexels, Pixabay and Coverr, the
# `hydra key` line names their page and the kind of key itself. ElevenLabs has its entry.
KEYS = {
    "PEXELS_API_KEY": Key("pexels", ("stock",), "https://www.pexels.com/api/", "an API key, which is free"),
    "PIXABAY_API_KEY": Key("pixabay", ("stock",), "https://pixabay.com/api/docs/",
                           "an API key, which is free and shows on that page once signed in"),
    "COVERR_API_KEY": Key("coverr", ("stock",), "https://coverr.co/developers",
                          "an API key from a new application under Profile, API, which is free at 50 requests an hour"),
    "ELEVENLABS_API_KEY": Key("elevenlabs", ("voice", "music", "sfx"), None, None),
}
VERBS = ["stock", "voice", "music", "sfx"]
FOR = {
    "stock": "to find B-roll for this video",
    "voice": "to speak this video's narration",
    "music": "to make a bed for this video",
    "sfx": "to make a sound effect for this video",
}
# The verbs each job may run that read a key: a cut takes stock cutaways and a voice for isolating a stream's
# speech or speaking one line; an edit takes stock over a talk; a make uses them all (DESIGN-2.md 3.2 and 6).
JOB_VERBS = {"cut": ("stock", "voice"), "edit": ("stock",), "make": ("stock", "voice", "music", "sfx")}


def keys_file():
    return Path.home() / ".config" / "cutroom" / "keys.env"


def from_file():
    """NAME -> value from keys.env where it exists: NAME=value lines, `export ` and quotes allowed, # for a comment."""
    f = keys_file()
    if not f.is_file():
        return {}
    found = {}
    for line in f.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, val = line.removeprefix("export ").split("=", 1)
        found[name.strip()] = val.strip().strip("'\"")
    return found


def value(name):
    """The key's value from the environment, else from keys.env; None where neither has it. Never print it."""
    return os.environ.get(name) or from_file().get(name) or None


def where(name):
    """Where this Mac has the key: "environment", "file" or None."""
    if os.environ.get(name):
        return "environment"
    return "file" if from_file().get(name) else None


def ask(name, verb=None):
    """The `hydra key` line that asks for the key on Hydra's page, for the work of `verb`."""
    k = KEYS[name]
    line = f'hydra key {k.service} --for "{FOR[verb or k.verbs[0]]}"'
    return line + (f' --page {k.page} --kind "{k.kind}"' if k.page else "")


def for_verbs(verbs):
    """The keys the verbs read, in the order of KEYS."""
    return [n for n, k in KEYS.items() if set(k.verbs) & set(verbs)]


def job_of(folder):
    """The job in DIR/brief.json, or None where there is none."""
    brief = Path(folder) / "brief.json"
    return json.loads(brief.read_text()).get("job") if brief.is_file() else None


def vault(folder):
    """The key names Hydra's vault holds for the company of `folder`, read with `hydra vault list` (names only):
    (names, None), or (None, why it was not read)."""
    hydra = shutil.which("hydra")
    if not hydra:
        return None, "hydra is not on this PATH"
    try:
        r = subprocess.run([hydra, "vault", "list"], cwd=folder, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return None, "`hydra vault list` did not answer within 60 s"
    if r.returncode:
        said = (r.stderr.strip().splitlines() or [f"exit code {r.returncode}"])[-1]
        return None, f"`hydra vault list` said: {said}"
    lines = [line for line in r.stdout.splitlines() if "stopped working" not in line]
    return {n for n in KEYS if any(re.search(rf"\b{n}\b", line) for line in lines)}, None


def prefix(verb, rows):
    """The command to run a verb with: `hydra vault run NAME... -- cutroom VERB` for the keys this Mac's environment
    and file lack and the vault holds (or may hold, where it was not read)."""
    names = [r["key"] for r in rows if verb in r["verbs"] and not r["where"] and r["vault"] is not False]
    return (f"hydra vault run {' '.join(names)} -- " if names else "") + f"cutroom {verb} ..."


def doctor_rows(folder=None):
    """One optional line for `cutroom doctor` for each key the job in DIR/brief.json would use (every key without one):
    (part, there, the command that gets it)."""
    job = job_of(folder) if folder else None
    verbs = JOB_VERBS.get(job, VERBS)
    return [(f"{name} for {', '.join(v for v in KEYS[name].verbs if v in verbs)} (optional)", bool(where(name)),
             ask(name, next(v for v in KEYS[name].verbs if v in verbs))) for name in for_verbs(verbs)]


def run(argv, as_json):
    from cutroom.cli import emit, fail

    ap = argparse.ArgumentParser(prog="cutroom keys", description="Say which keys this Mac has for the job in "
                                 "DIR/brief.json (every key without DIR) and the prefix to run each verb with.")
    ap.add_argument("dir", nargs="?", help="the project folder that holds brief.json")
    args = ap.parse_args(argv)
    folder = Path(args.dir or ".").expanduser()
    if args.dir and not (folder / "brief.json").is_file():
        return fail("keys", 2, f"{folder / 'brief.json'} is missing: run `cutroom brief {args.dir} ...` first", as_json)
    job = job_of(folder) if args.dir else None
    verbs = list(JOB_VERBS.get(job, VERBS))
    held, why = vault(folder)
    rows = [{"key": n, "verbs": [v for v in KEYS[n].verbs if v in verbs], "where": where(n),
             "vault": None if held is None else n in held} for n in for_verbs(verbs)]
    for r in rows:
        r["ask"] = None if r["where"] or r["vault"] else ask(r["key"], r["verbs"][0])
    runs = {v: prefix(v, rows) for v in verbs}
    vault_said = "read with `hydra vault list`" if held is not None else f"not read: {why}"
    if as_json:
        emit("keys", 0, (), [], job=job, keys=rows, run=runs, vault=vault_said, file=str(keys_file()))
        return 0
    print(f"keys for the {job} job in {folder / 'brief.json'}" if job else "keys for every job")
    for r in rows:
        has = r["where"] or ("Hydra's vault" if r["vault"] else "missing")
        print(f"  {r['key']:19s} {', '.join(r['verbs']):18s} {has}" + (f"  ->  {r['ask']}" if r["ask"] else ""))
    print(f"Hydra's vault: {vault_said}")
    print(f"Without Hydra, a key is read from the environment or from {keys_file()} (NAME=value lines).")
    print("run each verb with:")
    for v, line in runs.items():
        print(f"  {v:6s} {line}")
    return 0
