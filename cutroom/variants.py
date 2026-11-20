"""cutroom variants: children of a clip that each differ from their parent in one slot (DESIGN.md 4.2 item 4) and the
row each exported clip carries (DESIGN.md 4.4 item 2).

  cutroom variants CLIP [--opener in-order|FIRST-LAST] [--layer TEXT|ID] [--hold SECONDS|all] [--length N[,N...]]
                        [--caption PRESET] [--layout USE] [--title ID] [--kept]

CLIP is a clip's folder or its plan.json. Each option writes one child and an option given twice writes two:

- opener: what plays first. `in-order` leaves the cold open out, so the passage plays from its start. FIRST-LAST
  (word indices, such as 384-393) puts a cold open on those words first, in place of the parent's own.
- layer: another line for the first frame. Where it names a kept line of the plan's `titles` (by its id or its text),
  the child's titles lead with that line, as `cutroom titles --keep` writes them when that line is picked first.
- hold: how long the layer stays, in seconds from the first frame or `all` (DESIGN.md 4.3 item 3).
- length: a shorter cut, with the edit's parts N left out, counted from 1 in the plan's order. A cold open is left
  out by the opener and never by the length.
- caption: another caption preset (references/captions.md) or a Hydra caption id (DESIGN.md 4.3 item 5).
- layout: `speaker`, `split` or `strip`, for every format of the plan that can be drawn so (DESIGN.md 4.3 item 4).
- title: a kept line that goes to the post's title, by its id; the child's titles lead with it.
- --kept: a child for each kept line after the first, in the slot its `goes` names (`layer` or `title`), as
  DESIGN-2.md 6.2 item 4 says. A kept cover line makes no child, since `cutroom package` draws the cover.

SLOTS names the fields of a plan each slot may change. A child differs from its parent in those fields alone, with
its own `id` and `tree`: {"root", "parent", "slot", "path"}, where `path` lists each step from the root to the child
with its slot and the plan it made, so a child of a child carries its whole path. A child's folder sits beside its
parent's, named for the parent, the slot and a count (`03-river-layer1`). It holds a clone of everything in the
parent's folder but the plan and the renders (the face track, the plates, the voice and the assets), each an APFS
clone that costs no disk. render.py keys what it makes by the fields it reads, so a child's render makes again only
what its slot changes. A child whose edit changed has no `segments`: `cutroom plan` resolves it before it renders.
No part of the render reads the title, so a title child's renders are clones of its parent's. A child the same as
one that exists for the same parent and slot is not written again.

Three things warn, with exit code 4, in a child whose edit changed. A time reference (references/plan.md) that lands
in another part of the child's edit than of its parent's, or in none: a length child that leaves out the words an
overlay is timed to, or a cold open on words an overlay names without `@`. A `to` or an `until` on the child's first
word where the parent's edit starts on another, as a layer that left as the passage began leaves on the first frame
of the opener `in-order`. A kept title whose `pays` range (DIR/titles.json) no longer plays.

row() is the row `cutroom package` writes beside each exported clip as row.json (DESIGN.md 4.4 item 2). It holds what
Hydra's video row asks for that cutroom knows (Hydra's `video-finish/references/the-video-row.md`), in Hydra's ids
where its catalogues hold the value, with the profile and the title's family (DESIGN-2.md 8.6 and 6.2 item 5). It
says `"voice": "synthetic"` where the voice is made (6.3) and holds the fields the platforms' own numbers come back
into (DESIGN.md 6.6), which whoever reads the posts fills.
"""
import argparse
import copy
import hashlib
import json
import re
import subprocess
from pathlib import Path

from cutroom import layouts, profiles
from cutroom.plan import PlanError, kind, load

ROOT = Path(__file__).resolve().parent.parent
PRESETS = ROOT / "renderer" / "src" / "captions" / "presets.ts"

