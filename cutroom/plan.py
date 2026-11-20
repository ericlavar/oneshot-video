"""The plan of a video: its written schema and the check a plan passes before anything runs.

A plan is one JSON file (`references/plan.md`). `SCHEMA` below names every field a plan may hold,
nested as the plan nests them, for a clip and for a full edit alike: the two share their names and
the fields a full edit alone needs sit in a section of their own. A field the schema does not know
stops the run with its nearest known name, as "`captons` is not a field of a plan; did you mean
`captions`". `kind()` tells which renderer draws a plan.

The check reads names only. What a value means (a time reference, a preset, a word index) is read
by the step that uses it.

A full edit's plan written before the two shared their names is read through OLD_NAMES, the one
table of its old names: load() reads each old name as its new one and says so in one line.

The kit's components (KIT) are named the same way: an overlay whose `type`, or a cutaway whose `graphic`, is one of
them has its `props` read against the component's own: a misspelt prop stops the plan with the nearest name. A
cutaway's `graphic` must be a component the renderer draws: the kit's, a graphic of renderer/src/graphics/ or one of
the plan's own `components`.

To add a field, add one line to the table where it nests.
"""
import difflib
import json
import sys
from pathlib import Path

ANY = "any"  # a value whose inside the schema does not name: a number, a text, a list of indices, a graphic's props


def each(fields):
    """A list whose items are objects with these fields."""
    return [fields]


def keyed(fields):
    """An object whose keys are free (a format such as "9x16") and whose values have these fields."""
    return {"*": fields}


TIME = ANY  # a time reference: "#5096", "#5096.e+0.3", "#5096@2", 12.5, "end-2" (references/plan.md); "b16", a beat
            # of the plan's music (cutroom/music.py)

VISUAL = {
    "kind": ANY,                # graphic | image | slide | video
    "graphic": ANY,             # StanceBoard, SwapQuote, BigNumber, Timeline, Tokens, NextToken, Steps, BlackBox
    "props": ANY,               # the graphic's own props (references/graphics.md)
    "src": ANY,                 # the picture or video file
    "fit": ANY,                 # cover | contain
    "kenburns": {"from": ANY, "to": ANY},
    "highlight": {"x": ANY, "y": ANY, "w": ANY, "h": ANY, "at": TIME},
    "trimBefore": ANY,          # seconds of a video skipped at its start
    "panelH": ANY,              # height of the stage panel in pixels
}

SPAN = {
    "from": TIME, "to": TIME,
    "mode": ANY,                # speaker | stage | visual
    "visual": VISUAL,
    "cut": ANY,                 # enter without the fade
}

OVERLAY = {"type": ANY, "from": TIME, "to": TIME, "props": ANY, "formats": ANY}   # a graphic laid over the picture

# The kit's motion components, brought from oneshot-video (renderer/src/kit/), with the props a plan may give each.
# Every time among them (`at`, `until`, `land`) is a time reference; each is drawn over the whole frame as an overlay
# or in its box as a cutaway's picture (renderer/src/kit/index.tsx).
KIT = {
    "Slam": {"text", "size", "at", "color", "font", "overshoot", "y"},   # a word slams in at `at`; y: a share of the height
    "ShoutWord": {"text", "size", "at", "until", "hot", "bottom"},      # one shouted word, low in the box, at to until
    "Burst": {"at", "count", "colors", "frames", "origin"},             # squares flying out on the hit at `at`
    "Board": {"word", "label", "sub", "land", "cell", "y"},             # a split-flap board, its word settled by `land`
    "RouteMap": {"map", "paths", "from", "to", "highlight", "hideTo", "overview", "timing", "arcLift", "diveScale",
                 "chip", "caption", "ground"},      # a route over a map of `cutroom map`; from and to: points or names
    "Shot": {"src", "in", "zoom", "x", "y", "grade", "rate", "dim"},    # footage with a slow push, from `in` s of its file
    "Scrim": {"side", "strength"},                  # a dark gradient behind text: left | bottom | center
}
# The graphics of renderer/src/graphics/, whose props references/graphics.md gives.
GRAPHICS = ["StanceBoard", "SwapQuote", "BigNumber", "Timeline", "Tokens", "NextToken", "Steps", "BlackBox"]

