"""The pace rule (DESIGN.md 4.3 item 6, with the punch-in of DESIGN-2.md section 10 item 3).

It reads the plan's segments, layout spans, overlays and zooms, lists the times the picture changes and fills every
still stretch longer than the profile's `pace` row allows with a punch-in of the row's `punchIn`, cropped from the
source as every zoom is (cutroom/reframe.py). For `talk` a stretch that starts in the first 8 s of the edit may run
3 s and a later one 6 s; the punch-in is 1.15.

- **What counts as a change:** each cut; each layout span whose mode differs from the one before; an overlay coming
  in and going; a hand-written punch-in and its release; a cutaway coming in and going (cutroom/broll.py); the end
  card. A push eases in over seconds and changes no single frame, so it does not count. Nor does the layer leaving,
  since in `strip` it stays for the whole clip. The stretch under a cutaway is its own moving picture: no punch-in is
  laid under it, so a cutaway placed in a long stretch fills the gap a punch-in would.
- **On a cut:** under every profile but `calm` the layer's leaving and the coming and going of an overlay drawn over
  the whole frame (`COVERS`) land on a cut of the edit that falls within half a second of them, the reach in which a
  caption page ends on a cut (the `captionTiming` row's `cut`), since two changes of picture a few frames apart read
  as a flicker. A caption zone that starts or ends with such an overlay moves with it. render.py draws the times
  on_cuts() gives, `cutroom plan` prints each one it moves and the list of changes reads them.
- **Where a punch-in lands:** on the latest move of the speaker's head or hands that keeps the stretch within the
  limit, since a cut on the start of a motion goes unseen (Smith and Henderson, 2008; DESIGN-2.md 5.3); where the
  speaker is still, on the latest stressed word that does (an emphasised word, `captions.emph`, or one said 3 dB or
  more above the words around it); else on the latest word that does, else at the limit itself. This is the
  profile's `picture` row (`punchOn`: `move`); a profile whose row says `word` lands it on the latest sentence start
  or emphasised word instead. Each piece it leaves runs at least the cut report's `shortest` (1.2 s). Where the rest
  of the stretch is still too long after a punch-in, the rule releases it on a later moment chosen the same way and
  punches in again on the one after. A punch-in ends at the end of its stretch, at the latest, so two never stack.
- **A move** is read from the recording: each piece's picture at 10 frames a second, 960 px wide, the speaker's
  face found in each frame by YuNet and the picture's change from frame to frame measured around it, from half a
  face above it to three and a half below and two and a half to each side, where the hands are. A move starts where
  that change rises through its median over the piece after a quarter second under it and goes on rising, within
  half a second, by half the median and MOVE_FLOOR grey levels at least.
- **`stream`:** the game moves by itself, so its row holds no stretch. It takes one punch-in on the face at the
  reaction: the strongest mark of the project's `marks.json` (`cutroom marks`) that plays in the edit 1.2 s or more
  from the clip's start and end. It lands on the mark's `peak`, the start of its loudest second, where the mark has
  one that plays so, else on its `from`: a loud mark is a run of loud seconds, which can start seconds before the
  scream. It ends where the mark ends (its `to`, as the edit plays it) where that falls 1.2 s or more after it and
  before the next cut, else at the next cut. reframe.py draws a punch-in on the face part of `split` and never on the
  game.

A plan with no camera, whose spine is a narration or a track (cutroom/make.py), gets no punch-in: there is nothing to
crop. Its cutaways are its changes of picture.

Every zoom it writes is marked `"auto": true`. A run first takes away the zooms an earlier run wrote, then writes
them again from the plan as it stands, so a hand-written zoom is never touched and a second run on the same plan
changes nothing.

It runs inside `cutroom plan` (cutroom/edl.py), right after the edit is resolved to cut points. The segments it reads
exist from then on. Every re-cut runs it again, so the punch-ins move with the cut. It writes them into plan.json,
where the session reads them beside the edit before anything renders. A session that wants a punch-in elsewhere
writes its own zoom, which the rule counts as a change and leaves alone.
"""
import json
import re
import subprocess
from pathlib import Path

import numpy as np

from cutroom import broll, profiles, takes
from cutroom.music import is_beat

SENTENCE_END = re.compile(r"[.!?][\"')\]”’]?$")

MOVE_FPS = 10        # frames a second the speaker's motion is read at
MOVE_WIDTH = 960     # px: the picture's width for reading it, where a lecture hall's speaker has a face of about 28 px
MOVE_FLOOR = 1.5     # grey levels: the least rise of the change around the speaker that is a move
MOVE_STILL = 0.25    # s under the threshold before a move starts
STRESS_DB = 3.0      # a word said this far above the median of the words within STRESS_AROUND s of it is stressed
STRESS_AROUND = 2.0


