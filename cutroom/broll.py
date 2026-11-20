"""Cutaways in the plan (DESIGN-2.md 6.1, "How a cutaway is chosen and placed" and "How it is judged").

A cutaway is one entry of the plan's `broll` list, placed once and drawn in every format of the plan:

    {"at": "#5120", "for": 2.8, "shows": "a welder at work, sparks, close", "also": ["welding sparks", "..."],
     "src": "stock/pexels-31081011.mp4", "in": 4.0, "slot": "s3"}

`at` is where it starts, a time reference whose word is the word it shows: "#5120-0.4" starts 0.4 s before that
word, on a cut. It runs `for` seconds and the voice runs on under it. A video starts `in` seconds into its file,
where its motion has already begun. A still (.jpg, .jpeg, .png or .webp) moves across its box: `move` gives the
centre of what shows at the start (`from`) and at the end (`to`), each [x, y] in shares of the still; its `zoom` is
how much larger than the box it fills the still is drawn. Without a `move` it pans along the side it overflows most at
the profile's `still` speed, enlarged for room where it needs it up to the limit.

In place of a file a cutaway may name a `graphic`, a component drawn in its box with its `props`: one of the kit's
(cutroom/plan.py KIT), a graphic of renderer/src/graphics/ or one of the plan's own `components`. `whip` (left, right
or up) has it enter with the kit's Whip.

Every number is the profile's `broll` row (cutroom/profiles.py BROLL). `calm` has none, so under `calm` the list is
neither drawn nor checked and a plan that names no profile renders as it did before.

- **Wall to wall** (`story`, `promo`: the row's `wall`). The cutaways are the picture: a plan with no camera (its spine
  a narration or a track) has nothing under them. An entry with no `for` runs to the next entry's start and the last
  to the end, so a new voice moves every end with every start. A stretch no cutaway covers is a gap: `cutroom plan`
  names it with its words and ends with exit code 4. The render draws it as the palette's plain ground, so a gap
  shows in every still.
- **On the beat.** Where the plan's spine is a track, every cutaway starts on a beat: its `at` is a beat anchor
  ("b16") with no offset, so with the next one's start every cut is a beat.

- **Where it sits** (box()). The whole frame where the camera fills it. In `strip` the picture's box, so the layer's
  strip above it and the captions under it stay where they are. In `split` the game's part, so the streamer's face,
  which is what a stream's viewer watches, stays on screen.
- **The fit** (fit()). A video is cropped to its box's shape from the original `cutroom stock get` fetched at its
  own size (stock/originals/<id>.json, beside the file), never enlarged past `enlargeMax`, brought toward the main
  picture's brightness and colour by the gains `get` measured once for the file, brought to the clip's rate with no
  repeated frame (cutroom/camera.py rate_filter()) and trimmed from `in`. A file of the source's own (one with no
  such record) is cropped from itself and keeps its colour. A file too small for its box stops the render with its
  size, the box's and the way out: a larger file, or one of the frame's shape. A still is drawn whole by the
  renderer and moves across its box (still_move()); one that would be enlarged past the limit stops the render too.
- **The rules** (check(), which `cutroom plan` runs and warns of with exit code 4): a cutaway starts within `word` of
  the word it shows; runs `each` (2 to 4 s in `talk`) and never under `shortest`; ends where no word is being said;
  never covers the opening line, the last line or the payoff (clear_zones()); its file is large enough for every
  format, a video moves in its first five frames from `in`, repeats no frame where it plays and runs long enough, a
  still's move crosses no more than `moveMax` of its box's width a second. The cutaways together cover about the
  profile's `share` of the runtime and `cutroom plan` warns where they cover more than `over` times it.
- **The slots** (slots(), `cutroom plan --slots`). Besides the words that name something a camera could film, which
  are the session's to mark: a join of two pieces of one shot whose framing changes too little to hide it (read from
  the camera file) and a stretch where the picture stands still past the profile's `pace` row.
- **The sheet** (sheet(), which `cutroom check` writes beside the render). The middle frame of every cutaway, from
  its own fitted picture with no captions or layer over it, with each slot's id: what a fresh viewer reads to say
  what each shows without being told.
"""
import hashlib
import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np

from cutroom import camera, profiles
from cutroom.report_opening import SENTENCE_END, SIZES, find_path

