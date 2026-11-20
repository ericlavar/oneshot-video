"""The make job: a video made from a script or a track, with no camera of its own (DESIGN-2.md 3.2, 3.4 and 8.5).

A plan whose `spine` is `voice` or `music` has no camera. Its picture is its cutaways back to back and its graphics
(the `broll` layout of `story` and `promo`, cutroom/broll.py), with nothing under them but the palette's ground.
render.py draws it with no source video and no face track; the reports read every line of the camera as n/a.

- **A narration as the spine** (`"spine": "voice"`). The clock is the words of voice.words.json, which `cutroom voice`
  writes beside the plan in a transcript's shape. The edit is word ranges of the narration and every time in the plan
  is a word anchor ("#23", "#57-0.35"), so a second voice re-times the whole plan: `cutroom plan` resolves the same
  plan to new times and nothing is moved by hand. The clip's own voice, the narration as the edit cuts it, is
  voice.edit.wav (voice_stem()), since voice.wav beside the plan is the narration itself.
- **A track as the spine** (`"spine": "music"`). The clock is the beats `cutroom music beats` finds (`music.beats`,
  else found from the track). The edit is one part, `{"beats": [first, last]}`: the track plays from its beat `first`
  to its beat `last`, numbered as the anchors are ("b1" is the first). The video ends on `last`. Every time is a
  beat anchor ("b16") and every cutaway starts on one, so every cut is a beat (cutroom/broll.py). There are no words:
  each piece's word range is empty ([0, -1]). The sound is the track itself (cutroom/sound.py).

`cutroom plan` checks a make plan beyond its cutaways (checks()): its length is inside the profile's band (`story` 25
to 50 s); where the profile's captions are word pages each page holds one to three words; a track ends on a bar line,
so its last beat is the last of a bar, or on the track's peak (peak()). Where the spine is a narration and the
profile's opening report judges silence, no silence between two of its words runs that report's `silenceMin` (0.4 s
in every feed profile), since the narration's gaps are the video's silences (silences()).
"""
from pathlib import Path

import numpy as np

from cutroom import profiles

EDIT_STEM = "voice.edit.wav"


class MakeError(Exception):
    """A make plan that cannot be resolved: a track that is not there, an edit that is not one part of beats."""


def has_camera(plan):
    """Whether the plan's picture has a camera: a recording's, where the spine is the source. A plan whose spine is a
    narration or a track has none."""
    return (plan.get("spine") or "source") == "source"


def voice_stem(clip_dir, plan):
    """The clip's own voice as render.py writes it and the reports read it: voice.wav, or voice.edit.wav where the
    spine is a narration, whose voice.wav beside the plan is the narration itself."""
    return Path(clip_dir) / (EDIT_STEM if plan.get("spine") == "voice" else "voice.wav")


# ---------------------------------------------------------------- a track as the spine

def track(plan, folder):
    """The plan's track as a Bed (cutroom/music.py), with its beats; raises MakeError where it names none."""
    from cutroom.music import Bed, found

    music = plan.get("music") or {}
    if not music.get("file"):
        raise MakeError("a plan whose spine is a track names it in `music.file`, with its beats in `music.beats` "
                        "(`cutroom music beats FILE`)")
    path = found(music["file"], folder)
    if not path.is_file():
        raise MakeError(f"the track {music['file']} is not there")
    return Bed(path, found(music["beats"], folder) if music.get("beats") else None, plan.get("profile") or "calm", 0.0)


def track_segments(plan, folder):
    """A music spine's edit as the one piece the video plays: [{"a", "b", "w": [0, -1], "beats": [first, last]}], from
    the track's beat `first` to its beat `last`. Raises MakeError for an edit that is not one part of beats."""
    beats = track(plan, folder).grid["beats"]
    edit = plan.get("edit") or [{"beats": [1, len(beats)]}]
    if len(edit) != 1 or "beats" not in edit[0]:
        raise MakeError("where the spine is a track the edit is one part, {\"beats\": [first, last]}: the track from "
                        "one beat to another; to shorten it in whole bars, cut it first (`cutroom music cut`)")
    first, last = (int(b) for b in edit[0]["beats"])
    if not 1 <= first < last <= len(beats):
        raise MakeError(f"`edit[0].beats` is [{first}, {last}]; the track has beats 1 to {len(beats)}, the first before "
                        "the last")
    return [{"a": round(beats[first - 1], 4), "b": round(beats[last - 1], 4), "w": [0, -1], "beats": [first, last]}]


def peak(bed):
    """The track's peak: the number of the beat whose first 100 ms are the loudest of the music (before its `end`)."""
    from cutroom import beats as beat_tools

    x = beat_tools.load(bed.path)
    sr = beat_tools.SR
    grid = bed.grid
    level = [float(np.mean(x[int(b * sr):int((b + 0.1) * sr)] ** 2)) if int(b * sr) < len(x) else 0.0
             for b in grid["beats"] if b < grid.get("end", grid["seconds"]) - 1e-3]
    return int(np.argmax(level)) + 1


def ending(plan, bed):
    """The warning where a track's video ends neither on a bar line nor on the track's peak; None where it does."""
    first, last = plan["segments"][0]["beats"]
    grid = bed.grid
    lines = [k + 1 for k, b in enumerate(grid["beats"]) if any(abs(b - x) < 1e-3 for x in grid["bars"])]
    top = peak(bed)
    if last in lines or last == top:
        return None
    near = min(lines, key=lambda k: abs(k - last)) if lines else None
    return (f"the video ends on beat {last} (b{last}), neither the first beat of a bar, where the bar before it ends, nor "
            f"the track's peak (b{top}): end it on a bar line" + (f" such as b{near}" if near else "") + f" or on b{top}")


