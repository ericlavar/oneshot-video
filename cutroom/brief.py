"""cutroom brief: who watches and where, written down once (DESIGN-2.md 4.1 and 4.4).

  cutroom brief DIR --for "<who watches>" --where shorts,linkedin [SOURCES...]
                [--job cut|edit|make] [--profile NAME] [--caller WHO] [--length MIN-MAX]
                [--language CODE] [--disclosure WORDS] [--script FILE] [--song FILE]

It writes DIR/brief.json and prints three things: the job, the profile and the page to read next.
SOURCES are the recordings, the main one first.

The profile is picked in DESIGN-2.md 4.4's order, stopping at the first that answers:

1. The caller says: --profile names it.
2. The person says: words in --for name a profile ("my talk" is `talk`, "the whole lecture" is
   `lecture`). --job keeps only the profiles that do that job. Placements say where, not who.
3. The footage says, measured on about thirty frames sampled across the main recording with YuNet:
   no recording and a script is `story`; no recording and a song is `promo`; several recordings with
   a request for the whole of them is `lecture`; a small face that stays in one corner while the rest
   of the frame changes is `stream`; a face in most frames with speech most of the time is `talk`.
   The share of speech is read from the recording's transcript (the words.json `cutroom words`
   writes) in DIR or beside the recording, where one exists; its language becomes the brief's.
4. One question, only where two profiles still fit and a person is at the terminal. Otherwise the
   likelier is taken (the one whose usual placements hold more of --where) and `why` says so.

Two voices taking turns are not measured: nothing in cutroom tells speakers apart today. A
conversation is `talk` either way. Words such as "podcast" or "interview" make it talk with two
speakers; `why` says so.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from cutroom.profiles import AUDIENCES, PLACEMENTS, PROFILES, ProfileError, known, value

ROOT = Path(__file__).resolve().parent.parent
YUNET = ROOT / "models" / "face_detection_yunet_2023mar.onnx"

# Words that name a profile, tried in this order. Words one pattern finds are not read again, so "the whole
# lecture" names `lecture` and not `talk` as well.
WORDS = [
    ("lecture", r"\b(whole|entire|full|complete) (lecture|talk|keynote|class|course|seminar|workshop|panel|session)\b"),
    ("stream", r"\b(stream|streams|streamer|streaming|twitch|kick|vod|gameplay|gaming|gamers?)\b"),
    ("ad", r"\b(ads?|advert|advertisement|paid (post|reel|video))\b"),
    ("story", r"\b(story|stories|narrated|narration|faceless)\b"),
    ("promo", r"\b(promo|trailer|sizzle|launch film|music video)\b"),
    ("talk", r"\b(talks?|lectures?|keynote|podcast|interview|conversation|panel|speech)\b"),
]
WHOLE = r"\b(whole|entire|full|complete|all of (it|them))\b"   # a request for the whole of the recordings
TWO_VOICES = r"\b(podcast|interview|conversation|debate|two speakers|q ?& ?a)\b"
PAGES = {"cut": "workflows/cut.md", "edit": "workflows/edit.md", "make": "workflows/make.md"}

# The footage test. Measured on the fixture's talk and stream, a recorded lecture and a recorded game stream:
# the two face cams are 5.6 and 6.4 percent of the width and stay in their corner in 30
# and 29 of 30 frames; outside their corner the picture changes 1.38 and 1.64 times as much as around
# the face between frames, against 0.48 and 0.19 around the two speakers.
SAMPLES = 30
WIDTH = 1280        # px: frames are looked at this wide, or at their own width where it is smaller
NEAR = 0.05         # a face within this share of the width of another, in another frame, is the same face
STAYS = 0.6         # share of the frames a face cam is in
SMALL = 0.15        # a face cam is at most this share of the width
FACES = 0.5         # share of the frames with a face, for a talk
SPEECH = 0.5        # share of the time with speech, for a talk
SPEECH_GAP = 1.0    # s: words closer than this are one stretch of speech


class BriefError(Exception):
    """A wrong call: a file that is missing, a name that is not a placement or a profile."""


# ---------------------------------------------------------------- the person's words

def named(text):
    """[(profile, the words that name it)] in WORDS' order."""
    out = []
    for profile, pattern in WORDS:
        m = re.search(pattern, text, re.I)
        if m:
            out.append((profile, m.group(0)))
            text = re.sub(pattern, " ", text, flags=re.I)
    return out


# ---------------------------------------------------------------- the footage