CUTAWAY = {                     # a picture laid over the voice in place of the camera, placed once for every format
    "at": TIME,                 # where it starts: "#5120", or "#5120-0.4" to start on a cut before the word it shows
    "for": ANY,                 # seconds it runs; without one, under a profile whose cutaways run wall to wall, to the
                                # next one's start, the last to the end
    "shows": ANY,               # what the picture shows, as someone who uploaded it would tag it
    "also": ANY,                # two other ways to ask for that picture
    "src": ANY,                 # the file: stock/<id>.mp4 or .jpg from `cutroom stock get`, or the source's own picture
    "graphic": ANY,             # in place of a file: a component drawn in the cutaway's box (KIT, GRAPHICS, `components`)
    "props": ANY,               # the component's props
    "whip": ANY,                # left | right | up: it enters with the kit's Whip from that side
    "in": ANY,                  # seconds into a video where it starts, its motion already begun
    "move": {"from": ANY,       # a still: the centre of what shows, [x, y] in shares of the still, at the start...
             "to": ANY,         # ...and at the end
             "zoom": ANY},      # how much larger than the box it fills the still is drawn
    "slot": ANY,                # the slot's id (`cutroom plan --slots`)
}

LAYER = {                       # the line on the first frame
    "text": ANY,
    "to": TIME,                 # when it leaves; without one it leaves after `hold`
    "treatment": ANY,           # paper | float for the card; white | black for the sticker
    "collapseAt": ANY,
    "persist": ANY,
    "style": ANY,               # card | sticker (DESIGN.md 4.3 item 3)
    "size": ANY,                # the sticker's type size, [smallest, largest], on a 1,080-wide frame
    "hold": ANY,                # seconds from the first frame, or "all"
    "disclosure": ANY,          # the brief's words for a paid clip
}

