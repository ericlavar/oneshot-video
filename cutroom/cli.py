"""The cutroom command: one table of verbs (VERBS, at the end of this file).

  cutroom VERB [ARGS...] [--json]

A verb is either a call into a module of this package or a thin call that runs one of its modules
as a program (python -m cutroom.<name>), which gets its arguments as they were given. Every verb
reports the same way: what it prints, the files it wrote, then its warnings; with --json the same
comes as one JSON object on stdout.

Exit codes: 0 done, 1 failed, 2 a wrong call, 3 a missing key with the command that gets it,
4 a check that warns. A thin call passes its module's exit code through.

Any cutroom command first makes the skill links `cutroom` and `cutroom-edit` in the skills folder
of the user's Claude Code ($CLAUDE_CONFIG_DIR, else ~/.claude) where none exist, unless cutroom runs
from a Claude Code plugin, whose skill Claude Code loads itself.
"""
import argparse
import difflib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / ".venv" / "bin" / "python"
WARNING = re.compile(r"^\s*(!|WARN\b|warn\b|MISS\b)")
STAGES = ["the machine", "the start", "choosing", "the plan", "what goes in", "drawing it", "judging it", "handing over"]


@dataclass(frozen=True)
class Verb:
    name: str
    stage: str
    does: str
    run: Callable  # (verb, args, as_json) -> exit code


def emit(verb, code, files=(), warnings=(), **more):
    """The report of a verb as one JSON object: its exit code, the files it wrote and its warnings."""
    print(json.dumps({"verb": verb, "exit": code, "files": [str(f) for f in files], "warnings": list(warnings), **more},
                     indent=2, ensure_ascii=False))


def fail(verb, code, message, as_json):
    if as_json:
        emit(verb, code, error=message)
    else:
        print(message, file=sys.stderr)
    return code


# ---------------------------------------------------------------- the skill links

def link_skills():
    """Make the skill links for the user who runs the command where none exist; an existing link stays. A source
    folder inside a Claude Code plugins folder is a plugin's own copy (plugins/cache/<marketplace>/<plugin>/<version>,
    or a marketplace's in plugins/marketplaces/<marketplace>): Claude Code loads its skill from the plugin, so a link
    would load it twice and none is made."""
    parts = ROOT.parts
    if any(a == "plugins" and b in ("cache", "marketplaces") for a, b in zip(parts, parts[1:])):
        return
    skills = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser() / "skills"
    for name, target in (("cutroom", ROOT), ("cutroom-edit", ROOT / "edit")):
        link = skills / name
        if os.path.lexists(link):
            continue
        try:
            skills.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)
            print(f"linked the skill {name}: {link} -> {target}", file=sys.stderr)
        except OSError as e:
            print(f"! could not link the skill {name} at {link}: {e.strerror}", file=sys.stderr)


# ---------------------------------------------------------------- thin calls to modules

def snapshot(folders):
    """Every file under the folders with its modification time and size."""
    seen = {}
    for folder in folders:
        for top, _, names in os.walk(folder):
            for n in names:
                p = os.path.join(top, n)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                seen[p] = (st.st_mtime_ns, st.st_size)
    return seen


def call(verb, module, args, as_json, folders=(), warn_exit=False):
    """Run cutroom.<module> as a program with the arguments as given and report the files it wrote and its warnings.
    `folders` are where it writes; with `warn_exit` a run that ends well but printed a warning ends with code 4."""
    if not PY.exists():
        return fail(verb, 1, f"the Python environment {PY} is missing: run `cutroom setup`", as_json)
    cmd = [str(PY), "-P", "-m", f"cutroom.{module}", *args]
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    before = snapshot(folders)
    if as_json:
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
        out, err, code = proc.stdout.splitlines(), proc.stderr.splitlines(), proc.returncode
    else:
        out, err = [], []
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, env=env) as proc:
            for line in proc.stdout:
                print(line, end="", flush=True)
                out.append(line.rstrip("\n"))
        code = proc.returncode
    after = snapshot(folders)
    files = sorted(p for p, v in after.items() if before.get(p) != v)
    warnings = [line.strip() for line in out if WARNING.match(line)]
    if warn_exit and code == 0 and warnings:
        code = 4
    if as_json:
        emit(verb, code, files, warnings, script=f"cutroom/{module}.py", output=out, errors=err)
    else:
        tail(files, warnings)
    return code


