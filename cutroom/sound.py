"""Smooth sound (DESIGN-2.md 5.3, with 5.2 item 3): the joins of the voice, the bed under it and the master.

Under every profile but `calm`:

- Joins. Each piece of the voice overlaps the next by a crossfade of 12 ms centred on the join, which edl.py
  puts at a quiet point. The incoming piece moves by up to 5 ms so that a steady sound running through both
  pieces (the room's hum, a tone) meets itself in phase. The two fades are shaped by how alike the pieces
  are there: even power where they are unrelated, even gain where they hold the same sound, so the level holds
  either way.
- The voice keeps its level within 3 dB each side of a join, read over its voiced frames in the 400 ms each
  side. Where it would change more, the fader is ridden: the quieter side up, the louder down, crossing over
  in the pause at the join.
- Under every join runs the room's tone: the recording's own quietest second, looped and laid, after the
  voice is cleaned, at the floor measured each side of the join, wherever the voice there falls under it.
- The bed gives way to the voice with a time constant of 15 ms and comes back with one of 400 ms. It sits
  12 LU under the voice while words play, read by second as the cut report reads it. It rises in a gap of
  more than a second. It ends on the last beat of a bar at the final frame (cutroom/music.py lays it).
- The master brings the file to its profile's loudness, holds its loudest three seconds within 5 LU of that
  and limits its true peak at -2 dBTP, measured in the file as encoded. The limiter makes up its own
  look-ahead, so the sound in the file plays on the sample where the voice put it.

Under `calm` none of this runs: cutroom/audio.py and cutroom/render.py keep their fades, duck and mix.
The numbers are the `joins`, `bed` and `loudness` rows of cutroom/profiles.py.
"""
import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np

SR = 48000

# How the sound at a join is read, by the cut report (cutroom/report_cut.py) and by fill_floor: once the join is
# found, the lowest 5 ms level within JOIN_ZONE s of it against the lowest 5 ms level in the stretch from BESIDE[0]
# to BESIDE[1] s each side of it, where the pieces' own sound lies. The zone holds the 12 ms of a crossfade, or the
# two 12 ms fades that met end to end. A step or a click must stand out of the sound AROUND s each side.
JOIN_ZONE, BESIDE, AROUND = 0.012, (0.016, 0.040), 0.5


# ---------------------------------------------------------------- measuring

def k_weight(x):
    """The K-weighting of ITU-R BS.1770: its two filters at 48 kHz."""
    from scipy.signal import lfilter

    x = lfilter([1.53512485958697, -2.69169618940638, 1.19839281085285], [1.0, -1.69065929318241, 0.73248077421585], x)
    return lfilter([1.0, -2.0, 1.0], [1.0, -1.99004745483398, 0.99007225036621], x)


def loudness_by_second(x):
    """Loudness (LUFS, one channel) of each whole second of `x` at 48 kHz."""
    k = k_weight(np.asarray(x, np.float64))
    n = len(k) // SR
    return -0.691 + 10 * np.log10((k[: n * SR] ** 2).reshape(n, SR).mean(axis=1) + 1e-12)


def bed_under_voice(voice, bed, speech):
    """How far the bed sits under the voice (LU) in each whole second that holds half a second of speech or more:
    the cut report's measure of the bed and the one the mix sets the bed by."""
    lv, lb = loudness_by_second(voice), loudness_by_second(bed)
    return [float(lv[k] - lb[k]) for k in range(min(len(lv), len(lb)))
            if sum(max(0.0, min(e, k + 1) - max(s, k)) for s, e in speech) >= 0.5]


def loudness(x, spans=None):
    """Loudness (LUFS, one channel, ungated) of x, or of the parts of it inside `spans` (seconds)."""
    k = k_weight(np.asarray(x, np.float64)) ** 2
    if spans is not None:
        keep = np.zeros(len(k), bool)
        for s, e in spans:
            keep[max(int(s * SR), 0):max(int(e * SR), 0)] = True
        k = k[keep]
    return float(-0.691 + 10 * np.log10(k.mean() + 1e-20)) if len(k) else float("-inf")