# ---------------------------------------------------------------- the checks

def picture_cuts(plan, tl):
    """Edit seconds of every cut of the picture in a plan with no camera: the joins of the edit and every cutaway's
    start and end, which the captions' timing ends a page on (cutroom/captions.py)."""
    from cutroom import broll

    marks = [*tl.cuts, *(t for span in broll.spans(plan, tl) for t in span)]
    return sorted({round(t, 4) for t in marks if 0.05 < t < tl.duration - 0.05})


def pages(plan, W, tl):
    """The caption pages of the plan as the renderer groups them, before any render: [[word, ...]]."""
    import re

    from cutroom import captions

    resolved = profiles.resolve(plan)
    cap = resolved.get("captions") or {}
    if cap.get("off"):
        return []
    fixes = {int(k): v for k, v in cap.get("fixes", {}).items()}
    drop = set(cap.get("drop", [])) | set(plan.get("cut", []))
    breaks = set(cap.get("breaks", []))
    tokens = []
    for t, i, _ in sorted(tl.plays):
        text = fixes.get(i, W[i]["w"])
        if i in drop or not text or re.sub(r"[^\w]", "", text).lower() in {"um", "uh", "uhm", "erm", "er", "ah", "hmm", "mm"}:
            continue
        tokens.append({"text": text, "start": round(t, 3), "end": round(t + max(W[i]["e"] - W[i]["s"], 0.06), 3),
                       **({"breakAfter": True} if i in breaks else {})})
    fmt = (plan.get("formats") or ["9x16"])[0]
    fps = profiles.value(plan.get("profile") or "calm", "fps")
    timing = captions.timing_props(plan, fps if isinstance(fps, (int, float)) else 30, picture_cuts(plan, tl))
    drawn = {"preset": profiles.caption_style(cap["preset"])["preset"], "minPx": cap.get("minPx"),
             "opening": captions.opening(cap), "timing": timing}
    return [[t["text"] for t in g] for _, g, _ in captions.page_groups(drawn, fmt, tokens)]


def silences(tl, narration, t):
    """The narration's silences between two words as the edit plays them, each of the opening report's `silenceMin` or
    longer: [(edit seconds, seconds, the word before, the word after)]. A narration is the spine, so its gaps are the
    video's silences. They are found in the narration itself as the report finds them on the render
    (report_opening.silences(), under `silenceDb`). A silence on both sides of a join is one."""
    from cutroom.report_opening import silences as quiet

    found = quiet(str(narration), t["silenceDb"], 0.01, max(s["b"] for s in tl.segs))
    spans = sorted([tl.off[k] + max(a, s["a"]) - s["a"], tl.off[k] + min(b, s["b"]) - s["a"]]
                   for k, s in enumerate(tl.segs) for a, b in found if min(b, s["b"]) > max(a, s["a"]))
    joined = []
    for a, b in spans:
        if joined and abs(a - joined[-1][1]) < 1e-6 and any(abs(a - c) < 1e-6 for c in tl.cuts):
            joined[-1][1] = b
        else:
            joined.append([a, b])
    plays = sorted(tl.plays)
    out = []
    for a, b in joined:
        before = [i for at, i, _ in plays if at < (a + b) / 2]
        after = [i for at, i, _ in plays if at > (a + b) / 2]
        if b - a >= t["silenceMin"] and before and after:
            out.append((a, b - a, before[-1], after[0]))
    return out


def checks(plan, W, bed=None, narration=None):
    """What `cutroom plan` warns of in a plan with no camera besides its cutaways: one sentence for each rule broken.
    `bed` is the plan's music as laid, a track's beats where the spine is one; `narration` is the narration's sound
    where the spine is a voice."""
    from cutroom.pace import Timeline

    profile = plan.get("profile") or "calm"
    tl = Timeline(plan, W, bed)
    out = []
    report = profiles.value(profile, "openingReport") or {}
    if narration and report.get("silenceMin"):
        rule = (f"under `{profile}` no silence runs {report['silenceMin']:g} s under {report['silenceDb']} dB (the "
                "opening report's Silence)")
        for at, length, i, j in silences(tl, narration, report):
            a, b = W[i], W[j]
            said = f"between \"{a['w']}\" and \"{b['w']}\""
            if a["line"] == b["line"]:
                out.append(f"the narration is silent {length:.2f} s {said} inside line {a['line']}, at {at:.2f} s; "
                           f"{rule}: split the edit between them, so its join cuts the pause")
            else:
                out.append(f"the narration is silent {length:.2f} s {said}, after line {a['line']}, at {at:.2f} s; "
                           f"{rule}: shorten the `pause` after {a['line']} in `voice.script` by more than "
                           f"{length - report['silenceMin']:.2f} s")
    band = profiles.value(profile, "length")
    if band and not band[0] - 1e-6 <= tl.duration <= band[1] + 1e-6:
        out.append(f"the video runs {tl.duration:.2f} s; under `{profile}` it runs {band[0]:g} to {band[1]:g} s "
                   f"({profiles.words(profile, 'length')})")
    if (profiles.value(profile, "captionTiming") or {}).get("speech"):
        lo, hi = profiles.PAGE_WORDS
        for g in pages(plan, W, tl):
            if not lo <= len(g) <= hi:
                out.append(f"the caption page \"{' '.join(g)}\" holds {len(g)} words; under `{profile}` a page holds "
                           f"{lo} to {hi} ({profiles.words(profile, 'captions')}): write a break into it "
                           "(`captions.breaks`)")
    if plan.get("spine") == "music" and bed is not None and plan.get("segments"):
        warning = ending(plan, bed)
        if warning:
            out.append(warning)
    return out