STILLS = (".jpg", ".jpeg", ".png", ".webp")
# A time reference that names a word: "#5120", "#5120.e", "#5120@2", with an offset after it.
WORD = re.compile(r"^#(\d+)(?:\.e)?(@(?:-?\d+|last))?(?:[+-][\d.]+)?$")
SHEET_CELL = 384        # px: the longer side of each frame on the sheet
SLACK = 1 / 30          # s: a frame, the most a cutaway's end may reach into a word or its edge into a zone kept clear


class BrollError(Exception):
    """A cutaway that cannot be drawn: it points at nothing the edit plays, names no file or is too small for its box."""


def rules(plan):
    """The profile's `broll` row, or None under `calm`, where the plan's list is not drawn."""
    return profiles.value(plan.get("profile") or "calm", "broll")


def is_still(src):
    return Path(str(src)).suffix.lower() in STILLS


def word_of(at):
    """The reference of the word a cutaway's `at` names, or None where it names none."""
    m = WORD.match(str(at).strip())
    return f"#{m[1]}{m[2] or ''}" if m else None


def label(k, entry):
    """How a report names an entry: its number in the list, its slot and its `at`."""
    return f"broll {k + 1}" + (f" ({entry['slot']})" if entry.get("slot") else "") + f" at {entry.get('at')}"


def placed(plan, tl):
    """Each entry with where it plays in edit seconds: [{"k", "entry", "from", "to", "word"}]. `tl` is a timeline whose
    ref() reads a time reference (cutroom/pace.py Timeline); `from` is None where `at` points at nothing the edit
    plays and `to` where the entry names no length. Under a row that runs wall to wall an entry with no `for` runs to
    the start of the next entry that plays, the last to the end."""
    out = []
    for k, e in enumerate(plan.get("broll") or []):
        try:
            a = tl.ref(e["at"]) if e.get("at") is not None else None
        except (ValueError, IndexError):
            a = None
        w = word_of(e.get("at")) if a is not None else None
        n = float(e["for"]) if isinstance(e.get("for"), (int, float)) and e["for"] > 0 else None
        out.append({"k": k, "entry": e, "from": a, "to": a + n if a is not None and n else None,
                    "word": tl.ref(w) if w else None})
    if (rules(plan) or {}).get("wall"):
        for k, p in enumerate(out):
            if p["from"] is not None and p["entry"].get("for") is None:
                p["to"] = next((q["from"] for q in out[k + 1:] if q["from"] is not None), tl.duration)
    return out


def gaps(plan, tl):
    """[(from, to)] in edit seconds where no cutaway covers the picture, longer than a frame: under a row that runs
    wall to wall, the picture there is empty."""
    marks, reach, out = spans(plan, tl), 0.0, []
    for a, b in marks:
        if a > reach + SLACK:
            out.append((reach, a))
        reach = max(reach, b)
    if tl.duration > reach + SLACK:
        out.append((reach, tl.duration))
    return out


def spans(plan, tl):
    """[(from, to)] in edit seconds of every cutaway the plan draws, in order: none under `calm`."""
    if not rules(plan):
        return []
    return sorted((max(p["from"], 0.0), min(p["to"], tl.duration)) for p in placed(plan, tl)
                  if p["from"] is not None and p["to"])


def find(src, clip_dir):
    """A cutaway's file: absolute, or from the clip's folder, its project's, the working folder or the repository."""
    return find_path(src, clip_dir, Path(clip_dir).parent.parent)


def source(src, clip_dir):
    """(the file `src` names, the original a format is cropped from, the gains that bring it toward the main picture).
    A file `cutroom stock get` fetched has its record beside the originals; any other is its own original, with no
    gains."""
    path = find(src, clip_dir)
    record = path.parent / "originals" / f"{path.stem}.json"
    if not is_still(path) and record.is_file():
        d = json.loads(record.read_text())
        original = path.parent.parent / d["original"]
        if original.is_file():
            return path, original, d.get("gains")
    return path, path, None


def probe(path):
    """(width, height, frames a second, seconds) of a picture; a still gives no rate and no length."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,avg_frame_rate:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True)
    info = json.loads(out.stdout or "{}")
    if not info.get("streams"):
        raise BrollError(f"{path} has no picture")
    st = info["streams"][0]
    rate = st.get("avg_frame_rate") or "0/0"
    rate = float(Fraction(rate)) if not rate.endswith("/0") else None
    try:
        seconds = float(info.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        seconds = None
    return st["width"], st["height"], rate, seconds


# ---------------------------------------------------------------- where it sits and how it fits

def box(fmt, props):
    """Where a cutaway sits in a format as [x, y, w, h] and whether it hides the camera: the whole frame; the picture's
    box in `strip`; the game's part in `split`, which leaves the face part on screen."""
    if props.get("split"):
        return list(props["split"]["game"]["box"]), False
    if props.get("strip"):
        return list(props["strip"]["box"]), True
    w, h = SIZES[fmt]
    return [0, 0, w, h], True