def probe(path):
    """(width, height, seconds) of a recording, as it plays (a rotation of 90 degrees swaps the sides)."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:stream_side_data=rotation:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True)
    info = json.loads(out.stdout or "{}")
    if not info.get("streams"):
        raise BriefError(f"{path} has no picture")
    st = info["streams"][0]
    w, h = st["width"], st["height"]
    if any(abs(int(sd.get("rotation", 0))) % 180 == 90 for sd in st.get("side_data_list", []) or []):
        w, h = h, w
    return w, h, float(info["format"]["duration"])


def frame_at(path, t, size):
    """One frame at `t` seconds, scaled to `size`, as BGR; None where the file gives none there."""
    w, h = size
    raw = subprocess.run(["ffmpeg", "-v", "error", "-hwaccel", "videotoolbox", "-ss", f"{t:.3f}", "-i", str(path),
                          "-frames:v", "1", "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         capture_output=True).stdout
    return np.frombuffer(raw, np.uint8)[:w * h * 3].reshape(h, w, 3) if len(raw) >= w * h * 3 else None


def faces_in(frames, size):
    """YuNet's faces in each frame, as (centre x, centre y, width, height) in shares of the frame."""
    import cv2

    cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
    w, h = size
    det = cv2.FaceDetectorYN.create(str(YUNET), "", (w, h), 0.6, 0.3, 50)
    out = []
    for f in frames:
        _, found = det.detect(f)
        out.append([((x + fw / 2) / w, (y + fh / 2) / h, fw / w, fh / h)
                    for x, y, fw, fh in (r[:4] for r in (found if found is not None else []))])
    return out


def anchor(faces, aspect):
    """The face that is in the most frames at one place, the wider on a tie: its median box and how
    many frames hold it; None where no frame has a face."""
    best = None
    for found in faces:
        for cx, cy, fw, _ in found:
            hits = []
            for others in faces:
                near = [g for g in others if abs(g[0] - cx) <= NEAR and abs(g[1] - cy) <= NEAR * aspect]
                if near:
                    hits.append(min(near, key=lambda g: abs(g[0] - cx) + abs(g[1] - cy)))
            if best is None or (len(hits), fw) > (len(best), best[0][2]):
                best = hits
    if not best:
        return None
    box = [float(np.median([g[k] for g in best])) for k in range(4)]
    return {"x": box[0], "y": box[1], "width": box[2], "height": box[3], "frames": len(best)}


def corner(a):
    """The corner the face sits in ("top right" ...), or None where it is not in one."""
    col = "left" if a["x"] < 1 / 3 else "right" if a["x"] > 2 / 3 else None
    row = "top" if a["y"] < 1 / 3 else "lower" if a["y"] > 2 / 3 else None
    return f"{row} {col}" if row and col else None


def change_around(frames, a):
    """(outside, inside): the median change between consecutive frames (mean of 255 levels, on a small grey
    picture) outside the face's region and inside it. The region is three face widths and heights around it."""
    import cv2

    small = [cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (160, 90), interpolation=cv2.INTER_AREA).astype(np.float32)
             for f in frames]
    mask = np.zeros((90, 160), bool)
    x0, x1 = a["x"] - 1.5 * a["width"], a["x"] + 1.5 * a["width"]
    y0, y1 = a["y"] - 1.5 * a["height"], a["y"] + 1.5 * a["height"]
    mask[max(int(y0 * 90), 0):int(np.ceil(y1 * 90)), max(int(x0 * 160), 0):int(np.ceil(x1 * 160))] = True
    diffs = [np.abs(p - q) for p, q in zip(small, small[1:])]
    return float(np.median([d[~mask].mean() for d in diffs])), float(np.median([d[mask].mean() for d in diffs]))


def transcript_of(recording, folders):
    """The words.json in `folders` whose `source` is this recording, or None."""
    for folder in folders:
        for f in sorted(Path(folder).glob("*.words.json")):
            try:
                data = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            src = Path(str(data.get("source", ""))).expanduser()
            for base in ([src] if src.is_absolute() else [f.parent / src, ROOT / src, Path.cwd() / src]):
                if base.exists() and os.path.samefile(base, recording):
                    return data
    return None


def speech_share(words, seconds):
    """The share of `seconds` covered by speech: words closer than SPEECH_GAP are one stretch."""
    spans = []
    for w in words:
        if spans and w["s"] - spans[-1][1] <= SPEECH_GAP:
            spans[-1][1] = max(spans[-1][1], w["e"])
        else:
            spans.append([w["s"], w["e"]])
    return sum(b - a for a, b in spans) / seconds if seconds else 0.0


def sample(recording):
    """SAMPLES frames evenly across the recording, at most WIDTH wide: (frames, their size, the recording's seconds)."""
    w, h, seconds = probe(recording)
    aw = min(WIDTH, w)
    size = (aw, int(round(h * aw / w / 2) * 2))
    times = [seconds * (k + 0.5) / SAMPLES for k in range(SAMPLES)]
    with ThreadPoolExecutor(4) as pool:
        frames = [f for f in pool.map(lambda t: frame_at(recording, t, size), times) if f is not None]
    return frames, size, seconds


