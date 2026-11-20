"""cutroom music and cutroom sfx make: a track's beats, a cut on the bar, a bed made for the account, a made sound
effect and the bed as a plan lays it (DESIGN-2.md 6.4).

  cutroom music beats FILE [--out FILE]
  cutroom music cut FILE --seconds 30 [--out FILE]
  cutroom music make "<what it should sound like>" --seconds 45 [--dir DIR]
  cutroom sfx make "<the sound>" [--seconds 1.5] [--dir DIR]

`beats` writes the track's tempo, every beat and the first beat of each bar (cutroom/beats.py) into FILE's
.beats.json beside it. `cut` shortens a track in whole bars with its seam on a drum hit and checks the seam: it
tracks the cut again and reads the beat interval across the seam, which passes within `seamMs` of the cut's median
(`profiles.MUSIC`); a seam that does not ends with exit code 4. It writes the cut beside the track as a WAV and,
beside the cut, its beats: the source's beats laid onto the cut, with what the check read.

`make` asks ElevenLabs' music endpoint (POST /v1/music, 3 s to 10 min, instrumental, since a bed runs under a
voice) and keeps the bed in the project, in DIR/music/, with what was asked and its beats. `sfx make` asks its
sound effects endpoint (POST /v1/sound-generation, half a second to 30 s) and keeps the effect in DIR/sfx/. Both
read ELEVENLABS_API_KEY (cutroom/keys.py) and run only when a person or a session runs them; without the key they
end with exit code 3 and the `hydra key` line. A file made for the same request is kept and never asked for again.

**The bed in a plan.** `music.file` is the bed, `music.beats` its beats file (found from the bed itself where the
plan names none) and `music.licence` whose it is: `own`, the person's own file, which they own or have licensed,
or `made`, one made for the account. Under every profile but `calm` a bed of any other licence is refused (6.4).
There the bed starts with the picture and ends on the last beat of a bar at the final frame: it starts as far
into its file as puts the first of its bar lines at or after the video's length on the video's end. Its last beat
falls by the bed row's `lastBeatDb` to that end. A bed shorter than the video plays from its start, looped, fading
over its last 2 s. `calm` lays a bed from its start, as it always has.

**Beat anchors.** `"b16"` is the sixteenth beat of the plan's music in edit seconds, as the bed is laid; `"b16+0.1"`
and `"b16-0.05"` move it. A beat the video does not play resolves to nothing, as a word the edit cut does.

**The track as the spine.** Where the plan's `spine` is `music` the track is the video's clock (cutroom/make.py): it
plays from the edit's first beat, so a beat's edit second is its time in the track less that beat's.

**Effects.** Each effect lands on its event's anchor (`"sfx": [{"at": "#5096" or "b16", ...}]`). The profile's
`effects` row caps how many: `most` in a video, `perMinute` (rounded up for the video's length) or `perChapter`.
`cutroom plan` warns where a plan passes it.
"""
import argparse
import datetime
import functools
import hashlib
import json
import math
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from cutroom import beats, keys, profiles

API = "https://api.elevenlabs.io"
ENDPOINTS = {"music": "/v1/music", "sfx": "/v1/sound-generation"}
SECONDS = {"music": (3, 600), "sfx": (0.5, 30)}   # what each endpoint makes, from its API page
FORMAT = "mp3_44100_128"                          # each endpoint's default: MP3 at 44.1 kHz and 128 kb/s
UA = "cutroom/2 (a video editing tool)"
LICENCES = ("own", "made")
BEAT = re.compile(r"b(\d+)([+-][\d.]+)?")
APPS = {"shorts": "YouTube Shorts", "tiktok": "TikTok", "reels": "Instagram Reels"}


class MakeError(Exception):
    """ElevenLabs refused or could not be reached."""


class MissingKey(Exception):
    """ELEVENLABS_API_KEY is missing."""


# ---------------------------------------------------------------- the bed in a plan

def found(path, folder):
    """A path of the plan's music: absolute, or relative to the clip's folder."""
    p = Path(path).expanduser()
    return p if p.is_absolute() else Path(folder) / p