class Timeline:
    """The edit's clock: where each segment starts in edit seconds and where each word plays."""

    def __init__(self, plan, W, bed=None):
        self.W = W
        self.bed = bed  # the plan's music as laid (cutroom/music.py), whose beats "b16" reads
        segs = plan["segments"]
        cut = set(plan.get("cut", []))
        self.off = [0.0]
        for s in segs:
            self.off.append(self.off[-1] + s["b"] - s["a"])
        self.duration = self.off[-1]
        self.cuts = self.off[1:-1]
        # Every word that plays, in playing order: (edit seconds, index, which time it plays: 1, 2, ...).
        seen, self.plays = {}, []
        for k, s in enumerate(segs):
            for i in range(s["w"][0], s["w"][1] + 1):
                if i in cut or W[i]["s"] < s["a"] - 1e-3:
                    continue
                seen[i] = seen.get(i, 0) + 1
                self.plays.append((self.off[k] + W[i]["s"] - s["a"], i, seen[i]))
        self.segs = segs

    def source_to_edit(self, t):
        """Every edit second at which source second `t` plays (a cold open plays some twice)."""
        return [self.off[k] + t - s["a"] for k, s in enumerate(self.segs) if s["a"] <= t <= s["b"]]

    def ref(self, r):
        """A time reference of a plan (references/plan.md) in edit seconds; None where it points at cut material."""
        if r is None:
            return None
        if isinstance(r, (int, float)):
            return float(r)
        r = str(r).strip()
        m = re.fullmatch(r"end([+-][\d.]+)?", r)
        if m:
            return self.duration + float(m[1] or 0)
        if is_beat(r):
            return self.bed.at(r) if self.bed else None
        m = re.fullmatch(r"#(\d+)(\.e)?(@(?:-?\d+|last))?([+-][\d.]+)?", r)
        if not m:
            return float(r)
        i = int(m[1])
        t = self.W[i]["e" if m[2] else "s"]
        hits = [self.off[k] + min(max(t - s["a"], 0), s["b"] - s["a"])
                for k, s in enumerate(self.segs) if s["a"] - 1e-3 <= t <= s["b"] + 1e-3]
        if not hits:
            return None
        occ = m[3]
        n = 1 if not occ else (-1 if occ == "@last" else int(occ[1:]))
        return (hits[n - 1 if n > 0 else n] if abs(n) <= len(hits) else hits[-1]) + float(m[4] or 0)


def word_ref(i, n):
    """The reference of the n-th time word i plays."""
    return f"#{i}" if n == 1 else f"#{i}@{n}"


# The overlays drawn over the whole frame (renderer/src): a Takeover's dark ground, a Shot's footage and a RouteMap's
# map. on_cuts() lands their coming in and going on a cut near them.
COVERS = ("Takeover", "Shot", "RouteMap")


def on_cuts(plan, drawn, cuts):
    """The layer's leaving and each overlay of COVERS coming in and going, moved onto the nearest of `cuts` that falls
    within the profile's `captionTiming.cut` of it; a caption zone that starts or ends with such an overlay moves with
    it. An overlay that would then show for no time stays as it is. `cuts` are edit seconds: render.py gives each as
    the first frame of its piece, so an overlay that goes on a cut draws its last frame on the frame before it. `drawn`
    holds the times in edit seconds as render.py draws them (`hook`, `overlays` and `captions.zones`) and is moved in
    place. Under `calm`, whose captions have no such row, nothing moves. Returns [(what, was, now)] for each time it
    moves."""
    reach = (profiles.value(plan.get("profile") or "calm", "captionTiming") or {}).get("cut")
    moved = []
    if not reach:
        return moved

    def on_cut(t):
        near = [c for c in cuts if abs(c - t) <= reach]
        return round(min(near, key=lambda c: (abs(c - t), c)), 3) if near else t

    to = (drawn.get("hook") or {}).get("to")
    if to is not None and on_cut(to) != to:
        moved.append(("the layer leaves", to, on_cut(to)))
        drawn["hook"]["to"] = on_cut(to)
    zones = (drawn.get("captions") or {}).get("zones") or []
    for o in drawn.get("overlays") or []:
        if o.get("type") not in COVERS or o.get("from") is None or o.get("to") is None:
            continue
        now = {"from": on_cut(o["from"]), "to": on_cut(o["to"])}
        if now["from"] >= now["to"]:
            continue
        for key, verb in (("from", "comes in"), ("to", "goes")):
            if now[key] == o[key]:
                continue
            moved.append((f"the {o['type']} {verb}", o[key], now[key]))
            for z in zones:
                if isinstance(z.get(key), (int, float)) and abs(z[key] - o[key]) < 1e-3:
                    z[key] = now[key]
            o[key] = now[key]
    return moved


