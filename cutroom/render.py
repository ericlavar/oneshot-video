#!/usr/bin/env python3
"""Plan -> Remotion props -> rendered, mixed, loudness-normalized clip.

  render.py clip/plan.json [--formats 9x16,16x9] [--stills 12.5,40] [--skip-plate] [--skip-voice] [--draft]

Steps (each skipped when its output is newer than the plan, unless forced):
  1. voice.wav from the segments (audio.py)
  2. plate-<fmt>.mp4 per format (reframe.py; needs track.json, made by track.py). A format drawn as `split` or
     `strip` (cutroom/layouts.py: the plan's `layout.<fmt>.use`, else the profile's choice) gets a plate for each
     part instead, each a fixed rectangle of the recording
  3. caption tokens in edit time: fixes, cuts, emphasis, then re-timed against a
     fresh Parakeet pass over voice.wav, so captions sync with the audio that ships
  4. props-<fmt>.json with every time resolved to edit seconds, assets staged in the clip's own
     public/ folder with the fonts (Remotion's --public-dir; the tool's own folder is never written).
     Each format's plan is read through its profile (cutroom/profiles.py): the look, the layer and the
     captions' preset, the opening's preset, band and size are the profile's wherever the plan writes none. The
     plan's cutaways (`broll`) are placed in each format's box and fitted to it (cutroom/broll.py); under `calm`
     they are not drawn. Under every profile but `calm` the layer's leaving and the coming and going of an overlay
     drawn over the whole frame land on a cut of the edit within half a second of them (cutroom/pace.py on_cuts())
  5. Remotion render (muted, hardware H.264), then the sound mix. Under `calm`, in ffmpeg: voice + sfx + music
     (ducked under speech), limiter, two-pass loudnorm to -14 LUFS, encoded at the mux. Under every other profile,
     cutroom/sound.py: the bed ducked by the voice 12 LU under it, the profile's loudness with its loudest three
     seconds and its true peak held in the file as encoded, encoded once and muxed as it is

A plan whose spine is a narration or a track (cutroom/make.py) has no camera: no face track, no plate. Its picture is
its cutaways and graphics on the palette's ground, where a gap shows as that ground; its voice is the narration as the
edit cuts it, voice.edit.wav (a track's is silence: the track is its sound); its captions end a page on each
cutaway's cut. The kit's components (renderer/src/kit/) are drawn as overlays or as a cutaway's picture, a RouteMap
with the paths of its `map` (cutroom/maps.py); the plan's own `components`, each a file in its project's folder, are
imported through a module written beside the plan (renderer/remotion.config.ts).

A plan cut from takes (cutroom/takes.py) draws each piece from its own file: each take's face is tracked in that
file over the stretch its pieces use (track-<k>.json, the k-th take of `source.takes`, made again only where the
pieces reach past it) and laid on the project's clock as track.json, which the plates read; reframe.py reads each
piece's frames from its file and audio.py its sound, cleaned by the chain its own take asks for.

Time references in a plan (overlays, layout spans, sfx, zooms) may be:
  "#5096"      start of word 5096        "#5096.e"  end of word 5096
  "#5096+0.3"  with an offset (s)         12.5       edit seconds
  "#5096@2"    the second time that word plays (a cold open repeats material); "@last"
  "end", "end-2.5"                        the clip end, minus seconds
  "b16", "b16+0.1"                        the sixteenth beat of the plan's music, as its bed is laid (cutroom/music.py)
A word is one of the recording's transcript, or of the narration's voice.words.json where the plan's `spine` is
`voice` (cutroom/voice.py).
"""
import argparse, difflib, json, os, re, shutil, subprocess, sys, time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RENDERER = ROOT / "renderer"
PY = sys.executable
from cutroom import brief, broll, layouts, make, maps, pace, profiles  # noqa: E402
from cutroom import camera, captions, sound, takes  # noqa: E402
from cutroom.music import beat_time, is_beat, laid, refused  # noqa: E402
from cutroom.plan import read as read_plan  # noqa: E402
from cutroom.voice import spine_words  # noqa: E402
FPS = 30
SFX_DIR = ROOT / "assets" / "sfx"


def find_path(p, *bases):
    """A plan path may be absolute, or relative to the plan's folder, the working directory or the repo."""
    p = Path(p).expanduser()
    if p.is_absolute():
        return p
    for b in [*bases, Path.cwd(), ROOT]:
        if (Path(b) / p).exists():
            return Path(b) / p
    return p


class Timeline:
    def __init__(self, segs, words):
        self.segs = segs
        self.W = words
        self.off = np.concatenate([[0], np.cumsum([s["b"] - s["a"] for s in segs])])
        self.duration = float(self.off[-1])
        self.bed = None  # the plan's music as laid (cutroom/music.py), whose beats "b16" reads

    def edit(self, t, snap="next", occ=1):
        """Source seconds -> edit seconds (None when the moment was cut). A source moment
        used twice (a cold open repeats the payoff) is picked with occ (1, 2, ... or -1 = last)."""
        hits = [k for k, s in enumerate(self.segs) if s["a"] - 1e-3 <= t <= s["b"] + 1e-3]
        if hits:
            k = hits[occ - 1 if occ > 0 else occ] if abs(occ) <= len(hits) else hits[-1]
            s = self.segs[k]
            return float(self.off[k] + min(max(t - s["a"], 0), s["b"] - s["a"]))
        if snap == "next":
            for k, s in enumerate(self.segs):
                if s["a"] > t:
                    return float(self.off[k])
        return None

    def ref(self, r):
        if r is None:
            return None
        if isinstance(r, (int, float)):
            return float(r)
        r = str(r).strip()
        m = re.match(r"^end([+-][\d.]+)?$", r)
        if m:
            return self.duration + float(m.group(1) or 0)
        m = re.match(r"^#(\d+)(\.e)?(@(?:-?\d+|last))?([+-][\d.]+)?$", r)
        if m:
            w = self.W[int(m.group(1))]
            t = w["e"] if m.group(2) else w["s"]
            occ = m.group(3)
            occ = 1 if not occ else (-1 if occ == "@last" else int(occ[1:]))
            e = self.edit(t, occ=occ)
            if e is None:
                raise ValueError(f"time ref {r} points at material that was cut")
            return e + float(m.group(4) or 0)
        if is_beat(r):
            t = beat_time(self.bed, r)
            if t is None:
                raise ValueError(f"time ref {r} points at a beat of the music the video does not play")
            return t
        return float(r)


