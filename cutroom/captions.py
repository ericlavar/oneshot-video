"""Caption timing, reading speed and contrast under every profile but `calm` (DESIGN-2.md 5.3, the captions table).

The renderer lays the pages out and draws them (renderer/src/captions/layout.ts and Captions.tsx). This module holds
what both sides of that need in Python: the props render.py hands the renderer and the same rules as the renderer
applies them, so the reports read each page where it was drawn. Every number is the profile's `captionTiming` row
(cutroom/profiles.py). Under `calm` the props carry none and the renderer times pages as it always did.

- **Which preset.** Where the captions name an `opening` preset that differs from their own (DESIGN.md 4.3 item 5:
  `verdict` under every profile built on `attention`), the pages whose first word starts inside the opening, the first
  `seconds` of the edit, are drawn in it and the pages after them in the clip's own preset, so the switch falls
  between two pages. Each page keeps its own preset's size, lead and scrim, inside the band at the profile's smallest
  size (page_groups()). Where the opening's preset lays one to three words a page (`PAGE_WORDS`), as `verdict` does,
  its pages are word pages whatever the row: at least a lone word's time, or as long as their words take to say where
  they are said faster than `cps` (`WORD_PAGES`), since five sixths of a second for each would outrun the speech.

- **Arrival.** A page shows from the frame `lead` before its first word (the preset's own lead where shorter), never
  before the clip's first frame and never later than `lateFrames` after it. A cut inside that window takes the
  page's arrival onto it, where the page still has the time it needs before the next can arrive.
- **How long.** A page stays `hold` past its last word, as far as the next page's arrival. It stays at least `word`
  for one word and `page` for several and long enough to be read at `cps` characters a second (spaces counted);
  where the next page would arrive sooner, that page arrives later, up to the end of its own window. `max` at most.
  Where the row has `speech` (word pages), a page whose words are said faster than `cps` is read in time once it
  shows for as long as they take to say, from its first word's start to its last word's end.
- **Cuts.** A page that would end within `cut` of a cut ends on it, where its words have been said, it keeps its
  shortest time and the next page has not arrived.
- **Which words.** The preset groups the words into pages on breath and clause. Where a page would still be read
  faster than `cps` or shown for less than its shortest time, its words and those of the page each side of it are
  split into pages again, where some split lets every one of them pass (balance()). The words keep their times.
- **Contrast.** render.py measures the picture under the captions (under()): the brightest tenth of each cell of a
  grid, twice a second, from the plates as the layout lays them and from each cutaway's own frames where it plays
  (cutroom/broll.py), so a page over bright stock gets the scrim it needs. A page whose words, the unspoken ones at the
  preset's dimming included, would read under `contrast` to 1 against the brightest cell under it gets a scrim, the
  preset's own or a dark one, at the opacity that reaches it (scrim_alpha()).

Every time is held in whole frames: a page shows on the frames from `first` up to `end`; the renderer gets
showFrom and showTo a hundredth of a frame before them.
"""
import math
import re
import subprocess
from pathlib import Path

import numpy as np

from cutroom import profiles

EVERY = 0.5                 # s between the samples of the picture under the captions
CELLS = (20, 20)            # columns and rows of the grid the picture under the captions is read on
SCRIM = {"bg": "rgba(10,10,10,0)", "radius": 14, "padX": 22, "padY": 12}  # a page's scrim where its preset has none
STEP = 0.05                 # the scrim's opacity is raised in these steps until the page reads
MARGIN = 1.05               # and reads with this to spare, since the grid and the reports' boxes differ a little


def row(plan):
    """The profile's `captionTiming` row, or None under `calm`."""
    return profiles.value(plan.get("profile") or "calm", "captionTiming")


