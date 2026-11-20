"""The cut report: the fourteen lines of DESIGN-2.md 5.4, measured on a rendered clip.

  python -m cutroom.report_cut CLIP_DIR [--format 9x16] [--video FILE] [--judge PROFILE] [--out FILE]

Each line is measured as the table in DESIGN-2.md 5.4 says: the render's sound around each
join; Whisper on two seconds around each join; the loudness of the voice and bed stems by
second; ffmpeg's ebur128 on the file; the render's sound against the voice stem; the camera
file and the plan for framing, pieces and moves; frame differences and mpdecimate on the
inserts; the caption pages against the voice for timing and speed; the picture under the
pages for contrast. A line whose element is not in the clip (no B-roll, no bed) reads n/a
with the reason. The B-roll lines read the plan's cutaways as the props place them in the
format (cutroom/broll.py), each inside its own box, beside the layout's video spans.

The report is written to renders/<id>-<format>.cut.json beside the clip, or to --out.
Under `calm` every line is a value; with --judge PROFILE, or a plan that names one, each
line passes or warns. The exit code is 4 when a judged line warns.
"""
import contextlib, difflib, io, json, re, shutil, subprocess, tempfile
from pathlib import Path

import numpy as np

from cutroom import broll, captions, make, profiles
from cutroom.captions import contrast, lum_to_grey, srgb_lum
from cutroom.music import is_beat, laid
from cutroom.sound import (AROUND, BESIDE, JOIN_ZONE, bed_stem, bed_under_voice, extract,  # noqa: F401
                           loudness_by_second, measure, sides, voice_frames)
from cutroom.report_opening import (ROOT, caption_pages, cli, judge_level, line, palettes, read_audio,
                                    run, stage_shift)

WHISPER_MODEL = ROOT / "models" / "ggml-large-v3-turbo-q8_0.bin"
SFX_DIR = ROOT / "assets" / "sfx"
SR = 48000

# The numbers each profile judges against are the `cutReport` rows of cutroom/profiles.py. Under
# `calm` the lines are measured with `talk`'s numbers and not judged.
THRESHOLDS = profiles.thresholds("cut")

STEP_SPAN = 0.012   # s: a step is a change of level this fast, the length of a join's crossfade


# ---------------------------------------------------------------- sound

def levels(x, sr, t0, t1, win, hop):
    """(times, dB): the RMS level of `x` in windows of `win` s every `hop` s from t0 to t1, timed at each window's centre."""
    i0, i1 = max(int(t0 * sr), 0), min(int(t1 * sr), len(x))
    w, h = max(int(win * sr), 1), max(int(hop * sr), 1)
    if i1 - i0 < w:
        return np.zeros(0), np.zeros(0)
    cs = np.concatenate([[0.0], np.cumsum(x[i0:i1].astype(np.float64) ** 2)])
    starts = np.arange(0, i1 - i0 - w + 1, h)
    ms = (cs[starts + w] - cs[starts]) / w
    return (i0 + starts + w / 2) / sr, 10 * np.log10(ms + 1e-12)


def join_sound(x, sr, t):
    """The sound at one join, found at `t` in x (cutroom/sound.py's JOIN_ZONE, BESIDE and AROUND). The floor each
    side is the lowest 5 ms level in the stretch beside the join, where the two pieces' own sound lies; the
    join's own level is the lowest 5 ms level within JOIN_ZONE of it, read as how far it falls under the lower
    floor. A join sits where edl.py found each piece's quietest point, so both are lowest levels: a join that
    falls under its floor brings a dip of its own. The step is the largest change of level within STEP_SPAN at
    the join, beyond the largest in the sound around it. The click is the largest change from one sample to the
    next at the join, in dB over the largest in the sound around it."""
    tt, lv = levels(x, sr, t - AROUND, t + AROUND, 0.005, 0.001)
    zone = np.abs(tt - t) <= JOIN_ZONE
    before = (tt >= t - BESIDE[1]) & (tt <= t - BESIDE[0])
    after = (tt >= t + BESIDE[0]) & (tt <= t + BESIDE[1])
    if not zone.any() or before.sum() < 10 or after.sum() < 10:
        return None
    floor_b, floor_a = float(lv[before].min()), float(lv[after].min())
    low = float(lv[zone].min())
    t2, l2 = levels(x, sr, t - AROUND, t + AROUND, 0.002, 0.002)
    k = int(round(STEP_SPAN / 0.002))
    l2 = np.maximum(l2, -100.0)
    change = np.abs(l2[k:] - l2[:-k])
    z2 = np.abs((t2[k:] + t2[:-k]) / 2 - t) <= JOIN_ZONE
    step = float(change[z2].max() - change[~z2].max()) if z2.any() and (~z2).any() else 0.0
    i0, i1 = max(int((t - AROUND) * sr), 0), min(int((t + AROUND) * sr), len(x))
    jump = np.abs(np.diff(x[i0:i1].astype(np.float64)))
    near = np.abs((i0 + 1 + np.arange(len(jump))) / sr - t) <= JOIN_ZONE
    click = float(20 * np.log10(jump[near].max() / jump[~near].max())) if jump[near].max() > 0 and jump[~near].max() > 0 else 0.0
    return {"t": round(t, 3), "floorBefore": round(floor_b, 1), "floorAfter": round(floor_a, 1), "low": round(low, 1),
            "drop": round(min(floor_b, floor_a) - low, 1), "step": round(max(step, 0.0), 1), "click": round(max(click, 0.0), 1)}


def lag_seconds(a, b, search=0.2, span=30.0):
    """How late `b` runs against `a` in seconds (positive when b is late), by cross-correlating their first `span` s."""
    n = int(min(len(a), len(b), span * SR))
    size = 1 << int(np.ceil(np.log2(2 * n)))
    cc = np.fft.irfft(np.fft.rfft(b[:n], size) * np.conj(np.fft.rfft(a[:n], size)), size)
    m = int(search * SR)
    return (int(np.argmax(np.concatenate([cc[-m:], cc[: m + 1]]))) - m) / SR


