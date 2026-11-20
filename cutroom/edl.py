#!/usr/bin/env python3
"""Resolve a plan's edit (word ranges) into frame-safe source cut points.

Claude never writes timestamps. A plan's "edit" lists word-index ranges from the
transcript ([#index] in transcript.txt); this script turns them into cuts:

  head: just before the first word, at the quietest point of the gap before it
  tail: after the last word has rung out, at the quietest point of the gap after it
  pauses inside a range longer than --max-pause are cut out (a jump cut the camera
  hides with its alternating cut zoom); "keepPauses": true on a part keeps them, and
  plan "holds": {"word index": seconds} lets the pause after that word run longer (a
  question that needs a beat, a line that should land, a slide to read); on the last word
  kept before cut words, the word after the cut keeps that much lead-in, so the removed
  words leave their pause behind ("It works. Right, okay. And" -> "It works. And").

Writes plan["segments"] = [{a, b, w: [first, last]}] and prints the edit as text so
every head and tail can be read before anything renders.

Top-level "cut": [word indices] removes those words from the audio (fillers, a
stumble); captions.drop only hides words from the captions. A repeat with no pause
around it ("the old notebook. At least old notebook and") can only be cut inside a word:
end one part with "outAt": "#i+0.145" and start the next with "inAt": "#k+0.310" at the
closure of the same stop consonant in both copies (read the level at 5 ms first).

  edl.py clip/plan.json [--words work/<key>/transcript.words.json] [--max-pause S] [--lead S] [--tail S]

Where the plan's `spine` is `voice`, the word indices are the narration's: its words are voice.words.json, which
`cutroom voice` writes beside the plan or in its project. The cut points are found in voice.wav beside them.
Where it is `music`, the edit is one part of the track's beats, {"beats": [first, last]}: the piece runs from
one beat to the other (cutroom/make.py). A plan with either has no camera: the pace rule gives it no punch-in.
Besides its cutaways `cutroom plan` checks its length against the profile's band, its caption pages (one to three
words where the profile's are word pages), a narration's silences between two words (none of the opening report's
`silenceMin`) and a track's ending, on a bar line or on the track's peak.

A plan that writes `layout.<format>.gameIn` stops with exit code 2 before anything is resolved where the rectangle is
not inside the recording or leaves the game part of `split` no room clear of the face box (cutroom/layouts.py).

The plan is read through its profile (cutroom/profiles.py): `maxPause`, `lead`, `tail` and `minRun`
are the plan's where it writes them, else the flag's where one is given, else the profile's. Under a
profile the pauses follow its `pauses` row (for `talk` 0.45 s in the first 8 s of the edit, then 0.7 s)
where neither the plan nor a flag sets `maxPause`; the head of the edit's first part is searched no
further than the `opening` row's `headSearch` before its first word (0.25 s, so speech starts by 0.4 s)
and the edit's last part ends no later than the `ending` row's `afterWord` after its last word (0.8 s)
unless it carries a `tail`. `keepPauses`, `holds` and a part's own `maxPause` still win.

After the cut points it runs the pace rule (cutroom/pace.py), which fills a still stretch longer than the
profile allows with a punch-in marked `"auto": true` and prints what it added. A beat anchor ("b16") reads the
beats of the plan's music as its bed is laid (cutroom/music.py). It then prints each time the render moves onto a
cut: the layer's leaving and an overlay drawn over the whole frame coming in or going, where a cut of the edit falls
within half a second of it (cutroom/pace.py on_cuts()).

It warns where the plan's bed would be refused at render (its licence is neither `own` nor `made`, under every
profile but `calm`) and where its sound effects pass the profile's `effects` budget.

It checks the plan's cutaways (`broll`) against the profile's `broll` row (cutroom/broll.py): each starts within a
second of the word it shows, runs as long as the row allows, ends where no word is being said, stays off the opening
line, the last line and the payoff; its file is large enough, moves from `in` and repeats no frame; together they
cover about the row's share of the runtime. It names each entry that breaks a rule together with the rule and ends with exit
code 4. Under `calm` the list is not drawn and not checked. With --slots it prints the slots the code finds (joins of
one shot whose framing changes too little, stretches where the picture stands still past the profile's pace row),
each with the sentence at it, beside which the session marks the words a camera could film.

A plan cut from takes (`source.takes`, cutroom/takes.py) is written the same way, as word ranges of the project's
transcript. Each part stays inside one take: a part whose words run across the end of one take into the next stops
the plan with exit code 2, naming the two takes and the words at the seam, since the two sides are two recordings
and where one ends and the other starts is the editor's to write as two parts. Each part's cut points are found in
its own take's sound and stay inside the stretch of the clock the take holds. Each piece then names its file and the
second of it where it starts (`file`, `in`), which the printed edit shows beside the clock's seconds.

It warns, under every profile, where a piece starts or ends on a word the transcript gives no length:
transcribe.py stacks the words Whisper heard and Parakeet could not place at one instant, so where they
are said is unknown and a cut beside them may clip them. Time them again from the recording or end the
piece on a word that has a length.
"""
import argparse, json, re, subprocess
from pathlib import Path