def measure(path):
    """ffmpeg's ebur128 on a file, the cut report's own measure: (integrated LUFS, true peak dBTP, the loudest
    three seconds in LUFS, [(t, short-term LUFS of the three seconds that end at t)] every 100 ms)."""
    log = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "ebur128=peak=true",
                          "-f", "null", "-"], capture_output=True, text=True).stderr
    cut = log.rindex("Summary:")
    value = r"(-?(?:[\d.]+|inf))"
    i = float(re.search(r"I:\s+" + value + " LUFS", log[cut:]).group(1))
    tp = float(re.search(r"Peak:\s+" + value + " dBFS", log[cut:]).group(1))
    short = [(float(t), float(s)) for t, s in re.findall(r"\bt:\s*([\d.]+)\s.*?\sS:\s*" + value, log[:cut])]
    return i, tp, max((s for _, s in short), default=float("-inf")), short


def read(path, n=None):
    """A sound file as one channel of float32 at SR, cut or padded with silence to n samples."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32)
    return x if n is None else np.pad(x, (0, max(n - len(x), 0)))[:n].copy()


def write(path, x, channels=1):
    import soundfile as sf

    x = np.asarray(x, np.float32)
    sf.write(str(path), np.stack([x] * channels, axis=1) if channels > 1 else x, SR, subtype="FLOAT")


# ---------------------------------------------------------------- the pieces and the room's tone

def extract(src, t0, dur):
    """[t0, t0 + dur] (picture seconds) of the sound source `src` (cutroom/audiosrc.py) as one channel at SR, to the
    sample; silence where it reaches before the file starts."""
    ta = src.t(t0)
    before = max(-ta, 0.0)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(ta, 0.0):.6f}", "-t", f"{dur - before:.6f}", "-i", src.path,
                          *src.map_args(), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    x = np.concatenate([np.zeros(int(round(before * SR)), np.float32), np.frombuffer(raw, np.float32)])
    n = int(round(dur * SR))
    return np.pad(x, (0, max(n - len(x), 0)))[:n]


def quietest_second(x):
    """(first sample, mean square) of the quietest whole second of x, leaving out digital silence; None where there is none."""
    if len(x) < SR:
        return None
    cs = np.concatenate([[0.0], np.cumsum(np.asarray(x, np.float64) ** 2)])
    starts = np.arange(0, len(x) - SR + 1, SR // 100)
    ms = (cs[starts + SR] - cs[starts]) / SR
    ms = np.where(ms > 1e-9, ms, np.inf)   # under -90 dBFS: a muted input, not a room
    k = int(np.argmin(ms))
    return (int(starts[k]), float(ms[k])) if np.isfinite(ms[k]) else None


def room_tone(src, words, lo, hi, near=30.0, clear=0.1, longest=30.0):
    """The recording's own quietest second, as (samples, its start in picture seconds, its level in dBFS), or None.

    It is looked for in every pause of a second or more between the transcript's words within `near` s of the
    clip's span [lo, hi] (picture seconds), `clear` s from each word, so it holds the room and no voice; where
    there is no such pause, in the first minute of the span itself."""
    gaps = [(a["e"] + clear, b["s"] - clear) for a, b in zip(words, words[1:])]
    gaps = [(a, min(b, a + longest)) for a, b in gaps if b - a >= 1.0 and b > lo - near and a < hi + near]
    best = None
    for a, b in gaps or [(lo, min(hi, lo + 60.0))]:
        x = extract(src, a, b - a)
        q = quietest_second(x)
        if q and (best is None or q[1] < best[2]):
            best = (x[q[0]:q[0] + SR].copy(), a + q[0] / SR, q[1])
    return None if best is None else (best[0], round(best[1], 3), round(10 * np.log10(best[2]), 1))


def curves(n, rho=0.0):
    """(out, in): the gains of a crossfade over n samples for two sounds whose correlation is rho. Even power for
    unrelated sound (rho 0), even gain for the same sound (rho 1): in both the level holds through the fade."""
    th = (np.arange(n) + 0.5) / n * np.pi / 2
    k = 1 / np.sqrt(1 + rho * np.sin(2 * th))
    return (k * np.cos(th)).astype(np.float32), (k * np.sin(th)).astype(np.float32)


def looped(x, n, fade):
    """x repeated to n samples, each seam a crossfade of `fade` samples at even power."""
    fade_out, fade_in = curves(fade)
    out = np.zeros(n + len(x), np.float32)
    for k, at in enumerate(range(0, n, len(x) - fade)):
        piece = np.array(x, np.float32)
        if k:
            piece[:fade] *= fade_in
        piece[-fade:] *= fade_out
        out[at:at + len(x)] += piece
    return out[:n]


def highpass(x):
    """x above 80 Hz, where the voice's cleaning chain keeps it, so the low rumble it takes out does not steer a join."""
    from scipy.signal import butter, sosfiltfilt

    return sosfiltfilt(butter(2, 80, "highpass", fs=SR, output="sos"), np.asarray(x, np.float64))