def read_wav(path):
    import soundfile as sf

    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    if sr != SR:
        return read_audio(path, SR)
    return x.mean(axis=1)


def norm(w):
    """A word for matching: lower case, letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", w.lower())


def whisper(wavs, lang):
    """Whisper's text for each wav, from one run of whisper-cli, so the model loads once."""
    cmd = ["whisper-cli", "-m", WHISPER_MODEL, "-l", lang, "-t", "4", "-nfa", "-np", "-oj"]
    for w in wavs:
        cmd += ["-f", w]
    run(cmd)
    return [" ".join(s["text"].strip() for s in json.loads(Path(f"{w}.json").read_text())["transcription"]) for w in wavs]


def ref_time(clip, ref):
    """A plan's time reference in edit seconds, read as render.py reads it: a number, "end-2", or
    "#i", "#i.e", "#i@2", "#i@last", "#i+0.3" (the word's start or end in its nth playing), "b16" (a beat of the
    plan's music, cutroom/music.py). None for a word the edit does not play."""
    if isinstance(ref, (int, float)):
        return float(ref)
    m = re.match(r"^end([+-][\d.]+)?$", str(ref))
    if m:
        return clip.duration + float(m.group(1) or 0)
    if is_beat(ref):
        bed = laid(clip.plan, clip.dir)
        return bed.at(ref) if bed else None
    m = re.match(r"^#(\d+)(\.e)?(?:@(-?\d+|last))?([+-][\d.]+)?$", str(ref))
    if not m:
        return float(ref)
    plays = [w for w in clip.spoken if w["i"] == int(m.group(1))]
    if not plays:
        return None
    occ = m.group(3)
    k = 0 if occ is None else -1 if occ == "last" else int(occ) - 1 if int(occ) > 0 else int(occ)
    w = plays[k] if -len(plays) <= k < len(plays) else plays[-1]
    return (w["e"] if m.group(2) else w["s"]) + float(m.group(4) or 0)


# ---------------------------------------------------------------- the lines

def render_lag(clip):
    """How late the render's sound runs against its plan (s), so each join is looked for where it is: the render
    cross-correlated with the source of its first piece, read with the offset the voice was built with, or from its
    own take (cutroom/takes.py). Where the source cannot be read, the render against its voice stem."""
    try:
        from cutroom import audio, takes

        s = clip.plan["segments"][0]
        src = takes.sound_of(clip.plan, s)
        if not s.get("file"):
            with contextlib.redirect_stdout(io.StringIO()):
                audio.refine_offset(src, clip.plan)
        source = extract(src, s["a"], min(s["b"] - s["a"], 10.0))
        return lag_seconds(source, clip.sound[: len(source)], search=0.1)
    except (OSError, KeyError, subprocess.CalledProcessError):
        voice = make.voice_stem(clip.dir, clip.plan)
        return lag_seconds(read_wav(voice), clip.sound) if voice.exists() else 0.0


def line_join_sound(clip, t, judged):
    rule = (f"no step over {t['joinStepDb']} dB in the level or {t['joinClickDb']} dB from one sample to the next; "
            f"the sound at the join within {t['joinFloorDb']} dB of the floor each side")
    if len(clip.seg_off) < 3:
        return line("Sound at every join", rule, "no joins", "n/a", "the clip is one piece")
    lag = render_lag(clip)
    joins = []
    for planned in clip.seg_off[1:-1]:
        j = join_sound(clip.sound, SR, float(planned) + lag)
        if j:
            joins.append({**j, "t": round(float(planned), 3), "at": j["t"]})
    if not joins:
        return line("Sound at every join", rule, "no joins", "n/a", "the clip is one piece")
    voice = make.voice_stem(clip.dir, clip.plan)
    frames, voiced = voice_frames(read_wav(voice)) if voice.exists() else (None, None)
    for j in joins:
        j["stepped"] = j["step"] > t["joinStepDb"] or j["click"] > t["joinClickDb"]
        j["floorDrops"] = j["drop"] > t["joinFloorDb"]
        if frames is not None:
            before, after, _, _ = sides(frames, voiced, j["t"], 0.4)
            j["voiceChange"] = None if before is None or after is None else round(after - before, 1)
    clean = [j for j in joins if not (j["stepped"] or j["floorDrops"])]
    worst = max(joins, key=lambda j: j["drop"])
    changes = [abs(j["voiceChange"]) for j in joins if j.get("voiceChange") is not None]
    detail = (f"{sum(j['floorDrops'] for j in joins)} of {len(joins)} joins fall more than {t['joinFloorDb']} dB under "
              f"the floor beside them, by {np.median([j['drop'] for j in joins]):.0f} dB at the median and "
              f"{worst['drop']:.0f} dB at {worst['t']:.2f} s; {sum(j['stepped'] for j in joins)} step"
              + (f"; the voice changes by {np.median(changes):.1f} dB at the median and {max(changes):.1f} dB at most "
                 f"across a join, over the voiced 400 ms each side of it in the voice stem" if changes else "")
              + f"; the joins found {lag * 1000:+.0f} ms from the plan")
    return line("Sound at every join", rule, f"{len(clean)} of {len(joins)} clean",
                judge_level(len(clean) == len(joins), judged), detail, joins=joins, lag=round(lag, 4))


def same_word(a, b):
    """Two normalised words match when equal or nearly so in spelling ("post" and "pose", "we'll" and "will")."""
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.75


def align(planned, heard):
    """The longest in-order matching of planned to heard words: [(planned index, heard index)]."""
    n, m = len(planned), len(heard)
    best = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            best[i][j] = max(best[i + 1][j], best[i][j + 1], best[i + 1][j + 1] + same_word(planned[i], heard[j]))
    pairs, i, j = [], 0, 0
    while i < n and j < m:
        if same_word(planned[i], heard[j]) and best[i][j] == best[i + 1][j + 1] + 1:
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif best[i + 1][j] >= best[i][j + 1]:
            i += 1
        else:
            j += 1
    return pairs