def enlargement(size, box_size):
    """How many times a picture of `size` is enlarged to cover a box of `box_size`."""
    return max(box_size[0] / size[0], box_size[1] / size[1])


def too_small(name, path, size, box_size, k, limit):
    return (f"{name}: {Path(path).name} is {size[0]}x{size[1]}; filling the {box_size[0]}x{box_size[1]} box would "
            f"enlarge it {k:.2f} times, past the {limit:g} the profile allows: fetch a larger file "
            f"(`cutroom stock get ID --size {box_size[0]}x{box_size[1]}`) or one of the frame's shape")


def shaped(size, rate, fps):
    """The filters that crop a picture to a box of `size` and bring it from `rate` to the clip's `fps`."""
    w, h = size
    return [f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos", f"crop={w}:{h}",
            *[f for f in (camera.rate_filter(rate or fps, fps),) if f]]


def fit(name, entry, box_size, fps, clip_dir, limit):
    """A video cutaway fitted to a box: cropped to its shape from the original, never enlarged past `limit`, brought
    toward the main picture, at the clip's rate with no repeated frame, from `in` for its length and a frame more.
    Returns the file (under the clip's broll/, kept until what it is made from changes) with its enlargement."""
    src, original, gains = source(entry["src"], clip_dir)
    w0, h0, rate, _ = probe(original)
    k = enlargement((w0, h0), box_size)
    if k > limit + 1e-6:
        raise BrollError(too_small(name, original, (w0, h0), box_size, k, limit))
    w, h = box_size
    start, length = float(entry.get("in") or 0), float(entry["for"]) + 1 / fps
    key = hashlib.sha1(json.dumps([str(original.resolve()), original.stat().st_mtime_ns, start, length, w, h, fps,
                                   gains]).encode()).hexdigest()[:10]
    out = Path(clip_dir) / "broll" / f"{src.stem}-{w}x{h}-{key}.mp4"
    if out.is_file():
        return out, k
    out.parent.mkdir(parents=True, exist_ok=True)
    vf = shaped((w, h), rate, fps)
    vf += [f"colorchannelmixer=rr={gains[0]}:gg={gains[1]}:bb={gains[2]}"] if gains else []
    part = out.with_name(out.stem + ".part.mp4")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-i", str(original), "-t", f"{length:.3f}",
                        "-an", "-vf", ",".join([*vf, "format=yuv420p"]), "-c:v", "libx264", "-crf", "15", "-preset",
                        "fast", "-g", "15", "-movflags", "+faststart", str(part)], capture_output=True, text=True)
    if r.returncode:
        part.unlink(missing_ok=True)
        raise BrollError(f"{name}: ffmpeg could not fit {original.name}: {(r.stderr.strip().splitlines() or ['?'])[-1]}")
    part.rename(out)
    return out, k


def still_move(size, box_size, seconds, move, speed, limit):
    """How a still crosses its box: (scale, [x, y] of its top left corner in the box at the start, the same at the
    end), the still drawn at `scale` times its own size and moving at an even speed. `move` is the plan's; without
    one it pans along the side it overflows most at `speed` box widths a second, centred, enlarged for room up to
    `limit` and slower where even that leaves too little."""
    iw, ih = size
    bw, bh = box_size
    cover = enlargement(size, box_size)
    if move:
        k = cover * max(float(move.get("zoom") or 1.0), 1.0)   # under 1 it would leave the box uncovered

        def corner(c):
            cx, cy = c
            return [min(max(bw / 2 - cx * iw * k, bw - iw * k), 0.0), min(max(bh / 2 - cy * ih * k, bh - ih * k), 0.0)]

        return k, corner(move.get("from") or [0.5, 0.5]), corner(move.get("to") or [0.5, 0.5])
    travel = speed * seconds * bw
    across = iw * cover - bw >= ih * cover - bh
    k = cover
    room = iw * k - bw if across else ih * k - bh
    if room < travel:
        k = max(cover, min((bw + travel) / iw if across else (bh + travel) / ih, limit))
        room = iw * k - bw if across else ih * k - bh
    t = min(travel, room)
    x, y = (bw - iw * k) / 2, (bh - ih * k) / 2
    if across:
        return k, [x + t / 2, y], [x - t / 2, y]
    return k, [x, y + t / 2], [x, y - t / 2]