import sys

import numpy as np

from cutroom.audiosrc import AudioSrc  # noqa: E402
from cutroom import broll, camera, make, pace, profiles  # noqa: E402
from cutroom import music, takes  # noqa: E402
from cutroom.plan import read as read_plan  # noqa: E402
from cutroom.render import layer_props  # noqa: E402
from cutroom.voice import spine_sound, spine_words  # noqa: E402

SR = 16000


def rms_window(src, t0, t1):
    """RMS envelope (10 ms hops) of the audio between t0 and t1 (picture time).
    `src` is an AudioSrc or a file path."""
    t0 = max(t0, 0)
    if isinstance(src, AudioSrc):
        a = src.pcm(t0, t1 - t0, SR)
    else:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}", "-i", src, "-vn", "-ac", "1",
                              "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
        a = np.frombuffer(raw, np.float32)
    hop = SR // 100
    if len(a) < hop * 2:
        return t0, np.zeros(1)
    frames = np.lib.stride_tricks.sliding_window_view(a, hop * 2)[::hop]
    return t0, 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-9)


def quietest(src, lo, hi, prefer):
    """Quietest 10 ms point in [lo, hi], biased toward `prefer`."""
    if hi - lo < 0.04:
        return (lo + hi) / 2
    t0, db = rms_window(src, lo, hi)
    ts = t0 + np.arange(len(db)) * 0.01 + 0.01
    penalty = np.abs(ts - prefer) * 6  # dB per second away from the preferred point
    return float(ts[int(np.argmin(db + penalty))])


def gap_is_quiet(src, lo, hi, floor_db):
    """True when the audio between lo and hi is really a pause (word times can be off;
    a cut must never remove speech)."""
    if hi - lo < 0.05:
        return True
    _, db = rms_window(src, lo, hi)
    return float((db > floor_db + 7).mean()) < 0.12


def noise_floor(src, lo, hi):
    _, db = rms_window(src, lo, min(hi, lo + 60))
    return float(np.percentile(db, 15))


FILLER_WORDS = {"um", "uh", "uhm", "erm", "er", "ah", "hmm", "mm", "mhm"}


def word_ref(ref, W):
    """'#i' (a word's start) or '#i.e' (its end), optionally +/- seconds -> source time."""
    m = re.fullmatch(r"#(\d+)(\.e)?([+-][\d.]+)?", ref)
    return W[int(m[1])]["e" if m[2] else "s"] + float(m[3] or 0)


def merge_short(runs, W, min_run, max_gap=1.6):
    """Smoothness: a run shorter than min_run that was split off only by a pause or a
    filler (no cut word between) rejoins its neighbour, keeping the natural pause. A lone
    'But' followed by a cut sounds broken; the same 'But' and a breath sounds human."""
    if min_run <= 0:
        return runs
    changed = True
    while changed:
        changed = False
        for k in range(len(runs)):
            r0, r1 = runs[k]
            if W[r1]["e"] - W[r0]["s"] >= min_run:
                continue
            nxt = k + 1 < len(runs) and runs[k + 1][0] == r1 + 1 and W[runs[k + 1][0]]["s"] - W[r1]["e"] <= max_gap
            prv = k > 0 and runs[k - 1][1] == r0 - 1 and W[r0]["s"] - W[runs[k - 1][1]]["e"] <= max_gap
            if nxt:
                runs[k] = [r0, runs[k + 1][1]]
                del runs[k + 1]
            elif prv:
                runs[k - 1] = [runs[k - 1][0], r1]
                del runs[k]
            else:
                continue
            changed = True
            break
    return runs


