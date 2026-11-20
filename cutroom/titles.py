"""cutroom titles: the lines a video carries, each checked against what the video says (DESIGN-2.md 6.2).

  cutroom titles DIR [--real FILE] [--brief FILE] [--keep N,N,N]

DIR is a clip's folder: its plan.json and the titles.json a session writes there, about twelve
candidates across six families, in the words the profile's viewer uses (the speaker's own for `talk`,
a loose spoken sentence for `stream` and `ad`):

  {"candidates": [
    {"id": "t01", "family": "claim", "goes": "title",
     "text": "Why most startups die in their second year",
     "search": ["startups second year"], "pays": [120, 134]}, ...]}

- `family`: claim, number, stake, contrast, name or question (the question the video answers).
- `goes`: where the line goes. `layer` is the line on the first frame, `title` the post's title,
  `cover` the line set on the cover.
- `search`: the words a viewer would type to find the video.
- `pays`: the word range of the edit that delivers what the line promises, as [first, last] word
  indices of the source transcript, as every edit is written. They do not move when the edit does.

Each candidate passes or fails five checks, with the reason for each failure:

- Paid: every word of `pays` plays in the edit (a word the plan's `cut` takes out may sit inside
  it, but the line quotes none of them: no three words of the line in a row are said in `pays` only
  by words the plan cuts); a number in the line is said in those words, as digits or as words; a
  name is spelt as the captions spell it.
- Front-loaded: each of the `search` words ends within the first `front` characters.
- Sized: a title fits each of the plan's placements (its `post` row in cutroom/profiles.py: 100
  characters for YouTube with the search words in the first 50, 44 for Meta's primary text, 150
  for the opening of a LinkedIn post, one line for TikTok, one sentence for X, five hashtags for
  Reels); a layer holds ten words and fits two lines of the sticker at its smallest size inside
  the band; a cover holds four words.
- Adds: a layer whose words are the first seconds spoken, in order, adds nothing the footage lacks;
  it fails when `repeat` of its words (four in five) are found so.
- Plain: no word in capitals unless the recording spells it so (an acronym such as AI), one
  exclamation mark at most, none of the phrases Meta names and no request for a like or a comment.

The numbers are the profile's `titles` row; a profile with none (calm) checks no titles. It writes
DIR/titles.check.json with every check. With --real it writes the reader's folder for the viewer's
read (6.2 step 3): DIR/titles.read/ holds only viewer.txt, the brief's `viewer` sentence, and
lines.txt, the passing candidates mixed among real titles from the placement, numbered. The key
to which line is which is DIR/titles.key.json, outside the folder. --real names a file of real
titles, one a line (the first column of a .tsv, whose other columns go into the key). Two passing
candidates whose lines read the same in lines.txt are named in a warning, since the reader would see
one line twice.

--keep takes the reader's picks in its order, as line numbers of the reader's folder or as
candidate ids. Real titles among them are passed over; the first three candidates are kept. The
first is the default: it writes the plan's `titles` (the post's `title`, the default's `family`,
the `cover` line and the three `kept`) and, where the default goes to the layer, the layer's text.
The other two are the children of the slot their `goes` names (`layer` or `title`), each differing
from the parent in that slot alone; a kept cover line is no child, since `cutroom package` draws the
cover. Each kept line carries the cover line it is posted with: its own text for a cover line, else
the next passing cover line that was not kept. On `youtube` all three go into Test & compare, each
with its cover (post_copy() and draw_covers(), which cutroom/package.py calls).
"""
import argparse
import difflib
import json
import random
import re
from functools import lru_cache
from pathlib import Path

from cutroom import profiles
from cutroom.report_opening import ROOT, SIZES, band_box, find_path, sticker_style

FAMILIES = ["claim", "number", "stake", "contrast", "name", "question"]
GOES = ["layer", "title", "cover"]
FIELDS = ["id", "family", "goes", "text", "search", "pays", "note"]
FONT = ROOT / "renderer" / "public" / "fonts" / "InterVariable.woff2"  # the sticker's sans (renderer/src/theme.ts)

# Headlines that withhold what a story is or exaggerate it, the two kinds Meta lowers ("Further Reducing
# Clickbait in Feed", its newsroom, 4 August 2016; its Content Distribution Guidelines), in the phrases
# that carry them, "You won't believe" first. A line that holds one fails Plain.
BAIT = ["you won't believe", "you will not believe", "you'll never believe", "you will never believe",
        "you've got to see", "you have to see", "will shock you", "what happened next", "what happens next",
        "and saw this", "blow your mind"]
# A request for a like, a reaction, a comment, a share, a tag or a vote: the engagement bait Meta lowers
# ("Fighting Engagement Bait on Facebook", its newsroom, 18 December 2017, whose example is "LIKE this if
# you're an Aries!"), in the feeds' own words for it.
ASKS = [r"\b(like|react to) (this|if)\b", r"\bcomment (below|if|yes|with)\b", r"\bin the comments\b",
        r"\btag (a|your|someone)\b", r"\bshare (this|with|if)\b", r"\bvote (for|with|in)\b",
        r"\b(smash|hit|tap) (that|the) (like|subscribe)\b", r"\bsubscribe\b", r"\bfollow (for|me)\b"]

