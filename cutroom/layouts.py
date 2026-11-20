"""The layouts `split` and `strip` (DESIGN.md 4.3 items 4 and 5): the streamer's face box, the layout a
format takes where its plan names none and where the parts of each layout sit in the frame.

- `split`: two crops of one recording stacked in the upright frame, the streamer's face box on one part and
  the game on the other, with the captions on the seam between them. `faceOn` puts the face box on the
  `top` part or the `bottom` one. Under a profile whose `opening` row sets the camera's limit (`enlargeMax`)
  the face part is never enlarged past it, its zooms included, so a small face box takes a part narrower
  than the frame with the palette's plain ground beside it. `gameIn` names the rectangle of the recording
  the game part is taken from, so a plan can keep the stream's chat, alerts and overlays out of it.
- `strip`: the recording's whole picture in the middle of the frame, a strip above it that holds the layer
  for the whole clip and the captions under the picture.

Both keep the layer and the captions inside the band (cutroom/profiles.py ZONE, BAND in
renderer/src/theme.ts). cutroom/render.py makes each part's plate with reframe.py --rect and hands the
boxes to the renderer in the props.

The face box is the rectangle of the streamer's camera laid over the game. It is found once for a
recording from the frames cutroom/brief.py samples across it and kept in the project's project.json as
`faceBox` on the recording's entry under `sources`: {"rect": [x, y, w, h], "face": [x, y, w, h]} in the
recording's pixels, or null where the recording has none.
"""
import itertools
import json
import math
import os
from pathlib import Path

import numpy as np

from cutroom import brief
from cutroom.report_opening import SIZES, band_box, sticker_style

# The formats the two layouts are drawn on.
UPRIGHT = ("9x16",)

# ---------------------------------------------------------------- the face box

# A pixel whose level varies less than this across the samples (a standard deviation of 4 of 255) changes
# no more than the encoding's own noise.
NOISE = 16.0
# A side of the box that lies on the frame's edge shows no seam; it scores this, so a seam inside the frame
# wins over the edge only where it is stronger. The four seams of the fixture's box and the two of the
# proof stream's score 0.90 to 1.02 along their whole length.
EDGE = 0.6
# A line is a candidate side where its seam strength along the face reaches this.
PEAK = 0.3


def seams(frames):
    """How far each two pixels three apart fail to change together across the frames: (vertical, horizontal).
    vertical[y, x] is the seam between columns x - 1 and x, horizontal[y, x] the one between rows y - 1 and y.
    It is near 0 where both pixels belong to one picture (which changes together or not at all) and near 1
    where they belong to two pictures that change apart, as a camera laid over a game does."""
    import cv2

    g = np.stack([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32) for f in frames])
    g -= g.mean(axis=0)
    var = (g ** 2).mean(axis=0)
    _, h, w = g.shape
    vertical = np.zeros((h, w + 1), np.float32)
    horizontal = np.zeros((h + 1, w), np.float32)
    vertical[:, 2:w - 1] = ((g[:, :, :w - 3] - g[:, :, 3:]) ** 2).mean(axis=0) / (var[:, :w - 3] + var[:, 3:] + NOISE)
    horizontal[2:h - 1] = ((g[:, :h - 3] - g[:, 3:]) ** 2).mean(axis=0) / (var[:h - 3] + var[3:] + NOISE)
    return vertical, horizontal


def box_around(frames, size, face):
    """The rectangle around the face whose four sides are the strongest seams along their whole length, each
    side a seam or the frame's edge: (x0, y0, x1, y1) in the frames' pixels. `face` is brief.anchor()'s."""
    w, h = size
    vertical, horizontal = seams(frames)
    fx0, fx1 = max(int((face["x"] - face["width"] / 2) * w), 1), min(math.ceil((face["x"] + face["width"] / 2) * w), w - 1)
    fy0, fy1 = max(int((face["y"] - face["height"] / 2) * h), 1), min(math.ceil((face["y"] + face["height"] / 2) * h), h - 1)
    along = vertical[fy0:fy1].mean(axis=0)       # each column's seam beside the face
    across = horizontal[:, fx0:fx1].mean(axis=1)  # each row's seam above and below it

    def peaks(profile, lo, hi):
        found = [k for k in range(max(lo, 1), min(hi, len(profile) - 1))
                 if profile[k] >= PEAK and profile[k] >= profile[k - 1] and profile[k] >= profile[k + 1]]
        return sorted(found, key=lambda k: -profile[k])[:8]

    down = np.vstack([np.zeros((1, w + 1), np.float32), np.cumsum(vertical, axis=0)])
    right = np.hstack([np.zeros((h + 1, 1), np.float32), np.cumsum(horizontal, axis=1)])

    def side_v(x, y0, y1):
        return EDGE if x in (0, w) else float(down[y1, x] - down[y0, x]) / (y1 - y0)

    def side_h(y, x0, x1):
        return EDGE if y in (0, h) else float(right[y, x1] - right[y, x0]) / (x1 - x0)

    def score(r):
        x0, x1, y0, y1 = r
        return side_v(x0, y0, y1) + side_v(x1, y0, y1) + side_h(y0, x0, x1) + side_h(y1, x0, x1)

    x0, x1, y0, y1 = max(itertools.product(peaks(along, 2, fx0) + [0], peaks(along, fx1 + 1, w - 1) + [w],
                                           peaks(across, 2, fy0) + [0], peaks(across, fy1 + 1, h - 1) + [h]), key=score)
    return x0, y0, x1, y1