# The fields of a plan each slot may change. `segments` is the edit as `cutroom plan` resolves it, which a child whose
# edit changed leaves out. A line `cutroom titles` kept carries its family and its cover line in `titles`, so the
# layer and the title slots lead `titles` with the line they test.
SLOTS = {
    "opener": ("edit", "segments"),
    "layer": ("layer", "hook", "titles"),
    "hold": ("layer", "hook"),
    "length": ("edit", "segments"),
    "caption": ("captions",),
    "layout": ("layout",),
    "title": ("titles",),
}
USES = ("speaker", "split", "strip")
REF = re.compile(r"^#(\d+)(?:\.e)?(?:@(-?\d+|last))?(?:[+-][\d.]+)?$")

# Hydra's ids for what cutroom knows: its caption styles (video-finish/references/captions-and-sound.md, as DESIGN.md
# 4.3 item 5 maps them) and its layouts (video-edit/references/recipes.md). `stage` has no id of Hydra's.
HYDRA_CAPTION = {"verdict": "caption:word-key", "punch": "caption:word-key", "lecture": "caption:plain"}
HYDRA_LAYOUT = {"speaker": "layout:full", "split": "layout:split", "strip": "layout:title-strip"}

# Where the platforms' own numbers come back into a row (DESIGN.md 6.6, 4.1 item 5). Whoever posts and reads the clip
# fills them (inside Hydra `reel-post` and `reel-read`); cutroom never does.
RESULTS = {
    "posts": [],                # each post: its placement, its address, the day and its kind (a trial or a post)
    "past3s": None,             # the share of viewers past the first three seconds
    "watchShare": None,         # the average share of the clip watched
    "instagram": {"skip3s": None, "retention": None},   # the skip rate of the first three seconds; the retention chart
    "youtube": {"stayedToWatch": None, "averagePercentViewed": None, "engagedViews": None},
    "tiktok": {"retention": None},                       # its retention curve
}


class VariantsError(Exception):
    """A wrong call: a slot the parent cannot take, or a child that would not differ from it."""


# ---------------------------------------------------------------- reading a plan

def cold(edit):
    """Whether an edit opens on a cold open: a first part that plays ahead of the passage, its words played again
    later or coming after the next part's first word."""
    if len(edit) < 2:
        return False
    a, b = edit[0]["words"]
    return a > edit[1]["words"][0] or any(p["words"][0] <= b and a <= p["words"][1] for p in edit[1:])


def layer_field(plan):
    """The field a plan writes its layer in: `layer`, or `hook`, its old name."""
    return "layer" if "layer" in plan or "hook" not in plan else "hook"


def kept_line(plan, value):
    """The kept line of the plan's `titles` whose id or text is `value`, else None."""
    return next((k for k in (plan.get("titles") or {}).get("kept") or [] if value in (k.get("id"), k.get("text"))), None)


def lead(titles, line):
    """The plan's `titles` led by a kept line, as `cutroom titles --keep` writes them when that line is picked first:
    the post's title is the first kept line that goes to the title, the family and the cover are the line's own."""
    kept = [line, *[k for k in titles["kept"] if k["id"] != line["id"]]]
    title = next((k["text"] for k in kept if k["goes"] == "title"), None) or \
        next((k["text"] for k in kept if k["goes"] != "cover"), kept[0]["text"])
    return {**titles, "title": title, "family": line["family"], "cover": line.get("cover") or titles.get("cover"),
            "kept": kept}


def presets():
    """The caption presets the renderer draws (renderer/src/captions/presets.ts)."""
    body = PRESETS.read_text().split("export const PRESETS", 1)[1].split("\n};", 1)[0]
    return re.findall(r"^  (\w+): \{", body, re.M)


def plays(plan):
    """Every word index the plan's edit plays, less its `cut`."""
    return {i for p in plan.get("edit") or [] for i in range(p["words"][0], p["words"][1] + 1)} - set(plan.get("cut", []))


