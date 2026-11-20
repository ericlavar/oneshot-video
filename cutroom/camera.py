"""The camera under every profile but `calm` (DESIGN-2.md 5.3, the picture table): moves that are slow or instant, a
size that changes at every cut, the eyes level across it and the frame rate a clip plays at.

cutroom/reframe.py draws the plate; this module plans what it draws, from the profile's `picture` row
(cutroom/profiles.py):

- **The follow.** The crop's centre follows the face across one piece of the edit, never faster than `moveMax` of the
  crop's width a second (a seventh, from RED's guide to panning). It leaves the face alone within the first share of
  `zone` from the crop's middle and never lets it pass the second. Where the speaker moves faster than the camera may,
  it cuts: an instant reframe, taken where holding the face at the edge of its zone would cost more than `cutAfter`
  seconds of it. A reframe costs nothing on a frame where a punch-in starts or ends, since the picture cuts there
  anyway and never falls within the cut report's shortest piece (1.2 s) of another cut (cut_costs()). The path is
  the cheapest one under those rules (follow()), found over every frame of the piece at once, since the camera knows
  the future. The eyes' height is followed the same way within `eyeZone`, with no cut.
- **The size at every cut.** Each stretch between two cuts (an edit cut or a reframe) takes one of three sizes,
  `cutChange` apart (1/1.15, 1 and 1.15 times the usual framing), so the size changes by 15 percent at every cut
  with the pace rule's punch-ins inside their stretch (levels()). A punch-in is 1.15 on whatever size its stretch has,
  so a stretch that holds one takes a size the enlargement limit leaves room for.
- **The eyes level.** The zoom is taken about the eyes' place, which the follow keeps at the same height in the frame,
  and each piece's follow starts where the eyes sat at the end of the piece before.
- **The frame rate.** A clip plays at its profile's `fps` row: a number, or the source's own rate up to a limit
  (clip_fps()). A video insert is brought to that rate with no repeated frame (conform()).
"""
import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np

from cutroom import profiles

STEPS = 2          # the grid's steps a frame at the speed limit, so the path can also move at half of it
MOVE_COST = 1.0    # the cost of moving the crop by its own width: small, so the camera holds where nothing asks a move
LEVEL_COST = {1.0: 0.0, "in": 1.0, "out": 2.0}  # the usual size first, then the closer one, then the wider


def cut_costs(n, fps, cut_after, at, apart):
    """What a reframe costs on each frame of a piece: nothing where the picture cuts anyway (`at`, the frames where a
    punch-in starts or ends), `cut_after` seconds at the edge of the zone elsewhere and no reframe within `apart`
    seconds of the piece's ends or of those frames, so no stretch of picture runs shorter than a piece may."""
    costs = np.full(n, cut_after * fps if cut_after is not None else np.inf)
    gap = int(round(apart * fps))
    for f in [0, n, *at]:
        costs[max(f - gap + 1, 0):min(f + gap, n)] = np.inf
    for f in at:
        if 0 < f < n:
            costs[f] = 0.0
    return costs