SCHEMA = {
    # ---- what the video is
    "id": ANY,                  # the clip's folder name; output files use it
    "title": ANY,
    "job": ANY,                 # cut | edit | make
    "profile": ANY,             # from brief.json (cutroom/profiles.py); a value written in the plan wins over the profile's
    "placements": ANY,          # shorts, linkedin, ...
    "spine": ANY,               # source | voice | music: what the plan's times are anchored to
    "components": ANY,          # {"Name": "components/Name.tsx"}: components of the project's own, each a file in the
                                # project's folder, named by an overlay's `type` or a cutaway's `graphic`
    "tree": {"parent": ANY, "slot": ANY,   # a variant's parent and the one slot it changes (cutroom/variants.py)
             "root": ANY,               # the plan its tree starts from
             "path": ANY},              # each step from the root: [{"slot", "id"}], this plan's last

    # ---- what it is made from
    "source": {
        "video": ANY,           # the picture: the best camera original
        "audio": {              # the microphone: a path, or where it sits against the picture
            "path": ANY, "stream": ANY,
            "offset": ANY, "drift": ANY, "ref": ANY,   # audio time = picture time + offset + drift * (t - ref)
            "snr": ANY,         # dB: the signal-to-noise by which `cutroom ingest` chose this stream
            "note": ANY,
        },
        "words": ANY,           # the transcript the word indices refer to
        # takes that share no event, laid end to end on the project's clock in place of `video` (cutroom/takes.py):
        # each file holds the clock from `at` for `duration` s, as project.json lists them
        "takes": each({"path": ANY, "at": ANY, "duration": ANY}),
        # a full edit's cameras: close (the picture camera), wide (the room) and screen (the screen recording)
        "cameras": each({"id": ANY, "path": ANY, "offset": ANY, "drift": ANY, "ref": ANY,
                         "track": ANY}),        # the picture camera's track.json
    },
    "voice": {                  # a narration cutroom speaks (DESIGN-2.md 6.3; cutroom/voice.py)
        "script": each({"id": ANY, "text": ANY,   # one or two sentences a line, numbers written as they are said
                        "pause": ANY}),         # s of silence after the line; the profile's `voice` row without one
        "names": ANY,           # {"a name as the script writes it": "as it is said"}, one word each
        "narrator": {"id": ANY, "name": ANY, "chosen": ANY},  # the account's ElevenLabs voice and the day it was chosen
        "settings": ANY,        # ElevenLabs' voice settings, laid over the profile's
        "synthetic": ANY,       # written by `cutroom voice`: the video carries a made voice, which its row says
    },
    "music": {                  # the bed (DESIGN-2.md 6.4; cutroom/music.py); a full edit may lay a list of them
        "file": ANY,
        "at": TIME,             # a full edit's: where it starts; it plays at its own level, carrying its own dynamics
        "beats": ANY,           # its beats file (`cutroom music beats`), which `"b16"` and its ending on a bar read
        "licence": ANY,         # own: the person's own file | made: made for the account; any other is refused
        "gainDb": ANY,          # the bed's gain under `calm`
        "duckDb": ANY,          # how far it ducks while words play
        "underVoice": ANY,      # LU under the voice while words play, under every profile but `calm` (cutroom/sound.py)
    },

    # ---- the edit: word ranges in playing order
    "edit": each({
        "words": ANY,           # [first, last] word index
        "beats": ANY,           # a music spine's [first, last] beat ("b1" is 1): the track from one to the other
        "note": ANY,
        "keepPauses": ANY,
        "maxPause": ANY,
        "minRun": ANY,
        "tail": ANY,            # seconds the part rings out after its last word
        "inAt": ANY,            # a splice inside a word: "#i+0.310"
        "outAt": ANY,
    }),
    "cut": ANY,                 # word indices taken out of the sound
    "cutFillers": ANY,
    "holds": ANY,               # {"word index": seconds} a pause after that word may run
    "maxPause": ANY,
    "minRun": ANY,
    "lead": ANY,
    "tail": ANY,
    "segments": each({"a": ANY, "b": ANY, "w": ANY,     # written by edl.py
                      "beats": ANY,                     # a music spine's piece: its first and last beat
                      "file": ANY, "in": ANY}),         # a piece of a take: its file and the second of it it starts on

    # ---- the picture
    "formats": ANY,             # 9x16, 16x9, 1x1, 4x5
    "palette": ANY,             # paper | slate | editorial | nightlab | mono
    "camera": {
        "faceFrac": ANY,
        "eyeLine": ANY,
        "deadZone": ANY,
        "cutZoom": ANY,
        "hint": ANY,            # "x,y": follow the face nearest this source pixel
        # `auto`: written by the pace rule (cutroom/pace.py), which takes it away and writes it again on every run
        "zooms": each({"t": TIME, "until": TIME, "z": ANY, "kind": ANY, "dur": ANY, "release": ANY, "auto": ANY}),
    },
    "layout": keyed({           # by format
        "spans": each(SPAN),
        "mode": ANY,            # the camera's mode for the whole plate
        "faceFrac": ANY,
        "rect": ANY,
        "use": ANY,             # speaker | split | strip for the whole clip; where a plan names no layout the profile chooses (cutroom/layouts.py)
        "faceOn": ANY,          # split: top | bottom, the part the streamer's face box takes
        "gameIn": ANY,          # split: [x, y, w, h] in the recording's pixels, the rectangle the game part is taken from,
                                # clear of the face box (cutroom/layouts.py); it keeps a stream's chat and alerts out
    }),
    "broll": each(CUTAWAY),     # cutaways (DESIGN-2.md 6.1; cutroom/broll.py)
    "layer": LAYER,
    "hook": LAYER,              # the layer's old name
    "captions": {
        "preset": ANY,          # references/captions.md, or a Hydra caption id (cutroom/profiles.py CAPTION_IDS)
        "opening": ANY,         # the preset of the pages that start inside the opening, or null for none
        "band": ANY,            # true: baselines inside the feed's band (renderer/src/theme.ts BAND)
        "minPx": ANY,           # the smallest type on a 1,080-wide frame
        "fixes": ANY,           # {"word index": "text"}
        "drop": ANY,
        "emph": ANY,
        "breaks": ANY,
        "speakers": ANY,
        "zones": keyed(each({"from": TIME, "to": TIME, "hide": ANY, "y": ANY, "dim": ANY})),
        "off": ANY,
        "top": ANY,             # a full edit's [[from, to], ...]: subtitles at the top, over slides with text at the bottom
        "oneLine": ANY,         # a full edit's [[from, to], ...]: one-line subtitles, over slides with text top and bottom
        "burn": ANY,            # a full edit's: false burns no subtitles in and keeps the .srt beside the video
    },
    "overlays": each({**OVERLAY,
                      # a full edit's overlay is a span of the picture Remotion draws over (longrender.py): the
                      # opening title, a chapter title, a note where a section was cut, a B-roll graphic
                      "kind": ANY,      # title | chapter | note | broll
                      "overlays": each(OVERLAY),
                      "layout": each(SPAN),
                      "captionsOff": ANY,   # no subtitles under it
                      "captionBox": ANY}),  # the subtitles on their soft box under it
    "titles": {                 # the lines kept after the viewer's read, which `cutroom titles` writes (DESIGN-2.md 6.2)
        "title": ANY,           # the post's title: the first kept line that goes to `title`
        "family": ANY,          # the default line's family, for the row
        "cover": ANY,           # the line set on the cover
        "kept": ANY,            # the three kept lines in order, the default first: id, goes, family, text, cover
    },
    "end": {"text": ANY, "handle": ANY, "from": TIME},
    "progress": ANY,
    "grain": ANY,

    # ---- the sound
    "audio": {
        "clean": ANY,           # auto | light | strong | rnn | off
        "chain": ANY,           # a hand-made ffmpeg chain for an unusual room
        "lufs": ANY,            # the loudness target
    },
    "sfx": each({"at": TIME, "file": ANY, "gain": ANY,
                 "snap": ANY}),         # read by a project's own script, which starts it on the nearest cut

    # ---- packaging
    "cover": ANY,               # edit seconds of the cover still
    "post": {"x": ANY, "linkedin": ANY, "tiktok": ANY, "reels": ANY, "shorts_title": ANY,
             "youtube_title": ANY, "youtube": ANY},
    "flags": ANY,

    # ---- a full edit alone (job: edit; references/longform.md): longplan.py writes these, multicam.py directs the
    # cameras from them, longrender.py draws them, premiere.py hands them back
    "chapters": each({"title": ANY, "at": TIME}),
    "angles": each({"from": TIME, "to": TIME, "angle": ANY}),   # the director's angle for a range, over its own
    "audience": each({"from": TIME, "to": TIME}),   # where the audience speaks: the room microphone comes in
    "approvedCuts": ANY,        # the ids of structure.json's section cuts the owner approved
    "clips": each({"src": ANY, "from": TIME, "to": TIME,   # pre-rendered video ffmpeg lays over the picture
                   "captionsOff": ANY,
                   "behind": ANY,       # the vertical edit's: under the speaker's matte
                   "snap": ANY}),       # read by a project's own script, which starts it on the nearest cut
    "framing": ANY,             # {"angle": zoom} on the source where face-sized crops do not fit (a far camera)
    "fixedCrops": ANY,          # {"angle": [x, y, w, h]} on the source: a framing chosen by eye for a static camera
    "screenCrop": ANY,          # [x, y, w, h]: the slide's part of the screen recording
    "screenHold": ANY,          # s the deck stays up after a slide change before the speaker may return
    "shotLength": ANY,          # [shortest, longest] s of a speaker shot
    "minShot": ANY,             # s: a shorter shot joins the one before it
    "angleCycle": ANY,          # the speaker angles the director cycles through
    "noPunch": ANY,             # a cut inside a shot keeps its framing
    "endAt": ANY,               # s: read by a project's own script, which lets the last piece run on (applause)
    "premiere": {"layers": each({"path": ANY, "at": TIME, "kind": ANY, "name": ANY, "hidesCaptions": ANY,
                                 "enabled": ANY})},   # extra tracks of the hand-back
    "vertical": {               # the 9:16 version of a finished full edit (longvertical.py)
        "camera": ANY, "shots": ANY, "mix": ANY, "grain": ANY, "eyeY": ANY, "deadZone": ANY,
        "panel": {"cam": ANY, "y": ANY, "h": ANY},
        "zoom": ANY, "alt": ANY,
        "frame": each({"from": TIME, "to": TIME, "cx": ANY, "zoom": ANY, "note": ANY}),
        "captions": {"preset": ANY, "palette": ANY, "y": ANY},
        "behindBox": ANY,
    },
}
SCHEMA["overrides"] = keyed(SCHEMA)  # by format: any field of a plan, set again for that format