def changes(plan, tl, fmt):
    """Edit seconds at which the plan changes the picture of one format, in order, without the first frame and the
    last."""
    fplan = profiles.resolve({**plan, **plan.get("overrides", {}).get(fmt, {})})
    out = list(tl.cuts)
    spans = [{**s, "from": tl.ref(s.get("from")), "to": tl.ref(s.get("to"))}
             for s in fplan.get("layout", {}).get(fmt, {}).get("spans", [])]
    spans = [s for s in spans if s["from"] is not None and s["to"] is not None]
    for k, s in enumerate(spans):
        if not (k and spans[k - 1]["mode"] == s["mode"] and abs(spans[k - 1]["to"] - s["from"]) < 0.05):
            out.append(s["from"])
        if not (k + 1 < len(spans) and abs(spans[k + 1]["from"] - s["to"]) < 0.05):
            out.append(s["to"])
    overlays = [{"type": o.get("type"), "from": tl.ref(o.get("from")), "to": tl.ref(o.get("to"))}
                for o in fplan.get("overlays", []) if fmt in o.get("formats", [fmt])]
    on_cuts(plan, {"overlays": overlays}, tl.cuts)   # each where render.py draws it
    for o in overlays:
        out += [o["from"], o["to"]]
    for z in fplan.get("camera", {}).get("zooms", []):
        if z.get("kind", "punch") == "punch":
            out += [tl.ref(z.get("t")), tl.ref(z.get("until"))]
    out.append(tl.ref((fplan.get("end") or {}).get("from")))
    out += [t for span in broll.spans(plan, tl) for t in span]
    return sorted({round(t, 3) for t in out if t is not None and 0.05 < t < tl.duration - 0.05})


def anchors(plan, tl):
    """[(edit seconds, reference, kind)] of every word that plays, kind 2 for a sentence start or an emphasised word
    and 1 for any other."""
    emph = {int(k) for k in (plan.get("captions") or {}).get("emph", {})}
    W = tl.W
    return [(t, word_ref(i, n), 2 if i in emph or i == 0 or SENTENCE_END.search(W[i - 1]["w"]) else 1)
            for t, i, n in tl.plays]


def motion(video, a, b):
    """(times in source seconds, the change around the speaker from each frame to the one before, in grey levels)
    over [a, b] of the recording, at MOVE_FPS: the mean absolute difference of the picture in a box around the face
    YuNet finds in each frame, from half a face above it to three and a half below and two and a half to each side.
    The face nearest the one before is the speaker's; a frame with none keeps the last box."""
    import cv2

    from cutroom.report_opening import YUNET

    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                       "stream=width,height", "-of", "json", str(video)],
                                      capture_output=True, text=True, check=True).stdout)["streams"][0]
    w = MOVE_WIDTH
    h = int(round(probe["height"] * w / probe["width"] / 2)) * 2
    raw = subprocess.run(["ffmpeg", "-v", "error", "-hwaccel", "videotoolbox", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}",
                          "-i", str(video), "-vf", f"fps={MOVE_FPS},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt",
                          "bgr24", "-"], capture_output=True, check=True).stdout
    frames = np.frombuffer(raw, np.uint8)[:len(raw) // (w * h * 3) * w * h * 3].reshape(-1, h, w, 3)
    cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
    det = cv2.FaceDetectorYN.create(str(YUNET), "", (w, h), 0.6, 0.3, 50)
    face, change, prev = None, [], None
    for img in frames:
        _, found = det.detect(img)
        found = [] if found is None else [f[:4] for f in found]
        if found:
            face = (max(found, key=lambda f: f[2]) if face is None else
                    min(found, key=lambda f: np.hypot(f[0] - face[0], f[1] - face[1])))
        grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.int16)
        if prev is not None:
            if face is None:
                change.append(float(np.abs(grey - prev).mean()))
            else:
                fx, fy, fw, fh = face
                x0, x1 = int(max(fx + fw / 2 - 2.5 * fw, 0)), int(min(fx + fw / 2 + 2.5 * fw, w))
                y0, y1 = int(max(fy - 0.5 * fw, 0)), int(min(fy + fh + 3.5 * fw, h))
                change.append(float(np.abs(grey[y0:y1, x0:x1] - prev[y0:y1, x0:x1]).mean()))
        prev = grey
    return a + np.arange(1, len(frames)) / MOVE_FPS, np.array(change)