def move_speed(a, b, box_w, seconds):
    """Box widths a second a still's move crosses."""
    return max(abs(b[0] - a[0]), abs(b[1] - a[1])) / box_w / seconds if seconds > 0 else 0.0


def resolve(plan, tl, fmt, props, fps, clip_dir, stage, drawn=None):
    """The cutaways of one format as the renderer draws them (the props' `broll`): each with its edit seconds, the word
    it shows, its box, whether it hides the camera, its enlargement and its picture fitted to the box. `tl` reads time
    references (cutroom/pace.py Timeline); `props` is the format's, with its split or strip; `stage(path)` puts a file
    where Remotion reads it and returns its path there; `drawn(props)` resolves a graphic's props, their times to edit
    seconds and their files staged, as an overlay's are. None under `calm`. Raises BrollError for an entry that cannot
    be drawn."""
    r = rules(plan)
    if not r or not plan.get("broll"):
        return None
    where, covers = box(fmt, props)
    size = (where[2], where[3])
    out = []
    for p in placed(plan, tl):
        e, name = p["entry"], label(p["k"], p["entry"])
        if p["from"] is None:
            raise BrollError(f"{name}: `at` points at nothing the edit plays")
        if p["to"] is None or not (e.get("src") or e.get("graphic")):
            raise BrollError(f"{name}: a cutaway names its file (`src`) or its `graphic` with the seconds it runs (`for`)")
        start, end = max(p["from"], 0.0), min(p["to"], tl.duration)
        k = None
        if e.get("graphic"):
            visual = {"kind": "graphic", "graphic": e["graphic"],
                      "props": drawn(e.get("props") or {}) if drawn else e.get("props") or {}}
        elif is_still(e["src"]):
            path = find(e["src"], clip_dir)
            iw, ih, _, _ = probe(path)
            k, a, b = still_move((iw, ih), size, end - start, e.get("move"), r["still"], r["enlargeMax"])
            if k > r["enlargeMax"] + 1e-6:
                raise BrollError(too_small(name, path, (iw, ih), size, k, r["enlargeMax"]))
            visual = {"kind": "still", "src": stage(path), "size": [round(iw * k, 2), round(ih * k, 2)],
                      "from": [round(v, 2) for v in a], "to": [round(v, 2) for v in b]}
        else:
            made, k = fit(name, {**e, "for": end - start}, size, fps, clip_dir, r["enlargeMax"])
            visual = {"kind": "video", "src": stage(made)}
        out.append({"from": round(start, 3), "to": round(end, 3), "at": e["at"],
                    "word": round(p["word"], 3) if p["word"] is not None else None, "box": where, "covers": covers,
                    "enlarge": round(k, 3) if k is not None else None, "slot": e.get("slot"), "visual": visual,
                    **({"whip": e["whip"]} if e.get("whip") else {})})
    return out


# ---------------------------------------------------------------- what a cutaway shows at a moment