def line_join_words(clip, t, judged):
    rule = "the transcript of about two seconds around each join holds the planned words"
    joins = [float(s) for s in clip.seg_off[1:-1]]
    if not joins:
        return line("Words at every join", rule, "no joins", "n/a", "the clip is one piece")
    if not shutil.which("whisper-cli") or not WHISPER_MODEL.exists():
        return line("Words at every join", rule, "not measured", judge_level(False, judged),
                    "whisper-cli or its model in models/ is missing")
    from scipy.signal import resample_poly
    import soundfile as sf

    # The words a join can damage are the last three before it and the first three after it, as the
    # captions spell them, of those within `joinReach` of it. Whisper hears them with about half a second
    # of context each side, widened to whole words, since a word cut in half at the window's edge throws it
    # off the words beside it. A join with no word within `joinReach` of it (after a wordless stretch the
    # edit plays) has no word to damage.
    spoken = [w for w in clip.spoken if w["text"]]
    spans, rows = [], []
    for j in joins:
        k = sum(w["s"] < j for w in spoken)
        near = [w for w in spoken[max(k - 3, 0):k + 3] if w["e"] > j - t["joinReach"] and w["s"] < j + t["joinReach"]]
        if not near:
            rows.append({"t": round(j, 3), "planned": "", "heard": "", "missing": [], "between": [], "ok": True})
            continue
        a, b = near[0]["s"] - 0.5, near[-1]["e"] + 0.5
        a = min([a] + [w["s"] for w in spoken if w["s"] < a < w["e"]])
        b = max([b] + [w["e"] for w in spoken if w["s"] < b < w["e"]])
        spans.append((j, near, sum(w["s"] < j for w in near), max(a, 0.0), b))
    with tempfile.TemporaryDirectory() as tmp:
        wavs = []
        for k, (_, _, _, a, b) in enumerate(spans):
            path = str(Path(tmp) / f"join{k:03d}.wav")
            sf.write(path, resample_poly(clip.sound[int(a * SR):int(b * SR)], 1, 3).astype(np.float32), 16000)
            wavs.append(path)
        heard = whisper(wavs, clip.plan.get("language", "en")) if wavs else []
    for (j, near, n_before, _, _), text in zip(spans, heard):
        exp = [norm(w["text"]) for w in near]
        got = [norm(w) for w in text.split() if norm(w)]
        pairs = align(exp, got)
        found = {i for i, _ in pairs}
        missing = [near[i]["text"] for i in range(len(near)) if i not in found]
        # Words heard between the last word before the join and the first after it are kept for the reader.
        # A trace of a cut word lands there. So does Whisper writing "we'll" as "we will".
        hb = next((hj for i, hj in pairs if i == n_before - 1), None)
        ha = next((hj for i, hj in pairs if i == n_before), None)
        between = got[hb + 1:ha] if hb is not None and ha is not None else []
        rows.append({"t": round(j, 3), "planned": " ".join(w["text"] for w in near), "heard": text, "missing": missing,
                     "between": between, "ok": len(found) / len(near) >= t["joinHeard"]})
    rows.sort(key=lambda r: r["t"])
    bad = [r for r in rows if not r["ok"]]
    detail = "; ".join(f"at {r['t']:.2f} s '{r['planned']}' was heard as '{r['heard']}', without "
                       f"'{' '.join(r['missing'])}'" for r in bad[:4]) or "every join heard as planned"
    return line("Words at every join", rule, f"{len(rows) - len(bad)} of {len(rows)} as planned",
                judge_level(not bad, judged), detail, joins=rows)


def bed_source(clip, music, n):
    """The plan's bed file as render.py lays it: from where it starts in its file (cutroom/music.py), looped to the
    clip's length."""
    path = Path(music["file"]).expanduser()
    if not path.is_absolute():
        path = clip.dir / path
    x = read_audio(path, SR)
    bed = laid(clip.plan, clip.dir)
    x = x[int(round(bed.start * SR)):] if bed else x
    return np.tile(x, int(np.ceil(n / max(len(x), 1))))[:n]


def sfx_spans(clip):
    """(start, end) in edit seconds of every sound effect the plan places."""
    import soundfile as sf

    spans = []
    for ev in clip.plan.get("sfx", []):
        at = ref_time(clip, ev["at"])
        f = Path(ev["file"]).expanduser()
        f = f if f.is_file() else SFX_DIR / f"{ev['file']}.wav"
        if at is not None and f.is_file():
            spans.append((at, at + sf.info(str(f)).duration))
    return spans


def split_mix(voice, mix):
    """(voice, bed) as they sit in the mix. The mix is the voice, the effects and the bed under one gain, a
    few ms late (the limiter looks ahead): what the voice, aligned and scaled, does not explain is the bed
    and the effects."""
    late = int(round(lag_seconds(voice, mix) * SR))
    v = np.concatenate([np.zeros(late, np.float32), voice])[: len(voice)] if late >= 0 else voice[-late:]
    n = min(len(v), len(mix))
    v, m = v[:n], mix[:n]
    g = float(np.dot(m, v) / np.dot(v, v))
    return g * v, m - g * v