ONES = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                   "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
SCALES = {"hundred": 100, "thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}
SENTENCE_END = re.compile(r"[.!?:][\"')\]”’]*$")


class TitlesError(Exception):
    """A wrong call: a missing or misshapen file, or a plan whose profile checks no titles."""


# ---------------------------------------------------------------- reading

def read_json(path, what):
    try:
        return json.loads(Path(path).read_text())
    except OSError as e:
        raise TitlesError(f"cannot read {what} {path}: {e.strerror}") from None
    except json.JSONDecodeError as e:
        raise TitlesError(f"{path} is not JSON: {e.msg} at line {e.lineno}, column {e.colno}") from None


def candidates_of(data):
    """The candidates of a titles.json, each with an id; raises TitlesError for a misshapen one."""
    if not isinstance(data, dict) or not isinstance(data.get("candidates"), list):
        raise TitlesError('titles.json holds {"candidates": [...]}')
    out, seen = [], set()
    for k, c in enumerate(data["candidates"]):
        where = f"candidate {k + 1}"
        if not isinstance(c, dict):
            raise TitlesError(f"{where} is not an object")
        for key in c:
            if key not in FIELDS:
                near = difflib.get_close_matches(key, FIELDS, n=1, cutoff=0.6)
                raise TitlesError(f"`{key}` of {where} is not a field of a candidate"
                                  + (f"; did you mean `{near[0]}`" if near else f" (the fields: {', '.join(FIELDS)})"))
        c = {"id": f"t{k + 1:02d}", **c}
        for key, allowed in (("family", FAMILIES), ("goes", GOES)):
            if c.get(key) not in allowed:
                near = difflib.get_close_matches(str(c.get(key)), allowed, n=1)
                raise TitlesError(f"`{c.get(key)}` is not a {key} of a line ({where})"
                                  + (f"; did you mean `{near[0]}`" if near else "") + f" (the {key}s: {', '.join(allowed)})")
        if not isinstance(c.get("text"), str) or not c["text"].strip():
            raise TitlesError(f"{where} has no text")
        if str(c["id"]).isdigit() or c["id"] in seen:
            raise TitlesError(f"the id `{c['id']}` of {where} is " + ("taken" if c["id"] in seen else "only digits, "
                              "which --keep reads as a line of the reader's folder"))
        seen.add(c["id"])
        if isinstance(c.get("search"), str):
            c["search"] = [c["search"]]
        out.append(c)
    return out


def played(plan, words):
    """Every word the edit plays, in playing order: its index, its caption (with the plan's fixes), its
    start in edit seconds and whether it starts a sentence. From the plan's segments where `cutroom plan`
    wrote them, else from its edit's word ranges."""
    cut = set(plan.get("cut", []))
    fixes = {int(k): v for k, v in (plan.get("captions") or {}).get("fixes", {}).items()}
    pieces = [(s["w"], s["a"], s["b"]) for s in plan["segments"]] if plan.get("segments") else \
        [(p["words"], words[p["words"][0]]["s"], words[p["words"][1]]["e"]) for p in plan["edit"]]
    out, t = [], 0.0
    for (i0, i1), a, b in pieces:
        for i in range(i0, i1 + 1):
            if i in cut:
                continue
            first = not out or i == i0 or bool(SENTENCE_END.search(out[-1]["text"]))
            out.append({"i": i, "text": fixes.get(i, words[i]["w"]), "s": t + max(words[i]["s"] - a, 0.0), "first": first})
        t += b - a
    return out


# ---------------------------------------------------------------- words

def bare(word):
    """A word without the punctuation around it or a possessive."""
    return re.sub(r"['’]s$", "", re.sub(r"^[^\w]+|[^\w]+$", "", word))


def tokens(text):
    """The line's words, lowercased, for comparing with what is said."""
    return [t for t in (bare(w).lower().replace("’", "'") for w in text.split()) if t]


def repeat_share(line, said):
    """The share of a line's words found, in order, among the words `said` (each a word as spoken): 1.0 for a line
    said word for word. A layer repeats the spoken opening where this reaches the `titles` row's `repeat`, under the
    Adds check here and NO-LAYER in cutroom/candidates.py alike."""
    words, heard = tokens(line), [t for w in said for t in tokens(w)]
    if not words:
        return 0.0
    matched = sum(b.size for b in difflib.SequenceMatcher(None, words, heard, autojunk=False).get_matching_blocks())
    return matched / len(words)


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", " ".join(text.split())) if s]


def numbers(ws):
    """The numbers in a run of words, as values: digits (13, 1,000, 92%) and number words (one, twenty five). A run of
    two numbers under a hundred, the first ten or more, is also read as a year is said: "eighteen fifty-nine" is 1859."""
    out, run = set(), []

    def year():
        groups, open_ = [], False   # numbers under a hundred: a tens word takes the ones word after it
        for w in run:
            if w in SCALES:
                return
            if open_ and ONES.get(w, 10) < 10:
                groups[-1] += ONES[w]
                open_ = False
            else:
                groups.append(ONES.get(w, TENS.get(w)))
                open_ = w in TENS
        if len(groups) == 2 and 10 <= groups[0] <= 99 and 1 <= groups[1] <= 99:
            out.add(float(groups[0] * 100 + groups[1]))

    def close():
        if run:
            year()
            total = current = 0
            for w in run:
                if w in SCALES:
                    if SCALES[w] == 100:
                        current = max(current, 1) * 100
                    else:
                        total, current = total + max(current, 1) * SCALES[w], 0
                else:
                    current += ONES.get(w, TENS.get(w, 0))
            out.add(float(total + current))
            run.clear()

    for w in ws:
        for part in w.lower().split("-"):
            part = re.sub(r"[^\w.,%$]", "", part)
            digits = re.search(r"\d[\d,]*(\.\d+)?", part)
            if digits:
                close()
                out.add(float(digits.group().replace(",", "")))
            elif re.sub(r"\W", "", part) in ONES or re.sub(r"\W", "", part) in TENS or re.sub(r"\W", "", part) in SCALES:
                run.append(re.sub(r"\W", "", part))
            else:
                close()
    close()
    return out


def runs(ix):
    """Sorted word indices as runs: "320 to 342, 350"."""
    ix, out = sorted(ix), []
    for i in ix:
        if out and i == out[-1][1] + 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return ", ".join(f"{a}" if a == b else f"{a} to {b}" for a, b in out)


def shout(word):
    """A word of two letters or more, all in capitals."""
    letters = [ch for ch in word if ch.isalpha()]
    return len(letters) >= 2 and all(ch.isupper() for ch in letters)


# ---------------------------------------------------------------- the sticker and the cover, measured as drawn

@lru_cache(maxsize=None)
def font(size):
    """Inter at the sticker's weight, with the optical size Chrome gives it (the type size, at most 32)."""
    from PIL import ImageFont

    f = ImageFont.truetype(str(FONT), size)
    f.set_variation_by_axes([min(size, 32), 700])  # the axes are optical size, then weight
    return f


def width(text, size):
    """The width of a line as the renderer measures it: Inter 700 with a tracking of -0.01 em."""
    return font(size).getlength(text) - 0.01 * size * len(text)


def wrap(text, size, max_w):
    """The lines a text breaks into at `size` inside `max_w`, as stickerLines in renderer/src/overlays/Cards.tsx
    breaks them: each paragraph word by word; a paragraph of two lines is split where its longer line is shortest."""
    out = []
    for para in text.split("\n"):
        ws, lines, cur = para.split(), [], ""
        for w in ws:
            nxt = f"{cur} {w}" if cur else w
            if cur and width(nxt, size) > max_w:
                lines.append(cur)
                cur = w
            else:
                cur = nxt
        if cur:
            lines.append(cur)
        if len(lines) == 2:
            lines = min(([" ".join(ws[:k]), " ".join(ws[k:])] for k in range(1, len(ws))),
                        key=lambda pair: max(width(pair[0], size), width(pair[1], size)))
        out += lines
    return out


def sticker_lines(text, size, fmt="9x16"):
    """The lines of a layer drawn as the sticker at `size` inside the band."""
    band, st = band_box(fmt), sticker_style()
    return wrap(text, size, band["x1"] - band["x0"] - 2 * st["padX"] * size)


def grid(fmt):
    """The part of a cover a feed's grid shows, [x0, y0, x1, y1]: the centre 3:4 of an upright frame, which Reels
    shows on its grid (DESIGN-2.md 4.3), else the whole frame."""
    w, h = SIZES[fmt]
    if fmt == "9x16":
        gh = round(w * 4 / 3)
        return [0, (h - gh) // 2, w, (h + gh) // 2]
    return [0, 0, w, h]


def cover_box(text, fmt, sizes, face=None):
    """Where the cover's line goes: the largest type size in `sizes` at which it fits two lines inside the grid's
    width and in the room the face leaves, which is the grid below the face, or above it where that room is larger.
    Everything keeps a margin of the zone's side share of the frame's shorter edge. The box sits at the foot of its
    room. Without a face the room is the whole grid; where no size fits the room the smallest goes at the grid's
    foot. `face` is (x, y, w, h). Returns (size, lines, [x0, y0, x1, y1] of the box)."""
    st = sticker_style()
    x0, y0, x1, y1 = grid(fmt)
    margin = round(profiles.ZONE["side"] * min(SIZES[fmt]))
    inner = x1 - x0 - 2 * margin
    room = (y0 + margin, y1 - margin)
    if face:
        room = max((face[1] + face[3] + margin, y1 - margin), (y0 + margin, face[1] - margin), key=lambda r: r[1] - r[0])

    def layout(size):
        lines = wrap(text, size, inner - 2 * st["padX"] * size)
        return lines, len(lines) * st["lineHeight"] * size + 2 * st["padY"] * size

    for size in range(sizes[1], sizes[0] - 1, -2):
        lines, box_h = layout(size)
        widest = max(width(line, size) for line in lines)  # a word wider than the line is not broken
        if len(lines) <= 2 and box_h <= room[1] - room[0] and widest <= inner - 2 * st["padX"] * size:
            break
    else:
        size, room = sizes[0], (y0 + margin, y1 - margin)
        lines, box_h = layout(size)
    box_w = max(width(line, size) for line in lines) + 2 * st["padX"] * size
    left = (x0 + x1 - box_w) / 2
    return size, lines, [round(left), round(room[1] - box_h), round(left + box_w), round(room[1])]


def draw_cover(frame, text, fmt, out, sizes):
    """The cover: the frame with the line set large in the sticker's look (black words on a white box) inside the
    grid's centre, clear of the widest face YuNet finds on it. `frame` is read whole before `out` is written, so the
    two may be one file."""
    import numpy as np
    from PIL import Image, ImageDraw

    from cutroom.report_opening import detect_faces

    st = sticker_style()
    img = Image.open(frame).convert("RGB")
    if img.size != SIZES[fmt]:
        img = img.resize(SIZES[fmt])
    faces = detect_faces(np.ascontiguousarray(np.asarray(img)[:, :, ::-1]))
    size, lines, (bx0, by0, bx1, by1) = cover_box(" ".join(text.split()), fmt, sizes, faces[0][:4] if faces else None)
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([bx0, by0, bx1, by1], radius=round(st["radius"] * size), fill="white",
                           outline=(0, 0, 0), width=2)
    f, line_h = font(size), st["lineHeight"] * size
    ascent, descent = f.getmetrics()
    for k, line in enumerate(lines):
        x = (bx0 + bx1 - width(line, size)) / 2
        # The baseline as CSS sets it: the glyphs' height centred in the line's height.
        y = by0 + st["padY"] * size + k * line_h + (line_h - ascent - descent) / 2 + ascent
        for ch in line:  # drawn letter by letter, so the tracking matches the renderer's
            draw.text((x, y), ch, font=f, fill="black", anchor="ls")
            x += f.getlength(ch) - 0.01 * size
    img.save(out, quality=92)
    return Path(out)


# ---------------------------------------------------------------- the checks

class Context:
    """What every check reads about one clip: its profile's numbers, its placements and what it says."""

    def __init__(self, plan, words, placements):
        self.plan, self.words = plan, words
        self.profile = plan.get("profile") or "calm"
        self.n = profiles.value(self.profile, "titles")
        self.placements = placements
        self.spoken = played(plan, words)
        cut = set(plan.get("cut", []))
        self.plays = {i for p in plan["edit"] for i in range(p["words"][0], p["words"][1] + 1)} - cut
        self.cut = cut
        # The captions' words (a fix may hold several) and their names: a word they capitalise inside a sentence, or
        # one with a capital past its first letter.
        self.captions, self.names = set(), {}
        for w in self.spoken:
            for k, part in enumerate(w["text"].split()):
                b = bare(part)
                self.captions.add(b.lower())
                if b and b != "I" and not b.startswith("I'") and (any(ch.isupper() for ch in b[1:])
                                                                   or (b[0].isupper() and not (w["first"] and k == 0))):
                    self.names[b.lower()] = b
        fixes = (plan.get("captions") or {}).get("fixes", {}).values()
        self.capitals = {bare(w) for w in [x["w"] for x in words] + [x for f in fixes for x in f.split()] if shout(bare(w))}
        layer = profiles.resolve(plan).get("layer") or profiles.value(self.profile, "layer") or {}
        self.layer_px = (layer.get("size") or profiles.STICKER["size"])[0]
        self.opening = [w for w in self.spoken if w["s"] < self.n["opening"]]


def cut_quote(text, pays, cx, fixes):
    """The word indices of `pays` the line quotes that only the plan's `cut` holds: each run of three of the line's
    words in a row that three cut words in a row of the range say and no three playing words in a row say."""
    def said(ix):
        out = [(i, bare(fixes.get(i, cx.words[i]["w"])).lower().replace("’", "'")) for i in ix]
        return [(i, w) for i, w in out if w]

    span = range(pays[0], pays[1] + 1)
    heard = said(i for i in span if i in cx.plays)
    heard = {tuple(w for _, w in heard[k:k + 3]) for k in range(len(heard) - 2)}
    gone = said(i for i in span if i in cx.cut)
    cut = {tuple(w for _, w in gone[k:k + 3]): [i for i, _ in gone[k:k + 3]] for k in range(len(gone) - 2)
           if gone[k + 2][0] - gone[k][0] == 2}
    line = tokens(text)
    return {i for k in range(len(line) - 2) for run in [tuple(line[k:k + 3])]
            if run in cut and run not in heard for i in cut[run]}


def check_paid(c, cx):
    why, pays = [], c.get("pays")
    if not (isinstance(pays, list) and len(pays) == 2 and all(isinstance(i, int) for i in pays) and pays[0] <= pays[1]):
        return ["names no `pays` range [first, last] of word indices"]
    if pays[1] >= len(cx.words) or pays[0] < 0:
        return [f"its `pays` {pays} lies outside the transcript's words 0 to {len(cx.words) - 1}"]
    wanted = set(range(pays[0], pays[1] + 1)) - cx.cut
    missing = wanted - cx.plays
    if missing:
        why.append(f"its `pays` {pays} lies outside the edit: words {runs(missing)} do not play")
    fixes = {int(k): v for k, v in (cx.plan.get("captions") or {}).get("fixes", {}).items()}
    quoted = cut_quote(c["text"], pays, cx, fixes)
    if quoted:
        why.append(f"it quotes words {runs(quoted)}, which the plan's `cut` takes out")
    said = numbers([fixes.get(i, cx.words[i]["w"]) for i in sorted(wanted)])
    for n in sorted(numbers(c["text"].split()) - said):
        why.append(f"the number {n:,.12g} is not said in words {pays[0]} to {pays[1]}")
    ws = c["text"].split()
    for k, w in enumerate(ws):
        b = bare(w)
        if not b or b == "I" or b.startswith("I'"):
            continue
        low = b.lower()
        first = k == 0 or bool(SENTENCE_END.search(ws[k - 1]))
        if low in cx.names and b != cx.names[low]:
            why.append(f"`{b}` is spelt `{cx.names[low]}` in the captions")
        elif (any(ch.isupper() for ch in b[1:]) or (b[0].isupper() and not first)) and low not in cx.captions:
            joined = (low + bare(ws[k + 1]).lower()) if k + 1 < len(ws) else None
            near = cx.names.get(joined) or next(iter(difflib.get_close_matches(low, list(cx.names), n=1, cutoff=0.8)), None)
            if near:
                why.append(f"`{b}` is spelt `{cx.names.get(near, near)}` in the captions")
    return why


def check_front(c, cx, front=None):
    front = front or cx.n["front"]
    if not c.get("search"):
        return ["names no words a viewer would type (`search`)"]
    why, text = [], c["text"].replace("’", "'").lower()
    for s in c["search"]:
        m = re.search(r"(?<!\w)" + re.escape(s.replace("’", "'").lower()) + r"(?!\w)", text)
        if not m:
            why.append(f"`{s}` is not in the line")
        elif m.end() > front:
            why.append(f"`{s}` ends at character {m.end()}, past the first {front}")
    return why


def check_sized(c, cx):
    n, text, why = cx.n, " ".join(c["text"].split()), []
    count = len(tokens(c["text"]))
    if c["goes"] == "cover":
        if count > n["coverWords"]:
            why.append(f"a cover holds {n['coverWords']} words; this holds {count}")
        return why
    if c["goes"] == "layer":
        if count > n["layerWords"]:
            why.append(f"a layer holds {n['layerWords']} words; this holds {count}")
        lines = sticker_lines(c["text"], cx.layer_px)
        if len(lines) > n["layerLines"]:
            why.append(f"it takes {len(lines)} lines of the sticker at {cx.layer_px} px inside the band, "
                       f"where {n['layerLines']} fit")
        return why
    for p in cx.placements:
        post = profiles.PLACEMENTS[p]["post"][1] or {}
        if "title" in post and len(text) > post["title"]:
            why.append(f"{p}: {len(text)} characters, past the title's {post['title']}")
        if "front" in post:
            why += [f"{p}: {line}" for line in check_front(c, cx, post["front"]) if "ends at character" in line]
        if "primaryText" in post and len(text) > post["primaryText"]:
            why.append(f"{p}: {len(text)} characters, past the primary text's {post['primaryText']}")
        if "first" in post and len(text) > post["first"]:
            why.append(f"{p}: {len(text)} characters, past the {post['first']} that open a post")
        if "titleLine" in post and "\n" in c["text"].strip():
            why.append(f"{p}: the title is the caption's first line and this breaks into several")
        if "sentences" in post and len(sentences(text)) > post["sentences"]:
            why.append(f"{p}: {len(sentences(text))} sentences, where its post carries {post['sentences']}")
        if "hashtags" in post and len(re.findall(r"#\w+", text)) > post["hashtags"]:
            why.append(f"{p}: more than {post['hashtags']} hashtags")
    return why


def check_adds(c, cx):
    if c["goes"] != "layer":
        return None
    share = repeat_share(c["text"], [w["text"] for w in cx.opening])
    if share >= cx.n["repeat"]:
        return [f"{share:.0%} of its words are the first {cx.n['opening']:g} s spoken, in order: "
                f"\"{' '.join(w['text'] for w in cx.opening)}\""]
    return []


def check_plain(c, cx):
    why, text = [], c["text"]
    loud = [bare(w) for w in text.split() if shout(bare(w)) and bare(w) not in cx.capitals]
    if loud:
        why.append(f"{', '.join(f'`{w}`' for w in loud)} in capitals, where the recording does not spell "
                   f"{'it' if len(loud) == 1 else 'them'} so")
    if text.count("!") > cx.n["exclamations"]:
        why.append(f"{text.count('!')} exclamation marks, where {cx.n['exclamations']} is the most")
    low = text.replace("’", "'").lower()
    why += [f"`{p}` is a phrase Meta names as clickbait" for p in BAIT if p in low]
    asks = [m.group() for a in ASKS for m in [re.search(a, low)] if m]
    if asks:
        why.append(f"asks for a like or a comment (`{asks[0]}`)")
    return why


CHECKS = [("paid", check_paid), ("front", check_front), ("sized", check_sized), ("adds", check_adds),
          ("plain", check_plain)]


def check(c, cx):
    """One candidate's checks: each {"passes", "why"}, `adds` None where the line is not a layer."""
    out = {}
    for name, fn in CHECKS:
        why = fn(c, cx)
        out[name] = None if why is None else {"passes": not why, "why": why}
    return {**{k: c[k] for k in ("id", "family", "goes", "text", "search", "pays") if k in c},
            "passes": all(v["passes"] for v in out.values() if v), "checks": out}


# ---------------------------------------------------------------- the reader's folder and what is kept

def real_titles(path):
    """[(title, source)] from a file of real titles: one a line, or a .tsv whose first column is the title."""
    try:
        lines = Path(path).read_text().splitlines()
    except OSError as e:
        raise TitlesError(f"cannot read the real titles {path}: {e.strerror}") from None
    out = []
    for line in lines:
        title, _, source = line.partition("\t")
        if title.strip() and title.strip() != "title":
            out.append((title.strip(), source.strip()))
    return out


def shown(text):
    """A line as the reader's folder shows it: on one line, without hashtags, which real titles carry and
    candidates do not."""
    return " ".join(w for w in text.split() if not w.startswith("#"))


def same_words(passing):
    """A warning for each passing candidate whose line, as the reader's folder shows it, an earlier one carries."""
    first, out = {}, []
    for r in passing:
        line = shown(r["text"])
        if line in first:
            out.append(f"! {first[line]} and {r['id']} carry the same words, so the reader sees one line twice: "
                       "change one")
        else:
            first[line] = r["id"]
    return out


def reader(folder, key, viewer, passing, real, among, seed):
    """Write the reader's folder and its key; returns the files written."""
    rng = random.Random(seed)
    picked = rng.sample(real, min(len(real), among * len(passing)))
    lines = [{"candidate": r["id"], "text": shown(r["text"])} for r in passing] + \
            [{"real": t, "source": s, "text": shown(t)} for t, s in picked]
    rng.shuffle(lines)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():
        if old.name not in ("viewer.txt", "lines.txt"):
            raise TitlesError(f"the reader's folder {folder} holds {old.name}; it may hold only viewer.txt and lines.txt")
    (folder / "viewer.txt").write_text(viewer.strip() + "\n")
    (folder / "lines.txt").write_text("".join(f"{n}. {x['text']}\n" for n, x in enumerate(lines, 1)))
    key.write_text(json.dumps({"folder": folder.name, "seed": seed,
                               "lines": [{"n": n, **{k: v for k, v in x.items() if k != "text"}}
                                         for n, x in enumerate(lines, 1)]}, indent=2, ensure_ascii=False) + "\n")
    return [folder / "viewer.txt", folder / "lines.txt", key]


def keep(picks, results, key, many):
    """The kept lines from the reader's picks; returns (kept, notes)."""
    lines = {str(x["n"]): x for x in (key or {}).get("lines", [])}
    by_id = {r["id"]: r for r in results}
    kept, notes = [], []
    for p in picks:
        if p.isdigit():
            if p not in lines:
                raise TitlesError(f"line {p} is not a line of the reader's folder" if key else
                                  "there is no reader's folder to read a line number from: run `cutroom titles DIR --real FILE` first")
            if "real" in lines[p]:
                notes.append(f"line {p} is a real title: {lines[p]['real']}")
                continue
            p = lines[p]["candidate"]
        if p not in by_id:
            raise TitlesError(f"`{p}` is not a candidate of titles.json")
        if not by_id[p]["passes"]:
            raise TitlesError(f"`{p}` fails its checks and cannot be kept")
        if p not in [k["id"] for k in kept]:
            kept.append(by_id[p])
    if len(kept) < many:
        fill = [r for r in results if r["passes"] and r not in kept][:many - len(kept)]
        notes.append(f"the picks hold {len(kept)} candidates; " + (f"the next {len(fill)} passing in titles.json's "
                     "order fill the rest" if fill else "no other line passes"))
        kept += fill
    return kept[:many], notes


def kept_titles(kept, results):
    """The plan's `titles` from the kept lines (DESIGN-2.md 6.2 step 4)."""
    ids = {k["id"] for k in kept}
    others = iter([r["text"] for r in results if r["passes"] and r["goes"] == "cover" and r["id"] not in ids])
    own = [k["text"] for k in kept if k["goes"] == "cover"]
    first = own[0] if own else next(others, None)  # the default's cover: a kept cover line before any other
    out = [{"id": k["id"], "goes": k["goes"], "family": k["family"], "text": k["text"],
            "cover": k["text"] if k["goes"] == "cover" else first if n == 0 else next(others, first)}
           for n, k in enumerate(kept)]
    title = next((k["text"] for k in out if k["goes"] == "title"), None) or \
        next((k["text"] for k in out if k["goes"] != "cover"), out[0]["text"])
    return {"title": title, "family": out[0]["family"], "cover": out[0]["cover"], "kept": out}


# ---------------------------------------------------------------- the post and the cover, for package.py

LABELS = {"shorts": "YouTube Shorts title", "tiktok": "TikTok caption", "reels": "Instagram Reels caption",
          "reels-ad": "Reels ad primary text", "tiktok-ad": "TikTok ad primary text", "linkedin": "LinkedIn",
          "x": "X", "youtube": "YouTube titles for Test & compare"}
BODY = {"tiktok": "tiktok", "reels": "reels", "linkedin": "linkedin"}  # the plan's own `post` text under the title


def placements_of(plan, brief=None):
    """Where the video goes: the plan's placements, else the brief's, else its profile's usual ones."""
    return list(plan.get("placements") or (brief or {}).get("placements")
                or profiles.value(plan.get("profile") or "calm", "placements") or [])


def post_copy(plan, placements):
    """Each placement's post from the plan's kept titles, within its size: [(label, text, warnings)]. Empty for a
    plan with no titles, whose post package.py writes from its `post` fields as it always has. A placement's
    title opens its post; the plan's own `post` text for that placement (a caption's or a LinkedIn post's
    body) follows it."""
    titles = plan.get("titles") or {}
    kept = [k["text"] for k in titles.get("kept") or []]
    title = titles.get("title") or (kept[0] if kept else None)
    if not title:
        return []
    written, out = plan.get("post") or {}, []
    for p in placements:
        rule = profiles.PLACEMENTS[p]["post"][1]
        if not rule or p not in LABELS:
            continue
        warn = []
        if p == "youtube":
            out.append((LABELS[p], "\n".join(f"{k}. {t}" for k, t in enumerate(kept or [title], 1)), warn))
            if written.get("youtube"):
                out.append(("YouTube description", written["youtube"], []))
            continue
        if "primaryText" in rule:
            text = next((t for t in [title, *kept] if len(t) <= rule["primaryText"]), None)
            if text is None:
                out.append((LABELS[p], "", [f"! no kept line fits the {rule['primaryText']} characters of {p}'s primary text"]))
                continue
        elif "sentences" in rule:
            text = next((t for t in [title, *kept] if len(sentences(t)) <= rule["sentences"]), None)
            if text is None:
                out.append((LABELS[p], "", [f"! no kept line is one sentence, which {p}'s post carries"]))
                continue
        else:
            text = title
            body = (written.get(BODY.get(p)) or "").strip()
            if body and not body.startswith(title):
                text = f"{title}\n\n{body}"
        if "title" in rule and len(text) > rule["title"]:
            warn.append(f"! {p}: the title runs {len(text)} characters, past {rule['title']}")
        if "first" in rule and len(title) > rule["first"]:
            warn.append(f"! {p}: the title runs past the {rule['first']} characters that open the post")
        if "hashtags" in rule and len(re.findall(r"#\w+", text)) > rule["hashtags"]:
            warn.append(f"! {p}: the caption holds more than {rule['hashtags']} hashtags")
        out.append((LABELS[p], text, warn))
    return out


def draw_covers(frame, fmt, plan, placements):
    """Set the kept cover lines on a cover frame that package.py took: the cover line on cover.<fmt>.jpg and, for
    `youtube` in 16:9, the second and third kept lines' covers beside it for Test & compare. Returns the files
    written; none for a plan with no cover line."""
    titles, frame = plan.get("titles") or {}, Path(frame)
    sizes = (profiles.value(plan.get("profile") or "calm", "titles") or profiles.TITLES)["coverPx"]
    jobs = [(frame, titles.get("cover"))]
    if "youtube" in placements and fmt == "16x9" and titles.get("kept"):
        kept = titles["kept"]
        jobs = [(frame, kept[0].get("cover") or titles.get("cover"))] + \
               [(frame.with_name(f"cover.{fmt}.{k}.jpg"), x.get("cover")) for k, x in enumerate(kept[1:], 2)]
    written = []
    for out, line in reversed(jobs):  # the frame itself last, since the others are drawn from it
        if line:
            written.append(draw_cover(frame, line, fmt, out, sizes))
        elif out != frame:
            out.write_bytes(frame.read_bytes())
            written.append(out)
    return written[::-1]


# ---------------------------------------------------------------- the verb

def brief_of(d, path):
    for p in ([Path(path)] if path else [d / "brief.json", d.parent / "brief.json", d.parent.parent / "brief.json"]):
        if p.is_file():
            return read_json(p, "the brief"), p
    if path:
        raise TitlesError(f"cannot read the brief {path}")
    return None, None


def parse(argv):
    ap = argparse.ArgumentParser(prog="cutroom titles", description="Check the candidate lines of DIR/titles.json "
                                 "against the plan's edit and captions, write the reader's folder and keep three.")
    ap.add_argument("dir", type=Path, help="the clip's folder, with plan.json and titles.json")
    ap.add_argument("--titles", type=Path, help="the candidates (default DIR/titles.json)")
    ap.add_argument("--real", type=Path, help="real titles from the placement, one a line or a .tsv's first column; "
                    "with it the reader's folder is written")
    ap.add_argument("--brief", type=Path, help="brief.json, for the viewer sentence and the placements "
                    "(default: DIR's, else its project's)")
    ap.add_argument("--keep", help="the reader's picks in its order: line numbers of the reader's folder or "
                    "candidate ids, such as 7,2,11")
    return ap.parse_args(argv)


def run(argv, as_json):
    from cutroom.cli import emit, fail, tail

    args = parse(argv)
    d = args.dir.expanduser().resolve()
    files, warnings = [], []
    try:
        if not (d / "plan.json").is_file():
            raise TitlesError(f"{d} holds no plan.json")
        plan = read_json(d / "plan.json", "the plan")
        profile = profiles.known(plan.get("profile") or "calm", profiles.PROFILES, "profile")
        if profiles.value(profile, "titles") is None:
            raise TitlesError(f"`{profile}` checks no titles: write the brief's profile into the plan's `profile`")
        if not plan.get("edit"):
            raise TitlesError("the plan has no `edit` to check the lines against")
        cands = candidates_of(read_json(args.titles or d / "titles.json", "the titles"))
        from cutroom.voice import spine_words   # a narration's words are its voice.words.json (cutroom/make.py)

        words = read_json(find_path(spine_words(plan), d, d.parent.parent), "the transcript")["words"]
        brief, brief_path = brief_of(d, args.brief)
        places = placements_of(plan, brief)
        for p in places:
            profiles.known(p, profiles.PLACEMENTS, "placement")
        cx = Context(plan, words, places)
        results = [check(c, cx) for c in cands]
        passing = [r for r in results if r["passes"]]
        n = cx.n
        report = {"plan": str(d / "plan.json"), "profile": profile, "placements": places,
                  "numbers": n, "passing": len(passing), "candidates": results}
        (d / "titles.check.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        files.append(d / "titles.check.json")
        if len(passing) < n["keep"]:
            warnings.append(f"! {len(passing)} lines pass, where {n['keep']} are kept: write more candidates")
        warnings += same_words(passing)
        kept, notes = None, []
        key_path = d / "titles.key.json"
        if args.keep:
            key = read_json(key_path, "the reader's key") if key_path.is_file() else None
            kept, notes = keep([p.strip() for p in args.keep.split(",") if p.strip()], results, key, n["keep"])
            plan["titles"] = kept_titles(kept, results)
            default = plan["titles"]["kept"][0]
            if default["goes"] == "layer":
                field = "layer" if "layer" in plan or "hook" not in plan else "hook"
                plan[field] = {**(plan.get(field) or {}), "text": default["text"]}
                notes.append(f"the layer's text is now the default line: {default['text']}")
            (d / "plan.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n")
            files.append(d / "plan.json")
        elif args.real:
            viewer = (brief or {}).get("viewer")
            if not viewer:
                viewer = profiles.words(profile, "who") or ""
                warnings.append(f"! no brief with a `viewer` sentence: the reader is told the profile's own, \"{viewer}\"")
            real = real_titles(args.real)
            if len(real) < n["among"] * len(passing):
                warnings.append(f"! {len(real)} real titles, fewer than {n['among']} for each of the {len(passing)} "
                                "passing lines")
            files += reader(d / "titles.read", key_path, viewer, passing, real, n["among"], f"{plan.get('id', d.name)}")
        else:
            warnings.append("! no real titles given (--real FILE): the reader's folder was not written")
    except (TitlesError, profiles.ProfileError) as e:
        return fail("titles", 2, str(e), as_json)

    code = 4 if warnings else 0
    if as_json:
        emit("titles", code, files, warnings, passing=len(passing), candidates=results,
             kept=plan.get("titles") if kept else None, notes=notes)
        return code
    print(f"{profile}, for {', '.join(places) or 'no placement'}: {len(passing)} of {len(results)} lines pass")
    for r in results:
        print(f"  {'pass' if r['passes'] else 'FAIL'}  {r['id']:<5} {r['goes']:<6} {r['family']:<9} {shown(r['text'])}")
        for name, v in r["checks"].items():
            for why in (v or {}).get("why", []):
                print(f"          {name}: {why}")
    if kept:
        print("kept, the default first:")
        for k in plan["titles"]["kept"]:
            print(f"  {k['id']:<5} {k['goes']:<6} {k['family']:<9} {shown(k['text'])}"
                  + (f"  (cover: {k['cover']})" if k["cover"] and k["cover"] != k["text"] else ""))
    for note in notes:
        print(note)
    tail([str(f) for f in files], warnings)
    return code