def resolve(edit, W, src, cuts=(), max_pause=0.7, lead=0.10, tail=0.22, check_audio=True, fillers=(), min_run=0.0, holds=None,
            early=None, head=0.45, end=0.6, within=None):
    """Word-range parts -> [{a, b, w}] source cut points (see module docstring).
    `fillers` are (start, end) times of fillers the word list does not contain (Parakeet
    hears "uh" where Whisper writes nothing); a gap holding one is always cut.
    `early` is (seconds, pause): a pause that starts while the edit has run less than `seconds` is cut
    when it is longer than `pause` in place of max_pause. `head` is how far before its first word the
    edit's first part may start; `end` how far after its last word the edit's last part may end.
    `within` gives each part of a plan cut from takes (cutroom/takes.py) its take's sound and the stretch of the
    clock the take holds, (src, start, end): the part's cut points are found in that sound and stay inside it."""
    cuts = set(cuts)
    holds = holds or {}
    fill = sorted((float(f["s"]), float(f["e"])) for f in fillers)
    segs = []
    for n_part, part in enumerate(edit):
        src, lo, hi = within[n_part] if within else (src, -np.inf, np.inf)
        i, j = part["words"]
        keep = part.get("keepPauses", False)
        maxp = part.get("maxPause", max_pause)
        before = sum(s["b"] - s["a"] for s in segs)
        # Split the range wherever the speaker paused longer than max-pause.
        runs = [[i, i]]
        floor = None

        def elapsed(k):
            """About how far into the edit the pause after word k starts: the parts before, the runs closed so far
            in this one (each with its lead and tail) and the run up to word k."""
            t = before + lead + W[k]["e"] - W[runs[-1][0]]["s"]
            return t + sum(W[r1]["e"] - W[r0]["s"] + lead + tail for r0, r1 in runs[:-1])

        for k in range(i, j):
            gap = W[k + 1]["s"] - W[k]["e"]
            has_filler = any(W[k]["e"] - 0.05 <= fs and fe <= W[k + 1]["s"] + 0.05 for fs, fe in fill) if fill else False
            limit = holds.get(k, maxp)
            if early and k not in holds and "maxPause" not in part and early[1] < gap <= limit and elapsed(k) < early[0]:
                limit = early[1]
            if k + 1 in cuts:
                runs.append([k + 1, k + 1])
            elif has_filler and not keep:
                runs.append([k + 1, k + 1])
            elif not keep and gap > limit and k not in cuts:
                if check_audio:
                    if floor is None:
                        floor = noise_floor(src, W[i]["s"], W[j]["e"])
                    if not gap_is_quiet(src, W[k]["e"] + 0.08, W[k + 1]["s"] - 0.08, floor):
                        runs[-1][1] = k + 1
                        continue
                runs.append([k + 1, k + 1])
            else:
                runs[-1][1] = k + 1
        # Words listed in "cut" come out of the audio; drop runs made only of them.
        split = []
        for r0, r1 in runs:
            cur = None
            for k in range(r0, r1 + 1):
                if k in cuts:
                    if cur:
                        split.append(cur)
                    cur = None
                elif cur is None:
                    cur = [k, k]
                else:
                    cur[1] = k
            if cur:
                split.append(cur)
        split = merge_short(split, W, part.get("minRun", min_run))
        for n_run, (r0, r1) in enumerate(split):
            prev_e = W[r0 - 1]["e"] if r0 > 0 else W[r0]["s"] - 1.0
            next_s = W[r1 + 1]["s"] if r1 + 1 < len(W) else W[r1]["e"] + 1.0
            first = n_part == 0 and n_run == 0
            last = n_part == len(edit) - 1 and n_run == len(split) - 1
            a_lo = max(prev_e + 0.03, W[r0]["s"] - (head if first else 0.45), lo)
            a_hi = W[r0]["s"] - 0.02
            b_lo = W[r1]["e"] + 0.06
            b_hi = min(next_s - 0.04, W[r1]["e"] + (end if last else 0.6), hi)
            lead_r = lead
            hold = holds.get(split[n_run - 1][1]) if n_run else None
            h_lo, h_hi = max(prev_e + 0.03, W[r0]["s"] - (hold or 0) - 0.1, lo), min(a_hi, W[r0]["s"] - (hold or 0) + 0.1)
            if hold and h_hi > h_lo:
                # a hold on the last word kept before a cut carries over it: the next run keeps that much
                # lead-in (its own room tone), so the removed words leave their pause behind
                a_lo, a_hi, lead_r = h_lo, h_hi, hold
            if check_audio:
                # words that touch (no gap between their times): the times there are a guess, so the cut
                # goes to the quietest point near the boundary (exactly on it can clip the next word's onset)
                a = quietest(src, a_lo, a_hi, W[r0]["s"] - lead_r) if a_hi > a_lo else quietest(src, max(W[r0]["s"] - 0.1, lo), W[r0]["s"] + 0.03, W[r0]["s"])
                b = quietest(src, b_lo, b_hi, W[r1]["e"] + tail) if b_hi > b_lo else quietest(src, W[r1]["e"] - 0.1, min(W[r1]["e"] + 0.04, hi), W[r1]["e"])
            else:
                a = max(a_lo, W[r0]["s"] - lead) if a_hi > a_lo else W[r0]["s"] - 0.02
                b = min(b_hi, W[r1]["e"] + tail) if b_hi > b_lo else max(W[r1]["e"], next_s - 0.04)
            if n_run == len(split) - 1 and part.get("tail"):
                # a part may ring out longer (applause, a laugh): "tail": seconds after its last word
                b = min(next_s - 0.04, W[r1]["e"] + float(part["tail"]), hi)
            # a splice inside a word (the closure of a stop: "note|book"): "inAt"/"outAt" anchor the part's
            # first or last cut to a word, snapped to the quietest 10 ms within 15 ms
            if n_run == 0 and part.get("inAt"):
                t = word_ref(part["inAt"], W)
                a = quietest(src, t - 0.015, t + 0.015, t) if check_audio else t
            if n_run == len(split) - 1 and part.get("outAt"):
                t = word_ref(part["outAt"], W)
                b = quietest(src, t - 0.015, t + 0.015, t) if check_audio else t
            segs.append({"a": round(max(a, lo), 3), "b": round(min(b, hi), 3), "w": [r0, r1]})
    return segs


