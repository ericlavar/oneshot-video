"""The opening report: the ten lines of DESIGN.md 4.4, measured on a rendered clip.

  python -m cutroom.report_opening CLIP_DIR [--format 9x16] [--video FILE] [--judge PROFILE] [--out FILE]

The times come from the clip's plan, its props (the plan resolved to edit seconds, as the
renderer drew it) and its camera file. Each is checked on the rendered file: changes of
picture with ffmpeg's scene score, the sound with its silence filter, the first frame with
YuNet and the layer's card as drawn. Loudness is a line of the cut report. The report is
written to renders/<id>-<format>.attention.json beside the clip, or to --out.

A plan that names no profile is read under `calm`: every line is measured and shown as a
value. With --judge PROFILE, or a plan that names one, each line passes or warns against
that profile's numbers in cutroom/profiles.py. The exit code is 4 when a judged line warns.

This module also holds what both reports share (reading a clip, ffmpeg, the caption pages
as the renderer lays them out); cutroom.report_cut imports it.
"""
import argparse, json, re, subprocess, sys, tempfile
from functools import cached_property
from pathlib import Path

import numpy as np

from cutroom import profiles

ROOT = Path(__file__).resolve().parent.parent
RENDERER_SRC = ROOT / "renderer" / "src"
YUNET = ROOT / "models" / "face_detection_yunet_2023mar.onnx"
SIZES = {"9x16": (1080, 1920), "16x9": (1920, 1080), "1x1": (1080, 1080), "4x5": (1080, 1350)}

# The numbers each profile judges against are the `openingReport` rows of cutroom/profiles.py. A
# profile with none (calm) is measured with `attention`'s and not judged.
THRESHOLDS = profiles.thresholds("opening")

# A frame whose ffmpeg scene score reaches this is a change of picture. On the four lecture
# clips it was tuned on, no frame away from a planned change or a camera jump scores 0.05. Cuts score 0.06 to
# 0.73; the few under 0.1 change only the small speaker shot under a stage panel.
CHANGE_SCORE = 0.1
# A one-frame move of the camera's crop by this share of its width is a jump, not a follow.
CAMERA_JUMP = 0.05

LEVELS = ("pass", "warn", "value", "n/a")


# ---------------------------------------------------------------- running tools

def run(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, check=True, **kw)


def ffmpeg_stderr(cmd):
    """ffmpeg's log, where its measuring filters print."""
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True).stderr


def read_audio(path, sr=48000):
    """The file's sound as mono float32 at `sr`."""
    raw = run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]).stdout
    return np.frombuffer(raw, np.float32)


def read_frame(path, t, size=None):
    """One frame (BGR, uint8) at `t` seconds, optionally scaled to `size` (w, h)."""
    vf = ["-vf", f"scale={size[0]}:{size[1]}"] if size else []
    probe = json.loads(run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                            "-of", "json", path]).stdout)["streams"][0]
    w, h = size or (probe["width"], probe["height"])
    raw = run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1", *vf,
               "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]).stdout
    return np.frombuffer(raw, np.uint8)[:w * h * 3].reshape(h, w, 3)


def ts_object(path, name):
    """The data in `export const NAME ... = {...};` of a TypeScript file, so the reports read
    the renderer's own presets and palettes instead of a copy of them."""
    src = Path(path).read_text()
    start = src.index(f"export const {name}")
    body = src[src.index("= {", start) + 2: src.index("\n};", start) + 2]
    body = re.sub(r"//[^\n]*", "", body)
    body = re.sub(r"([{,]\s*)([A-Za-z_]\w*)\s*:", r'\1"\2":', body)
    body = re.sub(r",(\s*[}\]])", r"\1", body)
    return json.loads(body)


def find_path(p, *bases):
    """A plan path may be absolute, or relative to the clip, its project, the working directory or the repository."""
    p = Path(p).expanduser()
    if p.is_absolute():
        return p
    for b in [*bases, Path.cwd(), ROOT]:
        if (Path(b) / p).exists():
            return Path(b) / p
    return p


# ---------------------------------------------------------------- one rendered clip