def correlation(a, b):
    a, b = np.asarray(a, np.float64), np.asarray(b, np.float64)
    d = np.sqrt(np.dot(a, a) * np.dot(b, b))
    return float(np.dot(a, b) / d) if d > 0 else 0.0


def join(pieces, starts, n, pad, fade, shift, edge=None):
    """The pieces of a voice joined into one track of n samples on the edit timeline.

    pieces[k] holds the source from `pad` samples before piece k to `pad` samples after it; starts[k] is the edit
    sample its first sample plays on (starts[0] is 0). Each join is a crossfade of `fade` samples centred on it.
    The incoming piece moves by up to `shift` samples where the two pieces share a steady sound there (a
    correlation of 0.5 or more above 80 Hz), to meet it in phase. The fades follow how alike the two are.
    The first piece fades in and the last fades out over `edge` samples (the crossfade when None).

    Returns the track and one row per join: its time, the incoming piece's move (positive is later) and the
    correlation the fades were made for."""
    m, half = len(pieces), fade // 2
    edge = fade if edge is None else edge
    ctx = max(half, int(0.015 * SR))   # the sound read each side of a join to find the move

    def take(k, e0, e1, move):
        i0 = e0 - starts[k] - move + pad
        return pieces[k][i0:i0 + (e1 - e0)]

    moves, rhos = [0] * m, [0.0] * m
    for k in range(1, m):
        j = starts[k]
        moves[k], _ = best_shift(take(k - 1, j - ctx, j + ctx, moves[k - 1]), take(k, j - ctx - shift, j + ctx + shift, 0),
                                 shift)
        rhos[k] = float(np.clip(correlation(take(k - 1, j - half, j + half, moves[k - 1]),
                                            take(k, j - half, j + half, moves[k])), 0.0, 1.0))
    y = np.zeros(n, np.float32)
    for k in range(m):
        e0 = 0 if k == 0 else starts[k] - half
        e1 = n if k == m - 1 else starts[k + 1] + half
        seg = np.array(take(k, e0, e1, moves[k]), np.float32)
        if k == 0:
            seg[:edge] *= np.linspace(0, 1, edge, dtype=np.float32)
        else:
            seg[:2 * half] *= curves(2 * half, rhos[k])[1]
        if k == m - 1:
            seg[-edge:] *= np.linspace(1, 0, edge, dtype=np.float32)
        else:
            seg[-2 * half:] *= curves(2 * half, rhos[k + 1])[0]
        y[e0:e1] += seg
    return y, [{"t": round(starts[k] / SR, 4), "moveMs": round(moves[k] / SR * 1000, 2), "rho": round(rhos[k], 2)}
               for k in range(1, m)]


def best_shift(fixed, wide, shift, least=0.5):
    """(move, correlation): how many samples later than its middle the stretch of `wide` that best matches `fixed`
    sits, above 80 Hz, `wide` being `shift` samples longer than `fixed` at each end; of matches within 0.05 of the
    best, the least move. No move where the best match correlates under `least`. A negative correlation counts by its size, for a caller that may turn a sound over."""
    f, w = highpass(fixed), highpass(wide)
    cc = np.correlate(w, f, "valid") / np.sqrt(np.maximum(np.convolve(w ** 2, np.ones(len(f)), "valid") * np.dot(f, f), 1e-30))
    score = np.abs(cc) if least is None else cc
    if least is not None and score.max() < least:
        return 0, float(score.max())
    near = np.nonzero(score >= score.max() - 0.05)[0]   # a steady tone matches once a period: take the least move
    k = int(near[np.argmin(np.abs(shift - near))])
    return shift - k, float(cc[k])