def tail(files, warnings):
    """The end of a plain report: the files written, then the warnings."""
    here = Path.cwd()
    for title, lines in (("files written", [os.path.relpath(f, here) if f.startswith(f"{here}/") else f for f in files]),
                         ("warnings", warnings)):
        if lines:
            print(f"{title}:", *(f"  {line}" for line in lines), sep="\n")


def folder_of(path):
    p = Path(path)
    return p if p.is_dir() else p.parent


def writes_to(option=None):
    """Where a module writes, read from its arguments: the value of `option` (a folder, or a file
    whose folder it is); without an option, the first argument that names an existing file or folder."""
    def folders(args):
        if option:
            for k, a in enumerate(args):
                if a == option and k + 1 < len(args):
                    return [folder_of(args[k + 1])]
                if a.startswith(option + "="):
                    return [folder_of(a.split("=", 1)[1])]
            return []
        return next(([folder_of(a)] for a in args if not a.startswith("-") and Path(a).exists()), [])
    return folders


def module(name, writes=writes_to(), warn_exit=False):
    """A verb that is a thin call to cutroom.<name>."""
    return lambda verb, args, as_json: call(verb.name, name, args, as_json, writes(args), warn_exit)


# ---------------------------------------------------------------- verbs that read a plan's kind

RENDERERS = {"clip": "render", "edit": "longrender", "vertical": "longvertical"}
# The steps that make ready a full edit's picture, each a word after `cutroom render`: the face followed in a camera,
# the shot list of the director and the grade.
EDIT_STEPS = ("track", "multicam", "grade")


def kind_of(path):
    """The plan's kind (cutroom.plan.kind), or the reason it cannot be read."""
    from cutroom.plan import kind

    try:
        return kind(json.loads(Path(path).read_text())), None
    except OSError as e:
        return None, f"cannot read the plan {path}: {e.strerror}"
    except ValueError as e:
        return None, f"{path} is not JSON: {e}"


def render(verb, args, as_json):
    usage = ("usage: cutroom render PLAN [ARGS...]\n"
             "       cutroom render track|multicam|grade ARGS...\n"
             "Draws a clip with render.py, a full edit with longrender.py and a vertical full edit with "
             "longvertical.py. `cutroom render PLAN --help` lists the arguments of the one a plan uses. Before a "
             "full edit is drawn, `track` follows the face in a camera (track.py), `multicam` writes the edit's shot "
             "list (multicam.py) and `grade` its grade (grade.py); each word takes --help for its own arguments.")
    if args[:1] and args[0] in EDIT_STEPS:
        return call(verb.name, args[0], args[1:], as_json, writes_to("--out" if args[0] == "track" else None)(args[1:]))
    if not args or args[0].startswith("-"):
        return fail(verb.name, 0 if args[:1] in (["-h"], ["--help"]) else 2, usage, as_json)
    k, why = kind_of(args[0])
    if why:
        return fail(verb.name, 2, why, as_json)
    return call(verb.name, RENDERERS[k], args, as_json, [folder_of(args[0])])


def stills(verb, args, as_json):
    usage = ("usage: cutroom stills PLAN SECONDS [ARGS...]\n"
             "Draws stills of a clip or a vertical full edit at edit seconds such as 2,10,30. "
             "ARGS go to render.py or longvertical.py.")
    if len(args) < 2 or not re.fullmatch(r"[\d.]+(,[\d.]+)*", args[1]):
        return fail(verb.name, 0 if args[:1] in (["-h"], ["--help"]) else 2, usage, as_json)
    k, why = kind_of(args[0])
    if why:
        return fail(verb.name, 2, why, as_json)
    if k == "edit":
        return fail(verb.name, 2, "a full edit draws no stills; preview a span with `cutroom render PLAN --preview 0-60`", as_json)
    return call(verb.name, RENDERERS[k], [args[0], "--stills", args[1], *args[2:]], as_json, [folder_of(args[0])])