def bed_gain_changes(bed, source, quiet_spans, change_db, change_s):
    """Where the bed's gain changes by more than `change_db` within `change_s`: (times, largest change in dB).

    The gain is the bed's level as mixed against the level of its own file, aligned to it, both in
    10 ms windows, so the music's own beats do not read as changes. A change counts where both are
    within 20 dB of their usual level (in the first moments of a fade from silence the gain moves
    fast in decibels while nothing is heard) and away from `quiet_spans`, where sound effects play."""
    win, hop = 0.01, 0.01
    late = int(round(lag_seconds(source, bed, search=0.05) * SR))
    source = np.concatenate([np.zeros(late, np.float32), source])[: len(source)] if late >= 0 else source[-late:]
    n = min(len(bed), len(source))
    tt, l_mix = levels(bed[:n], SR, 0, n / SR, win, hop)
    _, l_src = levels(source[:n], SR, 0, n / SR, win, hop)
    gain = l_mix - l_src
    usable = (l_src > np.median(l_src) - 20) & (l_mix > np.median(l_mix) - 20)
    for s, e in quiet_spans:
        usable &= ~((tt > s - win) & (tt < e + win))
    lag = max(int(round(change_s / hop)), 1)
    jumps = np.abs(gain[lag:] - gain[:-lag])
    pairs = usable[lag:] & usable[:-lag]
    fast = [float(tt[k]) for k in np.where(pairs & (jumps > change_db))[0]]
    places = [round(p, 2) for k, p in enumerate(fast) if k == 0 or p - fast[k - 1] > 0.1]
    return places, float(jumps[pairs].max()) if pairs.any() else 0.0


def line_bed(clip, t, judged):
    lo, hi = t["bedBelow"]
    ms = int(t["bedChangeS"] * 1000)
    rule = f"{lo} to {hi} LU under the voice while words play; no change over {t['bedChangeDb']} dB in {ms} ms"
    music = clip.plan.get("music") or {}
    if not music.get("file"):
        return line("The bed under speech", rule, "no bed", "n/a", "the plan has no music bed")
    voice_p, mix_p = make.voice_stem(clip.dir, clip.plan), clip.dir / "mix.wav"
    if not voice_p.exists() or not mix_p.exists():
        return line("The bed under speech", rule, "not measured", judge_level(False, judged), "voice.wav or mix.wav is missing")
    # The mix under a profile writes the bed's stem; a mix without one is split into the voice, aligned and scaled,
    # and what it does not explain, which is the bed and the effects.
    if bed_stem(mix_p).exists():
        voice, bed, quiet, how = read_wav(voice_p), read_wav(bed_stem(mix_p)), [], "the voice and bed stems"
    else:
        (voice, bed), quiet, how = split_mix(read_wav(voice_p), read_wav(mix_p)), sfx_spans(clip), "the bed split from mix.wav"
    under = bed_under_voice(voice, bed, [(w["s"], w["e"]) for w in clip.spoken])
    median = float(np.median(under)) if under else None
    places, biggest = bed_gain_changes(bed, bed_source(clip, music, len(bed)), quiet, t["bedChangeDb"], t["bedChangeS"])
    ok = median is not None and lo <= median <= hi and not places
    detail = f"from {how}; " + (f"by second while words play, {min(under):.1f} to {max(under):.1f} LU under the voice; " if under else "") + \
        (f"the gain changes by up to {biggest:.1f} dB in {ms} ms, {len(places)} times, at {places[:8]} s" if places
         else f"the gain changes by at most {biggest:.1f} dB in {ms} ms")
    value = (f"{median:.1f} LU under, " if median is not None else "") + f"{len(places)} fast changes"
    return line("The bed under speech", rule, value, judge_level(ok, judged), detail,
                underVoice=round(median, 2) if median is not None else None, fastChanges=places,
                biggestChangeDb=round(biggest, 2))


def line_loudness(clip, t, judged):
    target = (clip.plan.get("audio") or {}).get("lufs", t["lufs"])   # a target written in the plan wins, as in the mix
    rule = (f"{target} LUFS within {t['lufsTol']} LU; true peak {t['truePeak']} dBTP or lower; "
            f"the loudest 3 s within {t['loudest3s']} LU")
    i_val, tp, s_max, _ = measure(clip.video)
    ok = abs(i_val - target) <= t["lufsTol"] and tp <= t["truePeak"] and s_max <= target + t["loudest3s"]
    return line("Loudness", rule, f"{i_val:.1f} LUFS", judge_level(ok, judged),
                f"true peak {tp:.1f} dBTP; the loudest 3 s at {s_max:.1f} LUFS ({s_max - target:+.1f} LU on {target})",
                integrated=i_val, truePeak=tp, loudest3s=s_max)


def line_sync(clip, t, judged):
    frame = 1 / clip.fps
    rule = f"within {t['syncFrames']} frame"
    voice_p = make.voice_stem(clip.dir, clip.plan)
    if not voice_p.exists():
        return line("Sound against picture", rule, "not measured", judge_level(False, judged), f"{voice_p.name} is missing")
    late = lag_seconds(read_wav(voice_p), clip.sound)
    # Each piece of picture starts on a whole frame; each piece of sound starts where the last one ended, moved by
    # the few ms its join moved it to meet a steady sound in phase (voice.joins.json, under a profile but calm).
    starts = clip.camera["segStarts"] if clip.camera else [round(float(o) * clip.fps) for o in clip.seg_off[:-1]]
    pic = [f / clip.fps - float(o) for f, o in zip(starts, clip.seg_off)]
    moves_p = voice_p.with_suffix(".joins.json")
    moves = [0.0] + [j["moveMs"] / 1000 for j in json.loads(moves_p.read_text())["joins"]] if moves_p.exists() else [0.0] * len(pic)
    worst = max((late + m - p for p, m in zip(pic, moves)), key=abs)
    ok = abs(worst) <= t["syncFrames"] * frame + 1e-4
    detail = (f"the render's sound runs {late * 1000:+.0f} ms against the voice stem; the pieces of picture start "
              f"{min(pic) * 1000:+.0f} to {max(pic) * 1000:+.0f} ms from their sound; a frame is {frame * 1000:.0f} ms "
              f"and positive is sound after picture")
    if any(moves):
        detail += f"; the joins move pieces of sound {min(moves) * 1000:+.1f} to {max(moves) * 1000:+.1f} ms"
    return line("Sound against picture", rule, f"{worst * 1000:+.0f} ms at worst", judge_level(ok, judged), detail,
                soundLate=round(late, 4), worst=round(worst, 4), pictureOffsets=[round(p, 4) for p in pic],
                soundMoves=[round(m, 4) for m in moves])