def move_starts(times, change):
    """The times a move starts: the change rises through its median after MOVE_STILL s under it and goes on rising,
    within half a second, by half the median and MOVE_FLOOR at least above where it lay."""
    if len(change) < 3:
        return []
    median = float(np.median(change))
    still, ahead = int(round(MOVE_STILL * MOVE_FPS)), int(round(0.5 * MOVE_FPS))
    rise = max(0.5 * median, MOVE_FLOOR)
    return [float(times[k]) for k in range(still, len(change))
            if change[k] >= median and (change[k - still:k] < median).all()
            and change[k:k + ahead].max() - change[k - still:k].min() >= rise]


def moves(plan, tl):
    """[(edit seconds, reference, 3)] of every move of the speaker the edit plays, each piece read from its own file (a
    take's, cutroom/takes.py); none where a recording is not on this Mac."""
    if plan.get("spine", "source") != "source":
        return []
    pieces = [takes.piece(plan, s) for s in tl.segs]
    if not all(video.is_file() for video, _ in pieces):
        return []
    out = []
    for k, (s, (video, t0)) in enumerate(zip(tl.segs, pieces)):
        try:
            times, change = motion(video, t0, t0 + s["b"] - s["a"])
        except (subprocess.CalledProcessError, ValueError):
            continue
        out += [(tl.off[k] + t - t0, round(tl.off[k] + t - t0, 2), 3) for t in move_starts(times, change)]
    return out