class Bed:
    """The plan's music as the mix lays it under a video of `duration` seconds."""

    def __init__(self, path, beats_path, profile, duration, start=None):
        self.path, self.beats_path, self.duration = Path(path), beats_path, duration
        self.bar = (profiles.value(profile, "bed") or {}).get("bar")
        self.fixed = start   # a track that is the spine plays from this second of its file

    @functools.cached_property
    def grid(self):
        """The bed's beats: the plan's beats file, else found from the bed itself."""
        if self.beats_path:
            return json.loads(Path(self.beats_path).read_text())
        return beats.track(self.path, profiles.MUSIC["bar"])

    @functools.cached_property
    def lay(self):
        """Where the bed starts in its file and, in edit seconds, its last beat and the end it falls to: the first bar
        line of its music at or after the video's length lands on the video's end. None under `calm` and for a bed
        shorter than the video."""
        if self.fixed is not None:
            end = self.fixed + self.duration
            last = max((b for b in self.grid["beats"] if b < end - self.grid["period"] / 2), default=self.fixed)
            return {"start": round(self.fixed, 4), "last": round(max(last - self.fixed, 0.0), 4),
                    "end": round(self.duration, 4)}
        if not self.bar:
            return None
        after = [x for x in beats.barlines(self.grid) if x >= self.duration - 1e-6]
        if not after:
            return None
        line = min(after)
        start = line - self.duration
        last = max((b for b in self.grid["beats"] if b < line - self.grid["period"] / 2), default=start)
        return {"start": round(start, 4), "last": round(max(last - start, 0.0), 4), "end": round(self.duration, 4)}

    @property
    def start(self):
        return self.lay["start"] if self.lay else 0.0

    def at(self, ref):
        """A beat anchor ("b16", "b16+0.1") in edit seconds; None where the video does not play that beat."""
        m = BEAT.fullmatch(str(ref).strip())
        n = int(m[1])
        if not 1 <= n <= len(self.grid["beats"]):
            return None
        t = self.grid["beats"][n - 1] - self.start + float(m[2] or 0)
        return t if -1e-3 <= t <= self.duration + 1e-3 else None


def laid(plan, folder):
    """The plan's music as laid (a Bed), or None where it names none. `folder` is the clip's folder."""
    music = plan.get("music") or {}
    if isinstance(music, list) or not music.get("file"):   # a full edit's list of beds plays where each is laid
        return None
    segments = plan.get("segments", [])
    start = segments[0]["a"] if plan.get("spine") == "music" and segments else None
    return Bed(found(music["file"], folder), found(music["beats"], folder) if music.get("beats") else None,
               plan.get("profile") or "calm", sum(s["b"] - s["a"] for s in segments), start)


def is_beat(ref):
    return isinstance(ref, str) and BEAT.fullmatch(ref.strip()) is not None


def beat_time(bed, ref):
    """A beat anchor in edit seconds through the plan's bed; a ValueError where the plan has no music."""
    if bed is None:
        raise ValueError(f"time ref {ref} is a beat of the plan's music; the plan names no music")
    return bed.at(ref)


def refused(plan):
    """Why the plan's bed is refused (DESIGN-2.md 6.4), or None: under every profile but `calm`, a bed whose
    licence is not `own` or `made`."""
    music = plan.get("music") or {}
    if isinstance(music, list):   # a full edit may lay several beds (cutroom/longrender.py)
        return next((r for r in (refused({**plan, "music": m}) for m in music) if r), None)
    if not music.get("file") or (plan.get("profile") or "calm") == "calm" or music.get("licence") in LICENCES:
        return None
    said = f"`{music['licence']}`" if music.get("licence") else "not written"
    return (f"the bed {music['file']} is refused: its licence is {said}. A bed burned in is the person's own file, "
            f"which they own or have licensed (\"licence\": \"own\"), or one made for the account (\"licence\": \"made\", "
            f"`cutroom music make`); for anything else leave the bed out and choose a sound in the app at posting")


# ---------------------------------------------------------------- effects and the post

def over_budget(plan, duration):
    """The warning where the plan's effects pass its profile's budget (the `effects` row); None within it."""
    profile = plan.get("profile") or "calm"
    row = profiles.value(profile, "effects")
    n = len(plan.get("sfx") or [])
    if not row or not n:
        return None
    if "most" in row:
        allowed, rule = row["most"], f"{row['most']} at most"
    elif "perMinute" in row:
        allowed = math.ceil(row["perMinute"] * duration / 60 - 1e-9)
        rule = f"{row['perMinute']} a minute, {allowed} in {duration:.0f} s"
    elif "perChapter" in row:
        chapters = len(plan.get("chapters") or []) or 1
        allowed, rule = row["perChapter"] * chapters, f"{row['perChapter']} a chapter, {row['perChapter'] * chapters} in all"
    else:
        return None
    if n <= allowed:
        return None
    return (f"the plan places {n} sound effects and `{profile}` allows {rule} ({profiles.words(profile, 'effects')}): "
            f"keep those on the events that matter")