def run(cmd, **kw):
    print("  $", " ".join(str(c) for c in cmd[:6]), "..." if len(cmd) > 6 else "")
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def stale(out, *deps, key=None):
    """True when `out` must be rebuilt: missing, older than a file dependency, or built from
    different plan content (`key`: the plan fields it depends on; editing post copy or
    captions never re-renders a camera plate)."""
    out = Path(out)
    if not out.exists():
        return True
    if key is not None:
        import hashlib
        h = hashlib.sha1(json.dumps(key, sort_keys=True).encode()).hexdigest()
        stamp = out.with_name(out.name + ".key")
        if not stamp.exists() or stamp.read_text() != h:
            return True
        deps = [d for d in deps if not str(d).endswith("plan.json")]
    return any(Path(d).exists() and Path(d).stat().st_mtime > out.stat().st_mtime for d in deps)


def stamp(out, key):
    import hashlib
    Path(out).with_name(Path(out).name + ".key").write_text(hashlib.sha1(json.dumps(key, sort_keys=True).encode()).hexdigest())


# ---------------------------------------------------------------- captions

def build_tokens(plan, tl):
    W = tl.W
    cap = plan.get("captions", {})
    fixes = {int(k): v for k, v in cap.get("fixes", {}).items()}
    drop = set(cap.get("drop", [])) | set(plan.get("cut", []))
    emph = {int(k): v for k, v in cap.get("emph", {}).items()}
    breaks = set(cap.get("breaks", []))
    speakers = {int(k): v for k, v in cap.get("speakers", {}).items()}
    fillers = {"um", "uh", "uhm", "erm", "er", "ah", "hmm", "mm"}
    toks = []
    cur_speaker = None
    for k, s in enumerate(tl.segs):
        i0, i1 = s["w"]
        for i in range(i0, i1 + 1):
            if i in speakers:
                cur_speaker = speakers[i]
            if i in drop:
                continue
            text = fixes.get(i, W[i]["w"])
            if not text or re.sub(r"[^\w]", "", text).lower() in fillers:
                continue
            # Map through this segment's own offset: a cold open plays some words twice.
            a = float(tl.off[k] + max(W[i]["s"], s["a"]) - s["a"])
            b = float(tl.off[k] + min(W[i]["e"], s["b"]) - s["a"])
            # A word the transcript gives no length is still a word. transcribe.py stacks the words it could not place
            # on one instant, all but the last with no length; they are said after it. Those of this piece take turns
            # from that instant in their order, a word's time (0.3 s) each at most, all starting before the next word
            # that starts later; retime() then moves each to where the voice says it.
            stack = [j for j in range(i0, i1 + 1) if W[j]["s"] == W[i]["s"]]
            if s["a"] <= W[i]["s"] <= s["b"] and any(W[j]["e"] <= W[j]["s"] for j in stack):
                later = min([W[j]["s"] for j in range(i0, i1 + 1) if W[j]["s"] > W[i]["s"]] + [s["b"]])
                d = min(0.3, (later - W[i]["s"]) / len(stack))
                a += stack.index(i) * d
                b = max(b, a + d)
            if b <= a:
                continue
            t = {"text": text, "start": round(a, 3), "end": round(max(b, a + 0.06), 3), "src": i,
                 "piece": round(float(tl.off[k]), 3)}
            if i in emph:
                t["emph"] = emph[i]
            if i in breaks:
                t["breakAfter"] = True
            if cur_speaker:
                t["speaker"] = cur_speaker
            toks.append(t)
    return toks


def retime(tokens, voice_wav, punct_ends=False):
    """Align caption tokens to a fresh Parakeet pass over the finished voice track. `punct_ends` lets a word's
    punctuation set its end (transcribe._pk_words()), as a plan that names no profile renders."""
    from cutroom.transcribe import _parakeet, _pk_words, norm  # noqa
    import soundfile as sf

    audio, sr = sf.read(voice_wav, dtype="float32")
    if sr != 16000:
        tmp = str(voice_wav) + ".16k.wav"
        run(["ffmpeg", "-v", "error", "-y", "-i", voice_wav, "-ac", "1", "-ar", "16000", tmp])
        voice_wav = tmp
        audio, sr = sf.read(voice_wav, dtype="float32")
    rec = _parakeet(vad=False)
    pk = []
    step = 45 * sr
    ov = 3 * sr
    tmpw = str(voice_wav) + ".win.wav"
    for i in range(0, len(audio), step):
        lo = max(i - ov, 0)
        sf.write(tmpw, audio[lo:i + step], sr)
        ws = _pk_words(rec.recognize(tmpw), lo / sr, punct_ends)
        pk.extend(w for w in ws if w["s"] >= i / sr - 1e-6 or i == 0)
    a = [norm(t["text"]) for t in tokens]
    b = [norm(w["w"]) for w in pk]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    new = [None] * len(tokens)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for d in range(i2 - i1):
                new[i1 + d] = (pk[j1 + d]["s"], pk[j1 + d]["e"])
    # A match far from where the token already sits is a repeat (a cold open and its
    # payoff share words), not a correction.
    for k, v in enumerate(new):
        if v and abs(v[0] - tokens[k]["start"]) > 1.5:
            new[k] = None
    matched = [k for k, v in enumerate(new) if v]
    deltas = [abs(new[k][0] - tokens[k]["start"]) for k in matched]
    # Unmatched tokens move with the offset of their nearest matched neighbours.
    for k in range(len(tokens)):
        if new[k]:
            continue
        prev = next((m for m in range(k - 1, -1, -1) if new[m]), None)
        nxt = next((m for m in range(k + 1, len(tokens)) if new[m]), None)
        offs = [new[m][0] - tokens[m]["start"] for m in (prev, nxt) if m is not None]
        d = float(np.mean(offs)) if offs else 0.0
        new[k] = (tokens[k]["start"] + d, tokens[k]["end"] + d)
    # A word's caption starts no earlier than its piece of the edit (`piece`, where build_tokens() gives it): Parakeet
    # can hear the first word of a piece a few frames before the cut that brings it in, and its caption would then
    # show over the shot before.
    for k, t in enumerate(tokens):
        s = max(new[k][0], t.get("piece", new[k][0]))
        t["start"], t["end"] = round(s, 3), round(max(new[k][1], s + 0.06), 3)
    for k in range(len(tokens) - 1):
        if tokens[k]["end"] > tokens[k + 1]["start"]:
            tokens[k]["end"] = tokens[k + 1]["start"]
        if tokens[k + 1]["start"] < tokens[k]["start"]:
            tokens[k + 1]["start"] = tokens[k]["start"]
    return len(matched) / max(len(tokens), 1), (float(np.median(deltas)) if deltas else 0.0), (float(np.max(deltas)) if deltas else 0.0)