def stressed(plan, tl):
    """The indices of the words said with stress: the plan's emphasised words and each word whose loudest 20 ms
    stands STRESS_DB or more above the median of the words played within STRESS_AROUND s of it."""
    emph = {int(k) for k in (plan.get("captions") or {}).get("emph", {})}
    if plan.get("spine", "source") != "source":
        return emph
    try:
        peaks = []
        for k, s in enumerate(tl.segs):
            x = takes.sound_of(plan, s).pcm(s["a"], s["b"] - s["a"])
            hop = 320   # 20 ms at 16 kHz
            db = 20 * np.log10(np.sqrt((x[:len(x) // hop * hop].reshape(-1, hop) ** 2).mean(axis=1)) + 1e-9)
            for t, i, _ in tl.plays:
                if tl.off[k] - 1e-6 <= t < tl.off[k + 1] - 1e-6:
                    a = int((tl.W[i]["s"] - s["a"]) * 50)
                    b = max(int(np.ceil((tl.W[i]["e"] - s["a"]) * 50)), a + 1)
                    if 0 <= a < len(db):
                        peaks.append((t, i, float(db[a:b].max())))
    except (OSError, KeyError, subprocess.CalledProcessError):
        return emph
    out = set(emph)
    for t, i, p in peaks:
        near = [q for u, _, q in peaks if abs(u - t) <= STRESS_AROUND]
        if p - float(np.median(near)) >= STRESS_DB:
            out.add(i)
    return out


def moments(plan, tl):
    """[(edit seconds, reference, kind)] where a punch-in may land under `punchOn`: `move`: each move of the speaker
    (kind 3), each stressed word (kind 2) and every other word (kind 1); `word`: anchors()."""
    pic = profiles.value(plan.get("profile") or "calm", "picture") or {}
    if pic.get("punchOn") != "move":
        return anchors(plan, tl)
    stress = stressed(plan, tl)
    return [(t, word_ref(i, n), 2 if i in stress else 1) for t, i, n in tl.plays] + moves(plan, tl)


def fill_gaps(changes_, words, duration, row, apart, covered=()):
    """The punch-ins that keep every still stretch within the row's limits: [{"at": (t, ref), "until": (t, ref)}],
    with the stretches no punch-in can split. Each lands on the latest moment of the highest kind that keeps the
    stretch within its limit (moments()). A stretch under one of the `covered` spans, the cutaways, is left alone."""
    added, unfilled = [], []
    marks = [0.0, *changes_, duration]
    for a, b in zip(marks, marks[1:]):
        if any(c0 - 1e-3 <= a and b <= c1 + 1e-3 for c0, c1 in covered):
            continue
        t, punched = a, False
        while True:
            limit = row["first8"] if t < profiles.FIRST else row["after"]
            if b - t <= limit + 1e-6:
                break
            lo, hi = t + apart, min(t + limit, b - apart)
            fits = [w for w in words if lo - 1e-6 <= w[0] <= hi + 1e-6]
            pick = next((max(k, key=lambda w: w[0]) for k in ([w for w in fits if w[2] == kind] for kind in (3, 2))
                         if k), None) or max(fits, key=lambda w: w[0], default=None)
            if pick is None:
                if hi < lo:
                    unfilled.append((round(t, 2), round(b, 2)))
                    break
                pick = (hi, round(hi, 2), 0)
            if punched:
                added[-1]["until"] = pick[:2]
            else:
                added.append({"at": pick[:2], "end": (b, None)})
            punched, t = not punched, pick[0]
    return added, unfilled


def fill(plan, W, folder=None, bed=None):
    """Take away the punch-ins an earlier run wrote, then write those the profile's pace row asks for into
    plan["camera"]["zooms"]. Returns (the zooms written, notes for the person). `folder` is the project's folder,
    where `cutroom marks` writes marks.json; `bed` the plan's music as laid, for beat anchors."""
    row = profiles.value(plan.get("profile") or "calm", "pace") or {}
    cam = plan.get("camera") or {}
    own = [z for z in cam.get("zooms", []) if not z.get("auto")]
    if "zooms" in cam:
        cam["zooms"] = own
    if not row.get("punchIn") or plan.get("spine", "source") != "source":
        return [], []   # a plan with no camera (cutroom/make.py) changes its picture with its cutaways
    tl = Timeline(plan, W, bed)
    apart = (profiles.value(plan.get("profile") or "calm", "cutReport") or profiles.CUT_REPORT)["shortest"]
    made, notes = [], []
    if row.get("first8") is not None:
        words = moments(plan, tl)
        covered = broll.spans(plan, tl)
        for fmt in plan.get("formats", ["9x16"]):
            planned = changes({**plan, "camera": {**cam, "zooms": own + made}}, tl, fmt)
            added, unfilled = fill_gaps(planned, words, tl.duration, row, apart, covered)
            for g in added:
                z = {"t": g["at"][1], "z": row["punchIn"], "kind": "punch", "auto": True}
                # A punch-in ends at its stretch's end; where that is a cut or the clip's end it ends there by itself.
                end = g.get("until") or g["end"]
                if "until" in g or not any(abs(end[0] - c) < 1e-3 for c in [*tl.cuts, tl.duration]):
                    z["until"] = end[1] if end[1] is not None else round(end[0], 2)
                made.append(z)
            notes += [f"{fmt}: the still stretch from {a:.2f} to {b:.2f} s has no room for a punch-in {apart:g} s "
                      f"from each end" for a, b in unfilled]
    if row.get("punchIns"):
        found = reaction(plan, tl, folder, apart)
        if found is None:
            notes.append("no mark of `cutroom marks` plays in this edit, so the reaction has no punch-in")
        else:
            at, end = found
            z = {"t": round(at, 2), "z": row["punchIn"], "kind": "punch", "auto": True}
            if end is not None:
                z["until"] = round(end, 2)
            made.append(z)
    if made:
        made.sort(key=lambda z: tl.ref(z["t"]))
        plan["camera"] = {**cam, "zooms": own + made}
    return made, notes


def reaction(plan, tl, folder, apart):
    """(edit seconds of the reaction, edit seconds its punch-in ends or None), from the strongest mark in the project's
    marks.json that plays in the edit `apart` or more from its start and its end: on the mark's `peak` where it has one
    that plays so, else on its `from`. It ends at the mark's `to` as the edit plays it, where that is `apart` or more
    after it and before the next cut; else None: the next cut ends it. None where no mark plays."""
    path = Path(folder) / "marks.json" if folder else None
    if not path or not path.is_file():
        return None
    for m in sorted(json.loads(path.read_text()).get("marks", []), key=lambda m: -m.get("strength", 0)):
        for src in [float(m[k]) for k in ("peak", "from") if m.get(k) is not None]:
            for t in sorted(tl.source_to_edit(src)):
                if apart <= t <= tl.duration - apart:
                    end = t + float(m["to"]) - src
                    cut = min(c for c in tl.off[1:] if c > t + 1e-6)
                    return t, (end if t + apart - 1e-6 <= end < cut - 1e-3 else None)
    return None


def describe(z, W):
    """A zoom the rule wrote, in words: where it lands and where it ends."""
    def at(ref):
        m = re.match(r"#(\d+)", str(ref))
        return f"{ref} (\"{W[int(m[1])]['w']}\")" if m else f"{ref} s"
    return f"a punch-in of {z['z']:g} at {at(z['t'])}" + (f" until {at(z['until'])}" if "until" in z else "")