def refs(o, where=""):
    """Every time reference to a word in a plan: (where, the reference, the word, its occurrence)."""
    if isinstance(o, dict):
        for k, v in o.items():
            yield from refs(v, f"{where}.{k}" if where else k)
    elif isinstance(o, list):
        for k, v in enumerate(o):
            yield from refs(v, f"{where}[{k}]")
    elif isinstance(o, str):
        m = REF.match(o)
        if m:
            yield where, o, int(m.group(1)), m.group(2)


def lands(edit, word, occ):
    """The word range of the edit's part a reference lands in, picked as render.py's Timeline picks it; None where
    no part plays the word."""
    hits = [tuple(p["words"]) for p in edit if p["words"][0] <= word <= p["words"][1]]
    if not hits:
        return None
    occ = 1 if not occ else (-1 if occ == "last" else int(occ))
    return hits[occ - 1 if occ > 0 else occ] if abs(occ) <= len(hits) else hits[-1]


# ---------------------------------------------------------------- one child

def child(parent, slot, value):
    """(the child's plan without its id and tree, what changed in words). Raises VariantsError for a wrong call."""
    plan, edit = copy.deepcopy(parent), parent.get("edit") or []
    same = VariantsError(f"the parent's {slot} is {value} already, so the child would not differ from it")
    if slot in ("opener", "length") and not edit:
        raise VariantsError("the plan has no `edit` to change")
    if slot == "opener":
        rest = edit[1:] if cold(edit) else edit
        if value == "in-order":
            if rest is edit:
                raise VariantsError("the parent plays its passage in order already: it has no cold open to leave out")
            plan["edit"] = copy.deepcopy(rest)
            change = "in order: the cold open, words {} to {}, left out".format(*edit[0]["words"])
        else:
            m = re.fullmatch(r"(\d+)-(\d+)", value)
            if not m or int(m[1]) > int(m[2]):
                raise VariantsError(f"--opener takes in-order or FIRST-LAST, such as 384-393; `{value}` is neither")
            words = [int(m[1]), int(m[2])]
            if rest is not edit and edit[0]["words"] == words:
                raise same
            plan["edit"] = [{"words": words, "note": "cold open"}, *copy.deepcopy(rest)]
            change = f"a cold open on words {words[0]} to {words[1]}"
        plan.pop("segments", None)
    elif slot == "length":
        try:
            out = sorted({int(x) for x in value.split(",")})
        except ValueError:
            raise VariantsError(f"--length takes the edit's parts to leave out, such as 4,5; `{value}` is not") from None
        if any(k < 1 or k > len(edit) for k in out):
            raise VariantsError(f"the edit has parts 1 to {len(edit)}; --length {value} names others")
        if cold(edit) and 1 in out:
            raise VariantsError("part 1 is the cold open, which the opener leaves out (--opener in-order)")
        keep = [p for k, p in enumerate(edit, 1) if k not in out]
        if not keep or (cold(edit) and len(keep) == 1):
            raise VariantsError(f"--length {value} leaves nothing of the passage")
        plan["edit"] = copy.deepcopy(keep)
        plan.pop("segments", None)
        change = "{} {} left out (words {})".format("part" if len(out) == 1 else "parts", ", ".join(map(str, out)),
                                                   ", ".join("{} to {}".format(*edit[k - 1]["words"]) for k in out))
    elif slot in ("layer", "hold"):
        field = layer_field(parent)
        layer = dict(parent.get(field) or {})
        if slot == "layer":
            line = kept_line(parent, value)
            if line and line["goes"] != "layer":
                raise VariantsError(f"`{line['id']}` goes to the {line['goes']}, so its child is in the {line['goes']} slot")
            text = line["text"] if line else value
            if layer.get("text") == text:
                raise same
            plan[field] = {**layer, "text": text}
            if line:
                plan["titles"] = lead(parent["titles"], line)
            change = f"the layer: {text}".replace("\n", " / ") + (f" ({line['id']}, {line['family']})" if line else "")
        else:
            if not layer.get("text"):
                raise VariantsError("the parent has no layer to hold")
            try:
                hold = "all" if value == "all" else float(value)
            except ValueError:
                raise VariantsError(f"--hold takes seconds or all; `{value}` is neither") from None
            if hold != "all":
                hold = int(hold) if hold.is_integer() else hold
                if hold <= 0:
                    raise VariantsError("--hold takes seconds over 0, or all")
            if (profiles.resolve(parent).get("layer") or {}).get("hold") == hold and "to" not in layer:
                raise same   # the hold the parent's layer has, written or from its profile
            plan[field] = {**{k: v for k, v in layer.items() if k != "to"}, "hold": hold}
            change = "the layer held for the whole clip" if hold == "all" else f"the layer held {hold} s"
    elif slot == "caption":
        if value not in presets() and value not in profiles.CAPTION_IDS:
            raise VariantsError(f"`{value}` is not a caption preset or a Hydra caption id (the presets: "
                                f"{', '.join(presets())}; the ids: {', '.join(profiles.CAPTION_IDS)})")
        captions = parent.get("captions") or {}
        if (profiles.resolve(parent).get("captions") or {}).get("preset") == value:
            raise same   # the preset the parent's captions have, written or from its profile
        plan["captions"] = {**captions, "preset": value}
        change = f"captions in {value}"
    elif slot == "layout":
        lay = parent.get("layout") or {}
        formats = [f for f in parent.get("formats", ["9x16"]) if value == "speaker" or f in layouts.UPRIGHT]
        formats = [f for f in formats if layouts.written(lay.get(f) or {}) != value]
        if not formats:
            raise VariantsError(f"{value} is drawn on {', '.join(layouts.UPRIGHT)} only and the plan draws it already "
                                "or makes none" if value != "speaker" else same.args[0])
        plan["layout"] = {**lay, **{f: {**(lay.get(f) or {}), "use": value} for f in formats}}
        change = f"{value} in {', '.join(formats)}"
    elif slot == "title":
        line = kept_line(parent, value)
        if not line:
            raise VariantsError(f"`{value}` is not a kept line of the plan's titles: `cutroom titles DIR --keep` keeps them")
        if line["goes"] != "title":
            raise VariantsError(f"`{line['id']}` goes to the {line['goes']}, not to the title")
        if parent["titles"]["kept"][0]["id"] == line["id"]:
            raise same
        plan["titles"] = lead(parent["titles"], line)
        change = f"the title: {line['text']} ({line['id']}, {line['family']})"
    return plan, change