class Clip:
    """What both reports read about one rendered format of a clip."""

    def __init__(self, clip_dir, fmt="9x16", video=None):
        self.dir = Path(clip_dir).expanduser().resolve()
        self.plan = json.loads((self.dir / "plan.json").read_text())
        self.id = self.plan["id"]
        self.fmt = fmt
        self.W, self.H = SIZES[fmt]
        self.video = Path(video).expanduser() if video else self.dir / "renders" / f"{self.id}-{fmt}.mp4"
        self.props = json.loads((self.dir / f"props-{fmt}.json").read_text())
        # A plan with no camera (cutroom/make.py: its picture is its cutaways) has no plate and no camera file; every
        # line about the camera reads n/a or measures the cutaways in its place.
        cam = self.dir / f"plate-{fmt}.camera.json"
        self.camera = json.loads(cam.read_text()) if cam.exists() or self.props.get("plate") else None
        self.fps = float(self.camera["fps"]) if self.camera else float(self.props["fps"])
        segs = self.plan["segments"]
        # Where each piece of sound starts on the edit timeline (the voice is joined from them).
        self.seg_off = np.concatenate([[0.0], np.cumsum([s["b"] - s["a"] for s in segs])])
        self.duration = float(self.seg_off[-1])

    @cached_property
    def words(self):
        """The words the plan's times are anchored to: the recording's transcript, a narration's voice.words.json;
        none for a track."""
        from cutroom.voice import spine_words

        if self.plan.get("spine") == "music":
            return []
        path = find_path(spine_words(self.plan), self.dir, self.dir.parent.parent)
        return json.loads(path.read_text())["words"]

    @cached_property
    def spoken(self):
        """Every word the edit plays, in playing order, with its times in edit seconds.
        `w` is the transcript's word; `text` is the caption's (with the plan's fixes).

        A piece plays the words of its `w` range that render.py build_tokens() places in it: a word whose time overlaps
        the piece's, or one the transcript gives no length whose instant lies inside it. A word a piece names that its
        times leave out, as in a cold open that ends before its word or a laugh after its last word, does not play
        there."""
        cut = set(self.plan.get("cut", []))
        fixes = {int(k): v for k, v in self.plan.get("captions", {}).get("fixes", {}).items()}
        out = []
        for k, s in enumerate(self.plan["segments"]):
            for i in range(s["w"][0], s["w"][1] + 1):
                if i in cut:
                    continue
                w = self.words[i]
                a = float(self.seg_off[k] + max(w["s"], s["a"]) - s["a"])
                b = float(self.seg_off[k] + min(w["e"], s["b"]) - s["a"])
                if b <= a and not (w["e"] <= w["s"] and s["a"] <= w["s"] < s["b"]):
                    continue
                out.append({"i": i, "w": w["w"], "text": fixes.get(i, w["w"]), "s": a, "e": max(b, a)})
        return out

    @cached_property
    def sound(self):
        """The render's sound, one channel at 48 kHz."""
        return read_audio(self.video, 48000)

    @cached_property
    def track(self):
        p = self.dir / "track.json"
        return json.loads(p.read_text()) if p.exists() else None

    @cached_property
    def cuts(self):
        """Edit seconds of every cut in the picture (from the camera file, else the joins of the edit)."""
        if not self.camera:
            return [round(float(o) * self.fps) / self.fps for o in self.seg_off[1:-1]]
        return [f / self.fps for f in self.camera["segStarts"][1:]]

    @cached_property
    def camera_jumps(self):
        """Frames where the crop moves or resizes by CAMERA_JUMP of its width in one frame, away from a cut."""
        if not self.camera:
            return []
        crop = np.array(self.camera["crop"], float)
        cuts = set(self.camera["segStarts"])
        left, right = crop[:, 0], crop[:, 0] + crop[:, 2]
        moved = np.maximum(np.abs(np.diff(left)), np.abs(np.diff(right))) / crop[1:, 2]
        return [(f, float(moved[f - 1])) for f in range(1, len(crop)) if f not in cuts and moved[f - 1] >= CAMERA_JUMP]

    @cached_property
    def plate_box(self):
        """Where the camera plate sits in the frame, [x, y, w, h]: the whole frame, or in `split` the face part and in
        `strip` the picture (cutroom/layouts.py). The camera file gives the face in the plate's own pixels."""
        part = (self.props.get("split") or {}).get("face") or self.props.get("strip")
        return part["box"] if part else [0, 0, self.W, self.H]

    def span_at(self, t):
        """What is on screen over the camera at `t` (edit seconds): span_at()."""
        return span_at(self.props, t)

    def face_at(self, frame):
        """The face at an edit frame, from the camera file and the face track: its width over the
        frame's width and how far its box reaches above and below the eye line, in face widths.
        None where the track has no face within half a second."""
        if not self.track:
            return None
        seg = max(k for k, f in enumerate(self.camera["segStarts"]) if f <= frame)
        src_t = self.plan["segments"][seg]["a"] + (frame - self.camera["segStarts"][seg]) / self.fps
        times = np.array(self.track["times"])
        k = int(np.argmin(np.abs(times - src_t)))
        subj = self.track["subject"][k]
        if not subj or abs(times[k] - src_t) > 0.5:
            return None
        eye_y = (subj["eyes"][1] + subj["eyes"][3]) / 2
        return {"frac": subj["w"] / self.camera["crop"][frame][2],
                "above": (eye_y - subj["y"]) / subj["w"], "below": (subj["y"] + subj["h"] - eye_y) / subj["w"]}

    def face_frac_median(self):
        """The face's median width over the frame's width across the clip, sampled twice a second."""
        if not self.camera:
            return None
        fracs = [f["frac"] for f in map(self.face_at, range(0, len(self.camera["crop"]), int(self.fps // 2))) if f]
        return float(np.median(fracs)) if fracs else None


def span_at(props, t):
    """What is on screen over the camera at `t` (edit seconds) in a format's props: a cutaway that hides the camera,
    as a span of mode `broll` (cutroom/broll.py), else the layout span, else None for the plain speaker shot."""
    cut = next((b for b in props.get("broll") or [] if b.get("covers") and b["from"] <= t < b["to"]), None)
    if cut:
        return {**cut, "mode": "broll"}
    return next((s for s in props.get("layout", []) if s["from"] <= t < s["to"]), None)


def cutaways(props):
    """[(from, to)] of the cutaways of a format's props (cutroom/broll.py)."""
    return [(b["from"], b["to"]) for b in props.get("broll") or []]


# ---------------------------------------------------------------- measuring the file

def scene_scores(video, fmt):
    """(time, score) for every frame after the first: ffmpeg's scene score, on a quarter-size picture."""
    w, h = SIZES[fmt]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "scene.txt"
        run(["ffmpeg", "-v", "error", "-i", video, "-an", "-sn", "-vf",
             f"scale={w // 4}:{h // 4},select='gte(scene,0)',metadata=print:key=lavfi.scene_score:file={out}",
             "-f", "null", "-"])
        text = out.read_text()
    times = [float(t) for t in re.findall(r"pts_time:([\d.]+)", text)]
    scores = [float(s) for s in re.findall(r"lavfi\.scene_score=([\d.]+)", text)]
    return list(zip(times, scores))


def silences(video, noise_db, min_dur, duration):
    """[(start, end)] of every silence under `noise_db` lasting `min_dur` or longer (ffmpeg silencedetect)."""
    log = ffmpeg_stderr(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vn", "-af",
                         f"silencedetect=noise={noise_db}dB:d={min_dur}", "-f", "null", "-"])
    starts = [max(float(s), 0.0) for s in re.findall(r"silence_start: (-?[\d.]+)", log)]
    ends = [float(e) for e in re.findall(r"silence_end: ([\d.]+)", log)]
    return [(s, ends[k] if k < len(ends) else duration) for k, s in enumerate(starts)]


def media_duration(video):
    return float(json.loads(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json",
                                 video]).stdout)["format"]["duration"])


def picture_changes(clip, scores):
    """Times the picture changes on the render, each named by what the plan and camera file
    put there. Frames of one change (a layout animating in) are merged into its first."""
    events = [(t, "cut") for t in clip.cuts]
    events += [(f / clip.fps, "camera jump") for f, _ in clip.camera_jumps]
    spans = clip.props.get("layout", [])
    for k, s in enumerate(spans):
        if s["from"] > 0 and not (k and spans[k - 1]["mode"] == s["mode"] and abs(spans[k - 1]["to"] - s["from"]) < 0.05):
            events.append((s["from"], f"layout to {s['mode']}"))
        if s["to"] < clip.duration - 0.05 and not (k + 1 < len(spans) and abs(spans[k + 1]["from"] - s["to"]) < 0.05):
            events.append((s["to"], f"layout from {s['mode']}"))
    for o in clip.props.get("overlays", []):
        events += [(o["from"], f"{o['type']} in"), (o["to"], f"{o['type']} out")]
    for a, b in cutaways(clip.props):
        events += [(a, "cutaway in"), (b, "cutaway out")]
    if clip.props.get("hook"):
        events.append((clip.props["hook"]["to"], "layer out"))
    changes = []
    for t, s in scores:
        if s < CHANGE_SCORE or t < 0.5 / clip.fps:
            continue
        if changes and t - changes[-1]["t"] <= 0.25:
            continue
        near = sorted({name for te, name in events if abs(te - t) <= 3.5 / clip.fps})
        changes.append({"t": round(t, 3), "score": round(s, 3), "what": ", ".join(near) or "in the picture itself"})
    return changes


def still_stretches(changes, duration, covered=()):
    """[(start, end)] between consecutive changes of picture, from the first frame to the last. Each of the `covered`
    spans, the cutaways, starts and ends a stretch and the stretch under it is its own moving picture, not a still
    one, as the pace rule counts them (cutroom/pace.py)."""
    marks = sorted({0.0, *(c["t"] for c in changes), *(t for span in covered for t in span), duration})
    return [(a, b) for a, b in zip(marks, marks[1:])
            if b > a and not any(c0 - 1e-3 <= a and b <= c1 + 1e-3 for c0, c1 in covered)]


# ---------------------------------------------------------------- captions as the renderer lays them out

CLAUSE_OPENERS = {"but", "so", "and", "because", "which", "that", "then", "when", "while", "if", "or", "although", "however"}
SENTENCE_END = re.compile(r"[.!?][\"')\]”’]?$")


def presets():
    return ts_object(RENDERER_SRC / "captions" / "presets.ts", "PRESETS")


def palettes():
    return ts_object(RENDERER_SRC / "theme.ts", "PALETTES")


def safe_area(fmt):
    return ts_object(RENDERER_SRC / "theme.ts", "SAFE")[fmt]


def band_box(fmt):
    """The band the renderer keeps the layer and the captions inside on this format, in pixels as bandBox in
    renderer/src/theme.ts gives it (top edge, lowest baseline, sides), or None where the format has none."""
    b = ts_object(RENDERER_SRC / "theme.ts", "BAND").get(fmt)
    if b is None:
        return None
    w, h = SIZES[fmt]
    return {"top": int(np.ceil(b["top"] * h)), "bottom": int(round((1 - b["bottom"]) * h)),
            "x0": int(np.ceil(b["side"] * w)), "x1": int(np.floor((1 - b["side"]) * w))}


def sticker_style():
    """The sticker's lengths in ems of its type size (STICKER in renderer/src/overlays/Cards.tsx)."""
    return ts_object(RENDERER_SRC / "overlays" / "Cards.tsx", "STICKER")


def group_pages(tokens, p):
    """Tokens -> pages, as groupPages in renderer/src/captions/layout.ts does."""
    ch = p["chunk"]
    pages, cur, chars = [], [], 0
    for i, t in enumerate(tokens):
        prev = tokens[i - 1] if i else None
        if cur:
            gap_ms = (t["start"] - prev["end"]) * 1000
            bare = re.sub(r"[^\w']", "", t["text"]).lower()
            dur = (t["end"] - cur[0]["start"]) * 1000
            too_long = len(cur) >= ch["maxWords"] or chars + len(t["text"]) + 1 > ch["maxChars"] * ch["maxLines"]
            speaker_change = t.get("speaker") is not None and t.get("speaker") != prev.get("speaker")
            if (prev.get("breakAfter") or speaker_change or gap_ms >= ch["breakOnSilenceMs"]
                    or SENTENCE_END.search(prev["text"]) or too_long
                    or (dur > ch["combineMs"] and (re.search(r"[,;:]$", prev["text"]) or bare in CLAUSE_OPENERS))
                    or dur > ch["combineMs"] * 1.8):
                pages.append(cur)
                cur, chars = [], 0
        cur.append(t)
        chars += len(t["text"]) + 1
    if cur:
        pages.append(cur)
    if ch["maxWords"] > 2:
        for i in range(len(pages) - 1, 0, -1):
            pg, before = pages[i], pages[i - 1]
            gap = pg[0]["start"] - before[-1]["end"]
            if (len(pg) == 1 and gap < 0.25 and not SENTENCE_END.search(before[-1]["text"])
                    and len(before) < ch["maxWords"] + 1 and pg[0].get("speaker") == before[0].get("speaker")
                    and not before[-1].get("breakAfter")):
                before.extend(pg)
                del pages[i]
    return pages


def drawn_preset(cap, fmt):
    """The caption preset as Captions.tsx draws it from the props: on an upright frame no smaller than
    `minPx`, with the props' dimming of unspoken words where they set one."""
    p = presets()[cap["preset"].lower()]
    if fmt in ("9x16", "4x5") and cap.get("minPx") and p["size"]["v"] < cap["minPx"]:
        p = {**p, "size": {**p["size"], "v": cap["minPx"]}}
    if cap.get("unspokenOpacity") is not None:
        p = {**p, "unspokenOpacity": cap["unspokenOpacity"]}
    return p


def on_screen(frm, to, zones, until):
    """[[from, to]] of the stretches of a page's time that the renderer draws it, from the first frame to `until` (the
    end card's `from`, from which Clip.tsx draws no caption, or the clip's end): at each moment the first zone of
    `captions.zones` that holds it decides. A zone that hides draws nothing (Captions.tsx)."""
    frm, to = max(frm, 0.0), min(to, until)
    if to <= frm:
        return []
    marks = sorted({frm, to, *(t for z in zones for t in (z["from"], z["to"]) if frm < t < to)})
    spans = []
    for a, b in zip(marks, marks[1:]):
        zone = next((z for z in zones if z["from"] <= (a + b) / 2 < z["to"]), None)
        if zone and zone.get("hide"):
            continue
        if spans and spans[-1][1] == a:
            spans[-1][1] = b
        else:
            spans.append([a, b])
    return spans


def caption_pages(clip):
    """The caption pages of the clip with their times on screen and an estimate of their box.

    Each page names the preset that draws it (`preset`): the clip's own, or the opening's for the
    pages that start inside the opening, with `wordPage` where they are word pages whatever the
    profile's row (cutroom/captions.py page_groups()). Timing follows layoutPages in layout.ts;
    hidden zones and the end card take a page off screen as Captions.tsx does: `spans` holds the
    stretches of its time the page is drawn and `hidden` is true where none is left. The page is
    placed where it is drawn (`at`): at its middle, or where that is hidden, at the middle of its
    longest stretch on screen. The box is estimated from the page's preset, since text is not
    measured here: line breaks from an average character width, the baseline from the preset,
    the stage layout's seam or a zone that moves it. Returns the pages and the clip's own preset."""
    from cutroom.captions import page_groups, time_pages

    cap = clip.props["captions"]
    p = drawn_preset(cap, clip.fmt)
    vertical = clip.H > clip.W
    safe = safe_area(clip.fmt)
    pages = []
    # A profile's pages are given their words again where they would be read too fast (cutroom/captions.py).
    for q, g, word in page_groups(cap, clip.fmt):
        pages.append({"tokens": g, "preset": q, "wordPage": word, "start": g[0]["start"], "end": g[-1]["end"],
                      "from": g[0]["start"] - q["leadMs"] / 1000, "to": g[-1]["end"] + q["holdMs"] / 1000,
                      "chars": len(" ".join(t["text"] for t in g)), "words": len(g)})
    if cap.get("timing"):
        # A profile's timing, as layout.ts timePages() gives it (cutroom/captions.py).
        time_pages(pages, cap["timing"], p["leadMs"])
    for i in range(len(pages) - 1 if not cap.get("timing") else 0):
        cur, nxt = pages[i], pages[i + 1]
        cur["to"] = min(cur["to"], nxt["from"] - 0.001)
        cur["to"] = max(cur["to"], min(cur["from"] + 0.5, nxt["from"] - 0.001))
        if cur["preset"].get("clearOnPauseMs") and nxt["start"] - cur["end"] > cur["preset"]["clearOnPauseMs"] / 1000:
            cur["to"] = min(cur["to"], cur["end"] + 0.5)
    # No caption is drawn from the end card on, nor after the clip's last frame (captions.Drawn reads props alone).
    until = min((clip.props.get("end") or {}).get("from", float("inf")), getattr(clip, "duration", float("inf")))
    zones = cap.get("zones", [])
    anchor = cap.get("anchor")  # split and strip: the page's middle on the seam, or its top under the picture
    band = band_box(clip.fmt) if cap.get("band") else None
    max_w = safe["x1"] - safe["x0"] - (0 if vertical else 300)
    for pg in pages:
        q = pg["preset"]
        size = q["size"]["v" if vertical else "h"]
        line_h = round(size * q["lineHeight"])
        char_w = size * (0.36 if q["family"] == "serif" else 0.5 if q["weight"] >= 700 else 0.47)
        pg["spans"] = on_screen(pg["from"], pg["to"], zones, until)
        pg["hidden"] = not pg["spans"]
        mid = (pg["from"] + pg["to"]) / 2
        if pg["spans"] and not any(a <= mid < b for a, b in pg["spans"]):
            a, b = max(pg["spans"], key=lambda s: s[1] - s[0])
            mid = (a + b) / 2
        pg["at"] = mid
        zone = next((z for z in zones if z["from"] <= mid < z["to"]), None)
        span = clip.span_at(mid)
        split = vertical and span is not None and span["mode"] == "stage"
        base = (zone or {}).get("y") or (q["y"].get("vSplit", q["y"]["v"]) if split else q["y"]["v" if vertical else "h"])
        if band:
            base = min(base, band["bottom"])
        text = " ".join(t["text"] for t in pg["tokens"])
        width = len(text) * char_w
        cap_w = min(max_w, q["chunk"]["maxChars"] * char_w)
        lines = 1 if width <= cap_w else min(q["chunk"]["maxLines"], max(2, int(np.ceil(width / max_w))))
        if anchor and not (zone or {}).get("y"):
            page_top = anchor["y"] - lines * line_h / 2 if anchor["at"] == "middle" else anchor["y"]
            base = round(page_top + (lines - 1) * line_h + (line_h - 1.21 * size) / 2 + 0.97 * size)
            base = min(base, band["bottom"]) if band else base
        top = base - (lines - 1) * line_h - ((line_h - 1.21 * size) / 2 + 0.97 * size)
        box_w = min(width, max_w) if lines == 1 else max_w
        side = ("right" if pg["tokens"][0].get("speaker") == "B" else "left") if q["align"] == "speaker" else q["align"]
        x = safe["x0"] if side == "left" else safe["x1"] - box_w if side == "right" else (clip.W - box_w) / 2
        pg.update({"text": text, "size": size, "baseline": base, "lines": lines,
                   "box": [round(x), round(top), round(box_w), lines * line_h],
                   "span": span["mode"] if span else "speaker"})
    return pages, p


# ---------------------------------------------------------------- report lines

def judge_level(ok, judged):
    """`value` when the line is not judged (calm, or a profile with no number for it), else pass or warn."""
    if not judged:
        return "value"
    return "pass" if ok else "warn"


def line(name, rule, value, level, detail="", **data):
    assert level in LEVELS
    return {"line": name, "rule": rule, "value": value, "level": level, "detail": detail, "data": data}


def merge(intervals):
    out = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def overlap(a, b):
    """Total length of the intersection of two lists of intervals."""
    total = 0.0
    for x0, x1 in merge(a):
        for y0, y1 in merge(b):
            total += max(0.0, min(x1, y1) - max(x0, y0))
    return total


def line_first_word(clip, t, judged, sound_from):
    limit = t["firstWord"]
    first = clip.spoken[0]
    # The render must already sound when the plan says the word starts.
    ok = limit is not None and first["s"] <= limit and sound_from <= first["s"] + 0.1
    detail = f"'{first['w']}' at {first['s']:.2f} s in the plan; the render's sound starts at {sound_from:.2f} s"
    return line("First word", f"by {limit} s" if limit is not None else "", f"{first['s']:.2f} s",
                judge_level(ok, judged and limit is not None), detail, plan=round(first["s"], 3),
                renderSoundFrom=round(sound_from, 3))


def line_words_by_3s(clip, t, judged):
    limit = t["wordsBy3s"]
    words = [w for w in clip.spoken if w["s"] < 3.0]
    return line("Words by 3 s", f"{limit} or more" if limit is not None else "", str(len(words)),
                judge_level(limit is not None and len(words) >= limit, judged and limit is not None),
                " ".join(w["text"] for w in words), count=len(words))


def find_card(frame, paper_hex):
    """The layer's card or sticker on a frame: the largest region of its colour (the palette's paper, or
    the sticker's white or black) in the top half that the box mostly fills. Returns (x, y, w, h, lines
    of text) or None."""
    import cv2

    bgr = np.array([int(paper_hex[i:i + 2], 16) for i in (5, 3, 1)], np.int16)
    top = frame[: frame.shape[0] // 2].astype(np.int16)
    mask = (np.abs(top - bgr).max(axis=2) <= 24).astype(np.uint8)
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    best = None
    for k in range(1, n):
        x, y, w, h, area = stats[k]
        if w >= 150 and h >= 50 and area >= 0.5 * w * h and (best is None or area > best[4]):
            best = (x, y, w, h, area)
    if best is None:
        return None
    x, y, w, h, _ = best
    # Lines are runs of rows with ink, read away from the box's rounded corners: both the card and the
    # sticker set their words further in from the sides than their corners reach.
    m = int(0.04 * w)
    ink = (np.abs(top[y:y + h, x + m:x + w - m] - bgr).max(axis=2) > 120).any(axis=1)
    lines, run_len = 0, 0
    for row in list(ink) + [False]:
        if row:
            run_len += 1
        else:
            lines += run_len >= 12
            run_len = 0
    return int(x), int(y), int(w), int(h), lines


def line_layer(clip, t, judged, frame0):
    limit, max_words = t["layerMinPx"], t["layerMaxWords"]
    on = judged and limit is not None
    rule = f"present, {limit} px or more, inside the band, {max_words} words or fewer" if limit is not None else ""
    hook = clip.props.get("hook")
    if not hook or hook.get("to", 0) <= 0:
        return line("Layer on frame 0", rule, "none", judge_level(False, on), "the plan has no line on the first frame")
    text = hook["text"].replace("\n", " / ")
    n_words = len(hook["text"].split())
    sticker = hook.get("style") == "sticker"
    if sticker:
        kind, colour = "sticker", "#000000" if hook.get("treatment") == "black" else "#FFFFFF"
    else:
        kind, colour = "card", palettes()[clip.props.get("palette", "paper")]["paper"]
    card = find_card(frame0, colour) if sticker or hook.get("treatment", "paper") == "paper" else None
    if card is None:
        return line("Layer on frame 0", rule, "not found", judge_level(False, on),
                    f"the plan sets '{text}' but no {kind} of its colour {colour} is on frame 0", words=n_words)
    x, y, w, h, lines = card
    if sticker:
        # The sticker's box is its lines at its line height with its padding above and below, all in ems.
        st = sticker_style()
        px = round(h / (max(lines, 1) * st["lineHeight"] + 2 * st["padY"]))
    else:
        # HookBar draws its card with 20 + 22 px of padding around lines set at 1.06 of the type size.
        px = round((h - 42) / (max(lines, 1) * 1.06))
    band = band_box(clip.fmt)
    inside = band is None or (y >= band["top"] and y + h <= band["bottom"] and x >= band["x0"] and x + w <= band["x1"])
    upper_third = y + h <= clip.H / 3
    ok = px >= (limit or 0) and inside and n_words <= max_words and (not sticker or (lines <= 2 and upper_third))
    centred = abs(x + w / 2 - clip.W / 2) <= 0.02 * clip.W
    where = (("top, centred" if centred else "top left" if x + w / 2 < clip.W / 2 else "top right")
             if y + h / 2 < clip.H / 3 else "lower")
    where_band = (f"{'inside' if inside else 'outside'} the band ({band['top']} to {band['bottom']} px)" if band
                  else "this format has no band")
    detail = (f"'{text}' in a {kind} at x {x}, y {y}, {w} by {h} px ({where}), {lines} lines; {where_band}"
              + (f"; {'inside' if upper_third else 'below'} the upper third" if sticker else "")
              + f"; held to {hook['to']:.1f} s")
    return line("Layer on frame 0", rule, f"{px} px, {n_words} words", judge_level(ok, on), detail,
                typePx=px, words=n_words, box=[x, y, w, h], lines=lines, insideBand=inside, holdTo=hook["to"], kind=kind)


def detect_faces(frame):
    """YuNet's faces on a frame: [(x, y, w, h, score, landmarks[10])], widest first."""
    import cv2

    # Errors only: YuNet's backend otherwise warns about targets on every load.
    cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
    h, w = frame.shape[:2]
    det = cv2.FaceDetectorYN.create(str(YUNET), "", (w, h), 0.6, 0.3, 50)
    _, faces = det.detect(frame)
    out = [(float(f[0]), float(f[1]), float(f[2]), float(f[3]), float(f[14]), [float(v) for v in f[4:14]])
           for f in (faces if faces is not None else [])]
    return sorted(out, key=lambda f: -f[2])


def turn(landmarks):
    """How far a face is turned from the camera: the nose's distance from the eyes' midpoint
    across the face, in eye distances (near 0 faces the camera; a three-quarter view reads about 0.7)."""
    rx, ry, lx, ly, nx, ny = landmarks[:6]
    return abs(nx - (rx + lx) / 2) / max(abs(lx - rx), 1.0)


def line_face_panel(clip, t, on, frame0):
    """The face line of `split` (DESIGN.md 4.4): the face panel is on frame 0 and YuNet finds a face in it. How
    large the face is and where it looks are shown and not judged, since the streamer's own camera sets both."""
    x, y, w, h = clip.props["split"]["face"]["box"]
    rule = "in split, the face panel on frame 0 and a face found in it"
    panel = frame0[y:y + h, x:x + w]
    # A panel that shows a picture, not the bare ground: the grey levels across it vary.
    shown = float(panel.std()) >= 8
    where = f"the face panel at y {y} to {y + h} px, {'above' if clip.props['split']['faceOn'] == 'top' else 'below'} the game"
    data = {"panel": [x, y, w, h], "panelShown": shown}
    faces = detect_faces(panel) if shown else []
    if not faces:
        return line("Face on frame 0", rule, "not found", judge_level(False, on),
                    f"{where}; " + ("YuNet finds no face in it" if shown else "it shows no picture"), **data)
    fx, fy, fw, fh, _, lm = faces[0]
    tr = turn(lm)
    detail = (f"{where}; a face {fw:.0f} px wide ({fw / clip.W:.0%} of the width) at x {x + fx + fw / 2:.0f}, "
              f"y {y + fy + fh / 2:.0f}, {'turned to the camera' if tr <= t['faceTurnMax'] else 'turned away'} "
              f"(turn {tr:.2f})")
    return line("Face on frame 0", rule, f"in the panel, {fw / clip.W:.0%}", judge_level(True, on), detail,
                frac=round(fw / clip.W, 3), widthPx=round(fw), turn=round(tr, 2), **data)


def line_face(clip, t, judged, frame0):
    limit = t["faceMinFrac"]
    on = judged and limit is not None
    if clip.props.get("split"):
        return line_face_panel(clip, t, on, frame0)
    rule = f"found, turned to the camera, {limit:.0%} of the width or more" if limit is not None else ""
    face0 = clip.face_at(0)
    planned = round(face0["frac"], 3) if face0 else None
    median = clip.face_frac_median()
    plan_txt = f"the camera file puts it at {planned:.0%} of the width" if planned else "the face track has no face there"
    plan_txt += f" and at {median:.0%} over the whole clip" if median else ""
    data = {"cameraFrac": planned, "clipMedianFrac": round(median, 3) if median else None}
    faces = detect_faces(frame0)
    if not faces:
        return line("Face on frame 0", rule, "not found", judge_level(False, on),
                    f"YuNet finds no face on the render's first frame; {plan_txt}", **data)
    x, y, w, h, _, lm = faces[0]
    frac, tr = w / clip.W, turn(lm)
    facing = tr <= t["faceTurnMax"]
    detail = (f"{w:.0f} px wide at x {x + w / 2:.0f}, y {y + h / 2:.0f}, "
              f"{'turned to the camera' if facing else 'turned away'} (turn {tr:.2f}); {plan_txt}")
    return line("Face on frame 0", rule, f"{frac:.0%}", judge_level(facing and frac >= (limit or 0), on), detail,
                frac=round(frac, 3), widthPx=round(w), turn=round(tr, 2), **data)


def line_first_change(clip, t, judged, changes):
    limit = t["firstChange"]
    on = judged and limit is not None
    rule = f"by {limit:g} s" if limit is not None else ""
    if not changes:
        return line("First change of picture", rule, "none", judge_level(False, on), "the picture never changes")
    c = changes[0]
    planned = next((x for x in changes if x["what"] not in ("camera jump", "in the picture itself")), None)
    detail = f"{c['what']} (scene score {c['score']:.2f})"
    if planned and planned is not c:
        detail += f"; the first change the plan makes is at {planned['t']:.2f} s ({planned['what']})"
    return line("First change of picture", rule, f"{c['t']:.2f} s", judge_level(c["t"] <= (limit or 0), on), detail,
                t=c["t"], what=c["what"], firstPlanned=planned["t"] if planned else None)


def line_still(clip, t, judged, changes):
    l8, la = t["stillFirst8"], t["stillAfter"]
    on = judged and l8 is not None
    rule = f"{l8:g} s in the first 8, {la:g} s after" if l8 is not None else ""
    stretches = still_stretches(changes, clip.duration, cutaways(clip.props))
    early = max((s for s in stretches if s[0] < 8.0), key=lambda s: s[1] - s[0], default=(0.0, 0.0))
    later = max((s for s in stretches if s[0] >= 8.0), key=lambda s: s[1] - s[0], default=None)
    e_len = early[1] - early[0]
    l_len = later[1] - later[0] if later else 0.0
    ok = l8 is not None and e_len <= l8 and l_len <= la
    detail = f"in the first 8 s, {early[0]:.1f} to {early[1]:.1f} s" + (f"; after, {later[0]:.1f} to {later[1]:.1f} s" if later else "")
    cuts = cutaways(clip.props)
    if cuts:
        detail += f"; {len(cuts)} cutaway{'s' if len(cuts) > 1 else ''} start and end a stretch, each its own moving picture"
    return line("Longest still stretch", rule, f"{e_len:.1f} s, then {l_len:.1f} s", judge_level(ok, on), detail,
                first8=round(e_len, 2), after=round(l_len, 2), changes=len(changes))


def line_silence(clip, t, judged, sil):
    on = judged and t["silenceMin"] is not None
    rule = f"none of {t['silenceMin']} s under {t['silenceDb']} dB"
    longest = max((e - s for s, e in sil), default=0.0)
    detail = ", ".join(f"{s:.2f} to {e:.2f} s" for s, e in sil) or f"none of {t['silenceMin']} s under {t['silenceDb']} dB"
    return line("Silence", rule, f"{len(sil)}" + (f", the longest {longest:.2f} s" if sil else ""),
                judge_level(not sil, on), detail, count=len(sil), longest=round(longest, 3))


def stage_shift(clip, page, fy):
    """How far Clip.tsx moves the plate down in an upright stage layout, so the speaker sits under the panel."""
    vis = (clip.span_at(page["at"]) or {}).get("visual") or {}
    panel = vis.get("panelH") or (820 if vis.get("kind") == "graphic" else 608)
    area_top = 150 + panel + 20
    return max(0.0, min(area_top, area_top + 0.2 * (clip.H - area_top) - fy))


def line_captions(clip, t, judged):
    limit, min_px = t["captionCover"], t["captionMinPx"]
    on = judged and limit is not None
    rule = (f"on screen for {limit:.0%} of speech, off every face, inside the band"
            + (f", {min_px} px or more" if min_px else "")) if limit is not None else ""
    cap = clip.props.get("captions", {})
    if cap.get("off") or not cap.get("tokens"):
        return line("Captions", rule, "none", judge_level(False, on), "the clip has no captions")
    pages, p = caption_pages(clip)
    shown = [pg for pg in pages if not pg["hidden"]]
    speech = [(w["s"], w["e"]) for w in clip.spoken]
    # A Takeover sets the spoken words large on the screen itself, each from its `at` to the overlay's end: those
    # words are on screen as surely as a caption's.
    takeover = [(w["at"], o["to"]) for o in clip.props.get("overlays", []) if o.get("type") == "Takeover"
                for w in (o.get("props") or {}).get("words", []) if isinstance(w.get("at"), (int, float))]
    cover = overlap(speech, [tuple(s) for pg in shown for s in pg["spans"]] + takeover) / max(overlap(speech, speech), 1e-9)
    on_face = []
    for pg in shown if clip.camera else []:
        frame = min(int(pg["at"] * clip.fps), len(clip.camera["face"]) - 1)
        face = clip.face_at(frame)
        if face is None or pg["span"] in ("visual", "broll"):
            continue
        px, py, pw, _ = clip.plate_box
        fx, fy = clip.camera["face"][frame]
        fx, fy = fx + px, fy + py
        if pg["span"] == "stage" and clip.H > clip.W:
            fy += stage_shift(clip, pg, fy)
        fw = face["frac"] * pw
        x, y, w, h = pg["box"]
        if x < fx + fw / 2 and fx - fw / 2 < x + w and y < fy + face["below"] * fw and fy - face["above"] * fw < y + h:
            on_face.append(round(pg["from"], 2))
    vertical = clip.H > clip.W
    baselines = sorted({pg["baseline"] for pg in shown})
    band = band_box(clip.fmt)
    in_band = band is None or all(pg["baseline"] <= band["bottom"] and pg["box"][1] >= band["top"] for pg in shown)
    # Each page at the size of the preset that draws it: the opening's own where the props name one, then the clip's.
    size = min((pg["size"] for pg in shown), default=0)
    first = [pg for pg in shown if pg["preset"] != p]
    drawn = ([[first[0]["preset"]["name"].lower(), first[0]["size"], len(first)]] if first else []) + \
        [[p["name"].lower(), p["size"]["v" if vertical else "h"], len(shown) - len(first)]]
    ok = cover >= (limit or 0) and not on_face and in_band and (not min_px or size >= min_px)
    said = ", then ".join(f"{name}, {px} px" + (f", for the {n} pages of the opening" if first and k == 0 else "")
                          for k, (name, px, n) in enumerate(drawn))
    detail = (f"preset {said}; baseline at "
              + ", ".join(f"{b} px ({b / clip.H:.0%})" for b in baselines) + "; "
              + (f"over the face at {on_face[:6]} s" if on_face else "clear of the face")
              + (f"; {len(takeover)} words set on screen by a Takeover count as captioned" if takeover else ""))
    value = f"{cover:.0%} of speech" + (f", baseline at {max(baselines) / clip.H:.0%}" if baselines else "")
    return line("Captions", rule, value, judge_level(ok, on), detail, cover=round(cover, 3), sizePx=size,
                baselines=baselines, onFace=on_face, insideBand=in_band, pages=len(shown), takeoverWords=len(takeover),
                presets=drawn)


def line_enlargement(clip, t, judged):
    limit = t["enlargeMax"]
    if not clip.camera:
        # No camera: the picture is its cutaways, each fitted to its box (cutroom/broll.py).
        ups = {f"broll {k + 1}" + (f" ({b['slot']})" if b.get("slot") else ""): b["enlarge"]
               for k, b in enumerate(clip.props.get("broll") or []) if b.get("enlarge") is not None}
        if not ups:
            return line("Enlargement", f"{limit:g} times at most", "no camera", "n/a", "the clip has no camera and no file")
        worst = max(ups.values())
        return line("Enlargement", f"{limit:g} times at most", f"{worst:.2f} times", judge_level(worst <= limit, judged),
                    "no camera; the cutaways: " + ", ".join(f"{k} {v:.2f}" for k, v in ups.items()), max=worst)
    ups = {f"plate-{clip.fmt}": clip.camera["maxUpscale"]}
    stage = clip.dir / f"plate-{clip.fmt}-stage.camera.json"
    if stage.exists():
        ups[f"plate-{clip.fmt}-stage"] = json.loads(stage.read_text())["maxUpscale"]
    if clip.props.get("split"):
        ups[f"plate-{clip.fmt}-game"] = json.loads((clip.dir / f"plate-{clip.fmt}-game.camera.json").read_text())["maxUpscale"]
    worst = max(ups.values())
    return line("Enlargement", f"{limit:g} times at most", f"{worst:.2f} times", judge_level(worst <= limit, judged),
                ", ".join(f"{k} {v:.2f}" for k, v in ups.items()), max=worst)


def line_ending(clip, t, judged, render_dur):
    limit = t["endAfterWord"]
    on = judged and limit is not None
    rule = f"on a finished sentence, {limit} s or less after the last word" if limit is not None else ""
    last = max(clip.spoken, key=lambda w: w["e"])
    gap = clip.duration - last["e"]
    finished = bool(SENTENCE_END.search(last["text"]))
    detail = (f"ends {gap:.2f} s after '{last['text']}', {'a finished sentence' if finished else 'mid-sentence'}; "
              f"the render runs {render_dur:.2f} s")
    return line("Ending", rule, f"{gap:.2f} s", judge_level(finished and gap <= (limit or 0), on), detail,
                afterLastWord=round(gap, 3), finished=finished, renderDuration=round(render_dur, 3))


def report(clip, judge=None):
    """The opening report of one rendered format: a dict with its ten lines."""
    judged = judge not in (None, "calm")
    t = THRESHOLDS[judge if judged else "attention"]
    render_dur = media_duration(clip.video)
    sil = silences(clip.video, t["silenceDb"], t["silenceMin"], render_dur)
    opening = silences(clip.video, t["silenceDb"], 0.02, render_dur)[:1]
    sound_from = opening[0][1] if opening and opening[0][0] <= 0.01 else 0.0
    frame0 = read_frame(clip.video, 0)
    changes = picture_changes(clip, scene_scores(clip.video, clip.fmt))
    lines = [
        line_first_word(clip, t, judged, sound_from),
        line_words_by_3s(clip, t, judged),
        line_layer(clip, t, judged, frame0),
        line_face(clip, t, judged, frame0),
        line_first_change(clip, t, judged, changes),
        line_still(clip, t, judged, changes),
        line_silence(clip, t, judged, sil),
        line_captions(clip, t, judged),
        line_enlargement(clip, t, judged),
        line_ending(clip, t, judged, render_dur),
    ]
    return {"report": "opening", "id": clip.id, "format": clip.fmt, "video": str(clip.video),
            "profile": judge if judged else "calm", "lines": lines,
            "warns": sum(x["level"] == "warn" for x in lines), "changes": changes}


# ---------------------------------------------------------------- output

def print_report(rep, out=sys.stdout):
    name = {"opening": "opening report", "cut": "cut report"}[rep["report"]]
    how = f"judged as {rep['profile']}" if rep["profile"] != "calm" else "calm: values only"
    print(f"\n{rep['id']} {rep['format']}  {name}, {how}", file=out)
    for x in rep["lines"]:
        tag = {"pass": "PASS", "warn": "WARN", "value": "    ", "n/a": "n/a "}[x["level"]]
        print(f"  {tag}  {x['line']:<26} {x['value']:<24} {x['detail']}", file=out)


def default_out(clip, suffix):
    return clip.dir / "renders" / f"{clip.id}-{clip.fmt}.{suffix}.json"


def write_report(rep, out):
    """The report as JSON; numpy numbers that reach it are written as plain ones."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, indent=2, ensure_ascii=False, default=lambda o: o.item()))


def cli(make_report, suffix, doc):
    ap = argparse.ArgumentParser(description=doc.split("\n\n")[0])
    ap.add_argument("clip_dir")
    ap.add_argument("--format", default="9x16", choices=SIZES)
    ap.add_argument("--video", help="the rendered file (default: renders/<id>-<format>.mp4 in the clip)")
    ap.add_argument("--judge", choices=["calm", *THRESHOLDS], help="judge against this profile (default: the plan's, else calm)")
    ap.add_argument("--out", help=f"where to write the JSON (default: renders/<id>-<format>.{suffix}.json)")
    args = ap.parse_args()
    clip = Clip(args.clip_dir, args.format, args.video)
    rep = make_report(clip, args.judge or clip.plan.get("profile", "calm"))
    out = Path(args.out) if args.out else default_out(clip, suffix)
    write_report(rep, out)
    print_report(rep)
    print(f"  -> {out}")
    raise SystemExit(4 if rep["warns"] else 0)


if __name__ == "__main__":
    cli(report, "attention", __doc__)