def picture_at(clip_dir, cut, t, size, fps, video=None):
    """The picture a cutaway of the props shows at edit second `t`, scaled to `size` (RGB), from its own fitted file:
    no captions, no layer. A graphic has no file of its own: its box is read from the rendered `video` where one is
    given, with whatever is drawn over it, else it is the palette's ground (None)."""
    w, h = size
    v = cut["visual"]
    if v["kind"] == "graphic":
        if not video or not Path(video).is_file():
            return None
        x, y, bw, bh = cut["box"]
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-vf",
                              f"crop={bw}:{bh}:{x}:{y},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True).stdout
        return np.frombuffer(raw, np.uint8)[:w * h * 3].reshape(h, w, 3) if len(raw) >= w * h * 3 else None
    path = Path(clip_dir) / "public" / v["src"]
    if v["kind"] == "video":
        at = max(round(t * fps) - round(cut["from"] * fps), 0) / fps
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{at:.3f}", "-i", str(path), "-frames:v", "1", "-vf",
                              f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
        if len(raw) < w * h * 3:
            raw = subprocess.run(["ffmpeg", "-v", "error", "-sseof", "-0.2", "-i", str(path), "-frames:v", "1", "-vf",
                                  f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
        return np.frombuffer(raw, np.uint8)[:w * h * 3].reshape(h, w, 3)
    import cv2

    img = cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)
    f0, f1 = round(cut["from"] * fps), round(cut["to"] * fps)   # the renderer moves it by the frame (Clip.tsx)
    q = min(max((round(t * fps) - f0) / max(f1 - f0, 1), 0.0), 1.0)
    s = w / cut["box"][2]
    k = cut["visual"]["size"][0] / img.shape[1]
    x = cut["visual"]["from"][0] + (cut["visual"]["to"][0] - cut["visual"]["from"][0]) * q
    y = cut["visual"]["from"][1] + (cut["visual"]["to"][1] - cut["visual"]["from"][1]) * q
    m = np.array([[k * s, 0, x * s], [0, k * s, y * s]], np.float32)
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def sheet(clip_dir, props, out, video=None):
    """The middle frame of every cutaway of a format's props, from its own fitted picture with no captions or layer
    over it, on one small sheet, each labelled with its slot's id and where it plays. A graphic's frame is its box in
    the rendered `video`, which may carry the captions. Returns `out`, or None where the format has no cutaway."""
    import cv2

    from cutroom.stock import tile

    cuts = props.get("broll") or []
    if not cuts:
        return None
    images, labels = [], []
    for n, cut in enumerate(cuts):
        w, h = cut["box"][2:]
        s = SHEET_CELL / max(w, h)
        size = (int(round(w * s / 2)) * 2, int(round(h * s / 2)) * 2)
        mid = (cut["from"] + cut["to"]) / 2
        seen = picture_at(clip_dir, cut, mid, size, props["fps"], video)
        if seen is None:
            seen = np.zeros((size[1], size[0], 3), np.uint8)
        images.append(cv2.cvtColor(seen, cv2.COLOR_RGB2BGR))
        what = f"{cut['visual']['graphic']}, " if cut["visual"]["kind"] == "graphic" else ""
        labels.append((cut.get("slot") or f"cutaway {n + 1}", f"{what}{cut['from']:.1f} to {cut['to']:.1f} s"))
    cell = (max(i.shape[1] for i in images) + 4, max(i.shape[0] for i in images) + 4)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), tile(images, labels, cell, 6), [cv2.IMWRITE_JPEG_QUALITY, 85])
    return Path(out)


# ---------------------------------------------------------------- the rules

def clear_zones(plan, tl):
    """The stretches no cutaway may cover, in edit seconds: [(from, to, what, its words)]. The opening line runs from
    the first frame to the end of the first sentence, the last line from the start of the last sentence to the end.
    Where the edit opens cold the payoff is the pulled line, the cold open's words, both times it plays."""
    from cutroom.variants import cold

    W = tl.W
    plays = sorted(tl.plays)
    if not plays:
        return []

    def end(k):
        t, i, _ = plays[k]
        return t + W[i]["e"] - W[i]["s"]

    def words(k0, k1):
        return " ".join(W[i]["w"] for _, i, _ in plays[k0:k1 + 1])

    ends = [k for k, (_, i, _) in enumerate(plays) if SENTENCE_END.search(W[i]["w"])]
    first = ends[0] if ends else len(plays) - 1
    out = [(0.0, end(first), "the opening line", words(0, first))]
    starts = [0] + [k + 1 for k in ends if k + 1 < len(plays)]
    out.append((plays[starts[-1]][0], tl.duration, "the last line", words(starts[-1], len(plays) - 1)))
    edit = plan.get("edit") or []
    if cold(edit):
        a, b = edit[0]["words"]
        for n in (1, 2):
            k0 = next((k for k, (_, i, m) in enumerate(plays) if i == a and m == n), None)
            k1 = next((k for k, (_, i, m) in enumerate(plays) if i == b and m == n), None)
            if k0 is not None and k1 is not None:
                out.append((plays[k0][0], end(k1), f"the payoff ({'its first' if n == 1 else 'its second'} playing)",
                            words(k0, k1)))
    return out