def timing_props(plan, fps, cuts):
    """What the renderer gets as `captions.timing`, or None under `calm`: the row with the language's reading speed,
    the clip's frame rate and the edit seconds of its cuts."""
    r = row(plan)
    if not r:
        return None
    lang = plan.get("language", "en")
    return {**{k: v for k, v in r.items() if k != "cps"}, "cps": r["cps"].get(lang, r["cps"]["default"]),
            "fps": fps, "cuts": sorted(round(float(c), 4) for c in cuts)}


def opening(cap):
    """What the renderer gets as `captions.opening` from a plan's resolved captions: the preset of the pages whose first
    word starts inside the opening, as a Hydra caption id draws it, the second the opening ends and `wordPages` where
    that preset lays one to three words a page; None where the captions name none or name their own preset."""
    from cutroom.report_opening import presets

    if not cap.get("opening"):
        return None
    style = profiles.caption_style(cap["opening"])
    if style == profiles.caption_style(cap["preset"]):
        return None
    words = presets()[style["preset"].lower()]["chunk"]["maxWords"] <= profiles.PAGE_WORDS[1]
    return {**style, "until": profiles.OPENING["seconds"], **({"wordPages": True} if words else {})}


def page_groups(cap, fmt, tokens=None):
    """The words of each page with the preset that draws it and whether it is timed as a word page whatever the row, as
    layout.ts pageGroups() gives them: [(preset, tokens, word page)]. `cap` is a format's `captions` props (the preset,
    the smallest size, the opening, the timing); `tokens` are its tokens where they are not in it. Each preset groups
    its words (report_opening.group_pages()) and, under a timing, gives them again (balance()). With an opening, its
    preset lays its pages over all the words, as word pages where it has `wordPages`; those whose first word starts
    before `until` are drawn in it and the clip's preset lays the words after them."""
    from cutroom.report_opening import drawn_preset, group_pages

    tokens = cap["tokens"] if tokens is None else tokens

    def lay(toks, q, timing):
        gs = group_pages(toks, q)
        return balance(gs, q, timing) if timing else gs

    head, first, timing = [], cap.get("opening"), cap.get("timing")
    if first:
        q = drawn_preset({"preset": first["preset"], "minPx": cap.get("minPx"),
                          "unspokenOpacity": first.get("unspokenOpacity")}, fmt)
        word = bool(first.get("wordPages") and timing)
        own = {**timing, "page": timing["word"], "speech": True} if word else timing
        head = [(q, g, word) for g in lay(tokens, q, own) if g[0]["start"] < first["until"]]
    used = sum(len(g) for _, g, _ in head)
    p = drawn_preset(cap, fmt)
    return head + [(p, g, False) for g in lay(tokens[used:], p, timing)]


# ---------------------------------------------------------------- when each page may show

class Clock:
    """The frames a page may show on under a profile's timing, counted as layout.ts counts them: from `lead` before its
    first word, never before the clip's first frame, to `lateFrames` after it; for `word` or `page` at least and long
    enough to be read at `cps`, or under `speech` as long as its words take to say where that is shorter."""

    def __init__(self, timing, lead_ms):
        self.t, self.fps = timing, timing["fps"]
        self.lead = min(lead_ms / 1000, timing["lead"])
        self.cuts = [math.floor(c * self.fps + 0.5) for c in timing["cuts"]]

    def early(self, start, lead_ms=None):
        lead = self.lead if lead_ms is None else min(lead_ms / 1000, self.t["lead"])
        return max(math.ceil((start - lead) * self.fps - 1e-6), 0)

    def late(self, start):
        return math.floor(start * self.fps + 1e-6) + self.t["lateFrames"]

    def need(self, chars, words, said, word=False):
        """The frames a page of `chars` characters and `words` words, said over `said` seconds, needs; `word` times it
        as a word page whatever the row."""
        least = self.t["word"] if words == 1 or word else self.t["page"]
        read = min(chars / self.t["cps"], said) if self.t["speech"] or word else chars / self.t["cps"]
        return math.ceil(max(least, read) * self.fps - 1e-6)

    def arrive(self, start, need, late_next, before, lead_ms=None):
        """A page's first frame: on a cut inside its window where it keeps `need` frames before `late_next` (the latest
        the next page may arrive, None for the last page), else its earliest; after the page before it and later where
        that page needs the time, as far as this page's own window allows. `before` is that page's first frame and the
        frame its need runs to, or None. `lead_ms` is the page's own preset's lead where it differs from the clock's."""
        e, l = self.early(start, lead_ms), self.late(start)
        a = next((c for c in self.cuts if e <= c <= l and (late_next is None or late_next - c >= need)), e)
        if before:
            a = max(a, before[0] + 1, min(before[1], l))
        return a

    def lay(self, pages):
        """[(first frame, need)] of pages laid in order; `pages` are [(first word's start, chars, words, last word's
        end[, the lead of the page's own preset in ms, whether it is a word page whatever the row])]."""
        out = []
        for k, (start, chars, words, end, *own) in enumerate(pages):
            lead_ms, word = own or (None, False)
            need = self.need(chars, words, end - start, word)
            late_next = self.late(pages[k + 1][0]) if k + 1 < len(pages) else None
            before = (out[-1][0], out[-1][0] + out[-1][1]) if out else None
            out.append((self.arrive(start, need, late_next, before, lead_ms), need))
        return out