def kept_asks(plan):
    """(slot, id) for each kept line after the first that goes to the layer or the title."""
    kept = (plan.get("titles") or {}).get("kept") or []
    if not kept:
        raise VariantsError("the plan keeps no titles: `cutroom titles DIR --keep` keeps them")
    return [(k["goes"], k["id"]) for k in kept[1:] if k["goes"] in ("layer", "title")]


def moved(parent, plan):
    """The time references that land in another part of the child's edit than of the parent's or end something on
    the child's first word where the parent's edit starts elsewhere, in words."""
    out, first = [], plan["edit"][0]["words"][0]
    for where, ref, word, occ in refs(plan):
        was, now = lands(parent["edit"], word, occ), lands(plan["edit"], word, occ)
        if was is not None and was != now:
            out.append(f"`{where}` {ref} lands in no part of the child, since it leaves the word out" if now is None else
                       f"`{where}` {ref} lands in the part of words {now[0]} to {now[1]}, where the parent's played "
                       f"words {was[0]} to {was[1]}")
        elif where.rsplit(".", 1)[-1] in ("to", "until") and word == first != parent["edit"][0]["words"][0]:
            out.append(f"`{where}` {ref} is the child's first word, so what it ends leaves on the first frame")
    return out


def unpaid(folder, parent, plan):
    """The kept titles whose `pays` range (DIR/titles.json) plays in the parent and no longer in the child."""
    from cutroom.titles import runs

    try:
        pays = {c["id"]: c.get("pays") for c in json.loads((folder / "titles.json").read_text())["candidates"]}
    except (OSError, ValueError, KeyError, TypeError):
        return []
    out, before, after = [], plays(parent), plays(plan)
    for k in (plan.get("titles") or {}).get("kept") or []:
        r = pays.get(k.get("id"))
        if not (isinstance(r, list) and len(r) == 2):
            continue
        lost = (set(range(r[0], r[1] + 1)) & before) - after
        if lost:
            out.append(f"the kept line {k['id']} pays words {r[0]} to {r[1]}, of which {runs(lost)} no longer play: "
                       "check its titles again with `cutroom titles`")
    return out