def motion(path, start, size, before=()):
    """How much each of a video's first five frames from `start` changes from the one before: the mean change of a
    pixel, of 255, at `size`, after the filters `before` (the fit's own crop and rate)."""
    w, h = size
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", str(path), "-frames:v", "6", "-vf",
                          ",".join([*before, f"scale={w}:{h}"]), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True).stdout
    fr = np.frombuffer(raw, np.uint8)[:len(raw) // (w * h) * w * h].reshape(-1, h, w).astype(np.int16)
    return [round(float(np.abs(fr[k + 1] - fr[k]).mean()), 2) for k in range(len(fr) - 1)]


def file_rules(name, entry, seconds, r, formats, clip_dir, fps):
    """What an entry's file breaks: too small for a format's frame, a video that does not move from `in`, repeats a
    frame where it plays or runs out before the cutaway ends, a still's move faster than the limit."""
    out = []
    path = find(entry["src"], clip_dir)
    if not path.is_file():
        return [f"{name}: its file {entry['src']} is not there"]
    limit = r["enlargeMax"]
    if is_still(path):
        iw, ih, _, _ = probe(path)
        for fmt in formats:
            frame = SIZES[fmt]
            k, a, b = still_move((iw, ih), frame, seconds, entry.get("move"), r["still"], limit)
            if k > limit + 1e-6:
                out.append(too_small(name, path, (iw, ih), frame, k, limit) + f" ({fmt})")
            speed = move_speed(a, b, frame[0], seconds)
            if speed > r["moveMax"] + 1e-6:
                out.append(f"{name}: its move crosses {speed:.3f} of the frame's width a second in {fmt}, faster than "
                           f"{r['moveMax']:.3f}; a still moves slowly")
            elif speed < r["still"] - 1e-6 and not entry.get("move") and k <= limit + 1e-6:
                out.append(f"{name}: in {fmt} the still has room to move {speed:.3f} of the frame's width a second at the "
                           f"enlargement limit, under the {r['still']:g} that shows in its first frames: a larger still")
            elif speed == 0:
                out.append(f"{name}: its `move` does not move in {fmt}; a still's first frames move")
        return out
    _, original, _ = source(entry["src"], clip_dir)
    w0, h0, rate, length = probe(original)
    for fmt in formats:
        k = enlargement((w0, h0), SIZES[fmt])
        if k > limit + 1e-6:
            out.append(too_small(name, original, (w0, h0), SIZES[fmt], k, limit) + f" ({fmt})")
    start = float(entry.get("in") or 0)
    if length is not None and start + seconds > length + 0.05:
        out.append(f"{name}: its file runs {max(length - start, 0):.2f} s from `in` ({start:g} s), shorter than the "
                   f"cutaway's {seconds:.2f} s")
    # The frames the fit makes from the original for the first format: its crop and its rate, as they will play.
    fw, fh = SIZES[formats[0]]
    diffs = motion(original, start, (max(fw // 4 // 2 * 2, 2), max(fh // 4 // 2 * 2, 2)), shaped((fw, fh), rate, fps))
    if len(diffs) < 5 or min(diffs) < r["motion"]:
        out.append(f"{name}: its first five frames from `in` ({start:g} s) change by {diffs}, under {r['motion']:g}: "
                   "start it where its motion has begun")
    # The frames it plays, as the fit makes them for the first format (a source may repeat frames of its own).
    repeated, frames = camera.repeated_frames(original, start, seconds, before=shaped(SIZES[formats[0]], rate, fps))
    if repeated:
        out.append(f"{name}: {repeated} of the {frames} frames it plays from `in` ({start:g} s) repeat the one before "
                   "(ffmpeg's mpdecimate): choose a span of the file where none does")
    return out


def check(plan, W, clip_dir, bed=None):
    """What `cutroom plan` warns of: one sentence for each rule of the profile's `broll` row an entry breaks, naming
    the entry and the rule, then the share where the cutaways cover far more of the runtime than the profile's.
    Empty under `calm` and for a plan with no cutaway."""
    r = rules(plan)
    if not r or not plan.get("broll"):
        return []
    from cutroom.pace import Timeline

    profile = plan.get("profile")
    tl = Timeline(plan, W, bed)
    zones = clear_zones(plan, tl) if r["clear"] else []
    fps = profiles.value(profile, "fps")
    fps = fps if isinstance(fps, (int, float)) else camera.clip_fps(plan)
    formats = plan.get("formats") or ["9x16"]
    out = []
    on_beats = plan.get("spine") == "music"
    for p in placed(plan, tl):
        e = p["entry"]
        name = label(p["k"], e)
        if not e.get("src") and not e.get("graphic"):
            out.append(f"{name}: names no file (`src`) and no `graphic`")
        if p["from"] is None:
            out.append(f"{name}: `at` points at nothing the edit plays")
            continue
        if p["to"] is None:
            out.append(f"{name}: names no length (`for`, in seconds)")
            continue
        a, b = max(p["from"], 0.0), p["to"]
        n = b - a
        if on_beats:
            # A track's clock is its beats: every cut is one (DESIGN-2.md 6.4, "In promo ... every cut is a beat").
            if not (isinstance(e["at"], str) and re.fullmatch(r"b\d+", e["at"].strip())):
                out.append(f"{name}: starts at {e['at']}, {p['from']:.2f} s, not on a beat; where the spine is a track "
                           "every cut is a beat, so `at` is a beat anchor with no offset (\"b16\")")
        elif p["word"] is None:
            out.append(f"{name}: `at` names no word; a cutaway starts within {r['word']:g} s of the word it shows, so "
                       "`at` is that word, or the word less the seconds to the cut before it ('#5120-0.4')")
        elif abs(p["from"] - p["word"]) > r["word"] + 1e-6:
            out.append(f"{name}: starts {p['from'] - p['word']:+.2f} s from the word it shows ({word_of(e['at'])} at "
                       f"{p['word']:.2f} s); a cutaway starts within {r['word']:g} s of its word")
        if n < r["shortest"] - 1e-6:
            out.append(f"{name}: runs {n:.2f} s, shorter than the shortest piece ({r['shortest']:g} s)")
        if r["each"] and not r["each"][0] - 1e-6 <= n <= r["each"][1] + 1e-6:
            out.append(f"{name}: runs {n:.2f} s; under `{profile}` a cutaway runs {r['each'][0]:g} to {r['each'][1]:g} s")
        if b > tl.duration + 1e-6:
            out.append(f"{name}: runs to {b:.2f} s, past the clip's end at {tl.duration:.2f} s")
        if r["endsOnWord"]:
            inside = [(t, i) for t, i, _ in tl.plays if t + SLACK < b < t + W[i]["e"] - W[i]["s"] - SLACK]
            if inside:
                t, i = inside[0]
                out.append(f"{name}: ends at {b:.2f} s inside the word '{W[i]['w']}' ({t:.2f} to "
                           f"{t + W[i]['e'] - W[i]['s']:.2f} s); a cutaway ends where no word is being said")
        for z0, z1, what, words in zones:
            if a < z1 - SLACK and b > z0 + SLACK:
                out.append(f"{name}: covers {what}, \"{words}\" ({z0:.2f} to {z1:.2f} s); a cutaway never covers the "
                           "opening line, the last line or the payoff")
        if e.get("src") and not e.get("graphic") and clip_dir is not None:
            out += file_rules(name, e, n, r, formats, clip_dir, fps)
    if r.get("wall"):
        for a, b in gaps(plan, tl):
            words = sentence(tl, a, b)
            out.append(f"the picture is empty from {a:.2f} to {b:.2f} s" + (f" (\"{words}\")" if words else "")
                       + f": under `{profile}` the cutaways run wall to wall and a gap is drawn as the palette's plain "
                       "ground; take `for` off the cutaway before it, so it runs to the next, or place one there")
    share = covered(spans(plan, tl)) / tl.duration if tl.duration else 0.0
    if r["share"] == 0 and share > 0:
        out.append(f"the cutaways cover {share:.1%} of the runtime; under `{profile}` a clip takes none: "
                   f"{profiles.words(profile, 'broll')}")
    elif r["share"] and share > r["share"] * r["over"] + 1e-9:
        out.append(f"the cutaways cover {share:.1%} of the runtime, more than {r['over']:g} times the {r['share']:.1%} "
                   f"`{profile}` asks for: take out the cutaways whose words are the least literal")
    return out


def covered(cuts):
    """Seconds the spans [(from, to)] cover together."""
    total, reach = 0.0, None
    for a, b in sorted(cuts):
        if reach is None or a > reach:
            total, reach = total + b - a, b
        elif b > reach:
            total, reach = total + b - reach, b
    return total


def summary(plan, W, bed=None):
    """One line on the cutaways a plan draws: how many, how long and the share of the runtime against the profile's;
    None under `calm` or with none."""
    r = rules(plan)
    if not r or not plan.get("broll"):
        return None
    from cutroom.pace import Timeline

    tl = Timeline(plan, W, bed)
    cuts = spans(plan, tl)
    total = covered(cuts)
    asks = f"; `{plan['profile']}` asks about {r['share']:.1%}" if r["share"] else ""
    return (f"broll: {len(cuts)} cutaway{'s' if len(cuts) != 1 else ''}, {total:.2f} s of {tl.duration:.2f} s "
            f"({total / tl.duration:.1%}){asks}")


# ---------------------------------------------------------------- the slots

def sentence(tl, a, b):
    """The sentences that play across [a, b] of the edit, as text: from the start of the sentence the first word in
    the span belongs to, to the end of the one the last belongs to. A span with no word in it reads the words each
    side."""
    W, plays = tl.W, sorted(tl.plays)
    inside = [k for k, (t, _, _) in enumerate(plays) if a - 1e-6 <= t <= b + 1e-6]
    if not inside:
        before = [k for k, (t, _, _) in enumerate(plays) if t < a]
        inside = [k for k in (before[-1] if before else None, len(before)) if k is not None and k < len(plays)]
    if not inside:
        return ""
    k0, k1 = min(inside), max(inside)
    while k0 > 0 and not SENTENCE_END.search(W[plays[k0 - 1][1]]["w"]):
        k0 -= 1
    while k1 < len(plays) - 1 and not SENTENCE_END.search(W[plays[k1][1]]["w"]):
        k1 += 1
    return " ".join(W[i]["w"] for _, i, _ in plays[k0:k1 + 1])


def slots(plan, W, clip_dir, bed=None):
    """Where a cutaway may go besides the words that name something a camera could film (DESIGN-2.md 6.1 item 1), from
    the resolved edit and the camera file: ([{"id", "kind", "from", "to", "why", "words", "clear"}], notes).

    - `join`: two pieces of the one shot meet with the framing changed by less than the cut report's `framing`, or the
      eyes moved more than its `eyesLevel`, so nothing hides the join. Read from the first format's camera file,
      plate-<format>.camera.json beside the plan, which a render or `cutroom stills` writes.
    - `still`: the picture stands still past the profile's `pace` row, counting the plan's own changes of picture and
      neither the pace rule's punch-ins nor the cutaways, which are what fill such a stretch.

    `clear` lists the lines kept clear (the opening line, the last line, the payoff) a slot reaches into, each with the
    part of the slot it takes: [(what, from, to)]."""
    from cutroom import pace

    profile = plan.get("profile") or "calm"
    tl = pace.Timeline(plan, W, bed)
    fmt = (plan.get("formats") or ["9x16"])[0]
    t = profiles.value(profile, "cutReport") or profiles.CUT_REPORT
    found, notes = [], []
    cam_file = Path(clip_dir) / f"plate-{fmt}.camera.json"
    if cam_file.is_file():
        cam = json.loads(cam_file.read_text())
        crop, face, fps, height = cam["crop"], cam["face"], float(cam["fps"]), SIZES[fmt][1]
        for f in cam["segStarts"][1:]:
            size = max(crop[f - 1][2], crop[f][2]) / min(crop[f - 1][2], crop[f][2]) - 1
            eyes = abs(face[f][1] - face[f - 1][1]) / height
            if size < t["framing"] - 0.002 or eyes > t["eyesLevel"]:
                why = (f"the framing changes by {size:.0%}, under {t['framing']:.0%}" if size < t["framing"] - 0.002
                       else f"the eyes move {eyes:.1%} of the height")
                found.append({"kind": "join", "from": round(f / fps, 3), "to": round(f / fps, 3), "why": why})
    else:
        notes.append(f"the joins are read from {cam_file.name}, which a render or `cutroom stills` writes; run one and "
                     "ask again")
    row = profiles.value(profile, "pace") or {}
    if row.get("first8") is not None:
        zooms = [z for z in (plan.get("camera") or {}).get("zooms", []) if not z.get("auto")]
        bare = {**plan, "broll": [], "camera": {**(plan.get("camera") or {}), "zooms": zooms}}
        marks = [0.0, *pace.changes(bare, tl, fmt), tl.duration]
        for a, b in zip(marks, marks[1:]):
            limit = row["first8"] if a < profiles.FIRST else row["after"]
            if b - a > limit + 1e-6:
                found.append({"kind": "still", "from": round(a, 3), "to": round(b, 3),
                              "why": f"the picture stands still {b - a:.1f} s, past `{profile}`'s {limit:g} s"})
    zones = clear_zones(plan, tl)
    found.sort(key=lambda s: (s["from"], s["kind"]))
    for k, s in enumerate(found):
        s["id"] = f"s{k + 1}"
        s["words"] = sentence(tl, s["from"], s["to"])
        s["clear"] = [(what, round(max(z0, s["from"]), 2), round(min(z1, s["to"]), 2)) for z0, z1, what, _ in zones
                      if z0 - SLACK <= s["to"] and s["from"] <= z1 + SLACK]
    return found, notes


def describe(slot):
    """A slot as `cutroom plan --slots` prints it."""
    where = f"{slot['from']:.2f} s" if slot["kind"] == "join" else f"{slot['from']:.2f} to {slot['to']:.2f} s"
    kept = "".join(f"; {what} ({a:.2f} to {b:.2f} s) is kept clear" for what, a, b in slot["clear"])
    return f"{slot['id']:<4} {slot['kind']:<6}{where:<17} {slot['why']}{kept}\n       \"{slot['words']}\""