# ---------------------------------------------------------------- props

def stage(path, job_dir, name=None):
    """Hard-link (or copy) an asset into job_dir and return its path as Remotion's staticFile() reads it.
    A clip stages into its own public folder (job_dir is the folder Remotion gets as --public-dir);
    a full edit stages into renderer/public/jobs/<id>/."""
    src = Path(path).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(src)
    dst = job_dir / (name or src.name)
    if not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime or dst.stat().st_size != src.stat().st_size:
        if dst.exists():
            dst.unlink()
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)
    public = RENDERER / "public"
    return str(dst.relative_to(public if public in dst.parents else job_dir))


def public_dir(clip_dir):
    """The clip's own public folder for Remotion: the fonts now, the plates and pictures as they are staged."""
    pub = clip_dir / "public"
    (pub / "fonts").mkdir(parents=True, exist_ok=True)
    for f in (RENDERER / "public" / "fonts").iterdir():
        stage(f, pub / "fonts")
    return pub


def components(plan, clip_dir):
    """The environment Remotion runs in: where the plan names components of its own, CUTROOM_COMPONENTS names a module
    written beside the plan that imports each from its file in the project's folder (renderer/remotion.config.ts)."""
    own = plan.get("components") or {}
    if not own:
        return None
    lines, names = [], []
    for k, (name, f) in enumerate(own.items()):
        path = find_path(f, clip_dir, clip_dir.parent.parent).resolve()
        if not path.is_file():
            print(f"components.{name}: {f} is not in the clip's folder or its project's", file=sys.stderr)
            raise SystemExit(2)
        lines.append(f"import * as c{k} from {json.dumps(str(path))};")
        names.append(f"  {json.dumps(name)}: (c{k} as any).default ?? (c{k} as any)[{json.dumps(name)}],")
    module = clip_dir / ".components.tsx"
    module.write_text("// Written by render.py: the plan's own components (its `components`).\n" + "\n".join(lines)
                      + "\n// eslint-disable-next-line @typescript-eslint/no-explicit-any\nexport const OWN: Record<string, any> = {\n"
                      + "\n".join(names) + "\n};\n")
    return {**os.environ, "CUTROOM_COMPONENTS": str(module)}


def remotion_flags(pub):
    """Remotion's flags for a clip: its own public folder, and no webpack cache where node_modules is shared.
    Remotion keeps that cache in node_modules/.cache and deletes one it finds there that it cannot use,
    which fails for a user who cannot write there. So where node_modules is shared (a link to the folder
    cutroom setup filled, or not this user's to write) no render makes one."""
    flags = [f"--public-dir={pub}"]
    modules = RENDERER / "node_modules"
    if modules.is_symlink() or not os.access(modules, os.W_OK):
        flags.append("--bundle-cache=false")
    return flags


def resolve_obj(o, tl, clip_dir, job_dir):
    """Resolve time refs (keys from/to/at/until) and asset paths (keys src/image/photo) recursively. A RouteMap's
    `map` becomes its paths and points first (cutroom/maps.py)."""
    if isinstance(o, dict) and o.get("type") == "RouteMap" and isinstance(o.get("props"), dict):
        o = {**o, "props": maps.inline(o["props"], clip_dir)}
    if isinstance(o, list):
        return [resolve_obj(x, tl, clip_dir, job_dir) for x in o]
    if not isinstance(o, dict):
        return o
    out = {}
    for k, v in o.items():
        if k in ("from", "to", "at", "until", "land", "subAt", "idsAt", "pickAt") and isinstance(v, list):
            out[k] = [round(tl.ref(x), 3) for x in v]
        elif k in ("from", "to", "at", "until", "land", "subAt", "idsAt", "pickAt") and (isinstance(v, (int, float)) or (isinstance(v, str) and (v.startswith("#") or v.startswith("end") or re.match(r"^[\d.]+$", v) or is_beat(v)))):
            out[k] = round(tl.ref(v), 3)
        elif k in ("src", "image", "photo") and isinstance(v, str) and not v.startswith("http"):
            out[k] = stage(find_path(v, clip_dir, clip_dir.parent.parent), job_dir)
        else:
            out[k] = resolve_obj(v, tl, clip_dir, job_dir)
    return out


def layer_props(layer, tl):
    """The layer as the renderer draws it, or None where the plan has no line. It leaves at the plan's `to`
    where the plan writes one, else after `hold`: seconds from the first frame, or "all" for the whole clip."""
    if not layer or not layer.get("text"):
        return None
    out = {k: v for k, v in layer.items() if k != "hold"}
    hold = layer.get("hold")
    if "to" not in out and hold is not None:
        out["to"] = round(tl.duration if hold == "all" else min(float(hold), tl.duration), 3)
    if out.get("disclosure") and out.get("style") != "sticker":
        print("  ! layer.disclosure is drawn by the sticker only; this layer is a card")
    return out


def caption_props(cap):
    """The captions' preset, band and smallest size as the renderer reads them; a Hydra caption id becomes its preset.
    Where the captions name an opening preset of their own, the pages that start inside the opening are drawn in it
    (cutroom/captions.py opening())."""
    style = profiles.caption_style(cap["preset"])
    out = {"preset": style["preset"], "band": bool(cap.get("band")), "minPx": cap.get("minPx")}
    if "unspokenOpacity" in style:
        out["unspokenOpacity"] = style["unspokenOpacity"]
    opening = captions.opening(cap)
    if opening:
        out["opening"] = opening
    return out