# A size change is read to the camera file's rounding: its crops are written to a tenth of a pixel, so 1.15 on a crop
# 540 px wide may read 14.99 percent.
SIZE_ROUNDING = 0.002


def framing_cuts(clip):
    """[(frame, kind)] of every cut inside one camera: the cuts of the edit and the frames inside a piece where the
    framing changes at once (a punch-in, its release, a reframe). A camera file made under a profile lists those as
    `framingCuts`; in one that does not, they are the frames where the crop's size changes by 2 percent or more at once,
    which an eased push never does. A clip with no camera has none."""
    if not clip.camera:
        return []
    starts = clip.camera["segStarts"]
    inside = clip.camera.get("framingCuts")
    if inside is None:
        w = np.array([c[2] for c in clip.camera["crop"]], float)
        inside = [f for f in range(1, len(w)) if f not in starts and abs(w[f] / w[f - 1] - 1) > 0.02]
    return sorted([(f, "edit") for f in starts[1:]] + [(f, "framing") for f in inside])


def line_framing(clip, t, judged):
    rule = f"{t['framing']:.0%} or more with the eyes level, or covered"
    if not clip.camera:
        return line("Framing at every cut", rule, "no camera", "n/a", "the clip has no camera: its picture is its cutaways")
    crop, face = clip.camera["crop"], clip.camera["face"]
    cuts = framing_cuts(clip)
    if not cuts:
        return line("Framing at every cut", rule, "no cuts", "n/a", "the clip is one piece and its framing never cuts")
    rows = []
    for f, kind in cuts:
        w0, w1 = crop[f - 1][2], crop[f][2]
        span = clip.span_at(f / clip.fps)
        size = max(w0, w1) / min(w0, w1) - 1
        eyes = abs(face[f][1] - face[f - 1][1]) / clip.H
        covered = bool(span and span["mode"] in ("visual", "broll"))
        rows.append({"t": round(f / clip.fps, 3), "kind": kind, "size": round(size, 3), "eyes": round(eyes, 3),
                     "covered": covered,
                     "ok": covered or (size >= t["framing"] - SIZE_ROUNDING and eyes <= t["eyesLevel"])})
    good = [r for r in rows if r["ok"]]
    sizes = sorted({round(r["size"], 2) for r in rows})
    edits = sum(r["kind"] == "edit" for r in rows)
    bad = [r for r in rows if not r["ok"]]
    detail = (f"{edits} cuts of the edit and {len(rows) - edits} inside a piece (punch-ins, their releases, reframes); "
              f"the size changes by {', '.join(f'{s:.0%}' for s in sizes[:6])}; the eyes move up to "
              f"{max(r['eyes'] for r in rows):.1%} of the height; {sum(r['covered'] for r in rows)} covered"
              + (f"; short of it at {[r['t'] for r in bad[:6]]} s" if bad else ""))
    return line("Framing at every cut", rule, f"{len(good)} of {len(rows)} pass", judge_level(len(good) == len(rows), judged),
                detail, cuts=rows)


def line_shortest(clip, t, judged):
    rule = f"{t['shortest']} s or more"
    durs = np.diff(clip.seg_off)
    short = [[round(float(clip.seg_off[k]), 2), round(float(d), 2)] for k, d in enumerate(durs) if d < t["shortest"]]
    k = int(np.argmin(durs))
    detail = f"at {clip.seg_off[k]:.2f} s; " + (f"{len(short)} of {len(durs)} pieces under {t['shortest']} s, at {short[:6]}"
                                                 if short else f"{len(durs)} pieces")
    return line("Shortest piece", rule, f"{durs[k]:.2f} s", judge_level(not short, judged), detail,
                shortest=round(float(durs[k]), 3), under=short)


def inserts(clip):
    """B-roll in the clip, in order: the plan's cutaways as the props place them (`broll`, each with its box and the
    edit second of the word it shows) and the layout spans whose picture is a video, each with its span as the plan
    wrote it."""
    raw = clip.plan.get("layout", {}).get(clip.fmt, {}).get("spans", [])
    spans = [{**s, "raw": raw[k] if k < len(raw) else {}} for k, s in enumerate(clip.props.get("layout", []))
             if (s.get("visual") or {}).get("kind") == "video"]
    return sorted(spans + [{**b, "mode": "broll"} for b in clip.props.get("broll") or []], key=lambda s: s["from"])


def insert_box(clip, s):
    """Where an insert sits: a cutaway's own box; the whole frame in `visual`, the panel in an upright `stage`
    (Clip.tsx)."""
    if s.get("box"):
        return tuple(s["box"])
    if s["mode"] == "visual" or clip.H <= clip.W:
        return 0, 0, clip.W, clip.H
    return 0, 150, clip.W, s["visual"].get("panelH") or 608


def insert_start(clip, s):
    """Where to read an insert from: a cutaway from its first frame, half a frame before it, so ffmpeg's first frame
    is the cutaway's own; a layout span from its time."""
    return (round(s["from"] * clip.fps) - 0.5) / clip.fps if s["mode"] == "broll" else s["from"]


def grey_frames(video, t, n, size):
    """`n` frames of `video` from `t`, each as the file holds it: no frame is repeated to fill the time from `t` to
    the first one."""
    raw = run(["ffmpeg", "-v", "error", "-ss", f"{t:.4f}", "-i", video, "-frames:v", str(n), "-fps_mode", "passthrough",
               "-vf", f"scale={size[0]}:{size[1]}", "-f", "rawvideo", "-pix_fmt", "gray", "-"]).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, size[1], size[0]).astype(np.int16)