def trending(plan, places):
    """The post's note on its sound where nothing is burned in: on the placements whose app adds a sound at posting, a
    trending one is chosen there (DESIGN-2.md 6.4 item 3), where the profile's bed is off or where it is on and the
    plan names no bed (a make plan with no file the licence allows: its video carries the voice alone). None
    elsewhere."""
    on = (profiles.value(plan.get("profile") or "calm", "bed") or {}).get("music")
    if (plan.get("music") or {}).get("file") or not (on is False or (on and plan.get("job") == "make")):
        return None
    apps = [APPS.get(p, p) for p in places if profiles.PLACEMENTS.get(p, {}).get("sounds", (None, False))[1]]
    if not apps:
        return None
    named = apps[0] if len(apps) == 1 else ", ".join(apps[:-1]) + " and " + apps[-1]
    why = "" if on is False else " It carries its voice with no bed, since the plan names none whose licence allows it."
    return (f"No music is burned into this video.{why} When posting it to {named}, choose a sound that is trending in "
            "the app.")


# ---------------------------------------------------------------- ElevenLabs

def post(url, body, key, timeout=600):
    """POST JSON to ElevenLabs: (its lowercased headers, its body). The tests replace this, so the suite never reaches
    the network. The key goes in the `xi-api-key` header and nowhere else."""
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"xi-api-key": key, "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return {k.lower(): v for k, v in r.headers.items()}, r.read()


def said(body):
    """What an ElevenLabs error says: the `msg` of each validation error, or the `message` of its detail."""
    try:
        detail = json.loads(body).get("detail")
    except (ValueError, AttributeError):
        return ""
    if isinstance(detail, list):
        return "; ".join(f"{'.'.join(map(str, d.get('loc', [])[1:]))}: {d.get('msg', '')}".lstrip(": ") for d in detail)
    if isinstance(detail, dict):
        return str(detail.get("message") or detail.get("status") or "")
    return str(detail or "")


def ask_elevenlabs(url, body, key):
    """The made file's headers and bytes; a MakeError that says what ElevenLabs answered, never the request."""
    try:
        return post(url, body, key)
    except urllib.error.HTTPError as e:
        why = said(e.read())
        raise MakeError(f"ElevenLabs answered {e.code} {e.reason}" + (f": {why}" if why else "")) from None
    except (urllib.error.URLError, OSError) as e:
        raise MakeError(f"ElevenLabs could not be reached ({getattr(e, 'reason', e)})") from None


def request(kind, what, seconds):
    """The address and the body of the request that makes a bed (`music`) or an effect (`sfx`)."""
    if kind == "music":
        body = {"prompt": what, "music_length_ms": int(round(seconds * 1000)), "force_instrumental": True}
    else:
        body = {"text": what, **({"duration_seconds": seconds} if seconds else {})}
    return f"{API}{ENDPOINTS[kind]}?output_format={FORMAT}", body


def make(kind, what, seconds, folder, key):
    """Make a bed or an effect with ElevenLabs and keep it in the project: DIR/music/ or DIR/sfx/, the MP3 and a record
    of what was asked beside it. Returns (the files written, the record, whether it was made now)."""
    url, body = request(kind, what, seconds)
    tag = hashlib.sha256(json.dumps([url, body], sort_keys=True).encode()).hexdigest()[:8]
    name = re.sub(r"[^a-z0-9]+", "-", what.lower()).strip("-")[:40] or kind
    out = Path(folder) / kind / f"{name}-{tag}.mp3"
    record = out.with_suffix(".json")
    if out.is_file() and record.is_file():
        return [], json.loads(record.read_text()), False
    head, audio = ask_elevenlabs(url, body, key)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(audio)
    rec = {"file": f"{kind}/{out.name}", "asked": what, "seconds": seconds, "endpoint": f"POST {ENDPOINTS[kind]}",
           "body": body, "outputFormat": FORMAT, "songId": head.get("song-id"), "day": datetime.date.today().isoformat(),
           "licence": "made", "madeWith": "ElevenLabs, for this account; kept with the account and never shared"}
    record.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n")
    return [out, record], rec, True


