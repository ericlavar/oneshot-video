#!/usr/bin/env python3
"""Render a finished full edit again at 9:16 (1080x1920): same segments, same sound, same cuts.

  longvertical.py DIR/edit-9x16.json [--preview 0-90] [--jobs 4] [--stills 12,40] [--chunk 3000]

The plan is a copy of the 16:9 edit.json with a "vertical" block and its own "clips" (graphics
drawn for 9:16). It reads the 16:9 project's edit.shots.json, tokens.json and mix.wav untouched,
so the vertical cut is frame for frame the 16:9 cut on another canvas.

Stage layout, every frame:
  - the speaker camera full-bleed, a virtual camera following the speaker (track.json) from the
    camera original: the 16:9 angle of each shot sets the framing (vertical.zoom: the room wide
    with the audience in front, the stage, a close framing; never past 2x upscale of the source),
    a cut between two pieces of the same framing changes the framing so it reads as a camera change
  - the screen camera (the deck) as a panel across the top (vertical.panel: {cam, y, h})
  - plan clips over it (pixel graphics); a clip with "behind": true goes under the speaker: Apple
    Vision's person matte of the picture is laid back over it (text behind the speaker)
  - word-timed captions from the Remotion renderer (vertical.captions: preset, palette, y), hidden
    under clips with captionsOff
Output: DIR/out/<id>-9x16-<full|preview-A-B>.mp4 with the 16:9 mix.wav and chapters.
"""
import argparse, hashlib, json, math, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RENDERER = ROOT / "renderer"
PY = sys.executable
FPS = 30
OW, OH = 1080, 1920
VERSION = 5  # bump when the shot compositing changes
from cutroom.render import Timeline, stage, stale, stamp  # noqa: E402
from cutroom.reframe import plan_axis, subject_series  # noqa: E402
from cutroom.longrender import cam_time, edit_tokens  # noqa: E402


def run(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def nframes(p):
    return int(subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
                               "stream=nb_read_packets", "-of", "csv=p=0", str(p)], capture_output=True, text=True).stdout.strip().split(",")[0] or 0)


def movie(path):
    return "movie='" + str(path).replace("\\", "\\\\").replace("'", "\\'").replace(":", "\\:") + "'"


# ---------------------------------------------------------------- framing

def zooms_for(shots, V, behind):
    """Framing per shot from its 16:9 angle; behind-text spans take the close framing; two
    pieces of the same framing joined by a jump in source time get different framings."""
    zmap = V.get("zoom", {})
    close = max(zmap.values() or [2.0])
    z = [float(zmap.get(s["angle"], zmap.get(s["cam"], 1.4))) for s in shots]

    def under(s, a, b):  # a shot is under a span when it holds more than 0.3 s of it
        return min(s["e1"], b) - max(s["e0"], a) > 0.3

    locked = set()
    for i, s in enumerate(shots):
        if any(under(s, a, b) for a, b in behind):
            z[i] = close; locked.add(i)
    for f in V.get("frame", []):
        for i, s in enumerate(shots):
            if "zoom" in f and under(s, f["from"], f["to"]):
                z[i] = float(f["zoom"]); locked.add(i)
    alt = V.get("alt", {"1.0": 1.4, "1.4": 2.0, "2.0": 1.4})
    levels = sorted({float(v) for v in zmap.values()} | {float(v) for v in alt.values()})

    def jump(i, j):
        p, s = shots[min(i, j)], shots[max(i, j)]
        return abs(p["a"] + (p["e1"] - p["e0"]) - s["a"]) > 1.5 / FPS

    def held(i):  # how much of a behind span this shot holds
        return max([min(shots[i]["e1"], b) - max(shots[i]["e0"], a) for a, b in behind] + [0])

    for _ in range(4):
        for i in range(len(shots)):
            nb = [j for j in (i - 1, i + 1) if 0 <= j < len(shots) and jump(i, j)]
            if not any(abs(z[j] - z[i]) < 0.05 for j in nb):
                continue
            if i in locked:
                # two locked shots meet in a jump: the one holding less of the text gives way
                j = next(j for j in nb if abs(z[j] - z[i]) < 0.05)
                if j not in locked or held(i) >= held(j):
                    continue
            taken = {z[j] for j in nb}
            want = float(alt.get(f"{z[i]:.1f}", 1.4))
            free = [lv for lv in levels if all(abs(lv - t) >= 0.05 for t in taken)]
            if free:
                z[i] = want if want in free else min(free, key=lambda lv: abs(lv - z[i]))
    return z