# A full edit's old names, each with the name the plans of every job share for it (DESIGN-2.md 3.4 item 3).
OLD_NAMES = {"inserts": "overlays", "bed": "music"}


class PlanError(Exception):
    """A plan that cannot be read or names a field the schema does not know."""


def kind(plan):
    """Which renderer draws a plan: "clip" (render.py), "edit" (longrender.py) or "vertical" (longvertical.py)."""
    if "vertical" in plan:
        return "vertical"
    if plan.get("job") == "edit" or any(k in plan for k in ("inserts", "angles", "chapters")) \
            or "cameras" in (plan.get("source") or {}):
        return "edit"
    return "clip"


def renamed(plan):
    """A full edit's plan with each of its old names read as the new one (OLD_NAMES), keeping the order of its fields,
    and the [(old, new)] it took. A clip's plan, and an old name whose new name the plan also holds, stay as they are."""
    if not isinstance(plan, dict) or kind(plan) == "clip":
        return plan, []
    taken = [(old, new) for old, new in OLD_NAMES.items() if old in plan and new not in plan]
    names = dict(taken)
    return {names.get(k, k): v for k, v in plan.items()}, taken


def check(plan):
    """Every unknown field of a plan as a sentence that names the nearest known field; empty when it passes. A full
    edit's old names are read as their new ones."""
    if not isinstance(plan, dict):
        return ["a plan is a JSON object"]
    plan, _ = renamed(plan)
    both = [old for old, new in OLD_NAMES.items() if old in plan and new in plan and kind(plan) != "clip"]
    problems = [f"`{old}` is the old name of `{OLD_NAMES[old]}`, which the plan holds too" for old in both]
    _walk({k: v for k, v in plan.items() if k not in both}, SCHEMA, "", problems)
    return problems + _components(plan)