# ---------------------------------------------------------------- the child's folder

def clone(src, dst):
    """Copy a file or a folder as an APFS clone, which costs no disk; a plain copy where the volume clones nothing."""
    if subprocess.run(["cp", "-c", "-p", "-R", str(src), str(dst)], capture_output=True).returncode:
        subprocess.run(["cp", "-p", "-R", str(src), str(dst)], check=True)


def existing(folder, parent, slot, plan):
    """The folder of a child of this parent in this slot that has the same value, else None."""
    for d in sorted(folder.parent.glob(f"{folder.name}-{slot}*")):
        try:
            other = json.loads((d / "plan.json").read_text())
        except (OSError, ValueError):
            continue
        tree = other.get("tree") or {}
        if (tree.get("parent"), tree.get("slot")) == (parent.get("id"), slot) and \
                all(other.get(f) == plan.get(f) for f in SLOTS[slot] if f != "segments"):
            return d
    return None


def write(folder, parent, slot, plan):
    """Write the child beside its parent's folder; returns (its folder, the files written)."""
    n = 1
    while (folder.parent / f"{folder.name}-{slot}{n}").exists():
        n += 1
    d, cid = folder.parent / f"{folder.name}-{slot}{n}", f"{parent['id']}-{slot}{n}"
    tree = parent.get("tree") or {}
    plan["id"] = cid
    plan["tree"] = {"root": tree.get("root") or parent["id"], "parent": parent["id"], "slot": slot,
                    "path": [*tree.get("path", []), {"slot": slot, "id": cid}]}
    d.mkdir()
    for p in sorted(folder.iterdir()):
        if p.name not in ("plan.json", "renders"):
            clone(p, d / p.name)
    files = []
    if slot == "title":
        for fmt in parent.get("formats", ["9x16"]):
            r = folder / "renders" / f"{parent['id']}-{fmt}.mp4"
            if r.is_file():
                (d / "renders").mkdir(exist_ok=True)
                clone(r, d / "renders" / f"{cid}-{fmt}.mp4")
                files.append(d / "renders" / f"{cid}-{fmt}.mp4")
    (d / "plan.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n")
    return d, [d / "plan.json", *files]


def differs(parent, plan):
    """The fields of a plan in which a child differs from its parent, its id and tree aside."""
    return [k for k in dict.fromkeys([*parent, *plan]) if k not in ("id", "tree") and parent.get(k) != plan.get(k)]


# ---------------------------------------------------------------- the verb

def parse(argv):
    ap = argparse.ArgumentParser(prog="cutroom variants", description="Write a child of a clip for each slot asked "
                                 "for, each differing from its parent in that slot alone (DESIGN.md 4.2 item 4).")
    ap.add_argument("clip", type=Path, help="the parent: a clip's folder or its plan.json")
    ap.add_argument("--opener", action="append", default=[], help="in-order, or FIRST-LAST: a cold open on those words")
    ap.add_argument("--layer", action="append", default=[], help="another line for the first frame, or a kept line's id")
    ap.add_argument("--hold", action="append", default=[], help="how long the layer stays: seconds, or all")
    ap.add_argument("--length", action="append", default=[], help="the edit's parts to leave out, counted from 1, "
                    "such as 4,5")
    ap.add_argument("--caption", action="append", default=[], help="another caption preset or Hydra caption id")
    ap.add_argument("--layout", action="append", default=[], choices=USES, help="the layout of every format that "
                    "can be drawn so")
    ap.add_argument("--title", action="append", default=[], help="a kept line that goes to the title, by its id")
    ap.add_argument("--kept", action="store_true", help="a child for each kept line after the first, in the slot "
                    "its `goes` names")
    return ap.parse_args(argv)