def follow(target, scale, speed, zone, cuts, fps, bounds=None, start=None):
    """The cheapest path of the crop's centre along one piece: (path, frames where it cuts).

    target: the face's place each frame (source px); scale: the crop's size each frame that `zone` is a share of;
    speed: the furthest the path may move in one frame without a cut; zone: (inner, outer) shares of `scale`;
    cuts: what a cut costs on each frame (cut_costs()), or None for no cut; bounds: (lo, hi) each frame, where the
    centre keeps the crop inside the source; start: (place, weight) the first frame is drawn towards."""
    target, scale, speed = (np.asarray(v, float) for v in (target, scale, speed))
    n = len(target)
    d_in, d_out = zone
    # The grid's step: most frames may move STEPS of it, a frame whose limit is lower (under a push) fewer.
    moving = speed[speed > 0]
    step = (float(np.percentile(moving, 10)) if len(moving) else 1.0) / STEPS
    lo = float(np.min(target - d_out * scale))
    hi = float(np.max(target + d_out * scale))
    if bounds is not None:
        lo, hi = max(lo, float(np.min(bounds[0]))), min(hi, float(np.max(bounds[1])))
    if hi <= lo:
        return np.full(n, float(np.median(target))), []
    grid = np.arange(lo, hi + step, step)
    m = len(grid)
    ks = np.floor(speed / step + 1e-9).astype(int)
    kmax = int(ks.max())
    cut_cost = np.full(n, np.inf) if cuts is None else np.asarray(cuts, float)

    def cost(i):
        off = np.abs(grid - target[i]) / scale[i]
        c = np.where(off <= d_in, 0.0, ((off - d_in) / (d_out - d_in)) ** 2)
        c[off > d_out + 1e-9] = np.inf
        if bounds is not None:
            c[(grid < bounds[0][i] - 1e-6) | (grid > bounds[1][i] + 1e-6)] = np.inf
        return c

    acc = cost(0)
    if start is not None:
        acc = acc + start[1] * ((grid - start[0]) / scale[0]) ** 2
    if not np.isfinite(acc).any():
        acc = np.where(np.isfinite(acc), acc, 0.0) + np.abs(grid - target[0])
    back = np.zeros((n, m), np.int32)
    by_cut = np.zeros((n, m), bool)
    idx = np.arange(m)
    for i in range(1, n):
        best = np.full(m, np.inf)
        arg = idx.copy()
        for dk in range(-min(kmax, ks[i]), min(kmax, ks[i]) + 1):
            moved = np.full(m, np.inf)
            if dk >= 0:
                moved[dk:] = acc[:m - dk]
            else:
                moved[:dk] = acc[-dk:]
            moved += MOVE_COST * abs(dk) * step / scale[i]
            better = moved < best
            best[better] = moved[better]
            arg[better] = idx[better] - dk
        j = int(np.argmin(acc))
        cut = acc[j] + cut_cost[i]
        take = cut < best
        best[take] = cut
        arg[take] = j
        by_cut[i] = take
        here = cost(i)
        if not np.isfinite(best + here).any():
            # Nothing in the zone can be reached: the nearest place to the target, by a cut where one is allowed.
            here = np.where(np.isfinite(here), here, 0.0) + np.abs(grid - target[i]) / scale[i]
        back[i] = arg
        acc = best + here
    j = int(np.argmin(acc))
    path, cuts = np.empty(n), []
    for i in range(n - 1, 0, -1):
        path[i] = grid[j]
        if by_cut[i, j]:
            cuts.append(i)
        j = back[i, j]
    path[0] = grid[j]
    cuts = sorted(cuts)
    # Each stretch between cuts is eased with a Gaussian of a quarter second, which starts and stops a move gently and
    # never makes it faster.
    sigma = 0.25 * fps
    ker = np.exp(-0.5 * (np.arange(-3 * sigma, 3 * sigma + 1) / sigma) ** 2)
    ker /= ker.sum()
    out = path.copy()
    for a, b in zip([0, *cuts], [*cuts, n]):
        if b - a > 1:
            pad = len(ker) // 2
            out[a:b] = np.convolve(np.pad(path[a:b], pad, mode="edge"), ker, mode="valid")[:b - a]
    return out, cuts


def levels(stretches, change, cap, fits, fixed=()):
    """The size of each stretch between cuts, as a factor on the usual framing: 1/(1 + change), 1 or 1 + change.

    stretches: [(zoom at its first frame, at its last, its largest)] before the size, in playing order; cap: the
    largest zoom a frame may take (None for no limit); fits(level, stretch): whether the crop stays inside the source;
    fixed: stretches whose size stays 1. Every cut changes the size by `change` or more where some choice allows it;
    elsewhere the choice that misses by least."""
    sizes = [1.0, 1 + change, 1 / (1 + change)]
    costs = [LEVEL_COST[1.0], LEVEL_COST["in"], LEVEL_COST["out"]]
    big = 1e6
    acc, back = None, []
    for k, (z0, z1, zmax) in enumerate(stretches):
        here = []
        for L, c in zip(sizes, costs):
            ok = (k in fixed) == (L == 1.0) if k in fixed else (cap is None or L * zmax <= cap + 1e-6) and fits(L, k)
            here.append(c if ok else big)
        if acc is None:
            acc = here
            back.append([0, 0, 0])
            continue
        p0, p1, _ = stretches[k - 1]
        new, arg = [], []
        for b, L in enumerate(sizes):
            best, at = np.inf, 0
            for a, Lp in enumerate(sizes):
                ratio = max(Lp * p1, L * z0) / min(Lp * p1, L * z0)
                miss = max(0.0, 1 + change - ratio) if ratio < 1 + change - 1e-6 else 0.0
                total = acc[a] + here[b] + (100 + 1000 * miss if miss else 0)
                if total < best:
                    best, at = total, a
            new.append(best)
            arg.append(at)
        acc = new
        back.append(arg)
    b = int(np.argmin(acc))
    out = [b]
    for k in range(len(stretches) - 1, 0, -1):
        b = back[k][b]
        out.append(b)
    return [sizes[b] for b in reversed(out)]