# ---------------------------------------------------------------- which words a page holds

def balance(groups, preset, timing):
    """The preset's pages, with the words of those that would be read too fast or shown too briefly given again, as
    layout.ts balancePages() does. A page falls short by the frames its need (Clock.need()) runs past the next page's
    arrival, the pages laid in order as time_pages() lays them. Around each page that falls short, the words of it and
    the page each side of it are split into pages again: the split that falls short by the fewest frames, then breaks
    off a clause the fewest times, then keeps the most of the preset's own breaks, then has the fewest pages, then the
    earliest breaks. Each page of a split fits the preset's lines (`maxChars` times `maxLines`) and holds at most
    `maxWords` words or one whole sentence, one speaker and no break the plan wrote inside it. A split is taken where
    none of its pages, nor the page before it, falls short and the pages in all fall short by fewer frames. `groups`
    are lists of tokens in order; the result is too."""
    from cutroom.report_opening import CLAUSE_OPENERS, SENTENCE_END

    clock = Clock(timing, preset["leadMs"])
    room = preset["chunk"]["maxChars"] * preset["chunk"]["maxLines"]
    most = preset["chunk"]["maxWords"]

    def chars(g):
        return sum(len(t["text"]) for t in g) + len(g) - 1

    def fits(g, before):
        whole = (before is None or SENTENCE_END.search(before["text"])) and SENTENCE_END.search(g[-1]["text"])
        return ((len(g) <= most or bool(whole)) and all(t.get("speaker") == g[0].get("speaker") for t in g)
                and not any(t.get("breakAfter") for t in g[:-1]))

    def on_clause(t, u):
        return bool(SENTENCE_END.search(t["text"]) or re.search(r"[,;:]$", t["text"])
                    or re.sub(r"[^\w']", "", u["text"]).lower() in CLAUSE_OPENERS)

    def lay(gs):
        return clock.lay([(g[0]["start"], chars(g), len(g), g[-1]["end"]) for g in gs])

    def shorts(gs):
        laid = lay(gs)
        return [max(0, laid[k][0] + laid[k][1] - laid[k + 1][0]) for k in range(len(laid) - 1)] + [0]

    def split(tokens, before, prior, late_after, breaks):
        """(frames short, pages) of the best split of `tokens`, laid after the page `prior` (its first frame and the
        frame its need runs to, or None) and before a page whose latest arrival is `late_after` (None at the end)."""
        m = len(tokens)
        best = [{} for _ in range(m + 1)]   # at each token: {(first frame, need's end) of the page before it: key}
        best[0][prior] = (0, 0, 0, 0, ())
        for j in range(m):
            for state, key in best[j].items():
                for i in range(j + 1, m + 1):
                    g = tokens[j:i]
                    if chars(g) > room:
                        break
                    if not fits(g, tokens[j - 1] if j else before):
                        continue
                    need = clock.need(chars(g), len(g), g[-1]["end"] - g[0]["start"])
                    late_next = clock.late(tokens[i]["start"]) if i < m else late_after
                    a = clock.arrive(g[0]["start"], need, late_next, state)
                    short = max(0, state[1] - a) if state else 0
                    if i == m and late_after is not None:
                        short += max(0, a + need - late_after)
                    cand = (key[0] + short, key[1] + (i < m and not on_clause(tokens[i - 1], tokens[i])),
                            key[2] - (i in breaks), key[3] + 1, key[4] + (i,))
                    here = (a, a + need)
                    if here not in best[i] or cand < best[i][here]:
                        best[i][here] = cand
        if not best[m]:
            return None
        key = min(best[m].values())
        out, a = [], 0
        for b in key[4]:
            out.append(tokens[a:b])
            a = b
        return key[0], out

    gs = [list(g) for g in groups]
    while True:
        now = shorts(gs)
        changed = False
        for k in [k for k, s in enumerate(now) if s]:
            a, b = max(k - 1, 0), min(k + 1, len(gs) - 1)
            laid = lay(gs)
            prior = (laid[a - 1][0], laid[a - 1][0] + laid[a - 1][1]) if a else None
            late_after = clock.late(gs[b + 1][0]["start"]) if b + 1 < len(gs) else None
            window, breaks = [], set()
            for g in gs[a:b + 1]:
                window += g
                breaks.add(len(window))
            found = split(window, gs[a - 1][-1] if a else None, prior, late_after, breaks)
            if found is None or found[0]:
                continue
            fresh = gs[:a] + found[1] + gs[b + 1:]
            if sum(shorts(fresh)) < sum(now):
                gs, changed = fresh, True
                break
        if not changed:
            return gs