def find_face_box(video):
    """The face box of a recording, measured on frames sampled across it: {"rect", "face"} in its pixels, or
    None where brief's rule for a stream (a small face that stays in one corner while the rest of the frame
    changes more) does not hold."""
    sampled = brief.sample(video)
    seen = brief.look(video, None, sampled)
    if not brief.is_stream(seen):
        return None
    frames, (w, h), _ = sampled
    sw, sh, _ = brief.probe(video)
    kx, ky = sw / w, sh / h
    x0, y0, x1, y1 = box_around(frames, (w, h), seen["face"])
    f = seen["face"]
    return {"rect": [round(x0 * kx), round(y0 * ky), round((x1 - x0) * kx), round((y1 - y0) * ky)],
            "face": [round((f["x"] - f["width"] / 2) * sw), round((f["y"] - f["height"] / 2) * sh),
                     round(f["width"] * sw), round(f["height"] * sh)]}


def same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return str(Path(a).expanduser().resolve()) == str(Path(b).expanduser().resolve())


def face_box(video, project):
    """The face box of `video` as the project keeps it in project.json; the first time it is asked for, it is
    found and written there, a recording without one as null. `project` is the project's folder."""
    path = Path(project) / "project.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    entry = next((s for s in data.get("sources", []) if s.get("path") and same_file(s["path"], video)), None)
    if entry is not None and "faceBox" in entry:
        return entry["faceBox"]
    box = find_face_box(video)
    if entry is None:
        entry = {"path": str(Path(video).expanduser().resolve())}
        data.setdefault("sources", []).append(entry)
    entry["faceBox"] = box
    path.write_text(json.dumps(data, indent=2) + "\n")
    return box


# ---------------------------------------------------------------- which layout

def written(lay):
    """The layout a plan writes for one format (`layout.<format>`): its `use`; `speaker` where it writes spans,
    a camera mode or a rectangle and no `use`, as every plan did before; None where it writes none."""
    if lay.get("use"):
        return lay["use"]
    return "speaker" if any(k in lay for k in ("spans", "mode", "rect")) else None


def choose(row, fmt, has_face_box, enlargement):
    """The layout a format takes where its plan names none, among those the profile's `layout` row allows
    (DESIGN.md 4.3 item 4): a stream with a face box takes `split`; a recording whose speaker crop would be
    enlarged more than the row's `stripOver` takes `strip`; anything else takes `speaker`, as before, with
    `stage` where the plan's spans put a panel. has_face_box() and enlargement() are called only where the
    choice needs them."""
    allowed = (row or {}).get("layout")
    allowed = allowed if isinstance(allowed, list) else [allowed]
    if fmt in UPRIGHT and "split" in allowed and has_face_box():
        return "split"
    if fmt in UPRIGHT and "strip" in allowed and enlargement() > row.get("stripOver", 2.0):
        return "strip"
    return "speaker"


# ---------------------------------------------------------------- where the parts sit

# Where the seam of `split` sits, as a share of the frame's height, by `faceOn`. With the face on top the
# seam sits low, so the face box's whole width fits above it and the face sits under the layer at the top
# of the band; with the face below, the two parts are even, as Hydra's `layout:split` cuts them.
SEAM = {"top": 0.6, "bottom": 0.5}
# Pixels between the layer's strip and the picture of `strip` and between the picture and its captions.
GAP = 20
# Pixels two lines of captions take under the picture of `strip`, down to the band's lowest baseline.
CAPTION_ROOM = 150


def even(v):
    return max(2, int(round(v / 2)) * 2)


def inset(rect, source):
    """The face box moved in by a few of the recording's pixels on each side that is not the frame's edge,
    so no line of the game shows at the face panel's edge."""
    x, y, w, h = rect
    sw, sh = source
    d = max(2, round(sw / 640))
    x0, y0 = x + (d if x > 0 else 0), y + (d if y > 0 else 0)
    x1, y1 = x + w - (d if x + w < sw else 0), y + h - (d if y + h < sh else 0)
    return [x0, y0, x1 - x0, y1 - y0]


class LayoutError(Exception):
    """A layout the plan writes that cannot be drawn from its recording, with the sentence that says why."""