def crop_paths(shots, z, track, V, tl_total):
    """Per shot: arrays x0, y0 (source px) for each output frame, crop size w x h.
    Consecutive shots with continuous source time and the same framing share one camera move."""
    sw, sh = track.get("width", 3840), track.get("height", 2160)
    eye_y = V.get("eyeY", 1006)
    band = V.get("deadZone", 0.16)
    runs, cur = [], [0]
    for i in range(1, len(shots)):
        p, s = shots[i - 1], shots[i]
        cont = abs(p["a"] + (p["e1"] - p["e0"]) - s["a"]) <= 1.5 / FPS and abs(z[i] - z[i - 1]) < 0.05
        if cont:
            cur.append(i)
        else:
            runs.append(cur); cur = [i]
    runs.append(cur)
    out = {}
    for r in runs:
        zz = z[r[0]]
        w, h = OW / zz, OH / zz
        ts, owner = [], []
        for i in r:
            s = shots[i]
            f0, f1 = round(s["e0"] * FPS), round(s["e1"] * FPS)
            t0 = s["a"] + (f0 / FPS - s["e0"])
            ts.extend(t0 + np.arange(f1 - f0) / FPS)
            owner.extend([i] * (f1 - f0))
        ts, owner = np.array(ts), np.array(owner)
        if not len(ts):
            continue
        fx, fy, _ = subject_series(track, ts)
        fx = fx.copy()
        for f in V.get("frame", []):
            if "cx" in f:
                e = np.concatenate([np.arange(round(shots[i]["e0"] * FPS), round(shots[i]["e1"] * FPS)) / FPS for i in r])
                m = (e >= f["from"]) & (e < f["to"])
                fx[m] = f["cx"]
        cx, _ = plan_axis(fx, FPS, band * w)
        cy, _ = plan_axis(fy, FPS, 0.05 * h)
        x0 = np.clip(cx - w / 2, 0, sw - w)
        y0 = np.clip(cy - eye_y / zz, 0, sh - h)
        for i in r:
            m = owner == i
            out[i] = (x0[m], y0[m], w, h)
    return out


# ---------------------------------------------------------------- one shot

def layout_mask(V):
    """Multiplier over the camera picture: a soft vignette, a darker band under the platform's top
    bar, a shadow under the deck panel, a darker band behind the captions."""
    P = V.get("panel", {"y": 150, "h": 608})
    yy, xx = np.mgrid[0:OH, 0:OW].astype(np.float32)
    m = 1 - 0.30 * (((xx - OW / 2) / (OW / 2)) ** 2 * 0.6 + ((yy - OH * 0.55) / (OH / 2)) ** 2 * 0.4)
    m *= np.clip(0.3 + 0.4 * yy / P["y"], 0, 1)
    below = P["y"] + P["h"]
    sh = np.clip((yy - below) / 36, 0, 1)
    m *= np.where(yy >= below, 0.55 + 0.45 * sh, 1)
    cap = V.get("captions", {}).get("y", 1490) - 40   # a soft dark band behind the captions, over a busy audience
    m *= 1 - 0.38 * np.exp(-0.5 * ((yy - cap) / 120) ** 2)
    return np.repeat(np.clip(m, 0, 1)[..., None], 3, 2)