def untimed(W, k):
    """True where the transcript gives word k no length of its own: its end at its start, or its start shared with
    a word beside it, the instant at which transcribe.py stacks the words it could not place."""
    s = W[k]["s"]
    return W[k]["e"] - s < 0.01 or any(0 <= n < len(W) and abs(W[n]["s"] - s) < 1e-6 for n in (k - 1, k + 1))


def untimed_edges(segs, W):
    """A note for each piece that starts or ends on a word the transcript gives no length, naming the words stacked
    with it."""
    notes = []
    for s in segs:
        for k, edge in ((s["w"][0], "starts"), (s["w"][1], "ends"))[:1 if s["w"][0] == s["w"][1] else 2]:
            if not untimed(W, k):
                continue
            i, j = k, k
            while i > 0 and untimed(W, i - 1) and abs(W[i - 1]["s"] - W[k]["s"]) < 1e-6:
                i -= 1
            while j + 1 < len(W) and untimed(W, j + 1) and abs(W[j + 1]["s"] - W[k]["s"]) < 1e-6:
                j += 1
            notes.append(f"the piece #{s['w'][0]} to #{s['w'][1]} {edge} on #{k} '{W[k]['w']}': the transcript gives "
                         f"\"{' '.join(W[n]['w'] for n in range(i, j + 1))}\" (#{i} to #{j}) no length at {W[k]['s']:.2f} s, "
                         "so where they are said is unknown and the cut may clip them; time them again from the recording "
                         "or end the piece on a word that has a length")
    return notes