def face_track(camera_json, step=3):
    cam = json.loads(Path(camera_json).read_text())
    return {"every": step, "xy": cam["face"][::step]}


def track_takes(plan, clip_dir, track):
    """The face track of a plan cut from takes on the project's clock (track.json): each take's face tracked in its own
    file over the stretch its pieces use, kept as track-<k>.json and tracked again only where the pieces reach past it.
    track.json is written only where it changes, so a plate made from it stays."""
    hint = plan.get("camera", {}).get("hint")
    merged = {"source": None, "takes": [], "times": [], "subject": [], "cuts": [], "others": []}
    for k, take in enumerate(takes.of(plan)):
        used = [s for s in plan["segments"] if s.get("file") == take["path"]]
        if not used:
            continue
        lo = round(max(min(s["in"] for s in used) - 0.5, 0.0), 2)
        hi = round(min(max(s["in"] + s["b"] - s["a"] for s in used) + 0.5, take["duration"]), 2)
        own = clip_dir / f"track-{k + 1}.json"
        kept = json.loads(own.read_text()) if own.exists() else None
        if not kept or kept["source"] != str(Path(take["path"]).resolve()) or kept["from"] > lo or kept["to"] < hi:
            run([PY, "-P", "-m", "cutroom.track", take["path"], "--from", f"{lo:.2f}", "--to", f"{hi:.2f}", "--out", own,
                 "--fps", "6"] + (["--hint", hint] if hint else []))
            kept = json.loads(own.read_text())
        at = float(take["at"])
        merged["takes"].append({"path": take["path"], "at": at, "track": own.name})
        merged["times"] += [round(t + at, 3) for t in kept["times"]]
        merged["cuts"] += [round(t + at, 3) for t in kept["cuts"]]
        for key in ("subject", "others"):
            merged[key] += kept[key]
        merged.update({key: kept[key] for key in ("width", "height", "fps")})
    merged.update({"from": merged["times"][0], "to": merged["times"][-1],
                   "coverage": round(sum(p is not None for p in merged["subject"]) / len(merged["subject"]), 3)})
    text = json.dumps(merged)
    if not track.exists() or track.read_text() != text:
        track.write_text(text)


# ---------------------------------------------------------------- the layouts split and strip

def arrange(plan, formats, clip_dir, resolved_plan, track):
    """{format: where its parts sit} for the formats drawn as `split` or `strip` (cutroom/layouts.py): those whose
    plan writes `layout.<format>.use` and those whose plan names no layout where the profile's choice falls on one.
    The face part of split is held to the camera's limit (the `opening` row's `enlargeMax`) at the largest zoom
    reframe.py takes on it."""
    row = profiles.value(plan.get("profile") or "calm", "layout")
    limit = (profiles.value(plan.get("profile") or "calm", "opening") or {}).get("enlargeMax")
    zoom = layouts.face_zoom(plan, (profiles.value(plan.get("profile") or "calm", "picture") or {}).get("cutChange"))
    video = plan["source"].get("video") or str(takes.picture(plan))
    found = {}

    def box():
        if "box" not in found:
            found["box"] = layouts.face_box(video, clip_dir.parent.parent)
        return found["box"]

    def enlargement(fmt):
        # The speaker plate's own camera path, planned and not drawn.
        dry = clip_dir / f".speaker-{fmt}.mp4"
        run([PY, "-P", "-m", "cutroom.reframe", "--plan", resolved_plan, "--format", fmt, "--track", track, "--out", dry, "--dry"])
        return json.loads(dry.with_name(f".speaker-{fmt}.camera.json").read_text())["maxUpscale"]

    out = {}
    for fmt in formats:
        lay = plan.get("layout", {}).get(fmt, {})
        use = layouts.written(lay) or layouts.choose(row, fmt, box, lambda: enlargement(fmt))
        if use not in ("split", "strip"):
            continue
        if fmt not in layouts.UPRIGHT:
            print(f"layout.{fmt}.use: {use} is drawn on {', '.join(layouts.UPRIGHT)} only", file=sys.stderr)
            raise SystemExit(2)
        source = brief.probe(video)[:2]
        if use == "split":
            if not box():
                print(f"layout.{fmt}.use: split needs a face box and none was found in {video}; "
                      f"write one as `faceBox` in {clip_dir.parent.parent / 'project.json'}", file=sys.stderr)
                raise SystemExit(2)
            try:
                out[fmt] = layouts.split_parts(fmt, source, box(), lay.get("faceOn") or (row or {}).get("faceOn") or "top",
                                               zoom, limit, lay.get("gameIn"))
            except layouts.LayoutError as e:
                print(e, file=sys.stderr)
                raise SystemExit(2) from None
        else:
            layer = profiles.resolve({**plan, **plan.get("overrides", {}).get(fmt, {})}).get("layer") or {}
            out[fmt] = layouts.strip_parts(fmt, source, layer.get("size") or profiles.STICKER["size"])
        out[fmt]["use"] = use
        print(f"  {fmt}: {use}" + ((", the face on top" if out[fmt]["faceOn"] == "top" else ", the face below")
                                   if use == "split" else ""))
    return out


def part_plates(fmt, parts, plan, resolved_plan, track, clip_dir, force, rate=()):
    """The plates of a split or strip format, each a fixed rectangle of the recording (reframe.py --rect):
    plate-<format>.mp4 is the face part of split or the picture of strip, plate-<format>-game.mp4 the game part.
    `rate` is reframe.py's --fps where the clip plays at other than 30."""
    named = {"": parts["face"], "-game": parts["game"]} if parts["use"] == "split" else {"": parts}
    for suffix, part in named.items():
        plate = clip_dir / f"plate-{fmt}{suffix}.mp4"
        # The part that holds the face takes the plan's punch-ins (reframe.py), so its plate depends on them; under a
        # profile it depends on the profile's camera and the clip's rate too.
        key = [plan["segments"], plan["source"], part["rect"], part["box"][2:]] + \
            ([plan.get("camera", {}).get("zooms", [])] if suffix == "" else []) + \
            ([plan.get("profile"), *rate] if rate or plan.get("profile") else [])
        if force or stale(plate, track, key=key):
            run([PY, "-P", "-m", "cutroom.reframe", "--plan", resolved_plan, "--format", fmt, "--track", track, "--out", plate,
                 "--rect", ",".join(f"{v:g}" for v in part["rect"]), "--size", f"{part['box'][2]}x{part['box'][3]}", *rate])
            stamp(plate, key)