def check(verb, args, as_json):
    usage = ("usage: cutroom check CLIP [ARGS...]\n"
             "Checks a finished render: a clip's folder or plan with qa.py, a full edit's plan with longqa.py.")
    if not args or args[0].startswith("-"):
        return fail(verb.name, 0 if args[:1] in (["-h"], ["--help"]) else 2, usage, as_json)
    target = Path(args[0])
    if target.is_dir():
        return call(verb.name, "qa", args, as_json, [target], warn_exit=True)
    k, why = kind_of(target)
    if why:
        return fail(verb.name, 2, why, as_json)
    if k == "clip":
        return call(verb.name, "qa", [str(target.parent), *args[1:]], as_json, [target.parent], warn_exit=True)
    return call(verb.name, "longqa", args, as_json, [target.parent], warn_exit=True)


# ---------------------------------------------------------------- the machine

def path(verb, args, as_json):
    argparse.ArgumentParser(prog="cutroom path", description="Print the source folder cutroom runs from ($CR).").parse_args(args)
    if as_json:
        emit(verb.name, 0, path=str(ROOT))
    else:
        print(ROOT)
    return 0


def hydra_skills_folder():
    """$HYDRA_SKILLS where it is set, else the skills of the newest plugin in Hydra's folder, else None."""
    if os.environ.get("HYDRA_SKILLS"):
        return Path(os.environ["HYDRA_SKILLS"]).expanduser()
    plugins = Path.home() / "Library" / "Application Support" / "Hydra" / "marketplace" / "plugins"
    versions = [p for p in plugins.iterdir() if p.is_dir()] if plugins.is_dir() else []
    if not versions:
        return None
    newest = max(versions, key=lambda p: [int(x) if x.isdigit() else -1 for x in re.split(r"[.-]", p.name)])
    return newest / "skills"


def hydra_skills(verb, args, as_json):
    argparse.ArgumentParser(prog="cutroom hydra-skills", description="Print the folder that holds Hydra's skills on this Mac: "
                            "$HYDRA_SKILLS where it is set, else the newest plugin in Hydra's folder.").parse_args(args)
    folder = hydra_skills_folder()
    if folder is None or not folder.is_dir():
        where = f"{folder} does not exist" if folder else "this Mac has no Hydra plugin"
        return fail(verb.name, 1, f"{where}: set HYDRA_SKILLS to the plugin/skills folder of a copy of Hydra's repository", as_json)
    if as_json:
        emit(verb.name, 0, skills=str(folder))
    else:
        print(folder)
    return 0


def profiles(verb, args, as_json):
    from cutroom import profiles as table

    argparse.ArgumentParser(prog="cutroom profiles", description="Print the profiles and the placements of DESIGN-2.md "
                            "section 4 and every number a profile sets (cutroom/profiles.py).").parse_args(args)
    if as_json:
        emit(verb.name, 0, **table.as_data())
    else:
        print(table.tables())
    return 0


def brief(verb, args, as_json):
    from cutroom.brief import run

    return run(args, as_json)


def marks(verb, args, as_json):
    """`cutroom marks signals` finds who speaks when and what the screen does, for a full edit (cutroom/signals.py);
    every other call writes the marks (cutroom/marks.py)."""
    if args[:1] == ["signals"]:
        return call(verb.name, "signals", args[1:], as_json, writes_to("--out")(args))
    from cutroom.marks import run

    return run(args, as_json)


def titles(verb, args, as_json):
    from cutroom.titles import run

    return run(args, as_json)