# ---------------------------------------------------------------- the verbs

def beats_file(path):
    return Path(path).with_suffix(".beats.json")


def summary(rec):
    return (f"{rec['tempo']:.2f} BPM ({rec['period'] * 1000:.1f} ms a beat), {len(rec['beats'])} beats from "
            f"{rec['beats'][0]:.3f} s, {len(rec['bars'])} bars of {rec['bar']}; the music ends at {rec['end']:.3f} s; "
            f"the beat varies by {rec['intervalMs']['sd']:.1f} ms (standard deviation)")


def cmd_beats(args):
    src = Path(args.file).expanduser()
    out = Path(args.out) if args.out else beats_file(src)
    rec = beats.track(src, profiles.MUSIC["bar"])
    out.write_text(json.dumps(rec) + "\n")
    phases = sorted(rec["phases"], reverse=True)
    warnings = [f"! the first beat of each bar is a close call ({rec['phases']}): check `bars` by ear"] \
        if phases[0] - phases[1] < 0.5 else []
    return 0, [out], warnings, {"tempo": rec["tempo"], "period": rec["period"], "beats": len(rec["beats"]),
                                "bars": len(rec["bars"]), "end": rec["end"], "said": [f"{out.name}: {summary(rec)}"]}


def cmd_cut(args):
    src = Path(args.file).expanduser()
    near = beats_file(src)
    if near.is_file() and near.stat().st_mtime >= src.stat().st_mtime:
        rec = json.loads(near.read_text())
    else:
        rec = beats.track(src, profiles.MUSIC["bar"])
    points = beats.cut_points(rec, args.seconds)
    if points is None:
        raise ValueError(f"{src.name}: its music runs {rec['end']:.2f} s, no longer than {args.seconds:g} s in whole "
                         f"bars, so there is nothing to cut")
    head, tail, end = points
    out = Path(args.out) if args.out else src.with_name(f"{src.stem}.{args.seconds:g}s.wav")
    parts = [(0.0, head), (tail, end)]
    beats.splice(src, parts, out)
    laid = beats.mapped(rec, parts)
    again = beats.track(out, profiles.MUSIC["bar"])
    rows = beats.seams(again["beats"], [head])
    most = profiles.MUSIC["seamMs"]
    last_bar = [b for b in laid["beats"] if b >= laid["bars"][-1] - 1e-4]
    ending = {"end": laid["seconds"], "lastBar": laid["bars"][-1], "beatsInLastBar": len(last_bar),
              "afterLastBeatMs": round((laid["seconds"] - laid["beats"][-1]) * 1000, 1)}
    cut = {**laid, "from": {"file": src.name, "kept": [[round(a, 4), round(b, 4)] for a, b in parts]},
           "seams": rows, "ending": ending, "tracked": {k: again[k] for k in ("tempo", "period", "intervalMs")}}
    out_beats = beats_file(out)
    out_beats.write_text(json.dumps(cut) + "\n")
    warnings = [f"! the beat across the seam at {r['at']:.3f} s is {r['offMs']:.1f} ms off the cut's median, over "
                f"{most} ms" for r in rows if r["offMs"] is None or r["offMs"] > most]
    said_ = [f"{out.name}: {laid['seconds']:.3f} s, the opening 0 to {head:.3f} s and the ending {tail:.3f} to "
             f"{end:.3f} s of {src.name}, {round((tail - head) / (rec['bar'] * rec['period']))} bars cut",
             *(f"  seam at {r['at']:.3f} s: the beat around it {r['intervalsMs']} ms against {r['medianMs']} ms, "
               f"{r['offMs']} ms off" for r in rows),
             f"  it ends at {laid['seconds']:.3f} s, a bar line {ending['afterLastBeatMs']:.0f} ms after the last of the "
             f"{ending['beatsInLastBar']} beats of its last bar"]
    return (4 if warnings else 0), [out, out_beats], warnings, {"seconds": laid["seconds"], "seams": rows,
                                                                 "ending": ending, "said": said_}