def look(recording, transcript, sampled=None):
    """What SAMPLES frames across the recording and its transcript show, as numbers. `sampled` is what
    sample() gave for this recording, where the caller has it already."""
    frames, size, seconds = sampled or sample(recording)
    faces = faces_in(frames, size)
    a = anchor(faces, size[0] / size[1])
    seen = {"seconds": round(seconds, 1), "frames": len(frames), "withFace": sum(bool(f) for f in faces), "face": None,
            "speech": None}
    if a:
        out, inside = change_around(frames, a) if len(frames) > 1 else (0.0, 0.0)
        seen["face"] = {**{k: round(v, 3) for k, v in a.items() if k != "frames"}, "frames": a["frames"],
                        "corner": corner(a), "changeOutside": round(out, 1), "changeAround": round(inside, 1)}
    if transcript:
        seen["speech"] = round(speech_share(transcript["words"], float(transcript.get("duration") or seconds)), 3)
    return seen


def is_stream(seen):
    f = seen["face"]
    return bool(f and f["corner"] and f["frames"] >= STAYS * seen["frames"] and f["width"] <= SMALL
                and f["changeOutside"] > f["changeAround"])


def is_talk(seen):
    return seen["frames"] > 0 and seen["withFace"] >= FACES * seen["frames"] and (seen["speech"] is None or seen["speech"] >= SPEECH)


def duration(seconds):
    return f"{seconds / 60:.0f} min" if seconds >= 120 else f"{seconds:.0f} s"


def footage(recordings, script, song, whole, transcript):
    """(the profiles the footage fits, the reason in words, what was measured). `transcript` is the main recording's."""
    if not recordings:
        if script and song:
            return ["story", "promo"], "no recording, a script and a song", None
        if script:
            return ["story"], "no recording and a script", None
        if song:
            return ["promo"], "no recording and a song", None
        return [], "nothing to look at", None
    if len(recordings) > 1 and whole:
        return ["lecture"], f"{len(recordings)} recordings and a request for the whole of them", None
    seen = look(recordings[0], transcript)
    which = (f"{len(recordings)} recordings; the first, of {duration(seen['seconds'])}," if len(recordings) > 1
             else f"one recording of {duration(seen['seconds'])};")
    f, n = seen["face"], seen["frames"]
    if is_stream(seen):
        return ["stream"], (f"{which} a face {f['width']:.0%} of the width stays in the {f['corner']} corner in "
                            f"{f['frames']} of {n} frames while the picture outside it changes "
                            f"{f['changeOutside'] / max(f['changeAround'], 0.1):.1f} times as much as the picture around it"
                            ).replace("%", " percent"), seen
    speech = ("no transcript yet, so the speech is not measured" if seen["speech"] is None
              else f"its transcript has speech for {seen['speech']:.0%} of the time".replace("%", " percent"))
    if is_talk(seen):
        return ["talk"], f"{which} a face in {seen['withFace']} of {n} frames and {speech}", seen
    return ["stream", "talk"], (f"{which} a face in {seen['withFace']} of {n} frames, none staying in a corner, "
                                f"and {speech}, which fits neither rule"), seen


# ---------------------------------------------------------------- choosing

def likelier(profiles, placements):
    """The profiles, the likelier first: the one whose usual placements hold more of `placements`, then the table's order."""
    return sorted(profiles, key=lambda p: (-len(set(value(p, "placements") or []) & set(placements)), AUDIENCES.index(p)))


def ask(a, b):
    """Ask the person at the terminal which of two profiles it is; the likelier `a` on an empty answer."""
    sys.stderr.write(f"Two profiles fit: {a} ({value(a, 'who')}) or {b} ({value(b, 'who')}). Which is it? [{a}] ")
    sys.stderr.flush()
    answer = sys.stdin.readline().strip().lower()
    return answer if answer in (a, b) else a


def choose(args, recordings, transcript, interactive):
    """(profile, why, what the footage measured, warnings) by DESIGN-2.md 4.4."""
    if args.profile:
        who = f" ({args.caller})" if args.caller else ""
        return args.profile, f"the caller{who} named it", None, []
    fits = [p for p in AUDIENCES if not args.job or args.job in value(p, "job")]
    if len(fits) == 1:
        return fits[0], f"the job {args.job} is {fits[0]}'s alone", None, []
    said = [(p, w) for p, w in named(args.viewer) if p in fits]
    if len(said) == 1:
        return said[0][0], f"the words '{said[0][1]}' name it", None, []
    if said:
        fits = [p for p, _ in said]
    found, reason, seen = footage(recordings, args.script, args.song, bool(re.search(WHOLE, args.viewer, re.I)), transcript)
    if not found and not said:
        raise BriefError("nothing to choose by: give a recording, a script or a song, or name the profile with --profile")
    left = likelier([p for p in found if p in fits] or fits, args.where)
    if len(left) == 1:
        return left[0], reason, seen, []
    a, b = left[:2]
    if interactive:
        choice = ask(a, b)
        return choice, f"{reason}; {a} and {b} both fit and the person at the terminal chose {choice}", seen, []
    why = f"{reason}; {a} and {b} both fit and nobody was at the terminal to ask, so {a}, the likelier, was taken"
    return a, why, seen, [f"! {a} and {b} both fit; {a} was taken without asking: pass --profile to choose"]