def plan(verb, args, as_json):
    """`cutroom plan edit DIR` writes a full edit's plan from DIR/structure.json (cutroom/longplan.py); every other call
    checks a plan and resolves its edit (cutroom/edl.py)."""
    if args[:1] == ["edit"]:
        return call(verb.name, "longplan", args[1:], as_json, writes_to()(args[1:]))
    return call(verb.name, "edl", args, as_json, writes_to()(args))


def variants(verb, args, as_json):
    from cutroom.variants import run

    return run(args, as_json)


def keys(verb, args, as_json):
    from cutroom.keys import run

    return run(args, as_json)


# stock's helpers that stay in cutroom/assets.py: portraits, a frame of a video, Commons portraits, deck pages and the
# line that sends `pexels` to `cutroom stock search`.
ASSETS = ("portrait", "frame", "commons", "deck", "pexels")


def stock(verb, args, as_json):
    if args[:1] and args[0] in ASSETS:
        return call(verb.name, "assets", args, as_json, writes_to("--out")(args))
    from cutroom.stock import run

    return run(args, as_json)


def voice(verb, args, as_json):
    """`cutroom voice breaths` lowers the breaths between a recording's words (cutroom/breaths.py); every other call is
    a narration's or a recorded voice's (cutroom/voice.py)."""
    if args[:1] == ["breaths"]:
        return call(verb.name, "breaths", args[1:], as_json, writes_to("--out")(args))
    from cutroom.voice import run

    return run(args, as_json)


def music(verb, args, as_json):
    from cutroom.music import run

    return run(args, as_json)


def map_(verb, args, as_json):
    from cutroom.maps import run

    return run(args, as_json)


def sfx(verb, args, as_json):
    """`cutroom sfx make` asks ElevenLabs for an effect (cutroom/music.py); every other call builds or lists the kit."""
    if args[:1] == ["make"]:
        from cutroom.music import run_sfx

        return run_sfx(args, as_json)
    return call(verb.name, "sfx", args, as_json, [ROOT / "assets" / "sfx"])


def doctor(verb, args, as_json):
    from cutroom.doctor import run

    return run(args, as_json)


def setup(verb, args, as_json):
    from cutroom.install import run

    return run(args, as_json)


def handback(verb, args, as_json):
    """A full edit's plan goes to premiere.py, which writes the Premiere Pro timeline and, with --to fcp, the Final Cut
    Pro one (cutroom/fcpxml.py); a film's folder, its Remotion project, goes to cutroom/film_layers.py."""
    if args[:1] and Path(args[0]).is_dir():
        from cutroom.film_layers import run_verb

        return run_verb(args, as_json)
    usage = ("usage: cutroom handback PLAN [--to fcp] [--preview A-B] [--out DIR]\n"
             "       cutroom handback FILM_DIR [--to fcp] [--comp Film] [--skip-render]\n"
             "A full edit's plan becomes a Premiere Pro timeline in DIR/out/premiere, with --to fcp a Final Cut Pro one "
             "beside it (--preview A-B holds that one to a span of the edit); a film's folder becomes its layers.")
    if not args or args[0].startswith("-"):
        return fail(verb.name, 0 if args[:1] in (["-h"], ["--help"]) else 2, usage, as_json)
    return call(verb.name, "premiere", args, as_json, writes_to("--out")(args) or [folder_of(args[0]) / "out"])


def report(verb, args, as_json):
    from cutroom.bugreport import run

    return run(args, as_json)


# ---------------------------------------------------------------- the table