def render_shot(job):
    (i, s, path_xywh, cams, grade, V, out, mask) = job
    f0, f1 = round(s["e0"] * FPS), round(s["e1"] * FPS)
    n = f1 - f0
    x0s, y0s, w, h = path_xywh
    P = V.get("panel", {"cam": "screen", "y": 150, "h": 608})
    pic = cams[V.get("camera", "close")]
    t = cam_time(pic, s["a"] + (f0 / FPS - s["e0"]))
    bx0 = max(int(math.floor(x0s.min())) - 4, 0) // 2 * 2
    by0 = max(int(math.floor(y0s.min())) - 4, 0) // 2 * 2
    bx1 = min(int(math.ceil(x0s.max() + w)) + 6, 3840)
    by1 = min(int(math.ceil(y0s.max() + h)) + 6, 2160)
    bw, bh = (bx1 - bx0) // 2 * 2, (by1 - by0) // 2 * 2
    g = (grade.get(pic["id"]) or "null").split(",vignette")[0]
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-hwaccel", "videotoolbox", "-ss", f"{max(t, 0):.3f}", "-i", pic["path"],
                            "-frames:v", str(n), "-vf", f"crop={bw}:{bh}:{bx0}:{by0},fps=30,{g},format=bgr24",
                            "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    scr = cams[P.get("cam", "screen")]
    td = cam_time(scr, s["a"] + (f0 / FPS - s["e0"]))
    pw, ph = OW, P["h"]
    deck = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{max(td, 0):.3f}", "-i", scr["path"], "-frames:v", str(n),
                             "-vf", f"scale={pw}:{ph}:flags=lanczos,fps=30,format=bgr24", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                            stdout=subprocess.PIPE)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{OW}x{OH}", "-r", str(FPS),
                            "-i", "-", "-c:v", "h264_videotoolbox", "-b:v", "16M", "-profile:v", "high", "-g", "60", "-pix_fmt", "yuv420p",
                            str(out)], stdin=subprocess.PIPE)
    fb, db = bw * bh * 3, pw * ph * 3
    last = lastd = None
    sx, sy = OW / w, OH / h
    for k in range(n):
        buf = dec.stdout.read(fb)
        img = np.frombuffer(buf, np.uint8).reshape(bh, bw, 3) if len(buf) == fb else last
        last = img
        dbuf = deck.stdout.read(db)
        dimg = np.frombuffer(dbuf, np.uint8).reshape(ph, pw, 3) if len(dbuf) == db else lastd
        lastd = dimg
        x, y = x0s[k] - bx0, y0s[k] - by0
        M = np.array([[sx, 0, -x * sx], [0, sy, -y * sy]], np.float32)
        fr = cv2.warpAffine(img, M, (OW, OH), flags=cv2.INTER_LANCZOS4 if sx > 1.01 else cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_REPLICATE)
        if sx > 1.25:
            blur = cv2.GaussianBlur(fr, (0, 0), 1.2)
            fr = cv2.addWeighted(fr, 1.3, blur, -0.3, 0)
        fr = (fr * mask).astype(np.uint8)
        if dimg is not None:
            fr[P["y"]:P["y"] + ph] = dimg
        enc.stdin.write(fr.tobytes())
    enc.stdin.close(); enc.wait()
    dec.stdout.close(); dec.wait(); deck.stdout.close(); deck.wait()
    got = nframes(out)
    if got != n:
        raise RuntimeError(f"shot {i}: {got} frames, wanted {n}")
    return out


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--preview", help="A-B edit seconds")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--chunk", type=int, default=3000, help="frames per Remotion caption render")
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--no-captions", action="store_true")
    ap.add_argument("--plate-only", action="store_true", help="stop after the picture with graphics")
    args = ap.parse_args()
    plan_path = Path(args.plan).resolve()
    d = plan_path.parent
    plan = json.loads(plan_path.read_text())
    V = plan["vertical"]
    W = json.loads(Path(plan["source"]["words"]).read_text())["words"]
    tl = Timeline(plan["segments"], W)
    shots = json.loads((d / V.get("shots", "edit.shots.json")).read_text())
    grade = json.loads((d / "grade.json").read_text()) if (d / "grade.json").exists() else {}
    cams = {c["id"]: c for c in plan["source"]["cameras"]}
    track = json.loads(Path(cams[V.get("camera", "close")]["track"]).read_text())
    total = tl.duration
    p0, p1 = 0.0, total
    if args.preview:
        p0, p1 = [float(x) for x in args.preview.split("-")]
        p1 = min(p1, total)
    tag = f"9x16-preview-{int(p0)}-{int(p1)}" if args.preview else "9x16-full"
    work = d / "vertical"
    (work / "shots").mkdir(parents=True, exist_ok=True)
    out_dir = d / "out"
    out_dir.mkdir(exist_ok=True)
    t_start = time.time()
    for f in V.get("frame", []):
        f["from"], f["to"] = tl.ref(f["from"]), tl.ref(f["to"])

    clips = []
    for c in plan.get("clips", []):
        a, b = tl.ref(c["from"]), tl.ref(c["to"])
        clips.append({**c, "a": a, "b": b})
    # text behind the speaker ends on a jump cut that falls late in it, rather than outliving the shot
    for c in clips:
        if c.get("behind"):
            for p_, s_ in zip(shots, shots[1:]):
                if c["a"] + 1.5 < s_["e0"] < c["b"] and abs(p_["a"] + (p_["e1"] - p_["e0"]) - s_["a"]) > 1.5 / FPS:
                    c["b"] = s_["e0"]
                    break
    behind = [(c["a"], c["b"]) for c in clips if c.get("behind")]

    # ---- 1. the picture: camera following the speaker, deck panel on top
    z = zooms_for(shots, V, behind)
    paths = crop_paths(shots, z, track, V, total)
    mask = layout_mask(V).astype(np.float32)
    todo = []
    for i, s in enumerate(shots):
        if not (s["e1"] > p0 and s["e0"] < p1):
            continue
        x0s, y0s, w, h = paths[i]
        src = [Path(cams[k]["path"]).stat() for k in (V.get("camera", "close"), V.get("panel", {}).get("cam", "screen"))]
        key = hashlib.sha1(json.dumps([VERSION, s, z[i], np.round(x0s, 1).tolist(), np.round(y0s, 1).tolist(), w, h,
                                       grade.get(V.get("camera", "close")), V.get("panel"), V.get("eyeY"),
                                       [[x.st_size, int(x.st_mtime)] for x in src]]).encode()).hexdigest()[:10]
        out = work / "shots" / f"{round(s['e0'] * FPS)}-{round(s['e1'] * FPS)}-{key}.mp4"
        todo.append((i, s, paths[i], cams, grade, V, out, mask))
    # a preview renders whole shots and trims the joined picture afterwards
    fresh = [j for j in todo if not (j[6].exists() and nframes(j[6]) == round(j[1]["e1"] * FPS) - round(j[1]["e0"] * FPS))]
    t1 = time.time()
    with ThreadPoolExecutor(args.jobs) as ex:
        list(ex.map(render_shot, fresh))
    files = [j[6] for j in todo]
    lst = work / f".shots-{tag}.txt"
    lst.write_text("".join(f"file '{f}'\n" for f in files))
    s_first = round(shots[todo[0][0]]["e0"] * FPS)
    picture = work / f"picture-{tag}.mp4"
    joined = work / f".joined-{tag}.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", joined])
    nwin = round(p1 * FPS) - round(p0 * FPS)
    skip = round(p0 * FPS) - s_first
    if skip or nframes(joined) != nwin:
        run(["ffmpeg", "-v", "error", "-y", "-i", joined, "-vf", f"trim=start_frame={skip}:end_frame={skip + nwin},setpts=PTS-STARTPTS",
             "-c:v", "h264_videotoolbox", "-b:v", "16M", "-profile:v", "high", "-g", "60", "-pix_fmt", "yuv420p", picture])
        joined.unlink()
    else:
        joined.replace(picture)
    print(f"picture: {len(files)} shots ({len(fresh)} new) in {time.time() - t1:.0f}s, {nframes(picture)} frames")

    # ---- 2. graphics over the picture; behind-clips under the speaker's matte
    fc, last, k = [], "0:v", 0
    for c in clips:
        a, b = c["a"], c["b"]
        if b <= p0 or a >= p1:
            continue
        k += 1
        skip_s = max(0.0, p0 - a)
        trim = f",trim=start={skip_s:.3f}" if skip_s else ""
        at, bt = max(a - p0, 0), b - p0
        fc.append(f"{movie(Path(c['src']).expanduser())}{trim},setpts=PTS-STARTPTS+{at:.3f}/TB[cm{k}];"
                  f"[{last}][cm{k}]overlay=enable='between(t,{at:.3f},{bt - 1 / FPS:.3f})':eof_action=pass[c{k}]")
        last = f"c{k}"
        if c.get("behind"):
            fg = work / f"fg-{tag}-{k:02d}.mov"
            fkey = [a, b, p0, nframes(picture), picture.stat().st_size, V.get("panel"), V.get("behindBox")]
            if stale(fg, key=fkey):
                seg = work / f".seg-{k:02d}.mp4"
                n = round((min(b, p1) - max(a, p0)) * FPS)
                # Vision finds a small figure only when it fills the frame: matte the band where the
                # speaker stands (vertical.behindBox, output px), not the whole picture
                bx, by, bw, bh = V.get("behindBox", [0, 776, OW, 660])
                run(["ffmpeg", "-v", "error", "-y", "-ss", f"{at:.3f}", "-i", picture, "-frames:v", str(n), "-vf",
                     f"crop={bw}:{bh}:{bx}:{by}", "-c:v", "libx264", "-crf", "10", "-preset", "fast", "-g", "15", "-pix_fmt", "yuv420p", seg])
                matte = subprocess.Popen([str(ROOT / "bin" / "matte"), str(seg), "0", f"{n / FPS:.3f}", str(bw), str(bh)],
                                         stdout=subprocess.PIPE)
                run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{bw}x{bh}", "-r", str(FPS), "-i", "-",
                     "-i", seg, "-filter_complex", "[0:v]gblur=sigma=1.0[m];[1:v][m]alphamerge,format=rgba",
                     "-frames:v", str(n), "-c:v", "png", "-pix_fmt", "rgba", fg], stdin=matte.stdout)
                matte.wait()
                seg.unlink()
                stamp(fg, fkey)
            k += 1
            bx, by = V.get("behindBox", [0, 776])[:2]
            fc.append(f"{movie(fg)},setpts=PTS-STARTPTS+{at:.3f}/TB[cm{k}];"
                      f"[{last}][cm{k}]overlay=x={bx}:y={by}:enable='between(t,{at:.3f},{bt - 1 / FPS:.3f})':eof_action=pass[c{k}]")
            last = f"c{k}"
    plate = work / f"plate-{tag}.mp4"
    if fc:
        run(["ffmpeg", "-v", "error", "-y", "-i", picture, "-filter_complex", ";".join(fc) + f";[{last}]null[vout]", "-map", "[vout]",
             "-frames:v", str(nwin), "-c:v", "h264_videotoolbox", "-b:v", "20M", "-profile:v", "high", "-g", "30", "-pix_fmt", "yuv420p", plate])
    else:
        picture.replace(plate)
    print(f"plate: {k} graphics layers ({time.time() - t_start:.0f}s)")
    if args.plate_only:
        return

    # ---- 3. captions (Remotion, word timed) over the plate
    tok_path = d / "tokens.json"
    tokens = json.loads(tok_path.read_text()) if tok_path.exists() else edit_tokens(plan, tl, W)
    tokens = [{"text": t["text"], "start": round(t["start"] - p0, 3), "end": round(t["end"] - p0, 3)}
              for t in tokens if t["end"] > p0 and t["start"] < p1]
    starts = [i for i, t in enumerate(tokens) if i == 0 or re.search(r"[.!?][\"')\]]?$", tokens[i - 1]["text"])]
    C = V.get("captions", {})
    zones = [{"from": round(c["a"] - p0, 3), "to": round(c["b"] - p0, 3), "hide": True} for c in clips if c.get("captionsOff")]
    zones.append({"from": -10, "to": p1 - p0 + 10, "y": C.get("y", 1490)})
    job_dir = RENDERER / "public" / "jobs" / f"{plan['id']}-9x16"
    job_dir.mkdir(parents=True, exist_ok=True)
    props = {"id": plan["id"], "format": "9x16", "fps": FPS, "durationInFrames": nwin, "palette": C.get("palette", "nightlab"),
             "plate": stage(plate, job_dir, plate.name), "face": {"every": 1, "xy": [[540, V.get("eyeY", 1006)]]},
             "captions": {"preset": C.get("preset", "karaoke"), "tokens": [] if args.no_captions else tokens,
                          "sentenceStarts": starts, "zones": zones, "off": args.no_captions},
             "layout": [], "overlays": [], "hook": None, "end": None, "grain": V.get("grain", 0)}
    pp = work / f"props-{tag}.json"
    pp.write_text(json.dumps(props))
    parts = []
    t3 = time.time()
    for c0 in range(0, nwin, args.chunk):
        c1 = min(nwin, c0 + args.chunk) - 1
        part = work / f"cap-{tag}-{c0:06d}.mp4"
        key = [props, c0, c1, plate.stat().st_size, int(plate.stat().st_mtime),
               max(f.stat().st_mtime for f in (RENDERER / "src").rglob("*.ts*"))]
        if stale(part, key=key) or nframes(part) != c1 - c0 + 1:
            cmd = ["npx", "remotion", "render", "src/index.ts", "Clip", part, f"--props={pp}", f"--frames={c0}-{c1}", "--muted",
                   f"--concurrency={args.concurrency}", "--timeout=120000", "--log=error", "--codec=h264", "--crf=15"]
            try:
                run(cmd, cwd=RENDERER)
            except subprocess.CalledProcessError:
                run([c if not str(c).startswith("--concurrency=") else "--concurrency=2" for c in cmd], cwd=RENDERER)
            stamp(part, key)
            print(f"  captions {c0}-{c1} ({time.time() - t3:.0f}s)")
        parts.append(part)
    lst2 = work / f".caps-{tag}.txt"
    lst2.write_text("".join(f"file '{f}'\n" for f in parts))

    # ---- 4. sound and chapters
    chapters = [(tl.ref(c["at"]), c["title"]) for c in plan.get("chapters", [])]
    if chapters and chapters[0][0] > 1.0:
        chapters.insert(0, (0.0, "Cold open"))
    meta = work / ".chapters.ffmeta"
    meta.write_text(";FFMETADATA1\n" + "".join(
        f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={int((t - p0) * 1000)}\nEND={int(((chapters[i + 1][0] if i + 1 < len(chapters) else p1) - p0) * 1000)}\ntitle={ttl}\n"
        for i, (t, ttl) in enumerate(chapters) if p0 <= t < p1))
    final = out_dir / f"{plan['id']}-{tag}.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst2, "-ss", f"{p0:.3f}", "-t", f"{p1 - p0:.3f}",
         "-i", d / V.get("mix", "mix.wav"), "-i", meta, "-map", "0:v", "-map", "1:a", "-map_metadata", "2", "-map_chapters", "2",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", final])
    nf = nframes(final)
    print(f"-> {final} ({nf} frames = {nf / FPS:.3f}s for {p1 - p0:.3f}s of sound; total {time.time() - t_start:.0f}s)")


if __name__ == "__main__":
    main()