def job_of(profile, args, recordings):
    if args.job:
        return args.job
    jobs = value(profile, "job")
    return jobs[0] if len(jobs) == 1 or recordings else "make"


# ---------------------------------------------------------------- the call

def parse(argv):
    ap = argparse.ArgumentParser(prog="cutroom brief", description="Write DIR/brief.json: who watches, where, the job "
                                 "and the profile; print the job, the profile and the page to read next.")
    ap.add_argument("dir", metavar="DIR", help="the job's folder")
    ap.add_argument("sources", metavar="SOURCES", nargs="*", help="the recordings, the main one first")
    ap.add_argument("--for", dest="viewer", required=True, help="who watches, in one or two sentences")
    ap.add_argument("--where", required=True, help="the placements, such as shorts,linkedin")
    ap.add_argument("--job", choices=list(PAGES), help="cut, edit or make, where the person or the caller says")
    ap.add_argument("--profile", help="the profile, where the caller names it")
    ap.add_argument("--caller", help="who calls, such as `a-caller, form:clip`")
    ap.add_argument("--length", help="seconds, as MIN-MAX; else the profile's")
    ap.add_argument("--language", help="the language as an ISO code, where no transcript says it")
    ap.add_argument("--disclosure", help="the words a paid clip carries on its first frame")
    ap.add_argument("--script", help="the script of a narration")
    ap.add_argument("--song", help="the track a music-led film is cut to")
    args = ap.parse_intermixed_args(argv)
    args.where = [w.strip() for w in args.where.split(",") if w.strip()]
    for w in args.where:
        known(w, PLACEMENTS, "placement")
    if args.profile:
        known(args.profile, PROFILES, "profile")
        if args.profile not in AUDIENCES:
            raise BriefError(f"`{args.profile}` is not an audience profile; the audience profiles: {', '.join(AUDIENCES)}")
    if args.length:
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*[-,]\s*(\d+(?:\.\d+)?)\s*", args.length)
        if not m or float(m[1]) > float(m[2]):
            raise BriefError(f"--length {args.length}: write it as MIN-MAX in seconds, such as 15-40")
        args.length = [float(m[1]) if "." in m[1] else int(m[1]), float(m[2]) if "." in m[2] else int(m[2])]
    for name in ("script", "song"):
        if getattr(args, name) and not Path(getattr(args, name)).expanduser().is_file():
            raise BriefError(f"--{name} {getattr(args, name)} is not a file")
    for s in args.sources:
        if not Path(s).expanduser().is_file():
            raise BriefError(f"{s} is not a file")
    return args


def run(argv, as_json):
    from cutroom.cli import emit, fail, tail

    try:
        args = parse(argv)
    except (BriefError, ProfileError) as e:
        return fail("brief", 2, str(e), as_json)
    folder = Path(args.dir).expanduser()
    recordings = [Path(s).expanduser().resolve() for s in args.sources]
    transcript = transcript_of(recordings[0], [folder, recordings[0].parent]) if recordings else None
    try:
        profile, why, seen, warnings = choose(args, recordings, transcript, sys.stdin.isatty())
    except BriefError as e:
        return fail("brief", 2, str(e), as_json)
    if profile == "talk" and re.search(TWO_VOICES, args.viewer, re.I):
        why += f"; talk with two speakers, from the words '{re.search(TWO_VOICES, args.viewer, re.I).group(0)}'"
    job = job_of(profile, args, recordings)
    brief = {
        "viewer": args.viewer,
        "placements": args.where,
        "job": job,
        "profile": profile,
        "why": why,
        "length": args.length or value(profile, "length"),
        "language": (transcript or {}).get("language") or args.language,
        "disclosure": args.disclosure,
        "caller": args.caller,
    }
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / "brief.json"
    out.write_text(json.dumps(brief, indent=2, ensure_ascii=False) + "\n")
    page = ROOT / PAGES[job]
    if as_json:
        emit("brief", 0, [out.resolve()], warnings, job=job, profile=profile, read=str(page), why=why, measured=seen)
    else:
        print(f"job      {job}\nprofile  {profile}\nread     {page}")
        tail([str(out.resolve())], warnings)
    return 0
