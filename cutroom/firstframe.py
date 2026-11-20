"""The first-frame score (DESIGN.md 4.3 item 1): how well one frame shows a stranger a face.

A frame scores from 0 to 1 on the widest face YuNet finds in it, from five things:

- the face found at all: a frame with no face scores 0;
- turned to the camera: YuNet's five landmarks give the nose's distance from the eyes' midpoint in eye distances,
  as the opening report reads it. Up to the report's `faceTurnMax` (0.35) the face looks at the camera; at AWAY
  (1.0) it shows its side;
- both eyes in view: the eyes sit EYES (0.3) of the face's width apart or more. A face in profile shows one eye,
  and its landmarks then fall 0.08 to 0.2 of its width apart;
- its width against the width the profile's opening asks for (`opening.face`, 26 percent of the frame's under
  `attention`);
- its sharpness: the variance of the Laplacian of the face, brought to 96 px wide. A speaker's face in focus reads
  50 to 140 on a recorded lecture and the fixture talk; faces out of focus behind the speaker read 8 to 48. From SHARP (40) up
  a face counts as sharp.

The score is the weighted sum of the four terms (WEIGHTS), each from 0 to 1. A face turned away loses most of it.

- `candidates.py` scores the first second of each candidate's opening on the recording, each face at the width the
  opening shot can give it. It flags an opening whose first frame scores under the profile's `opening.firstFrame`,
  so the reader moves the opening.
- `package.py` takes each cover at the best-scored frame of the profile's `opening.cover` span of the rendered file
  (cover_time). Under `calm` the cover is the frame at 1 s; a plan's own `cover` wins under every profile.
"""
import subprocess

import numpy as np

from cutroom import profiles
from cutroom.report_opening import SIZES, THRESHOLDS, detect_faces, turn

FACING = THRESHOLDS["attention"]["faceTurnMax"]   # 0.35: turned to the camera up to here...
AWAY = 1.0                                         # ...and showing its side from here
EYES = 0.3                                         # both eyes in view: this share of the face's width apart
SHARP = 40                                         # the Laplacian's variance of a face in focus, at 96 px wide
WEIGHTS = {"turn": 0.4, "eyes": 0.2, "width": 0.2, "sharp": 0.2}
FPS = 6                                            # frames a second scored in a span


def sharpness(img, x, y, w, h):
    """The variance of the Laplacian of the face's box, brought to 96 px wide."""
    import cv2

    x0, y0 = max(int(x), 0), max(int(y), 0)
    box = img[y0:max(int(y + h), y0 + 1), x0:max(int(x + w), x0 + 1)]
    if box.size == 0:
        return 0.0
    grey = cv2.cvtColor(box, cv2.COLOR_BGR2GRAY)
    grey = cv2.resize(grey, (96, max(1, round(96 * grey.shape[0] / grey.shape[1]))), interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(grey, cv2.CV_64F).var())


def measure(img, target, frac_of=None):
    """One frame's score and what it rests on. `target` is the face's width the opening asks for, as a share of the
    frame's; `frac_of(w)` turns a face's width in this image into its share of the frame as shown (default: of this
    image's own width)."""
    faces = detect_faces(img)
    if not faces:
        return {"score": 0.0, "found": False}
    x, y, w, h, _, lm = faces[0]
    tr = turn(lm)
    eyes = abs(lm[2] - lm[0]) / max(w, 1.0)
    frac = frac_of(w) if frac_of else w / img.shape[1]
    lap = sharpness(img, x, y, w, h)
    terms = {"turn": float(np.clip((AWAY - tr) / (AWAY - FACING), 0, 1)), "eyes": min(1.0, eyes / EYES),
             "width": min(1.0, frac / target), "sharp": min(1.0, lap / SHARP)}
    return {"score": round(sum(WEIGHTS[k] * v for k, v in terms.items()), 3), "found": True, "turn": round(tr, 2),
            "eyes": round(eyes, 2), "frac": round(frac, 3), "sharp": round(lap, 1),
            "terms": {k: round(v, 2) for k, v in terms.items()}}


def why(m):
    """What lowers a frame's score, in words."""
    if not m["found"]:
        return "no face"
    said = []
    if m["terms"]["turn"] < 1:
        said.append(f"the face turned away (turn {m['turn']:.2f})")
    if m["terms"]["eyes"] < 1:
        said.append(f"one eye in view (the eyes {m['eyes']:.2f} of the face's width apart)")
    if m["terms"]["width"] < 1:
        said.append(f"the face {m['frac']:.0%} of the width")
    if m["terms"]["sharp"] < 1:
        said.append(f"the face soft (sharpness {m['sharp']:.0f})")
    return ", ".join(said) or "a sharp face turned to the camera"


def frames(video, t0, seconds, fps=FPS, width=None):
    """[(t, image)] of `video` from `t0` for `seconds` at `fps`, scaled to `width` (keeping the shape) where given."""
    from cutroom.brief import probe

    sw, sh, _ = probe(video)
    w = min(width or sw, sw)
    h = int(round(sh * w / sw / 2) * 2)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(t0, 0):.3f}", "-t", f"{seconds:.3f}", "-i", str(video),
                          "-vf", f"fps={fps},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         capture_output=True).stdout
    n = len(raw) // (w * h * 3)
    imgs = np.frombuffer(raw, np.uint8)[:n * w * h * 3].reshape(n, h, w, 3)
    return [(round(t0 + k / fps, 3), img) for k, img in enumerate(imgs)]


def opening(video, t, profile, fmt="9x16", seconds=1.0):
    """The scores of the frames of the opening's first second on the recording, from `t` (source seconds): each face
    at the width the opening shot can give it in `fmt`, the face at up to the profile's `opening.face` of the crop's
    width with the crop enlarged no more than `opening.enlargeMax` times and no wider than the recording allows."""
    from cutroom.brief import probe

    op = profiles.value(profile, "opening")
    sw, sh, _ = probe(video)
    ow, oh = SIZES[fmt]
    widest = min(sw, sh * ow / oh)          # the widest crop of the format's shape the recording holds
    shot = frames(video, t, seconds, width=1920)
    scale = sw / shot[0][1].shape[1] if shot else 1.0

    def frac_of(w):
        w = w * scale
        crop = min(max(w / op["face"], ow / op.get("enlargeMax", float("inf"))), widest)
        return w / crop

    return [{"t": ft, **measure(img, op["face"], frac_of)} for ft, img in shot]


def cover_time(plan, video):
    """Edit seconds of the cover still: the plan's own `cover` where it writes one; else the profile's `opening.cover`,
    a time (calm's 1 s) or a span whose best-scored frame of the rendered `video` it is (the earliest of equals)."""
    if plan.get("cover") is not None:
        return float(plan["cover"])
    op = profiles.value(plan.get("profile") or "calm", "opening") or {}
    span = op.get("cover", 1.0)
    if not isinstance(span, (list, tuple)):
        return float(span)
    scored = [(m["score"], -ft, ft) for ft, img in frames(video, span[0], span[1] - span[0])
              for m in [measure(img, op["face"])]]
    return max(scored)[2] if scored else float(span[0])