def fill_floor(y, joins, room):
    """Lay the room's tone under each join wherever the voice within BESIDE[0] s of it falls under the floor beside it.

    The floor is the lowest 5 ms level of the voice from BESIDE[0] to BESIDE[1] s each side of the join, as the cut
    report reads it. Wherever the voice falls more than a decibel under the lower of the two, the room's tone fills
    it up to that decibel under, sample by sample, by power, from BESIDE[0] s before the join to BESIDE[0] s after
    it; less than a decibel is the 5 ms levels' own ripple. To meet a hum there in phase the
    tone (`room`, looped to the track's length) is moved by up to 5 ms to match the dip itself and laid the way up
    that lifts the dip's quietest 5 ms more; where neither way lifts it, it is left out. Returns y and the largest
    gain at each join, as a share of the floor."""
    from scipy.ndimage import maximum_filter1d

    w5 = int(0.005 * SR)
    box = np.ones(w5) / w5
    shift = w5
    near, far, half = int(BESIDE[0] * SR), int(BESIDE[1] * SR), int(BESIDE[0] * SR) + w5
    rms = np.sqrt(np.mean(np.asarray(room, np.float64) ** 2))
    lv = lambda x: np.convolve(np.asarray(x, np.float64) ** 2, box, "valid")
    gains = []
    for t in joins:
        j = int(round(t * SR))
        a, b = j - half, j + half
        if j - far - shift < 0 or j + far + shift > len(y):
            gains.append(0.0)
            continue
        floor = min(float(lv(y[j - far:j - near]).min()), float(lv(y[j + near:j + far]).min())) * 10 ** -0.1
        here = np.asarray(y[a:b], np.float64)
        wide = np.asarray(y[a - w5:b + w5], np.float64)   # read a window wider each side, so the ends read whole windows
        e = np.sqrt(np.convolve(wide ** 2, box, "same")[w5:-w5] / max(floor, 1e-20))
        gain = np.sqrt(1 - np.minimum(e, 1) ** 2)   # by power: never under the floor, at most 3 dB over it where in phase
        gain = np.convolve(maximum_filter1d(gain, 2 * w5), box, "same")   # held over each dip, then eased
        gain *= np.minimum(1, np.minimum(np.arange(b - a), np.arange(b - a)[::-1]) / w5)
        dip = np.nonzero(gain > 0.05)[0]
        if not len(dip):   # nowhere under the floor, or by too little to lay any tone under
            gains.append(0.0)
            continue
        i0, i1 = max(dip[0] - w5, 0), min(dip[-1] + w5, b - a)
        k, c = best_shift(here[i0:i1], room[a + i0 - shift:a + i1 + shift], shift, least=None)   # matched on the dip itself
        tone = np.asarray(room[a - k:b - k], np.float64) * (np.sqrt(floor) / rms)
        # the tone either way up; the one that lifts the quietest 5 ms more, none where neither lifts it
        filled = max(((here + gain * tone * sign).astype(np.float32) for sign in ((1, -1) if c >= 0 else (-1, 1))),
                     key=lambda f: lv(f).min())
        if lv(filled).min() <= lv(here).min():
            gains.append(0.0)
            continue
        y[a:b] = filled
        gains.append(float(gain.max()))
    return y, gains


def voice_frames(y, floor=20.0):
    """The level (dBFS) of each 10 ms frame of a voice track and the level its speech reaches (the 95th percentile);
    a frame is voiced when it is within `floor` dB of that."""
    n = len(y) // 480
    frames = 10 * np.log10((np.asarray(y[:n * 480], np.float64).reshape(n, 480) ** 2).mean(axis=1) + 1e-12)
    return frames, float(np.percentile(frames, 95)) - floor


def sides(frames, voiced, t, span):
    """The voice's level (dBFS, the power of its voiced frames) in the `span` s before and after t, each None with
    under 0.1 s of voice; and the end of the last voiced frame before t and the start of the first after it."""
    k, w = int(round(t * 100)), int(round(span * 100))
    before, after = frames[max(k - w, 0):k], frames[k:k + w]
    vb, va = np.nonzero(before > voiced)[0], np.nonzero(after > voiced)[0]
    level = lambda f: float(10 * np.log10(np.mean(10 ** (f / 10)))) if len(f) >= 10 else None
    last = (max(k - w, 0) + vb[-1] + 1) / 100 if len(vb) else t - span
    first = (k + va[0]) / 100 if len(va) else t + span
    return level(before[vb]), level(after[va]), last, first