def layout_props(props, parts, layer, own_layer, tl, clip_dir, job_dir):
    """The props of a split or strip format: where its parts sit, where the captions go (on the seam of split,
    under the picture of strip), the face track moved to where its plate sits and, in strip, the layer held for
    the whole clip where the plan's own layer says nothing of how long."""
    fmt = props["format"]
    if parts["use"] == "split":
        game = stage(clip_dir / f"plate-{fmt}-game.mp4", job_dir, f"plate-{fmt}-game.mp4")
        props["split"] = {"faceOn": parts["faceOn"], "seam": parts["seam"],
                          "face": {"src": props["plate"], "box": parts["face"]["box"]},
                          "game": {"src": game, "box": parts["game"]["box"]}}
        props["captions"]["anchor"] = {"y": parts["seam"], "at": "middle"}
        x, y = parts["face"]["box"][:2]
    else:
        props["strip"] = {"box": parts["box"]}
        props["captions"]["anchor"] = {"y": parts["captions"], "at": "top"}
        x, y = parts["box"][:2]
        if layer and not any(k in own_layer for k in ("hold", "to")):
            props["hook"] = resolve_obj(layer_props({**layer, "hold": "all"}, tl), tl, clip_dir, job_dir)
    props["face"]["xy"] = [[round(fx + x, 1), round(fy + y, 1)] for fx, fy in props["face"]["xy"]]
    if any(o["type"] == "TextBehind" for o in props["overlays"]):
        print(f"  ! {fmt}: TextBehind cuts the speaker out of a plate that fills the frame, so {parts['use']} leaves it out")
        props["overlays"] = [o for o in props["overlays"] if o["type"] != "TextBehind"]


# ---------------------------------------------------------------- audio mix