def run(argv, as_json):
    from cutroom.cli import emit, fail, tail

    args = parse(argv)
    path = (args.clip / "plan.json" if args.clip.is_dir() else args.clip).expanduser().resolve()
    folder = path.parent
    try:
        parent = load(path)
        if kind(parent) != "clip":
            raise VariantsError("variants are made of a clip's plan; this is a full edit's")
        if not parent.get("id"):
            raise VariantsError("the plan has no `id`, which its children's ids are made from")
        asks = [(slot, v) for slot in SLOTS for v in getattr(args, slot)]
        if args.kept:
            asks += kept_asks(parent)
        if not asks:
            raise VariantsError("name a slot: --opener, --layer, --hold, --length, --caption, --layout, --title or --kept")
        made = [(slot, value, *child(parent, slot, value)) for slot, value in asks]
    except (PlanError, VariantsError) as e:
        return fail("variants", 2, str(e), as_json)

    files, warnings, children = [], [], []
    for slot, value, plan, change in made:
        d = existing(folder, parent, slot, plan)
        if d is None:
            d, wrote = write(folder, parent, slot, plan)
            files += wrote
        else:
            plan = json.loads((d / "plan.json").read_text())
        if plan.get("edit") != parent.get("edit"):
            warnings += [f"! {plan['id']}: {w}" for w in moved(parent, plan) + unpaid(folder, parent, plan)]
        children.append({"id": plan["id"], "dir": str(d), "slot": slot, "change": change,
                         "differs": differs(parent, plan), "new": d / "plan.json" in files})

    code = 4 if warnings else 0
    if as_json:
        emit("variants", code, files, warnings, parent=parent["id"], children=children)
        return code
    print(f"{parent['id']}: {len(children)} {'child' if len(children) == 1 else 'children'}")
    for c in children:
        print(f"  {c['id']:<28} {c['slot']:<8} {c['change']}; differs in {', '.join(c['differs'])}"
              + ("" if c["new"] else " (written before)"))
    resolve = [c["id"] for c in children if "edit" in c["differs"]]
    if resolve:
        print(f"its edit changed, so `cutroom plan` resolves it before it renders: {', '.join(resolve)}")
    same = [c["id"] for c in children if c["slot"] == "title"]
    if same:
        print(f"the title changes nothing that is drawn, so its renders are its parent's: {', '.join(same)}")
    tail([str(f) for f in files], warnings)
    return code


# ---------------------------------------------------------------- the row

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def opening_line(clip_dir, edit):
    """The words of the edit's first part as the captions show them (the clip's tokens.json), else None."""
    try:
        tokens = json.loads((Path(clip_dir) / "tokens.json").read_text())
    except (OSError, ValueError):
        return None
    if not edit:
        return None
    a, b = edit[0]["words"]
    line = []
    for t in tokens:
        if not a <= t.get("src", -1) <= b:
            break
        line.append(t["text"])
    return " ".join(line) or None