def line_broll_motion(clip, t, judged):
    rule = "the first five frames move"
    ins = inserts(clip)
    if not ins:
        return line("Motion at every B-roll start", rule, "no B-roll", "n/a", "the clip has no B-roll")
    rows = []
    for s in ins:
        x, y, w, h = insert_box(clip, s)
        fr = grey_frames(clip.video, insert_start(clip, s), 6, (clip.W // 4, clip.H // 4))[:, y // 4:(y + h) // 4,
                                                                                           x // 4:(x + w) // 4]
        diffs = [round(float(np.abs(fr[k + 1] - fr[k]).mean()), 2) for k in range(len(fr) - 1)]
        rows.append({"t": round(s["from"], 2), "diffs": diffs, "ok": len(diffs) == 5 and min(diffs) >= t["brollMotion"]})
    still = [r for r in rows if not r["ok"]]
    return line("Motion at every B-roll start", rule, f"{len(rows) - len(still)} of {len(rows)} move",
                judge_level(not still, judged),
                "; ".join(f"at {r['t']} s the first frames change by {r['diffs']}" for r in still[:4])
                or "every insert starts moving; the first five frames change by at least "
                + ", ".join(f"{min(r['diffs']):.1f} at {r['t']} s" for r in rows) + " grey levels, inside each one's box",
                inserts=rows)


def line_repeats(clip, t, judged):
    rule = f"{t['repeats']} inside an insert" if t["repeats"] else "none inside an insert"
    ins = inserts(clip)
    if not ins:
        return line("Repeated frames", rule, "no inserts", "n/a", "the clip has no B-roll")
    from cutroom.camera import repeated_frames

    rows = []
    for s in ins:
        # The frames read and the frames mpdecimate keeps, each counted where ffmpeg shows it; a cutaway's own frames
        # inside its box.
        if s["mode"] == "broll":
            f0, f1 = round(s["from"] * clip.fps), round(s["to"] * clip.fps)
            repeated, frames = repeated_frames(clip.video, (f0 - 0.5) / clip.fps, (f1 - f0) / clip.fps, s["box"])
        else:
            repeated, frames = repeated_frames(clip.video, s["from"], s["to"] - s["from"])
        rows.append({"t": round(s["from"], 2), "frames": frames, "repeated": repeated})
    total = sum(r["repeated"] for r in rows)
    return line("Repeated frames", rule, str(total), judge_level(total <= t["repeats"], judged),
                "; ".join(f"{r['repeated']} of {r['frames']} at {r['t']} s" for r in rows if r["repeated"])
                or "none in " + ", ".join(f"{r['frames']} frames at {r['t']} s" for r in rows),
                inserts=rows)


def line_moves(clip, t, judged):
    rule = "none faster than a seventh of the width a second"
    if not clip.camera:
        return line("Moves", rule, "no camera", "n/a", "the clip has no camera; each still's move is held to the rule "
                    "by `cutroom plan` (cutroom/broll.py)")
    crop = np.array(clip.camera["crop"], float)
    # A cut of the edit and a cut of the framing (the pace rule's punch-ins and their releases, a reframe) change the
    # picture at once: they are cuts, which the framing line judges, not moves.
    cuts = set(clip.camera["segStarts"]) | {f for f, _ in framing_cuts(clip)}
    # Each edge of the crop, across or up and down, against the crop's width: a pan, a tilt or a push alike.
    edges = np.stack([crop[:, 0], crop[:, 0] + crop[:, 2], crop[:, 1], crop[:, 1] + crop[:, 3]])
    speed = np.abs(np.diff(edges, axis=1)).max(axis=0) / crop[1:, 2] * clip.fps
    frames = [f for f in range(1, len(crop)) if f not in cuts]
    fast = [f for f in frames if speed[f - 1] > t["moveMax"] + 1e-3]
    moves = [f for k, f in enumerate(fast) if k == 0 or f - fast[k - 1] > 1]
    top = float(max((speed[f - 1] for f in frames), default=0.0))
    jumps = [f for f in fast if speed[f - 1] / clip.fps >= 0.05]
    detail = (f"{len(moves)} moves over {t['moveMax']:.3f} widths a second, the fastest {top:.3f}; "
              f"in {len(jumps)} frames away from a cut the crop jumps 5 percent of its width or more at once"
              + (f", at {[round(f / clip.fps, 2) for f in jumps[:6]]} s" if jumps else "")
              + f"; {len(cuts - {0})} cuts of the edit or the framing are not moves")
    return line("Moves", rule, f"{len(moves)}, the fastest {top:.3f} widths/s", judge_level(not moves, judged), detail,
                moves=[round(f / clip.fps, 2) for f in moves], fastest=round(top, 4), jumps=[round(f / clip.fps, 2) for f in jumps])


def has_captions(clip):
    cap = clip.props.get("captions", {})
    return not cap.get("off") and bool(cap.get("tokens"))


def shown_pages(clip):
    pages, p = caption_pages(clip)
    return [pg for pg in pages if not pg["hidden"]], p


def frames_shown(clip, pg):
    """(first, end) frame of a caption page: shown on every frame whose time falls in [from, to), never before frame 0."""
    first = max(int(np.ceil(pg["from"] * clip.fps - 1e-6)), 0)
    end = max(int(np.ceil(pg["to"] * clip.fps - 1e-6)), first)
    return first, end


def picture_cuts(clip):
    """Edit seconds of every cut in the picture: the props' own list where a profile timed the captions on it, else
    the cuts of the edit and of the framing in the camera file."""
    timing = clip.props.get("captions", {}).get("timing")
    if timing:
        return list(timing["cuts"])
    return [f / clip.fps for f, _ in framing_cuts(clip)]


def line_caption_timing(clip, t, judged):
    T = t["captionTiming"]
    late_lim = t["captionLateFrames"] / clip.fps
    hold, near = profiles.CAPTION_TIMING["hold"], profiles.CAPTION_TIMING["cut"]
    rule = (f"from {t['captionEarly']} s before its word to {t['captionLateFrames']} frame after; a lone word "
            f"{T['word']} s, a page {T['page']:.2f} to {t['captionMax']:g} s; {hold:g} s past its last "
            f"word when nothing follows; on a cut within {near:g} s of its end")
    if not has_captions(clip):
        return line("Caption timing", rule, "no captions", "n/a", "the clip has no captions")
    pages, _ = caption_pages(clip)
    cuts = picture_cuts(clip)
    frame = 1 / clip.fps
    rate = t["captionCps"].get(clip.plan.get("language", "en"), t["captionCps"]["default"])
    rows = []
    for k, pg in enumerate(pages):
        if pg["hidden"]:
            continue
        # A page's word is timed by its token, which render.py times again on the finished voice. A hidden page still
        # takes its place in the timing, as in the renderer.
        first, end = frames_shown(clip, pg)
        arrive = first / clip.fps - pg["tokens"][0]["start"]
        dur = (end - first) / clip.fps
        # A word page whatever the row (the opening's, where its preset lays word pages) stays a lone word's time.
        speech = T["speech"] or pg["wordPage"]
        need = T["word"] if len(pg["tokens"]) == 1 or pg["wordPage"] else T["page"]
        to, said = end / clip.fps, pg["tokens"][-1]["end"]
        nxt = frames_shown(clip, pages[k + 1])[0] / clip.fps if k + 1 < len(pages) else clip.duration
        # A cut it could have ended on: within reach of its end, after its words and before the next page arrives,
        # leaving it its shortest time and the time to read it (under `speech`, no longer than its words take to say).
        read = len(pg["text"]) / rate
        read = max(need, min(read, said - pg["tokens"][0]["start"]) if speech else read)
        could = [c for c in cuts if abs(c - to) <= near and abs(c - to) > frame / 2 and c >= said - 1e-6
                 and c - first / clip.fps >= read - 1e-6 and c <= nxt + 1e-6]
        on_cut = any(abs(c - to) <= frame / 2 for c in cuts)
        rows.append({"t": round(first / clip.fps, 3), "text": pg["text"], "arrive": round(arrive, 3), "for": round(dur, 3),
                     "early": arrive < -t["captionEarly"] - 1e-3, "late": arrive > late_lim + 1e-3,
                     "short": dur < need - 1e-3, "long": dur > t["captionMax"],
                     "cut": bool(could) and not on_cut,
                     "hold": nxt > said + hold + frame and to < said + hold - frame - 1e-6 and not on_cut})
    flags = ("early", "late", "short", "long", "cut", "hold")
    bad = [r for r in rows if any(r[f] for f in flags)]
    never = [r["t"] for r in rows if r["for"] == 0]
    arrivals = [r["arrive"] for r in rows]
    detail = (f"pages arrive {min(arrivals) * 1000:+.0f} to {max(arrivals) * 1000:+.0f} ms from their first word; "
              + ", ".join(f"{sum(r[f] for r in rows)} {f}" for f in flags)
              + "".join(f"; {f} at {[r['t'] for r in rows if r[f]][:4]} s" for f in flags if any(r[f] for r in rows))
              + (f"; {len(never)} never reach the screen, at {never[:4]} s" if never else ""))
    return line("Caption timing", rule, f"{len(rows) - len(bad)} of {len(rows)} pass", judge_level(not bad, judged), detail,
                failing=bad[:40], neverShown=never)


def line_caption_speed(clip, t, judged):
    lang = clip.plan.get("language", "en")
    rate = t["captionCps"].get(lang, t["captionCps"]["default"])
    speech = t["captionTiming"]["speech"]
    rule = f"{rate} characters a second or slower ({lang})" + (
        "; a word page said faster, shown for as long as its words take to say" if speech else "")
    if not has_captions(clip):
        return line("Caption speed", rule, "no captions", "n/a", "the clip has no captions")
    pages, _ = shown_pages(clip)
    rows = []
    for pg in pages:
        first, end = frames_shown(clip, pg)
        if end > first:
            # Under `speech` (word pages) a page read faster than the rate passes when it shows for at least as long
            # as its words take to say, from its first word's start to its last word's end (DESIGN-2.md 5.1, the BBC).
            saying = pg["end"] - pg["start"]
            rows.append({"t": first / clip.fps, "cps": len(pg["text"]) * clip.fps / (end - first),
                         "said": len(pg["text"]) / max(saying, 1 / clip.fps),
                         "spoken": (speech or pg["wordPage"]) and end - first >= saying * clip.fps - 1e-6})
    fast = [[round(r["t"], 2), round(r["cps"], 1)] for r in rows if r["cps"] > rate and not r["spoken"]]
    spoken = [[round(r["t"], 2), round(r["cps"], 1), round(r["said"], 1)] for r in rows if r["cps"] > rate and r["spoken"]]
    top = max(r["cps"] for r in rows)
    detail = (f"median {np.median([r['cps'] for r in rows]):.1f} characters a second over the frames each page is shown; "
              f"{len(fast)} pages over {rate}" + (f", at {fast[:4]}" if fast else "")
              + (f"; {len(spoken)} over {rate} shown for as long as their words take to say, at [s, shown, said] "
                 f"{spoken[:4]}" if spoken else ""))
    return line("Caption speed", rule, f"{top:.1f} chars/s at most", judge_level(not fast, judged), detail,
                fastest=round(top, 2), over=fast, atSpeech=spoken)


def page_contrast(text_hex, opacity, box_rgb):
    """The WCAG contrast of a page's text against the brightest tenth of the picture under it,
    and of its unspoken words where the preset dims them (CSS opacity, which mixes in sRGB)."""
    lum_bg = float(np.percentile(srgb_lum(box_rgb.reshape(-1, 3)), 90))
    rgb = [int(text_hex[i:i + 2], 16) for i in (1, 3, 5)]
    c = contrast(float(srgb_lum(rgb)), lum_bg)
    if 0 < opacity < 1:
        grey = lum_to_grey(lum_bg)
        c = min(c, contrast(float(srgb_lum([opacity * v + (1 - opacity) * grey for v in rgb])), lum_bg))
    return c


def line_caption_contrast(clip, t, judged):
    rule = f"{t['contrast']} to 1 against the picture under it, through its scrim where it has one"
    if not has_captions(clip):
        return line("Caption contrast", rule, "no captions", "n/a", "the clip has no captions")
    pages, _ = caption_pages(clip)
    try:
        measured = captions.under(clip.dir, clip.fmt, clip.props, (clip.W, clip.H))
    except (subprocess.CalledProcessError, FileNotFoundError, ValueError) as e:
        return line("Caption contrast", rule, "not measured", judge_level(False, judged), f"the plates are missing: {e}")
    pal = palettes()[clip.props.get("palette", "paper")]
    scrims = clip.props["captions"].get("scrims")
    rows, over_visual, scrimmed, over_cut = [], 0, 0, 0
    for k, pg in enumerate(pages):
        if pg["hidden"]:
            continue
        p = pg["preset"]   # the preset that draws the page: the opening's or the clip's
        if pg["span"] == "visual":
            over_visual += 1
            continue
        over_cut += any(a < pg["to"] and pg["from"] < b for a, b in
                        ((c["from"], c["to"]) for c in clip.props.get("broll") or []))
        fy = clip.camera["face"][min(int(pg["at"] * clip.fps), len(clip.camera["face"]) - 1)][1] if clip.camera else 0.0
        shift = stage_shift(clip, pg, fy) if pg["span"] == "stage" and clip.H > clip.W else 0
        x, y, w, h = pg["box"]
        # The picture under the page while it is drawn: its stretches on screen.
        lum = max(captions.page_lum(measured, [x, y - shift, w, h], a, b, (clip.W, clip.H)) for a, b in pg["spans"])
        # The scrim the page was drawn on: the props' own under a profile, else the preset's.
        r, g, b, own = captions.rgb_of((p.get("scrim") or captions.SCRIM)["bg"])
        alpha = scrims[k] if scrims else (own if p.get("scrim") else 0.0)
        scrimmed += alpha > 0
        grey = alpha * (r + g + b) / 3 + (1 - alpha) * captions.lum_to_grey(lum)
        text = pal["cool"] if pg["tokens"][0].get("speaker") == "B" else pal["text"]
        rows.append([round(max(pg["from"], 0.0), 2), round(captions.reads(text, p["unspokenOpacity"], grey), 2), round(alpha, 2),
                     round(lum, 3)])
    low = [x for x in rows if x[1] < t["contrast"]]
    worst = min(rows, key=lambda x: x[1]) if rows else None
    detail = (f"{len(rows)} pages measured against the brightest tenth of the picture under them (the plates as laid, "
              f"without the text's shadow), the unspoken words at the preset's dimming; {scrimmed} on a scrim"
              + (f" at {min(x[2] for x in rows if x[2]):.2f} to {max(x[2] for x in rows):.2f}" if scrimmed else "")
              + f"; {len(low)} under {t['contrast']} to 1" + (f", the lowest at {worst[0]} s" if worst else "")
              + (f"; {over_cut} over a cutaway, against its own frames" if over_cut else "")
              + (f"; {over_visual} pages over a full-frame visual are not measured" if over_visual else ""))
    return line("Caption contrast", rule, f"{worst[1]:.1f} to 1 at worst" if worst else "not measured",
                judge_level(bool(rows) and not low, judged), detail, worst=worst, under=low[:40], measured=len(rows))


def line_broll_word(clip, t, judged):
    rule = f"each clip starts within {t['brollWord']:g} s of the word it shows"
    ins = inserts(clip)
    if not ins:
        return line("B-roll and its word", rule, "no B-roll", "n/a", "the clip has no B-roll")
    rows = []
    for s in ins:
        if s["mode"] == "broll":   # the edit second of the word its `at` names (cutroom/broll.py)
            word, name = s["word"], broll.word_of(s.get("at"))
        else:
            m = re.match(r"^#\d+", str(s["raw"].get("from", "")))
            word, name = ref_time(clip, m.group(0)) if m else None, m.group(0) if m else None
        rows.append({"t": round(s["from"], 2), "word": name,
                     "off": round(s["from"] - word, 3) if word is not None else None})
    bad = [r for r in rows if r["off"] is None or abs(r["off"]) > t["brollWord"]]
    detail = "; ".join(f"the cutaway at {r['t']} s " + ("names no word" if r["off"] is None else f"starts {r['off']:+.2f} s from {r['word']}")
                       for r in bad[:4]) or ("every cutaway starts within a second of its word: "
                                             + ", ".join(f"{r['off']:+.2f} s from {r['word']} at {r['t']} s" for r in rows))
    return line("B-roll and its word", rule, f"{len(rows) - len(bad)} of {len(rows)}", judge_level(not bad, judged), detail,
                inserts=rows)


def judged_by(name):
    """The numbers the lines judge by under profile `name`: its `cutReport` row, with its `captionTiming` row for the
    caption lines, the row the renderer times the pages by."""
    return {**THRESHOLDS[name], "captionTiming": profiles.value(name, "captionTiming")}


def report(clip, judge=None):
    """The cut report of one rendered format: a dict with its fourteen lines."""
    judged = judge not in (None, "calm")
    t = judged_by(judge if judged else "talk")
    lines = [
        line_join_sound(clip, t, judged),
        line_join_words(clip, t, judged),
        line_bed(clip, t, judged),
        line_loudness(clip, t, judged),
        line_sync(clip, t, judged),
        line_framing(clip, t, judged),
        line_shortest(clip, t, judged),
        line_broll_motion(clip, t, judged),
        line_repeats(clip, t, judged),
        line_moves(clip, t, judged),
        line_caption_timing(clip, t, judged),
        line_caption_speed(clip, t, judged),
        line_caption_contrast(clip, t, judged),
        line_broll_word(clip, t, judged),
    ]
    return {"report": "cut", "id": clip.id, "format": clip.fmt, "video": str(clip.video),
            "profile": judge if judged else "calm", "lines": lines, "warns": sum(x["level"] == "warn" for x in lines)}


if __name__ == "__main__":
    cli(report, "cut", __doc__)