def keep_level(y, joins, keep, span, most=3.0):
    """y with the fader ridden at each join where the voice's level changes by more than `keep` dB, read over its
    voiced frames in the `span` s each side. The quieter side is raised and the louder lowered, each by half of
    what brings the change to `keep` less a decibel and by `most` dB at most. Each ride is held over the `span` s
    next to the join, eased in and out over the `span` s beyond and crosses over in the pause between the last
    voiced frame before the join and the first after it, so the room's floor moves slowly. Natural speech
    changes as much across a sentence's end, so the ride is no more than the rule needs.

    Returns y and one row per join: the voice each side in dBFS as it was and the ride each side in dB."""
    frames, voiced = voice_frames(y)
    times = np.arange(len(y)) / SR
    db = np.zeros(len(y))
    rows = []
    for t in joins:
        before, after, last, first = sides(frames, voiced, t, span)
        ride = 0.0
        if before is not None and after is not None and abs(after - before) > keep:
            ride = float(np.sign(after - before) * min((abs(after - before) - (keep - 1)) / 2, most))
        rows.append({"t": round(t, 4), "before": None if before is None else round(before, 1),
                     "after": None if after is None else round(after, 1), "rideDb": round(ride, 2)})
        if ride:
            if first - last < 0.04:
                last, first = t - 0.02, t + 0.02
            db += np.interp(times, [t - 2 * span, t - span, last, first, t + span, t + 2 * span],
                            [0, ride, ride, -ride, -ride, 0])
    if db.any():
        y = (y * 10 ** (db / 20)).astype(np.float32)
    return y, rows


# ---------------------------------------------------------------- the bed

def duck(n, speech, level, rise, attack, release, gap, step=0.001):
    """The bed's gain in dB for each of n samples: `level` while words play, joined across gaps of `gap` s or
    less and `rise` dB higher in longer gaps. It gives way with a time constant of `attack` s and comes back
    with one of `release` s."""
    t = np.arange(0, n / SR + step, step)
    key = np.zeros(len(t), bool)
    merged = []
    for s, e in sorted(speech):
        if merged and s - merged[-1][1] <= gap:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    for s, e in merged:
        key[(t >= s) & (t < e)] = True
    target = np.where(key, level, level + rise)
    down, up = np.exp(-step / attack), np.exp(-step / release)
    g = np.empty(len(t))
    g[0] = target[0]
    for i in range(1, len(t)):
        c = down if target[i] < g[i - 1] else up
        g[i] = target[i] + c * (g[i - 1] - target[i])
    return np.interp(np.arange(n) / SR, t, g)


# ---------------------------------------------------------------- the mix and the master

def mix(voice, sfx, bed, speech, dur, bed_row, loud, out_wav, lay=None):
    """The voice, its effects and its bed mixed and mastered into out_wav and encoded once into out_wav's .m4a.

    `sfx` is [(file, edit seconds, gain dB)]; `bed` the bed's file or None; `speech` the (start, end) of the words in
    edit seconds, which key the duck. `lay` says where the bed starts in its file and, in edit seconds, its last beat
    and the bar line it ends on (cutroom/music.py): the bed falls `lastBeatDb` over its last beat and is silent from
    that bar line. Without `lay` it is laid from its start and looped, fading out over the last 2 s. The bed sits
    `underVoice` LU under the voice's words and `duckDb` higher in long gaps; where no words play at all it is the
    sound itself, at its own level. As laid, before the master, it is written beside the mix as its stem (bed_stem),
    which the cut report reads. Returns what master() returns, with the bed's gain while words play."""
    n = int(round(dur * SR))
    v = read(voice, n)
    x = v.copy()
    for path, at, gain in sfx:
        s = read(path)
        i = int(round(max(at, 0) * SR))
        if i < n:
            x[i:i + len(s)] += s[:n - i] * np.float32(10 ** (gain / 20))
    level = None
    if bed is not None:
        b = read(bed)
        if lay:
            b = b[int(round(lay["start"] * SR)):]
        b = np.tile(b, int(np.ceil(n / max(len(b), 1))))[:n]
        if speech:
            under = bed_under_voice(v, b, speech)   # the voice over the bed as laid, by second, while words play
            level = (float(np.median(under)) if under else loudness(v, speech) - loudness(b)) - bed_row["underVoice"]
            g = duck(n, speech, level, bed_row["duckDb"], bed_row["attack"], bed_row["release"], bed_row["gap"])
        else:
            level, g = 0.0, np.zeros(n)
        edge = np.ones(n)
        k = min(int(0.01 * SR), n)
        edge[:k] = np.linspace(0, 1, k)              # no click where the bed starts with the picture
        if lay:
            a, e = min(int(round(lay["last"] * SR)), n), min(int(round(lay["end"] * SR)), n)
            edge[a:e] *= 10 ** (np.linspace(0, -bed_row["lastBeatDb"], e - a) / 20)
            k = min(int(0.005 * SR), e)
            edge[e - k:e] *= np.linspace(1, 0, k)    # and no click where it ends
            edge[e:] = 0
        else:
            k = min(int(2.0 * SR), n)
            edge[n - k:] *= np.linspace(1, 0, k)
        laid = (b * 10 ** (g / 20) * edge).astype(np.float32)
        write(bed_stem(out_wav), laid)
        x += laid
    out = master(x, loud, out_wav)
    out["bedDb"] = None if level is None else round(level, 1)
    return out