def _components(plan):
    """A kit component's props against its own; a cutaway's `graphic` against the components the renderer draws."""
    own = list(plan.get("components") or {}) if isinstance(plan.get("components"), dict) else []
    problems = []

    def props(where, name, given):
        if name not in KIT or not isinstance(given, dict):
            return
        for key in given:
            if key not in KIT[name]:
                near = difflib.get_close_matches(key, sorted(KIT[name]), n=1, cutoff=0.6)
                problems.append(f"`{where}.props.{key}` is not a prop of {name}"
                                + (f"; did you mean `{where}.props.{near[0]}`" if near else
                                   f" (its props: {', '.join(sorted(KIT[name]))})"))

    for k, o in enumerate(plan.get("overlays") or []):
        if isinstance(o, dict):
            props(f"overlays[{k}]", o.get("type"), o.get("props"))
    for k, c in enumerate(plan.get("broll") or []):
        if not isinstance(c, dict) or c.get("graphic") is None:
            continue
        name, known = c["graphic"], [*KIT, *GRAPHICS, *own]
        if name not in known:
            near = difflib.get_close_matches(str(name), known, n=1, cutoff=0.6)
            problems.append(f"`broll[{k}].graphic` names `{name}`, which the renderer does not draw"
                            + (f"; did you mean `{near[0]}`" if near else
                               "; a component of the project's own is named in the plan's `components`"))
        props(f"broll[{k}]", name, c.get("props"))
    return problems


def _walk(value, spec, path, problems):
    if spec is ANY:
        return
    if isinstance(spec, list):
        if isinstance(value, list):
            for i, item in enumerate(value):
                _walk(item, spec[0], f"{path}[{i}]", problems)
        return
    if isinstance(value, list) and "*" not in spec:   # a field that holds one object or a list of them
        for i, item in enumerate(value):
            _walk(item, spec, f"{path}[{i}]", problems)
        return
    if not isinstance(value, dict):
        return
    for key, inner in value.items():
        where = f"{path}.{key}" if path else key
        if "*" in spec:
            _walk(inner, spec["*"], where, problems)
        elif key in spec:
            _walk(inner, spec[key], where, problems)
        else:
            near = difflib.get_close_matches(key, list(spec), n=1, cutoff=0.6)
            line = f"`{where}` is not a field of a plan"
            if near:
                line += f"; did you mean `{path + '.' if path else ''}{near[0]}`"
            problems.append(line)


def load(path):
    """The plan at `path`, checked, with a full edit's old names read as their new ones (which it says on stderr).
    Raises PlanError when it is not JSON or fails the check."""
    try:
        plan = json.loads(Path(path).read_text())
    except OSError as e:
        raise PlanError(f"cannot read the plan {path}: {e.strerror}") from None
    except json.JSONDecodeError as e:
        raise PlanError(f"{path} is not JSON: {e.msg} at line {e.lineno}, column {e.colno}") from None
    problems = check(plan)
    if problems:
        raise PlanError("\n".join(problems))
    plan, taken = renamed(plan)
    if taken:
        print(f"{Path(path).name} holds a full edit's old names: "
              + ", ".join(f"`{old}` is read as `{new}`" for old, new in taken), file=sys.stderr)
    return plan


def read(path):
    """The plan at `path`, checked; a plan that fails stops the program with exit code 2 (a wrong call)."""
    try:
        return load(path)
    except PlanError as e:
        print(e, file=sys.stderr)
        raise SystemExit(2) from None