# ---------------------------------------------------------------- when each page shows

def time_pages(pages, timing, lead_ms):
    """Each page's first frame and end frame (exclusive), as layout.ts timePages() gives them. `pages` are dicts with
    `start` and `end` (its first word's start and its last word's end, edit seconds), `chars` (its text with spaces)
    and `words`, with `preset` where the page names the preset that draws it and `wordPage` where it is a word page
    whatever the row; `lead_ms` is the preset's own lead for a page that names none. Returns the pages with `first`,
    `endFrame`, `from` and `to`."""
    clock = Clock(timing, lead_ms)
    fps = timing["fps"]
    reach = timing["cut"] * fps
    laid = clock.lay([(p["start"], p["chars"], p["words"], p["end"], p["preset"]["leadMs"] if "preset" in p else lead_ms,
                       p.get("wordPage", False)) for p in pages])
    for k, p in enumerate(pages):
        a, need = laid[k]
        nxt = laid[k + 1][0] if k + 1 < len(pages) else None
        said = math.ceil(p["end"] * fps - 1e-6)
        # Half a second past its last word, or as long as it needs, as far as the next page's arrival.
        end = max(math.ceil((p["end"] + timing["hold"]) * fps - 1e-6), a + need)
        if nxt is not None:
            end = min(end, nxt)
        near = [c for c in clock.cuts if abs(c - end) <= reach and c != end and c >= said and c - a >= need
                and (nxt is None or c <= nxt)]
        if near:
            end = min(near, key=lambda c: (abs(c - end), c))
        end = max(min(end, a + math.floor(timing["max"] * fps + 0.5)), a)
        p.update({"first": a, "endFrame": end, "from": (a - 0.01) / fps, "to": (end - 0.01) / fps})
    return pages


# ---------------------------------------------------------------- the picture under the captions

def srgb_lum(rgb):
    """WCAG relative luminance of sRGB values (0 to 255, RGB on the last axis)."""
    c = np.asarray(rgb, float) / 255
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return c @ np.array([0.2126, 0.7152, 0.0722])