def mix_audio(plan, tl, voice, sfx_events, out_wav, clip_dir):
    """The clip's sound into out_wav. Under every profile but `calm` it is cutroom/sound.py's mix, mastered and encoded
    once; the encoded file is returned for the mux. Under `calm` it is the mix below, encoded at the mux."""
    sound.bed_stem(out_wav).unlink(missing_ok=True)   # a bed's stem from an earlier mix is no longer this mix's
    if profiles.value(plan.get("profile") or "calm", "loudness")["loudest3s"] is not None:
        return mix_profile(plan, tl, voice, sfx_events, out_wav, clip_dir)
    dur = tl.duration + 0.05
    inputs = ["-i", str(voice)]
    filters = []
    labels = ["[0:a]"]
    n = 1
    for ev in sfx_events:
        f = find_path(ev["file"], clip_dir, clip_dir.parent.parent)   # a made effect is kept in the project
        if not f.exists():
            f = SFX_DIR / f"{ev['file']}.wav"
        if not f.exists():
            print(f"  ! missing sfx {ev['file']}")
            continue
        inputs += ["-i", str(f)]
        ms = int(max(ev["at"], 0) * 1000)
        filters.append(f"[{n}:a]aformat=channel_layouts=mono,volume={ev.get('gain', -20)}dB,adelay={ms}:all=1[s{n}]")
        labels.append(f"[s{n}]")
        n += 1
    music = plan.get("music")
    if music and music.get("file"):
        mf = Path(music["file"]).expanduser()
        if not mf.is_absolute():
            mf = clip_dir / mf
        inputs += ["-stream_loop", "-1", "-i", str(mf)]
        gain = music.get("gainDb", -22)
        # Duck under speech from the transcript: -duck dB while words play, eased.
        segs = []
        for t in json.loads((clip_dir / "tokens.json").read_text()):
            if segs and t["start"] - segs[-1][1] < 0.6:
                segs[-1][1] = t["end"]
            else:
                segs.append([t["start"], t["end"]])
        duck = music.get("duckDb", 8)
        expr = "+".join(f"between(t,{a - 0.15:.2f},{b + 0.4:.2f})" for a, b in segs) or "0"
        fade_out = max(dur - 2.0, 0)
        filters.append(f"[{n}:a]aformat=channel_layouts=mono,atrim=0:{dur:.2f},volume={gain}dB,"
                       f"volume='if(gt({expr},0),{10 ** (-duck / 20):.4f},1)':eval=frame,"
                       f"afade=t=in:d=1.2,afade=t=out:st={fade_out:.2f}:d=2[m]")
        labels.append("[m]")
        n += 1
    filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=first[mx]")
    # Limiter first, then two-pass loudnorm in linear mode to -14 LUFS / -1 dBTP.
    pre = Path(str(out_wav) + ".pre.wav")
    run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(filters), "-map", "[mx]",
         "-ar", "48000", "-ac", "2", str(pre)])
    probe = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(pre), "-af",
                            "alimiter=limit=0.89:level=false,loudnorm=I=-14:TP=-1:LRA=11:print_format=json", "-f", "null", "-"],
                           capture_output=True, text=True).stderr
    m = json.loads(probe[probe.rindex("{"):probe.rindex("}") + 1])
    ln = (f"alimiter=limit=0.89:level=false,loudnorm=I=-14:TP=-1:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
          f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true:print_format=json")
    res = subprocess.run(["ffmpeg", "-hide_banner", "-y", "-i", str(pre), "-af", ln, "-ar", "48000", str(out_wav)],
                         capture_output=True, text=True).stderr
    r = json.loads(res[res.rindex("{"):res.rindex("}") + 1])
    print(f"  mix: {len(sfx_events)} sfx, music={'yes' if music and music.get('file') else 'no'}, "
          f"loudnorm {r.get('normalization_type')} -> {r.get('output_i')} LUFS, TP {r.get('output_tp')}")
    pre.unlink(missing_ok=True)


def mix_profile(plan, tl, voice, sfx_events, out_wav, clip_dir):
    """The mix under a profile (cutroom/sound.py): the effects on their samples, the bed ducked by the words of
    tokens.json, the whole at the profile's loudness (the plan's `audio.lufs` wins), encoded once. Returns the
    encoded file."""
    profile = plan.get("profile") or "calm"
    sfx = []
    for ev in sfx_events:
        f = find_path(ev["file"], clip_dir, clip_dir.parent.parent)   # a made effect is kept in the project
        f = f if f.exists() else SFX_DIR / f"{ev['file']}.wav"
        if not f.exists():
            print(f"  ! missing sfx {ev['file']}")
            continue
        sfx.append((f, ev["at"], ev.get("gain", -20)))
    music = plan.get("music") or {}
    bed = None
    if music.get("file"):
        # The bed starts with the picture and ends on the last beat of a bar at the final frame (cutroom/music.py).
        laid_bed = tl.bed or laid(plan, clip_dir)
        bed, lay = laid_bed.path, laid_bed.lay
        if lay:
            print(f"  bed: from {lay['start']:.3f} s of {bed.name}, its last beat at {lay['last']:.3f} s, ending on the "
                  f"bar at {lay['end']:.3f} s")
        else:
            print(f"  ! the bed {bed.name} runs shorter than the video: it loops and fades over its last 2 s")
    speech = [(t["start"], t["end"]) for t in json.loads((clip_dir / "tokens.json").read_text())]
    row = {**profiles.value(profile, "bed"), **{k: music[k] for k in ("underVoice", "duckDb") if k in music}}
    loud = {**profiles.value(profile, "loudness"), **{k: v for k, v in (plan.get("audio") or {}).items() if k == "lufs"}}
    r = sound.mix(voice, sfx, bed, speech, tl.duration + 0.05, row, loud, out_wav, lay=lay if bed else None)
    print(f"  mix: {len(sfx)} sfx, music={'yes, ' + str(r['bedDb']) + ' dB while words play' if bed else 'no'}; "
          f"as encoded {r['lufs']} LUFS, true peak {r['truePeak']} dBTP, loudest 3 s {r['loudest3s']} LUFS "
          f"(limiter at {r['ceiling']} dB, {r['passes']} passes)")
    return r["encoded"]


def mux(video, mixed, encoded, out):
    """The picture with the clip's sound: the encoded sound as it is where the mix made one, else the mix encoded here."""
    run(["ffmpeg", "-v", "error", "-y", "-i", video, "-i", encoded or mixed, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
         *(["-c:a", "copy"] if encoded else ["-c:a", "aac", "-b:a", "256k"]), "-shortest", "-movflags", "+faststart", out])


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--formats")
    ap.add_argument("--stills", help="comma-separated edit seconds: render stills instead of video")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--draft", action="store_true", help="half-resolution fast render")
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--no-retime", action="store_true")
    ap.add_argument("--audio-only", action="store_true",
                    help="rebuild voice and mix and remux them onto the existing renders (sound changes only)")
    args = ap.parse_args()

    plan_path = Path(args.plan).resolve()
    clip_dir = plan_path.parent
    plan = read_plan(plan_path)
    try:
        profiles.resolve(plan)
    except profiles.ProfileError as e:
        print(e, file=sys.stderr)
        raise SystemExit(2) from None
    if refused(plan):   # a bed whose licence is unknown (DESIGN-2.md 6.4)
        print(refused(plan), file=sys.stderr)
        raise SystemExit(2)
    if "segments" not in plan:
        sys.exit("run edl.py first (plan has no resolved segments)")
    # A track's clock is its beats, with no words (cutroom/make.py).
    W = [] if plan.get("spine") == "music" else \
        json.loads(find_path(spine_words(plan), clip_dir, clip_dir.parent.parent).read_text())["words"]
    tl = Timeline(plan["segments"], W)
    tl.bed = laid(plan, clip_dir)
    has_camera = make.has_camera(plan)
    env = components(plan, clip_dir)
    if plan.get("broll") and not broll.rules(plan):
        print("  ! the plan's broll is drawn under a profile; this plan names none, so it is drawn as before, without it")
    formats = (args.formats or ",".join(plan.get("formats", ["9x16"]))).split(",")
    # The rate the clip plays at: the profile's `fps` row, a number or the source's own up to its limit (cutroom/camera.py).
    fps = camera.clip_fps(plan)
    rate = [] if fps == FPS else ["--fps", f"{fps:g}"]
    smooth = bool((profiles.value(plan.get("profile") or "calm", "picture") or {}).get("moveMax"))
    print(f"{plan['id']}: {tl.duration:.1f}s, {len(plan['segments'])} segments, formats {formats}"
          + (f", {fps:g} frames a second" if rate else ""))

    # 1. voice: the recording's, or a narration's as the edit cuts it; a track has none, so its voice is silence
    voice = make.voice_stem(clip_dir, plan)
    joins = profiles.value(plan.get("profile") or "calm", "joins")
    voice_key = [plan["segments"], plan.get("audio"), plan.get("source")] + ([joins] if joins["crossfade"] else [])
    narration = [find_path(spine_words(plan), clip_dir, clip_dir.parent.parent).with_name("voice.wav")] \
        if plan.get("spine") == "voice" else []
    if plan.get("spine") == "music":
        if args.force or stale(voice, key=voice_key):
            sound.write(voice, np.zeros(int(round((tl.duration + 0.05) * sound.SR)), np.float32))
            stamp(voice, voice_key)
    elif args.force or stale(voice, *narration, key=voice_key):
        run([PY, "-P", "-m", "cutroom.audio", "--plan", plan_path, "--out", voice, "--clean", (plan.get("audio") or {}).get("clean", "auto")])
        stamp(voice, voice_key)

    if args.audio_only:
        # Captions are burned into the picture; check they still sit on the new voice.
        probe = json.loads((clip_dir / "tokens.json").read_text())
        frac, med, mx = retime(probe, voice, (plan.get("profile") or "calm") == "calm")
        print(f"  captions vs the new voice: {frac:.0%} matched, median shift {med * 1000:.0f} ms, max {mx * 1000:.0f} ms"
              + ("  (over 80 ms: re-render the picture too)" if med > 0.08 else ""))
        tl_sfx = [resolve_obj(s, tl, clip_dir, clip_dir / "public") for s in plan.get("sfx", [])]
        mixed = clip_dir / "mix.wav"
        encoded = mix_audio(plan, tl, voice, tl_sfx, mixed, clip_dir)
        for fmt in formats:
            final = clip_dir / "renders" / f"{plan['id']}-{fmt}.mp4"
            if not final.exists():
                print(f"  ! no render for {fmt}; run without --audio-only")
                continue
            tmp = final.with_name(final.stem + ".remux.mp4")
            mux(final, mixed, encoded, tmp)
            tmp.replace(final)
            print(f"  -> {final} (new sound)")
        return

    # 2. tracking + plates, where the plan has a camera
    cam, arranged = {}, {}
    track = clip_dir / "track.json"
    lo = min(s["a"] for s in plan["segments"]) - 0.5
    hi = max(s["b"] for s in plan["segments"]) + 0.5
    if has_camera and takes.of(plan):
        track_takes(plan, clip_dir, track)
    elif has_camera and not track.exists():
        hint = plan.get("camera", {}).get("hint")
        run([PY, "-P", "-m", "cutroom.track", plan["source"]["video"], "--from", f"{lo:.2f}", "--to", f"{hi:.2f}",
             "--out", track, "--fps", "6"] + (["--hint", hint] if hint else []))
    # Zoom events may use word refs; resolve them on the edit timeline (a cold open can
    # repeat source material, so source seconds would be ambiguous).
    if has_camera:
        cam = json.loads(json.dumps(plan.get("camera", {})))
        for z in cam.get("zooms", []):
            z["te"] = tl.ref(z.pop("t"))
            if z.get("until") is not None:
                z["untile"] = tl.ref(z.pop("until"))
        resolved_plan = clip_dir / ".plan.resolved.json"
        resolved_plan.write_text(json.dumps({**plan, "camera": cam}))
        arranged = arrange(plan, formats, clip_dir, resolved_plan, track)
    for fmt in formats if has_camera else []:
        if fmt in arranged:
            part_plates(fmt, arranged[fmt], plan, resolved_plan, track, clip_dir, args.force, rate)
            continue
        plate = clip_dir / f"plate-{fmt}.mp4"
        lay_cam ={k: v for k, v in plan.get("layout", {}).get(fmt, {}).items() if k != "spans"}
        # Under a profile the camera is the profile's (reframe.py), so the plate depends on it.
        plate_key = [plan["segments"], cam, plan["source"], lay_cam] + ([plan.get("profile"), *rate] if smooth or rate else [])
        if args.force or stale(plate, track, key=plate_key):
            run([PY, "-P", "-m", "cutroom.reframe", "--plan", resolved_plan, "--format", fmt, "--track", track, "--out", plate, *rate])
            stamp(plate, plate_key)
        # Horizontal stage layouts get a second camera: a speaker-only shot for the right third.
        spans = plan.get("layout", {}).get(fmt, {}).get("spans", [])
        if fmt == "16x9" and any(sp.get("mode") == "stage" for sp in spans):
            sp_plate = clip_dir / f"plate-{fmt}-stage.mp4"
            if args.force or stale(sp_plate, track, key=plate_key):
                run([PY, "-P", "-m", "cutroom.reframe", "--plan", resolved_plan, "--format", fmt, "--track", track, "--out", sp_plate,
                     "--size", "820x1080", "--mode", "follow", "--face-frac", "0.2", *rate])
                stamp(sp_plate, plate_key)

    # 3. captions
    tokens_path = clip_dir / "tokens.json"
    tokens = build_tokens(plan, tl)
    if tokens and not args.no_retime:
        t0 = time.time()
        frac, med, mx = retime(tokens, voice, (plan.get("profile") or "calm") == "calm")
        print(f"  captions re-timed on the voice track: {frac:.0%} matched, median shift {med * 1000:.0f} ms, "
              f"max {mx * 1000:.0f} ms ({time.time() - t0:.0f}s)")
    tokens_path.write_text(json.dumps(tokens, ensure_ascii=False))
    starts = [i for i, t in enumerate(tokens) if i == 0 or re.search(r"[.!?][\"')\]]?$", tokens[i - 1]["text"])]

    # 4. props per format
    job_dir = public_dir(clip_dir)
    out_dir = clip_dir / "renders"
    out_dir.mkdir(exist_ok=True)
    sfx_events = [resolve_obj(s, tl, clip_dir, job_dir) for s in plan.get("sfx", [])]
    for ev in sfx_events:
        ev["at"] = ev["at"]
    ptl = pace.Timeline(plan, W, tl.bed)
    if (broll.rules(plan) or {}).get("wall"):
        for a, b in broll.gaps(plan, ptl):
            print(f"  ! the picture is empty from {a:.2f} to {b:.2f} s: drawn as the palette's plain ground")
    for fmt in formats:
        fplan = profiles.resolve({**plan, **plan.get("overrides", {}).get(fmt, {})})
        props = {
            "id": plan["id"],
            "format": fmt,
            "fps": fps,
            "durationInFrames": int(round(tl.duration * fps)),
            "palette": fplan["palette"],
            "plate": stage(clip_dir / f"plate-{fmt}.mp4", job_dir, f"plate-{fmt}.mp4") if has_camera else None,
            "face": face_track(clip_dir / f"plate-{fmt}.camera.json") if has_camera else {"every": 3, "xy": []},
            "stagePlate": stage(clip_dir / f"plate-{fmt}-stage.mp4", job_dir, f"plate-{fmt}-stage.mp4")
            if (clip_dir / f"plate-{fmt}-stage.mp4").exists() else None,
            "captions": {
                **caption_props(fplan["captions"]),
                "tokens": tokens,
                "sentenceStarts": starts,
                "zones": resolve_obj(fplan["captions"].get("zones", {}).get(fmt, []), tl, clip_dir, job_dir),
                "off": fplan["captions"].get("off", False),
            },
            "layout": resolve_obj(fplan.get("layout", {}).get(fmt, {}).get("spans", []), tl, clip_dir, job_dir),
            "overlays": resolve_obj([o for o in fplan.get("overlays", []) if fmt in o.get("formats", [fmt])], tl, clip_dir, job_dir),
            "hook": resolve_obj(layer_props(fplan.get("layer"), tl), tl, clip_dir, job_dir),
            "end": resolve_obj(fplan.get("end"), tl, clip_dir, job_dir),
            "progress": fplan["progress"],
            "grain": fplan["grain"],
            "cutFlash": [round(float(x), 3) for x in tl.off[1:-1]],
        }
        if fmt in arranged:
            own = {**plan, **plan.get("overrides", {}).get(fmt, {})}
            layout_props(props, arranged[fmt], fplan.get("layer"), own.get("layer", own.get("hook")) or {}, tl, clip_dir, job_dir)
        # The layer's leaving and each overlay over the whole frame, on a cut near them (cutroom/pace.py): on the frame
        # the piece after it starts on, so the overlay's last frame, from + its length in frames, is the one before.
        pace.on_cuts(plan, props, [round(c * fps) / fps for c in tl.off[1:-1]])
        # The plan's cutaways in this format's box, each fitted to it (cutroom/broll.py).
        try:
            cuts = broll.resolve(plan, ptl, fmt, props, fps, clip_dir, lambda f: stage(f, job_dir, Path(f).name),
                                 lambda o: resolve_obj(maps.inline(o, clip_dir), tl, clip_dir, job_dir))
        except broll.BrollError as e:
            print(e, file=sys.stderr)
            raise SystemExit(2) from None
        if cuts:
            props["broll"] = cuts
        if smooth:
            # Every video insert plays at the clip's rate with no repeated frame (cutroom/camera.py).
            for span in props["layout"]:
                v = span.get("visual") or {}
                if v.get("kind") == "video":
                    made = camera.conform(job_dir / v["src"], fps, job_dir / f"{Path(v['src']).stem}-{fps:g}fps.mp4")
                    v["src"] = str(made.relative_to(job_dir))
        # Caption timing under a profile, on the cuts of the edit and of the framing (cutroom/captions.py); each page's
        # scrim as dark as the picture under it asks.
        cam_file = clip_dir / f"plate-{fmt}.camera.json"
        framing = json.loads(cam_file.read_text()).get("framingCuts", []) if cam_file.exists() else []
        timing = captions.timing_props(plan, fps, [*tl.off[1:-1], *(f / fps for f in framing)] if has_camera
                                       else make.picture_cuts(plan, ptl))
        if timing:
            props["captions"]["timing"] = timing
            props["captions"]["scrims"] = captions.scrims(clip_dir, props)
        # Text behind the speaker: an alpha cut-out of the speaker for just that span.
        if not has_camera and any(o["type"] == "TextBehind" for o in props["overlays"]):
            print(f"  ! {fmt}: TextBehind cuts a speaker out of the camera; this plan has none, so it is left out")
            props["overlays"] = [o for o in props["overlays"] if o["type"] != "TextBehind"]
        for k, o in enumerate(props["overlays"]):
            if o["type"] != "TextBehind":
                continue
            fg = clip_dir / f"fg-{fmt}-{k}.webm"
            plate = clip_dir / f"plate-{fmt}.mp4"
            fg_key = [o["from"], o["to"], plan["segments"], cam]
            if args.force or stale(fg, plate, key=fg_key):
                w, h = {"9x16": (1080, 1920), "16x9": (1920, 1080), "1x1": (1080, 1080), "4x5": (1080, 1350)}[fmt]
                a, d = o["from"], o["to"] - o["from"]
                matte = subprocess.Popen([str(ROOT / "bin" / "matte"), str(plate), f"{a:.3f}", f"{d:.3f}", str(w), str(h)],
                                         stdout=subprocess.PIPE)
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-r", f"{fps:g}",
                                "-i", "-", "-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", str(plate), "-filter_complex",
                                "[1:v][0:v]alphamerge,format=yuva420p", "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "8M",
                                "-deadline", "good", "-cpu-used", "4", "-an", str(fg)], stdin=matte.stdout, check=True)
                matte.wait()
                stamp(fg, fg_key)
            o.setdefault("props", {})["fg"] = stage(fg, job_dir, fg.name)
        props_path = clip_dir / f"props-{fmt}.json"
        props_path.write_text(json.dumps(props, ensure_ascii=False))

        if args.stills:
            for s in args.stills.split(","):
                fr = int(round(float(s) * fps))
                run(["npx", "remotion", "still", "src/index.ts", "Clip", out_dir / f"still-{fmt}-{s}.png",
                     f"--frame={fr}", f"--props={props_path}", *remotion_flags(job_dir), "--log=error"], cwd=RENDERER, env=env)
            continue

        video = out_dir / f".{plan['id']}-{fmt}.video.mp4"
        cmd = ["npx", "remotion", "render", "src/index.ts", "Clip", video, f"--props={props_path}", *remotion_flags(job_dir), "--muted",
               f"--concurrency={args.concurrency}", "--hardware-acceleration=if-possible", f"--video-bitrate={'8M' if fmt in ('9x16', '4x5', '1x1') else '10M'}",
               "--log=error"]
        if args.draft:
            cmd += ["--scale=0.5"]
        cmd += ["--timeout=120000"]
        t0 = time.time()
        try:
            run(cmd, cwd=RENDERER, env=env)
        except subprocess.CalledProcessError:
            # Headless Chrome can time out or drop a page on a loaded machine; retry once gentler.
            half = max(1, args.concurrency // 2)
            print(f"  render failed; retrying {fmt} at concurrency {half}")
            run([f"--concurrency={half}" if str(c).startswith("--concurrency=") else c for c in cmd], cwd=RENDERER, env=env)
        print(f"  rendered {fmt} in {time.time() - t0:.0f}s")

    if args.stills:
        return
    # 5. sound mix once, muxed into every format
    mixed = clip_dir / "mix.wav"
    encoded = mix_audio(plan, tl, voice, sfx_events, mixed, clip_dir)
    for fmt in formats:
        video = out_dir / f".{plan['id']}-{fmt}.video.mp4"
        final = out_dir / f"{plan['id']}-{fmt}.mp4"
        mux(video, mixed, encoded, final)
        video.unlink(missing_ok=True)
        print(f"  -> {final}")


if __name__ == "__main__":
    main()