def drawn(clip_dir, plan, fmt):
    """The layout a file was drawn in, from the props render.py kept (props-<format>.json), else from the plan: split
    or strip, else stage where a span puts a panel beside the speaker, else speaker."""
    props = Path(clip_dir) / f"props-{fmt}.json"
    if props.is_file():
        p = json.loads(props.read_text())
        use = "split" if p.get("split") else "strip" if p.get("strip") else None
        spans = p.get("layout") or []
    else:
        lay = (plan.get("layout") or {}).get(fmt) or {}
        use = layouts.written(lay)
        if use is None:
            return None
        use, spans = (use if use in ("split", "strip") else None), lay.get("spans") or []
    use = use or ("stage" if any(s.get("mode") == "stage" for s in spans) else "speaker")
    return {"use": use, "id": HYDRA_LAYOUT.get(use)}


def opening_report(clip_dir, plan, fmt):
    """The opening report's lines for a format where `cutroom check` wrote one, else None."""
    try:
        report = json.loads((Path(clip_dir) / "renders" / f"{plan.get('id')}-{fmt}.attention.json").read_text())
    except (OSError, ValueError):
        return None
    return [{k: line.get(k) for k in ("line", "value", "level")} for line in report.get("lines", [])]


def row(plan, clip_dir, placements, files):
    """The row of an exported clip. `files` are (format, path, seconds) for each file package.py wrote; the first
    one's seconds are the clip's length."""
    resolved = profiles.resolve(plan)
    edit, titles, music = plan.get("edit") or [], plan.get("titles") or {}, plan.get("music") or {}
    made = [fmt for fmt, _, _ in files]
    takes = {p: next((f for f in profiles.PLACEMENTS[p]["frame"][1] if f in made), None)
             for p in placements if p in profiles.PLACEMENTS}
    layer = resolved.get("layer") or {}
    spine = plan.get("spine") or "source"
    preset = (resolved.get("captions") or {}).get("preset")
    end, source = plan.get("end") or {}, plan.get("source") or {}
    lufs = (plan.get("audio") or {}).get("lufs") or (profiles.value(resolved["profile"], "loudness") or {}).get("lufs")
    return {
        "id": plan.get("id"),
        "form": "form:clip" if (plan.get("job") or "cut") == "cut" else None,
        "profile": resolved["profile"],
        "tree": plan.get("tree") or {"root": plan.get("id"), "parent": None, "slot": None, "path": []},
        "placements": placements,
        "files": [{"file": Path(p).name, "format": fmt, "placements": [x for x, f in takes.items() if f == fmt],
                   "seconds": round(s, 2), "sha256": sha256(p)} for fmt, p, s in files],
        "hook": {"line": opening_line(clip_dir, edit)},
        "opener": {"id": "opener:narrator" if spine == "voice" else None if spine == "music" else
                   "opener:cold-open" if cold(edit) else "opener:host-line",
                   "words": edit[0]["words"] if edit else None},
        "layer": {k: layer[k] for k in ("text", "style", "to" if "to" in layer else "hold") if k in layer}
        if layer.get("text") else None,
        "layout": {fmt: drawn(clip_dir, plan, fmt) for fmt in made},
        "title": {"text": titles.get("title") or plan.get("title"), "family": titles.get("family"),
                  "cover": titles.get("cover")},
        "length": round(files[0][2], 2) if files else None,
        "end": {"id": "end:on-screen", "words": end["text"]} if end.get("text") else {"id": "end:none"},
        "sound": {"id": "sound:bed" if spine == "music" else "sound:voice+bed" if music.get("file") else "sound:voice",
                  **({"bed": music["file"]} if music.get("file") else {}), "lufs": lufs},
        "caption": {"preset": preset, "id": preset if str(preset).startswith("caption:") else HYDRA_CAPTION.get(preset)},
        **({"voice": "synthetic"} if (plan.get("voice") or {}).get("synthetic") else {}),
        "source": {"spine": spine, "video": source.get("video"),   # a narration's words are its voice.words.json
                   "words": "voice.words.json" if spine == "voice" else source.get("words"),
                   "edit": [p["words"] for p in edit], "cut": plan.get("cut", [])},
        "opening": {fmt: opening_report(clip_dir, plan, fmt) for fmt in made},
        "results": copy.deepcopy(RESULTS),
    }