def lum_to_grey(lum):
    """The sRGB grey level (0 to 255) of a relative luminance."""
    return 255 * (lum * 12.92 if lum <= 0.0031308 else 1.055 * lum ** (1 / 2.4) - 0.055)


def contrast(a, b):
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def rgb_of(css):
    """(r, g, b, alpha) of '#RRGGBB' or 'rgba(r,g,b,a)'."""
    if css.startswith("#"):
        return int(css[1:3], 16), int(css[3:5], 16), int(css[5:7], 16), 1.0
    r, g, b, *a = [float(v) for v in re.findall(r"[\d.]+", css)]
    return r, g, b, a[0] if a else 1.0


def reads(text_hex, opacity, grey):
    """The page's contrast against a grey picture under it (sRGB level): its words and its unspoken ones where the
    preset dims them (CSS opacity mixes in sRGB)."""
    rgb = rgb_of(text_hex)[:3]
    lum_bg = float(srgb_lum([grey] * 3))
    c = contrast(float(srgb_lum(rgb)), lum_bg)
    if 0 < opacity < 1:
        c = min(c, contrast(float(srgb_lum([opacity * v + (1 - opacity) * grey for v in rgb])), lum_bg))
    return c


def scrim_alpha(text_hex, opacity, lum, scrim_bg, target):
    """The scrim's opacity a page takes over a picture whose brightest tenth has luminance `lum`: the preset's own
    where that reads at `target` with MARGIN to spare, else raised in STEPs until it does, at most 0.95; 0 where the
    preset has no scrim and the picture alone reads."""
    r, g, b, alpha = rgb_of(scrim_bg)
    grey = lum_to_grey(lum)
    while alpha < 0.95 - 1e-9 and reads(text_hex, opacity, alpha * (r + g + b) / 3 + (1 - alpha) * grey) < target * MARGIN:
        alpha = round(alpha + STEP, 4)
    return round(alpha, 4)