def clear_of(rect, source, aspect, within=None):
    """The largest rectangle of `aspect` (width over height) inside `within` [x, y, w, h] (the whole recording
    where None) that stays clear of `rect`, centred on `within`'s centre as far as the room beside, above or
    below `rect` allows; None where no room is left."""
    sw, sh = source
    x, y, w, h = rect
    d = max(2, round(sw / 640))
    x0, y0, x1, y1 = x - d, y - d, x + w + d, y + h + d
    ax, ay, aw, ah = within or (0, 0, sw, sh)
    best = None
    for rx0, ry0, rx1, ry1 in ((ax, ay, min(x0, ax + aw), ay + ah), (max(x1, ax), ay, ax + aw, ay + ah),
                               (ax, ay, ax + aw, min(y0, ay + ah)), (ax, max(y1, ay), ax + aw, ay + ah)):
        rw, rh = rx1 - rx0, ry1 - ry0
        if rw <= 0 or rh <= 0:
            continue
        cw = min(rw, rh * aspect)
        ch = cw / aspect
        cx = min(max(ax + aw / 2 - cw / 2, rx0), rx1 - cw)
        cy = min(max(ay + ah / 2 - ch / 2, ry0), ry1 - ch)
        if best is None or cw * ch > best[2] * best[3]:
            best = [cx, cy, cw, ch]
    return [round(v, 1) for v in best] if best else None


def inside(rect, source, fmt):
    """Raises LayoutError where the plan's `layout.<fmt>.gameIn` is written and is not a rectangle [x, y, w, h]
    inside the recording."""
    if rect is None:
        return
    sw, sh = source
    if not (isinstance(rect, list) and len(rect) == 4 and all(isinstance(v, (int, float)) for v in rect)) \
            or rect[2] <= 0 or rect[3] <= 0 or rect[0] < 0 or rect[1] < 0 or rect[0] + rect[2] > sw or rect[1] + rect[3] > sh:
        raise LayoutError(f"`layout.{fmt}.gameIn` {json.dumps(rect)} is not a rectangle [x, y, w, h] inside the "
                          f"recording, which is {sw} by {sh} pixels")


def face_zoom(plan, change):
    """The largest zoom reframe.py takes on the face part of `split`: the largest of the plan's zooms and, under a
    profile whose camera changes the size at every cut by `change` (the `picture` row's `cutChange`), that change
    where the edit has a cut. reframe.py never lays the cut's change on a zoom where the two would pass the limit."""
    zooms = [float(z.get("z", 1.12)) for z in (plan.get("camera") or {}).get("zooms", [])]
    cut = 1 + change if change and len(plan.get("segments", [])) > 1 else 1.0
    return max([cut, *zooms])


def split_parts(fmt, source, box, face_on, zoom=1.0, limit=None, game_in=None):
    """Where the parts of `split` sit: the seam's height and, for the face part and the game part, its `box`
    in the frame [x, y, w, h] and the `rect` of the recording it shows. The face box is shown at the frame's
    width, or, where that would enlarge it more than `limit` times at its largest zoom (`zoom`), at the widest
    that stays within the limit, centred; its edge is on the seam and it is cropped around the face where it is
    taller than its part. The game part shows the largest piece of the recording, or of the plan's `gameIn`
    rectangle (`game_in`), that stays clear of the face box. Raises LayoutError where `game_in` is not a
    rectangle inside the recording or leaves the game part no room."""
    W, H = SIZES[fmt]
    seam = even(SEAM[face_on] * H)
    bx, by, bw, bh = inset(box["rect"], source)
    pw = W if limit is None else min(W, int(limit * bw / zoom / 2) * 2)
    room = seam if face_on == "top" else H - seam
    ph = min(even(pw * bh / bw), room)
    rh = min(bw * ph / pw, bh)
    fcy = box["face"][1] + box["face"][3] / 2
    ry = min(max(fcy - rh / 2, by), by + bh - rh)
    face = {"box": [(W - pw) // 2, seam - ph if face_on == "top" else seam, pw, ph],
            "rect": [round(v, 1) for v in (bx, ry, bw, rh)]}
    game_h = H - seam if face_on == "top" else seam
    inside(game_in, source, fmt)
    rect = clear_of(box["rect"], source, W / game_h, game_in)
    if rect is None:
        raise LayoutError(f"`layout.{fmt}.gameIn` {json.dumps(game_in)} leaves the game part no room clear of the face "
                          f"box {json.dumps(box['rect'])}")
    game = {"box": [0, seam if face_on == "top" else 0, W, game_h], "rect": rect}
    return {"faceOn": face_on, "seam": seam, "face": face, "game": game}


def strip_parts(fmt, source, layer_size):
    """Where the parts of `strip` sit: the picture's `box` in the frame [x, y, w, h], the `rect` of the
    recording it shows (all of it) and `captions`, the height their first line hangs from. The strip above
    the picture runs from the band's top and holds two lines of the layer at its largest size; the picture
    takes the band's width, or less where its own height would push the captions out of the band."""
    W, _ = SIZES[fmt]
    band = band_box(fmt)
    st = sticker_style()
    top = band["top"] + math.ceil(layer_size[1] * (2 * st["lineHeight"] + 2 * st["padY"])) + GAP
    sw, sh = source
    w = min(band["x1"] - band["x0"], (band["bottom"] - CAPTION_ROOM - GAP - top) * sw / sh)
    w, h = even(w), even(w * sh / sw)
    return {"box": [(W - w) // 2, top, w, h], "rect": [0, 0, sw, sh], "captions": top + h + GAP}