VERBS = [
    Verb("doctor", "the machine", "check this Mac; print `ready` or the command that fixes each gap", doctor),
    Verb("setup", "the machine", "fill or repair the shared folder: Python, models, Remotion, the matte tool", setup),
    Verb("path", "the machine", "print the source folder cutroom runs from", path),
    Verb("hydra-skills", "the machine", "print the folder that holds Hydra's skills on this Mac", hydra_skills),
    Verb("keys", "the machine", "say which keys this Mac has for the job and the prefix to run each verb with", keys),
    Verb("profiles", "the machine", "print the table of profiles and placements", profiles),
    Verb("brief", "the start", "write brief.json: the job, the profile and the page to read next", brief),
    Verb("ingest", "the start", "look at every source file once and write DIR/project.json; --takes lays takes end to "
         "end on one clock (ingest.py)",
         module("ingest", writes_to("--project"))),
    Verb("words", "the start", "transcribe a recording, or a project's takes each once and end to end, to words and "
         "sentences (transcribe.py)",
         module("transcribe", writes_to("--out"))),
    Verb("marks", "the start", "write marks.json and transcript.marked.txt: replays, loud seconds, the room, clips, chat; "
         "`signals` finds who speaks when and what the screen does for a full edit (signals.py)", marks),
    Verb("find", "choosing", "gate the candidate clips in candidates.json (candidates.py)", module("candidates", warn_exit=True)),
    Verb("plan", "the plan", "check a plan, resolve its edit to cut points and print it as text (edl.py); `edit` writes "
         "a full edit's plan from its structure (longplan.py)", plan),
    Verb("variants", "the plan", "write a child plan for each slot of a parent", variants),
    Verb("stock", "what goes in", "B-roll from seven sources: search, sheet, frames, get; portraits, frames and deck "
         "pages (assets.py)", stock),
    Verb("titles", "what goes in", "check the candidate titles, layers and covers; write the reader's folder; keep three",
         titles),
    Verb("voice", "what goes in", "speak a script as a narration with its word times; find a narrator; the voice "
         "changer; isolate a voice; `breaths` lowers the breaths between a recording's words (breaths.py)", voice),
    Verb("music", "what goes in", "find a track's beats, cut it in whole bars, make a bed with ElevenLabs", music),
    Verb("map", "what goes in", "project a map's regions and points for the kit's RouteMap (oneshot-video's mapsvg.py)",
         map_),
    Verb("sfx", "what goes in", "build the sound kit, or list it with --list (sfx.py); make an effect with ElevenLabs",
         sfx),
    Verb("stills", "drawing it", "draw stills of a plan at edit seconds", stills),
    Verb("render", "drawing it", "render a plan in every format it names; `track`, `multicam` and `grade` make a full "
         "edit's picture ready (track.py, multicam.py, grade.py)", render),
    Verb("check", "judging it", "check a finished render and make its contact sheet (qa.py, longqa.py)", check),
    Verb("package", "handing over", "collect finished clips into DIR/exports/DATE with covers and post copy (package.py)",
         module("package")),
    Verb("handback", "handing over", "hand a full edit to Premiere Pro, or Final Cut Pro with --to fcp, as an editable "
         "timeline; a film's folder as its layers (premiere.py, fcpxml.py, film_layers.py)", handback),
    Verb("report", "handing over", "write a bug report of this Mac, the tool and a job into its folder, with private "
         "paths taken out; it sends nothing", report),
]
TABLE = {v.name: v for v in VERBS}


def usage():
    lines = ["usage: cutroom VERB [ARGS...] [--json]", ""]
    for stage in STAGES:
        lines.append(stage[0].upper() + stage[1:])
        lines += [f"  {v.name:13s} {v.does}" for v in VERBS if v.stage == stage]
    lines += ["", "Exit codes: 0 done, 1 failed, 2 a wrong call, 3 a missing key, 4 a check that warns."]
    return "\n".join(lines)


def main(argv):
    link_skills()
    as_json = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(usage(), file=sys.stdout if argv else sys.stderr)
        return 0 if argv else 2
    name, args = argv[0], argv[1:]
    verb = TABLE.get(name)
    if verb is None:
        near = difflib.get_close_matches(name, list(TABLE), n=1)
        return fail(name, 2, f"`{name}` is not a verb of cutroom" + (f"; did you mean `{near[0]}`" if near else "")
                    + "\n`cutroom --help` lists the verbs", as_json)
    try:
        return verb.run(verb, args, as_json)
    except KeyboardInterrupt:
        return 130