def under(clip_dir, fmt, props, size):
    """The picture under the captions, as the renderer gets it in `captions.under`: for each sample EVERY s apart, the
    luminance of the brightest tenth of each cell of a CELLS grid over the frame, from the plates laid as the layout
    lays them (the whole frame, or the parts of split and strip on the palette's ground) and each cutaway's own
    picture in its box while it plays."""
    from cutroom import broll

    W, H = size
    q = 4
    w, h = W // q, H // q
    pal = palette(props.get("palette", "paper"))
    ground = np.array(rgb_of(pal["ground"])[:3], np.uint8)
    parts = []
    if props.get("split"):
        parts = [(props["split"]["game"]["src"], props["split"]["game"]["box"]),
                 (props["split"]["face"]["src"], props["split"]["face"]["box"])]
    elif props.get("strip"):
        parts = [(props["plate"], props["strip"]["box"])]
    elif props.get("plate"):
        parts = [(props["plate"], [0, 0, W, H])]   # a plan with no camera has no plate: its cutaways on the ground
    n = int(math.ceil(props["durationInFrames"] / props["fps"] / EVERY)) + 1
    canvas = np.empty((n, h, w, 3), np.uint8)
    canvas[:] = ground
    for src, (x, y, bw, bh) in parts:
        x0, y0, pw, ph = x // q, y // q, max(bw // q, 1), max(bh // q, 1)
        # The plate as staged in the clip's public folder, else as reframe.py wrote it beside the plan.
        path = Path(clip_dir) / "public" / src
        path = path if path.exists() else Path(clip_dir) / Path(src).name
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf",
                              f"fps={1 / EVERY},scale={pw}:{ph}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True, check=True).stdout
        frames = np.frombuffer(raw, np.uint8)[:len(raw) // (pw * ph * 3) * pw * ph * 3].reshape(-1, ph, pw, 3)
        m = min(len(frames), n)
        canvas[:m, y0:y0 + ph, x0:x0 + pw] = frames[:m, :h - y0, :w - x0]
        if 0 < m < n:
            canvas[m:, y0:y0 + ph, x0:x0 + pw] = frames[m - 1, :h - y0, :w - x0]
    for cut in props.get("broll") or []:
        x, y, bw, bh = cut["box"]
        x0, y0, pw, ph = x // q, y // q, max(bw // q, 1), max(bh // q, 1)
        for k in range(n):
            if cut["from"] <= k * EVERY < cut["to"]:
                # A graphic has no file of its own before the render: the ground stands for it.
                seen = broll.picture_at(clip_dir, cut, k * EVERY, (pw, ph), props["fps"])
                if seen is not None:
                    canvas[k, y0:y0 + ph, x0:x0 + pw] = seen[:h - y0, :w - x0]
    cols, rows = CELLS
    lum = srgb_lum(canvas)
    out = []
    for k in range(n):
        cells = [[round(float(np.percentile(lum[k, r * h // rows:(r + 1) * h // rows, c * w // cols:(c + 1) * w // cols], 90)), 4)
                  for c in range(cols)] for r in range(rows)]
        out.append(cells)
    return {"every": EVERY, "cells": [cols, rows], "lum": out}


def page_lum(under_props, box, frm, to, size):
    """The brightest cell under a page's box [x, y, w, h] across the samples it shows over (renderer's pageLum)."""
    W, H = size
    cols, rows = under_props["cells"]
    x, y, w, h = box
    c0, c1 = max(int(x * cols // W), 0), min(int(math.ceil((x + w) * cols / W)), cols)
    r0, r1 = max(int(y * rows // H), 0), min(int(math.ceil((y + h) * rows / H)), rows)
    lum = under_props["lum"]
    k0 = max(int(math.floor(frm / under_props["every"])), 0)
    k1 = min(int(math.ceil(to / under_props["every"])), len(lum) - 1)
    vals = [lum[k][r][c] for k in range(k0, k1 + 1) for r in range(r0, r1) for c in range(c0, c1)]
    return max(vals) if vals else 0.0


def palette(name):
    from cutroom.report_opening import palettes

    return palettes()[name]


class Drawn:
    """A format's props as report_opening.caption_pages() reads a rendered clip, before it is rendered."""

    def __init__(self, props):
        from cutroom.report_opening import SIZES

        self.props, self.fmt = props, props["format"]
        self.W, self.H = SIZES[self.fmt]

    def span_at(self, t):
        from cutroom.report_opening import span_at

        return span_at(self.props, t)


def scrims(clip_dir, props):
    """Each page's scrim opacity, in the order the renderer lays the pages out: the scrim of the page's own preset where
    the page reads at the row's contrast on it, else raised until it does (scrim_alpha()), against the brightest cell
    of the picture under the page's lines across the whole width they may take, while it shows."""
    from cutroom.report_opening import caption_pages, safe_area

    drawn = Drawn(props)
    pages, _ = caption_pages(drawn)
    seen = under(clip_dir, drawn.fmt, props, (drawn.W, drawn.H))
    pal = palette(props.get("palette", "paper"))
    safe = safe_area(drawn.fmt)
    out = []
    for pg in pages:
        p = pg["preset"]
        # The page's box as the reports estimate it, a line taller and the whole width, since the renderer measures
        # its words and may set them on one line more.
        x, y, w, h = pg["box"]
        line = round(pg["size"] * p["lineHeight"])
        box = [safe["x0"], y - line, safe["x1"] - safe["x0"], h + 2 * line]
        lum = page_lum(seen, box, pg["from"], pg["to"], (drawn.W, drawn.H))
        text = pal["cool"] if pg["tokens"][0].get("speaker") == "B" else pal["text"]
        out.append(scrim_alpha(text, p["unspokenOpacity"], lum, (p.get("scrim") or SCRIM)["bg"],
                               props["captions"]["timing"]["contrast"]))
    return out