def bed_stem(mix_wav):
    """The bed as the mix laid it, beside mix.wav: mix.bed.wav."""
    return Path(mix_wav).with_name(Path(mix_wav).stem + ".bed.wav")


def hold_loudest(x, most, tmp):
    """x with its loudest stretches turned down until no three seconds pass `most` LUFS as ebur128 reads them;
    each reduction covers the three seconds it is read over and moves over half a second."""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d

    for _ in range(4):
        write(tmp / "hold.wav", x, 2)
        _, _, top, short = measure(tmp / "hold.wav")
        if top <= most:
            break
        db = np.zeros(len(x))
        for t, s in short:
            if s > most:
                a, b = int(max(t - 3, 0) * SR), int(t * SR)
                db[a:b] = np.minimum(db[a:b], most - s - 0.2)
        db = uniform_filter1d(minimum_filter1d(db, SR // 2), SR // 2)
        x = (x * 10 ** (db / 20)).astype(np.float32)
    return x


def master(x, loud, out_wav, bitrate="256k"):
    """x mastered into out_wav (two channels) and encoded once into out_wav's .m4a, which the render muxes as it is.

    The gain brings it to `loud["lufs"]`; hold_loudest keeps every three seconds within `loudest3s` LU of that;
    ffmpeg's alimiter, with oneshot-video master.sh's settings and its look-ahead made up, limits the peaks. The
    encoded file is measured and the limiter's ceiling lowered until its true peak is `truePeak` dBTP or lower.
    Returns the encoded file and its measures."""
    out_wav = Path(out_wav)
    enc = out_wav.with_suffix(".m4a")
    target, peak_most, over = loud["lufs"], loud["truePeak"], loud["loudest3s"]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        write(tmp / "in.wav", x, 2)
        i, *_ = measure(tmp / "in.wav")
        gain, ceiling = (target - i if np.isfinite(i) and i > -70 else 0.0), peak_most - 0.5
        for passes in range(1, 7):
            y = hold_loudest(x * np.float32(10 ** (gain / 20)), target + over - 0.5, tmp)
            write(tmp / "level.wav", y, 2)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp / "level.wav"), "-af",
                            f"alimiter=limit={10 ** (ceiling / 20):.4f}:attack=1:release=50:level=false:latency=1",
                            "-ar", str(SR), "-ac", "2", str(out_wav)], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(out_wav), "-c:a", "aac", "-b:a", bitrate, str(enc)],
                           check=True)
            got, peak, top, _ = measure(enc)
            if not np.isfinite(i) or i <= -70:
                break
            if peak > peak_most:
                ceiling -= peak - peak_most + 0.1
            elif abs(got - target) > 0.3:
                gain += target - got
            else:
                break
    return {"encoded": enc, "lufs": got, "truePeak": peak, "loudest3s": top, "ceiling": round(ceiling, 2),
            "gainDb": round(gain, 2), "passes": passes}