def cut_settings(plan, max_pause=None, lead=None, tail=None):
    """resolve()'s settings for a plan, each the plan's own value, else the flag's, else its profile's
    (cutroom/profiles.py). Raises profiles.ProfileError for a profile that does not exist."""
    settings = profiles.resolve(plan)
    profile = settings["profile"]

    def setting(key, flag):
        if key in plan:
            return plan[key]
        return flag if flag is not None else settings[key]

    pauses = profiles.value(profile, "pauses")
    own = "maxPause" in plan or max_pause is not None or not pauses
    return {"max_pause": setting("maxPause", max_pause) if own else pauses["after"],
            "early": None if own or pauses["first8"] == pauses["after"] else (profiles.FIRST, pauses["first8"]),
            "lead": setting("lead", lead), "tail": setting("tail", tail), "min_run": settings["minRun"],
            "head": (profiles.value(profile, "opening") or {}).get("headSearch", 0.45),
            "end": (profiles.value(profile, "ending") or {}).get("afterWord", 0.6)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--words")
    ap.add_argument("--max-pause", type=float, help="cut pauses longer than this (s); default: the profile's")
    ap.add_argument("--lead", type=float, help="seconds a part starts before its first word; default: the profile's")
    ap.add_argument("--tail", type=float, help="seconds a part ends after its last word; default: the profile's")
    ap.add_argument("--cut-fillers", action="store_true", help="also cut um/uh (full edits; plan \"cutFillers\": true)")
    ap.add_argument("--slots", action="store_true", help="print where a cutaway may go: the joins and still stretches "
                    "the code finds, each with its sentence (cutroom/broll.py)")
    args = ap.parse_args()

    plan_path = Path(args.plan)
    plan = read_plan(plan_path)
    try:
        settings = cut_settings(plan, args.max_pause, args.lead, args.tail)
    except profiles.ProfileError as e:
        print(e, file=sys.stderr)
        raise SystemExit(2) from None
    # The project's folder: DIR of a clip's DIR/clips/ID/plan.json, where `cutroom marks` writes marks.json and
    # project.json keeps a recording's face box.
    project = plan_path.resolve().parent.parent.parent
    # The game part of split from the plan's own rectangle of the recording (cutroom/layouts.py).
    for fmt, lay in (plan.get("layout") or {}).items():
        if lay.get("gameIn") is None:
            continue
        from cutroom import brief, layouts

        video = plan["source"].get("video") or str(takes.picture(plan))
        source, box = brief.probe(video)[:2], layouts.face_box(video, project)
        face_on = lay.get("faceOn") or (profiles.value(plan.get("profile") or "calm", "layout") or {}).get("faceOn") or "top"
        try:
            if box:
                layouts.split_parts(fmt, source, box, face_on, game_in=lay["gameIn"])
            else:   # render.py stops on a split with no face box
                layouts.inside(lay["gameIn"], source, fmt)
        except layouts.LayoutError as e:
            print(e, file=sys.stderr)
            raise SystemExit(2) from None

    fixes = {int(k): v for k, v in plan.get("captions", {}).get("fixes", {}).items()}
    drop = set(plan.get("captions", {}).get("drop", []))

    def text(i, j):
        return " ".join(fixes.get(k, W[k]["w"]) for k in range(i, j + 1) if k not in drop and fixes.get(k, W[k]["w"]))

    if plan.get("spine") == "music":
        # A track's clock is its beats: the edit is one part of them and no word plays (cutroom/make.py).
        W = []
        try:
            segs = make.track_segments(plan, plan_path.parent)
        except make.MakeError as e:
            print(e, file=sys.stderr)
            raise SystemExit(2) from None
    else:
        words_path = Path(args.words or spine_words(plan)).expanduser()
        if not words_path.is_absolute():
            for base in [plan_path.parent, plan_path.parent.parent.parent, Path.cwd(), Path(__file__).resolve().parent.parent]:
                if (base / words_path).exists():
                    words_path = base / words_path
                    break
        W = json.loads(words_path.read_text())["words"]
        laid = takes.of(plan)
        src = None if laid else AudioSrc(spine_sound(plan, words_path))
        wdata = json.loads(words_path.read_text())
        cut_fillers = args.cut_fillers or plan.get("cutFillers", False)
        cuts = set(plan.get("cut", []))
        if cut_fillers:
            cuts |= {w["i"] for w in W if re.sub(r"[^a-z]", "", w["w"].lower()) in FILLER_WORDS}
        try:   # a plan cut from takes: each part inside one take, its cut points found in that take's sound
            within = [(takes.sound(t), t["at"], t["at"] + t["duration"]) for t in takes.parts(plan["edit"], W, laid)] \
                if laid else None
        except takes.TakeError as e:
            print(e, file=sys.stderr)
            raise SystemExit(2) from None
        segs = resolve(plan["edit"], W, src, cuts, fillers=wdata.get("fillers", []) if cut_fillers else (),
                       holds={int(k): float(v) for k, v in plan.get("holds", {}).items()}, within=within, **settings)
        if laid:
            takes.resolved(segs, W, laid)
    plan["segments"] = segs
    added, notes = pace.fill(plan, W, project, music.laid(plan, plan_path.parent))
    plan_path.write_text(json.dumps(plan, indent=2, ensure_ascii=False))

    t = 0.0
    files = {s["file"] for s in segs if s.get("file")}
    width = max((len(Path(f).name) for f in files), default=0)
    print(f"{'edit':>7}  {'source':>17}  {'dur':>5}  " + (f"{'take':<{width}}  {'in the take':>13}  " if files else "") + "text")
    for s in segs:
        d = s["b"] - s["a"]
        take = f"{Path(s['file']).name:<{width}}  {s['in']:6.2f}-{s['in'] + d:6.2f}  " if s.get("file") else ""
        print(f"{t:7.2f}  {s['a']:8.2f}-{s['b']:8.2f}  {d:5.2f}  {take}{text(*s['w'])}")
        t += d
    heads = [W[s["w"][0]]["w"] for s in segs if s["w"][0] <= s["w"][1]]
    weak = [h for h in heads[:1] if re.sub(r"\W", "", h).lower() in {"so", "and", "but", "or", "because", "like", "um", "uh"}]
    print(f"\n{len(segs)} segments, {t:.1f}s" + (f"  (opens on '{weak[0]}': consider starting one word later)" if weak else ""))
    for z in added:
        print(f"pace: {pace.describe(z, W)}")
    # The layer's leaving and each overlay over the whole frame, on a cut near it as render.py draws them.
    ptl = pace.Timeline(plan, W, music.laid(plan, plan_path.parent))
    fps = camera.clip_fps(plan)
    formats = plan.get("formats") or ["9x16"]
    for fmt in formats:
        fplan = profiles.resolve({**plan, **plan.get("overrides", {}).get(fmt, {})})
        hook = layer_props({k: v for k, v in (fplan.get("layer") or {}).items() if k in ("text", "hold", "to")}, ptl)
        drawn = {"hook": hook and {"to": ptl.ref(hook.get("to"))},
                 "overlays": [{"type": o.get("type"), "from": ptl.ref(o.get("from")), "to": ptl.ref(o.get("to"))}
                              for o in fplan.get("overlays", []) if fmt in o.get("formats", [fmt])]}
        for what, was, now in pace.on_cuts(plan, drawn, [round(c * fps) / fps for c in ptl.cuts]):
            print(f"on a cut: {what} at {now:.2f} s, not {was:.2f} s" + (f" ({fmt})" if len(formats) > 1 else ""))
    for note in notes + (untimed_edges(segs, W) if W else []):
        print(f"  ! {note}")
    profile = plan.get("profile") or "calm"
    if plan.get("end") and (profiles.value(profile, "ending") or {}).get("endCard") is False:
        print(f"  ! the plan's end card plays, though `{profile}` ends with none; \"end\": null leaves it out")
    for warning in (music.refused(plan), music.over_budget(plan, t)):   # the bed's licence, the effects' budget
        if warning:
            print(f"  ! {warning}")
    # The cutaways against the profile's broll row (cutroom/broll.py).
    bed = music.laid(plan, plan_path.parent)
    share = broll.summary(plan, W, bed)
    if share:
        print(share)
    broken = broll.check(plan, W, plan_path.parent, bed)
    if not make.has_camera(plan):   # a make plan: its length, its caption pages, its silences, a track's ending
        broken += make.checks(plan, W, bed, src.path if plan.get("spine") == "voice" else None)
        if (profiles.value(profile, "bed") or {}).get("music") and not (plan.get("music") or {}).get("file"):
            print(f"bed: none. The plan names no bed, so the video carries the voice alone (`{profile}`: "
                  f"{profiles.words(profile, 'bed')}) and its post names a sound to add in the app")
    for warning in broken:
        print(f"  ! {warning}")
    if args.slots:
        found, slot_notes = broll.slots(plan, W, plan_path.parent, bed)
        print(f"\nslots: {len(found)} found by the code; mark beside them the words a camera could film")
        for slot in found:
            print(f"  {broll.describe(slot)}")
        for note in slot_notes:
            print(f"  {note}")
    if plan.get("broll") and not broll.rules(plan):
        print("  ! the plan's broll is drawn under a profile; this plan names none, so it is not drawn or checked")
    if broken:
        raise SystemExit(4)


if __name__ == "__main__":
    main()
