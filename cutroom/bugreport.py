"""cutroom report: a bug report of this Mac, the tool and a job, with private paths taken out.

  cutroom report DIR --title "render: Chrome timed out" [--step "render 9x16"] [--log FILE] [--note "..."] [--json]

Writes DIR/bug-report.md: what failed, the last lines of the log, the Mac (macOS, its chip and memory, ffmpeg, node,
Python and Remotion), the tool (its version and what `cutroom doctor` says) and the job (its brief, its plans and the
files in its folder). The home folder is written as `~`; the user name, the Mac's name, e-mail addresses and anything
that looks like a key are taken out. It sends nothing anywhere: the person reads it and files it where they choose.
"""
import argparse
import contextlib
import getpass
import io
import json
import platform
import re
import socket
import subprocess
from pathlib import Path

from cutroom.cli import PY, ROOT

LOG_LINES = 80


def scrub(text):
    """The text with the home folder as `~` and the Mac's name, the user name, e-mail addresses and keys taken out."""
    text = text.replace(str(Path.home()), "~")
    host = socket.gethostname()
    for name, mark in ((host, "<host>"), (host.split(".")[0], "<host>"), (getpass.getuser(), "<user>")):
        if name:
            text = re.sub(re.escape(name), mark, text, flags=re.IGNORECASE)
    text = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "<email>", text)
    return re.sub(r"(sk-|sk_|key=|token=|Bearer |Authorization: )[^\s\"']+", r"\1<redacted>", text)


def first(*cmd):
    """The first line a command prints, or `unknown`."""
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return out.splitlines()[0] if out else "unknown"


def mac():
    from cutroom.doctor import ffmpeg_filter

    memory = first("sysctl", "-n", "hw.memsize")
    ffmpeg = first("ffmpeg", "-version")
    remotion = ROOT / "renderer" / "node_modules" / "remotion" / "package.json"
    return [f"macOS {first('sw_vers', '-productVersion')} on {platform.machine()}, "
            f"{first('sysctl', '-n', 'machdep.cpu.brand_string')}, "
            + (f"{int(memory) / 2 ** 30:.0f} GB of memory" if memory.isdigit() else "memory unknown"),
            f"ffmpeg {ffmpeg.split()[2] if ffmpeg.startswith('ffmpeg version') else ffmpeg}, "
            f"{'with' if ffmpeg_filter('ass') else 'without'} the ass filter",
            f"node {first('node', '--version')}",
            f"{first(str(PY), '--version')}",
            f"Remotion {json.loads(remotion.read_text())['version'] if remotion.is_file() else 'not installed'}"]


def tool(folder):
    from cutroom import doctor

    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        doctor.run([str(folder)], False)
    return [f"cutroom {first('git', '-C', str(ROOT), 'describe', '--tags', '--always', '--dirty')} at {ROOT}",
            *said.getvalue().splitlines()]


def plans(folder):
    found = [folder / "plan.json", *sorted(folder.glob("edit*.json")), *sorted(folder.glob("clips/*/plan.json"))]
    return [p for p in found if p.is_file() and not p.name.endswith(".shots.json")]


def job(folder):
    from cutroom.plan import check, kind

    brief = folder / "brief.json"
    try:
        b = json.loads(brief.read_text()) if brief.is_file() else {}
        said = ", ".join(f"{k} {b[k]}" for k in ("job", "profile", "placements") if k in b) or "none"
    except ValueError:
        said = "not JSON"
    lines = [f"folder: {folder}", f"brief: {said}"]
    for p in plans(folder):
        name = p.relative_to(folder)
        try:
            plan = json.loads(p.read_text())
        except ValueError as e:
            lines.append(f"{name}: not JSON ({e})")
            continue
        if not isinstance(plan, dict):
            lines.append(f"{name}: not a plan")
            continue
        problems = check(plan)
        lines.append(f"{name}: a plan of the {kind(plan)} kind, id {plan.get('id')}, profile {plan.get('profile') or 'calm'}; "
                     + ("the schema passes" if not problems else "; ".join(problems)))
    lines.append("files:")
    for f in sorted(folder.iterdir()):
        if f.is_dir():
            lines.append(f"  {f.name}/")
        else:
            size = f.stat().st_size
            lines.append(f"  {f.name}  " + (f"{size / 1e6:.1f} MB" if size >= 1e6 else f"{size / 1e3:.0f} kB"))
    return lines


def write(folder, title, step=None, log=None, note=None):
    """The report of the job in `folder`, written to folder/bug-report.md with private paths taken out."""
    parts = [f"# {title}", "", f"**What failed:** {step or 'not said'}", ""]
    if note:
        parts += [note, ""]
    if log:
        lines = Path(log).read_text(errors="replace").splitlines()[-LOG_LINES:]
        parts += [f"## The log ({Path(log).name}, its last {len(lines)} lines)", "", "```", *lines, "```", ""]
    for heading, lines in (("The Mac", mac()), ("The tool", tool(folder)), ("The job", job(folder))):
        parts += [f"## {heading}", "", "```", *lines, "```", ""]
    out = folder / "bug-report.md"
    out.write_text(scrub("\n".join(parts)))
    return out


def run(argv, as_json):
    from cutroom.cli import emit, fail, tail

    ap = argparse.ArgumentParser(prog="cutroom report", description="Write DIR/bug-report.md: what failed, the log, "
                                 "this Mac, the tool and the job, with private paths taken out. It sends nothing.")
    ap.add_argument("dir", help="the job's folder")
    ap.add_argument("--title", required=True, help="one line: the verb and what went wrong")
    ap.add_argument("--step", help="the step that failed, as `render 9x16`")
    ap.add_argument("--log", help="a log or the error output; its last 80 lines go in")
    ap.add_argument("--note", help="anything else the person saw")
    args = ap.parse_args(argv)
    folder = Path(args.dir).expanduser().resolve()
    if not folder.is_dir():
        return fail("report", 2, f"{args.dir} is not a folder: give the job's folder", as_json)
    if args.log and not Path(args.log).is_file():
        return fail("report", 2, f"the log {args.log} does not exist", as_json)
    out = write(folder, args.title, args.step, args.log, args.note)
    said = "nothing was sent anywhere: read it, then file it where you choose"
    if as_json:
        emit("report", 0, [out], [], said=said)
    else:
        print(f"-> {out}\n   {said}")
        tail([str(out)], [])
    return 0