# ---------------------------------------------------------------- the frame rate

def source_fps(video):
    """The video's own frame rate (its average rate), as a float."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate",
                          "-of", "json", str(video)], capture_output=True, text=True, check=True).stdout
    rate = json.loads(out)["streams"][0]["avg_frame_rate"]
    return float(Fraction(rate)) if rate and rate != "0/0" else 30.0


def clip_fps(plan):
    """The rate a clip plays at: its profile's `fps` row, a number or the source's own rate up to the row's `max`."""
    row = profiles.value(plan.get("profile") or "calm", "fps")
    if not isinstance(row, dict):
        return row or 30
    from cutroom.takes import picture

    rate = source_fps(picture(plan))   # the recording's, or the first take's
    if row.get("max"):
        rate = min(rate, float(row["max"]))
    # A camera's 29.97 plays as 30, as the renderer counts whole frames a second.
    return int(round(rate)) if abs(rate - round(rate)) < 0.05 else rate


def source_file(path):
    """A plan's path to a recording, as the scripts find it: absolute, or from the working folder or the repository."""
    p = Path(path).expanduser()
    return p if p.is_absolute() or p.exists() else Path(__file__).resolve().parent.parent / p


def rate_filter(rate, fps):
    """ffmpeg's filter that brings a picture at `rate` to `fps` with no repeated frame, or None where the two are one:
    a rate within a five-hundredth of it (29.97 for 30) plays its own frames at `fps`, a faster one drops frames
    evenly and a slower one has frames made between its own by motion."""
    if abs(rate - fps) < 0.01:
        return None
    if abs(rate - fps) / fps < 0.002:
        return f"setpts=N/({fps:g}*TB),fps={fps:g}"
    return f"fps={fps:g}" if rate > fps else f"minterpolate=fps={fps:g}:mi_mode=mci:mc_mode=aobmc:vsbmc=1"


def conform(src, fps, out):
    """An insert brought to the clip's rate with no repeated frame (rate_filter()). Returns `out`, kept until the
    source changes."""
    src, out = Path(src), Path(out)
    vf = rate_filter(source_fps(src), fps)
    if vf is None:
        return src
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-an", "-vf", vf, "-c:v", "libx264", "-crf", "16",
                    "-preset", "medium", "-pix_fmt", "yuv420p", str(out)], check=True)
    return out


def repeated_frames(video, start=None, dur=None, box=None, before=()):
    """The frames of `video` (from `start` for `dur` s, inside `box` [x, y, w, h] where one is given, after the filters
    `before`) that ffmpeg's mpdecimate takes for repeats of the one before: (repeated, frames read), counted by a
    showinfo before mpdecimate and one after it."""
    cut = (["-ss", f"{start:.3f}"] if start is not None else []) + (["-t", f"{dur:.3f}"] if dur is not None else [])
    chain = (["crop={2}:{3}:{0}:{1}".format(*box)] if box else []) + [f for f in ",".join(before).split(",") if f]
    log = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *cut, "-i", str(video), "-an", "-vf",
                          ",".join([*chain, "showinfo", "mpdecimate", "showinfo"]), "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    read = len(re.findall(rf"Parsed_showinfo_{len(chain)} [^\n]*\bn:\s*\d+", log))
    kept = len(re.findall(rf"Parsed_showinfo_{len(chain) + 2} [^\n]*\bn:\s*\d+", log))
    return read - kept, read