def cmd_make(kind, args):
    lo, hi = SECONDS[kind]
    if args.seconds is not None and not lo <= args.seconds <= hi:
        raise ValueError(f"ElevenLabs makes {'a bed' if kind == 'music' else 'an effect'} of {lo:g} to {hi:g} s; "
                         f"{args.seconds:g} s was asked")
    key = keys.value("ELEVENLABS_API_KEY")
    if not key:
        raise MissingKey()
    folder = Path(args.dir).expanduser()
    files, rec, new = make(kind, args.what, args.seconds, folder, key)
    out = folder / rec["file"]
    warnings = []
    said_ = [f"{rec['file']}: " + ("made with ElevenLabs" if new else "made before for the same request; kept")]
    more = {"file": str(out), "record": rec}
    if kind == "music":
        grid = beats_file(out)
        if new or not grid.is_file():
            grid.write_text(json.dumps(beats.track(out, profiles.MUSIC["bar"])) + "\n")
            files.append(grid)
        said_.append(f"  beats: {summary(json.loads(grid.read_text()))}")
        line = {"file": str(out.resolve()), "beats": str(grid.resolve()), "licence": "made"}
        said_.append(f"in the plan: \"music\": {json.dumps(line)}")
    else:
        line = {"at": "<the event's anchor>", "file": str(out.resolve()), "gain": -20}
        said_.append(f"in the plan: \"sfx\": [{json.dumps(line)}]")
    return 0, files, warnings, {**more, "said": said_}


def parse(prog, argv, kinds):
    ap = argparse.ArgumentParser(prog=prog, description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    if "music" in kinds:
        p = sub.add_parser("beats", help="write the tempo, every beat and the first beat of each bar")
        p.add_argument("file")
        p.add_argument("--out", help="the beats file (default FILE's .beats.json beside it)")
        p = sub.add_parser("cut", help="shorten a track in whole bars with its seam on a drum hit and check the seam")
        p.add_argument("file")
        p.add_argument("--seconds", type=float, required=True, help="the shortest the cut may be")
        p.add_argument("--out", help="the cut (default FILE.<seconds>s.wav beside it)")
    p = sub.add_parser("make", help="make a bed with ElevenLabs" if "music" in kinds else "make an effect with ElevenLabs")
    p.add_argument("what", help="what it should sound like")
    p.add_argument("--seconds", type=float, required="music" in kinds,
                   help=f"its length: {SECONDS[kinds[0]][0]:g} to {SECONDS[kinds[0]][1]:g} s"
                   + ("" if "music" in kinds else "; without it ElevenLabs chooses"))
    p.add_argument("--dir", default=".", help="the project folder that keeps it (default the current one)")
    return ap.parse_args(argv)


def report(verb, code, files, warnings, more, as_json):
    from cutroom.cli import emit, tail

    if as_json:
        emit(verb, code, [Path(f).resolve() for f in files], warnings, **{k: v for k, v in more.items() if k != "said"})
    else:
        print("\n".join(more["said"]))
        tail([str(Path(f).resolve()) for f in files], warnings)
    return code


def verb(name, kinds, argv, as_json):
    from cutroom.cli import emit, fail

    args = parse(f"cutroom {name}", argv, kinds)
    if args.cmd in ("beats", "cut") and not Path(args.file).expanduser().is_file():
        return fail(name, 2, f"{args.file} is not a file", as_json)
    try:
        if args.cmd == "beats":
            out = cmd_beats(args)
        elif args.cmd == "cut":
            out = cmd_cut(args)
        else:
            out = cmd_make(kinds[0], args)
    except MissingKey:
        line = keys.ask("ELEVENLABS_API_KEY", name)
        if as_json:
            emit(name, 3, (), [], missing=[{"key": "ELEVENLABS_API_KEY", "ask": line}])
        else:
            print(f"ELEVENLABS_API_KEY is missing; ask for it in the background, then run this again:\n  {line}")
        return 3
    except ValueError as e:
        return fail(name, 2, str(e), as_json)
    except MakeError as e:
        return fail(name, 1, str(e), as_json)
    except subprocess.CalledProcessError:
        return fail(name, 1, f"ffmpeg could not read {getattr(args, 'file', None) or 'the made file'} as sound", as_json)
    return report(name, *out, as_json)


def run(argv, as_json):
    """`cutroom music`."""
    return verb("music", ("music",), argv, as_json)


def run_sfx(argv, as_json):
    """`cutroom sfx make`."""
    return verb("sfx", ("sfx",), argv, as_json)
