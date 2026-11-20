"""A track's beats and bars, its drum hits and a cut in whole bars (DESIGN-2.md 6.4, "How a bed is laid").

This is oneshot-video's `scripts/beats.py`, brought into the package: the tempo from the autocorrelation of the
spectral flux, every beat by dynamic programming (Ellis 2007) and the drum hit nearest a time as the steepest rise
of the sound above 4 kHz, all with numpy and scipy. To it this module adds four things.

- **Each beat on its drum hit.** The tracker reads the flux in steps of 256 samples at 22,050 Hz, 11.6 ms. Each
  beat moves onto the drum hit within 30 ms of it, read to the millisecond, where the sound above 4 kHz rises by
  `HIT` (5 dB) or more in a millisecond. Then each beat goes where the beats on hits around it put it, onto the hit
  within 10 ms of that place: a hit off the beat (a flam, a clap laid late) gives way to the one on it. A beat
  with no hit of its own (a kick with nothing above 4 kHz) keeps to the beats around it. The track's beat
  (`period`) is the median time over eight beats.
- **The first beat of each bar.** A bar holds `profiles.MUSIC["bar"]` beats (four). Each beat is weighed by how
  loud its low end is (under 150 Hz, the kick and the bass) and by how far the spectrum from 60 Hz to 2 kHz over
  it differs from the one over the beat before (a chord or a bass note that changes with the bar). Of the four
  ways to group the beats into bars, the one whose first beats weigh most is taken; the record keeps each way's
  weight (`phases`), so a close call can be read.
- **Where the music ends.** A track that fades out or rings on after its last hit holds bars that are near
  silence. The music ends (`end`) with the last bar whose level is within `FULL` (6 dB) of the median bar's.
- **The cut.** `cut_points` keeps the track's opening (from its start to a bar line) and its ending (from a later
  bar line to where the music ends), so that what is cut is whole bars and the cut is the shortest that lasts the
  seconds asked for, with its seam as near its middle as those bars allow. `splice` joins them with the seam on the
  later bar line's first beat and a crossfade at even power over the `FADE` (6 ms) before it, so that beat's hit
  plays whole and on time. The cut ends on the bar line after its last beat, so the last beat it plays is the last
  of a bar. `seams` reads the beat interval across each seam from the beats tracked on the cut itself.
"""
import subprocess
from pathlib import Path

import numpy as np
from scipy.ndimage import uniform_filter1d
from scipy.signal import butter, sosfiltfilt

SR = 22050          # the tracker's sample rate
HOP = 256           # its step: 11.6 ms
HITS = 48000        # the rate drum hits are read at, to the millisecond
NEAR = 0.03         # s: a beat moves onto a drum hit this close to it
STEADY = 0.01       # s: ...and then onto one this close to where the beats around it put it
FULL = 6            # dB: the music ends with its last bar this close to the level of its median bar
HIT = 0.5           # a drum hit: the sound above 4 kHz rises by this much (log10 of its energy, 5 dB) in 1 ms
FADE = 0.006        # s: the crossfade before a seam's hit


def load(path, sr=SR, channels=1):
    """A sound file as float32 samples at `sr`: one channel as a vector, more as rows of samples."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", str(channels), "-ar", str(sr),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32)
    return x if channels == 1 else x.reshape(-1, channels)


def frames(x, n=2048):
    """The magnitude spectra of Hann-windowed frames of x, one every HOP samples."""
    f = np.lib.stride_tricks.sliding_window_view(np.pad(x, (n // 2, n // 2)), n)[::HOP] * np.hanning(n)
    return np.abs(np.fft.rfft(f, axis=1))


def flux(mag):
    """Spectral flux onset strength, one value per HOP samples."""
    m = np.log1p(10 * mag)
    d = np.maximum(np.diff(m, axis=0, prepend=m[:1]), 0).sum(axis=1)
    d -= np.convolve(d, np.ones(16) / 16, mode="same")  # take away the slow level so quiet and loud parts count alike
    return np.maximum(d, 0)


def tempo(env, lo=70, hi=180, prior=None):
    """Beats a minute from the autocorrelation of the onset strength, between lo and hi."""
    fr = SR / HOP
    ac = np.correlate(env - env.mean(), env - env.mean(), mode="full")[len(env) - 1:]
    lags = np.arange(int(fr * 60 / hi), int(fr * 60 / lo) + 1)
    score = ac[lags] * (np.exp(-0.5 * (np.log2(60 * fr / lags / prior)) ** 2 / 0.1) if prior else 1)
    lag = lags[np.argmax(score)]
    if 1 <= lag - lags[0] < len(lags) - 1:  # the peak refined on a parabola
        a, b, c = ac[lag - 1], ac[lag], ac[lag + 1]
        lag = lag + 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) else lag
    return 60 * fr / lag


def track_beats(env, bpm, tight=100.0):
    """Dynamic-programming beat tracker (Ellis 2007): beats on strong onsets, spaced near the period. Seconds."""
    fr = SR / HOP
    period = 60 * fr / bpm
    score = env / (env.std() or 1)
    best = score.copy()
    back = -np.ones(len(env), int)
    lo, hi = int(round(period / 2)), int(round(period * 2))
    for t in range(hi, len(env)):
        prev = np.arange(t - hi, t - lo + 1)
        cost = -tight * np.log((t - prev) / period) ** 2
        k = np.argmax(best[prev] + cost)
        best[t] = score[t] + best[prev[k]] + cost[k]
        back[t] = prev[k]
    t = int(np.argmax(best[-hi:]) + len(env) - hi)
    beats = []
    while t >= 0:
        beats.append(t)
        t = back[t]
    return np.array(beats[::-1]) / fr


def rises(x, sr=HITS, cutoff=4000):
    """How fast the sound above `cutoff` rises in each millisecond (log10 of its energy, smoothed over 2 ms)."""
    hp = sosfiltfilt(butter(4, cutoff, "highpass", fs=sr, output="sos"), np.asarray(x, np.float64))
    e = np.log10(uniform_filter1d(hp ** 2, max(1, int(sr * 0.002))) + 1e-10)
    return np.diff(e[:: sr // 1000])


def hit_near(t, rise, near=NEAR, least=HIT, nearest=False):
    """The drum hit within `near` s of t, to the millisecond, where the sound rises by `least` or more: the steepest
    rise there, or with `nearest` the rise of `least` or more nearest t that is steeper than the milliseconds beside
    it. None where there is none."""
    a, b = max(int(round((t - near) * 1000)), 0), min(int(round((t + near) * 1000)), len(rise))
    if b <= a:
        return None
    w = rise[a:b]
    if nearest:
        peaks = [k for k in range(len(w)) if w[k] >= least and (k == 0 or w[k] >= w[k - 1])
                 and (k == len(w) - 1 or w[k] >= w[k + 1])]
        return (a + min(peaks, key=lambda k: abs(a + k + 1 - t * 1000)) + 1) / 1000 if peaks else None
    k = int(np.argmax(w))
    return (a + k + 1) / 1000 if w[k] >= least else None


def on_hits(times, rise, period):
    """Each beat moved onto its drum hit where it has one. The beats before the first one the tracker found are
    taken back to the start, one period at a time, for as long as each falls on a hit, since the tracker begins its
    chain within its first two periods. Returns the beats and which of them sit on a hit."""
    out = [(h, True) if (h := hit_near(t, rise)) is not None else (float(t), False) for t in times]
    while out and (h := hit_near(out[0][0] - period, rise)) is not None and h < out[0][0] - period / 2:
        out.insert(0, (h, True))
    return np.array([t for t, _ in out]), np.array([on for _, on in out])


def steady(times, hit, rise, span=8, near=STEADY):
    """Each beat where the beats on hits around it put it, moved onto a drum hit within `near` s of that. Each beat
    on a hit `span` or fewer beats away guesses its place at the local beat (the median slope between those beats);
    the median guess is where it goes. A hit the tracker took that sits off the beat (a flam, a clap laid late, a
    fill) gives way to the one on it; a beat with no hit keeps to the beats around it."""
    t = np.asarray(times, float)
    out = t.copy()
    for k in range(len(t)):
        near_hits = [j for j in range(max(k - span, 0), min(k + span + 1, len(t))) if hit[j] and j != k]
        if len(near_hits) < 2:
            continue
        period = float(np.median([(t[j] - t[i]) / (j - i) for i in near_hits for j in near_hits if j > i]))
        expect = float(np.median([t[j] + (k - j) * period for j in near_hits]))
        h = hit_near(expect, rise, near, nearest=True)
        out[k] = h if h is not None else expect
    return out


def first_of_bar(x, mag, beats, bar):
    """Which beat of the first `bar` begins a bar, with each way's weight: the mean, over the beats it makes first
    of a bar, of their low end (under 150 Hz, in the 60 ms after the beat) and of the change of their spectrum
    (60 Hz to 2 kHz, over the beat) from the beat before, each in standard units."""
    lo = sosfiltfilt(butter(4, 150, "lowpass", fs=SR, output="sos"), np.asarray(x, np.float64))
    w = int(0.06 * SR)
    at = [min(int(round(b * SR)), len(lo) - w) for b in beats]
    low = np.array([np.log10(np.mean(lo[i:i + w] ** 2) + 1e-12) for i in at])
    hz = np.fft.rfftfreq(2048, 1 / SR)
    band = np.log1p(10 * mag[:, (hz >= 60) & (hz <= 2000)])
    edges = [int(round(b * SR / HOP)) for b in beats] + [len(band)]
    spec = np.array([band[a:max(b, a + 1)].mean(axis=0) for a, b in zip(edges, edges[1:])])
    change = np.concatenate([[0.0], np.abs(np.diff(spec, axis=0)).mean(axis=1)])
    z = lambda v: (v - v.mean()) / (v.std() or 1)
    weight = z(low) + z(change)
    weight[0] = 0.0  # the first beat has no beat before it
    phases = [float(weight[p::bar].mean()) if len(weight[p::bar]) else float("-inf") for p in range(bar)]
    return int(np.argmax(phases)), [round(p, 3) for p in phases]


def track(path, bar):
    """The record `cutroom music beats` writes: the track's length, its tempo and beat, every beat on its drum hit,
    the first beat of each bar, the weight of each way to group the beats into bars and where the music ends."""
    x = load(path)
    mag = frames(x)
    env = flux(mag)
    bpm = tempo(env)
    rise = rises(load(path, HITS))
    beats = steady(*on_hits(track_beats(env, bpm), rise, 60 / bpm), rise)
    phase, phases = first_of_bar(x, mag, beats, bar)
    iv = np.diff(beats)
    span = min(8, len(beats) - 1)   # the beat: the median time over eight beats, finer than the ms each hit is read to
    period = float(np.median((beats[span:] - beats[:-span]) / span))
    rec = {"file": Path(path).name, "seconds": round(len(x) / SR, 3), "tempo": round(60 / period, 3),
           "period": round(period, 5), "bar": bar, "beats": [round(float(b), 4) for b in beats],
           "bars": [round(float(b), 4) for b in beats[phase::bar]], "phases": phases,
           "intervalMs": {"median": round(period * 1000, 2), "sd": round(float(iv.std()) * 1000, 2)}}
    lines = [*rec["bars"], round(rec["bars"][-1] + bar * period, 4)]
    lines = [t for t in lines if t <= rec["seconds"] + 0.005]
    db = np.array([10 * np.log10(np.mean(x[int(a * SR):int(b * SR)] ** 2) + 1e-12) for a, b in zip(lines, lines[1:])])
    full = np.nonzero(db >= np.median(db) - FULL)[0]
    rec["end"] = lines[full[-1] + 1] if len(full) else lines[-1]
    return rec


def barlines(rec):
    """The bar lines of the music in seconds: the first beat of each bar up to where the music ends (`end`, the
    end of its last bar within FULL dB of its median bar), with that end."""
    lines = [t for t in rec["bars"] if t < rec["end"] - 1e-4]
    return lines + [rec["end"]]


def cut_points(rec, seconds):
    """(the opening's end, the ending's start, the track's last bar line), all bar lines: the cut that keeps the
    opening and the ending in whole bars, the shortest that lasts `seconds` or more, its seam as near its middle as
    those bars allow. None where the track is no longer than that already."""
    lines = barlines(rec)
    last = lines[-1] if lines else 0.0
    if len(lines) < 3 or last <= seconds:
        return None
    pairs = [(len(lines) - 1 - (j - i), abs(lines[i] - (lines[i] + last - lines[j]) / 2), i, j)
             for i in range(len(lines) - 1) for j in range(i + 1, len(lines) - 1)
             if lines[i] + last - lines[j] >= seconds]
    if not pairs:
        return None
    _, _, i, j = min(pairs)
    return lines[i], lines[j], last


def splice(path, parts, out, sr=HITS):
    """The parts [(start, end) in seconds of the track] joined into `out` (two channels at `sr`, 32-bit float WAV).
    Each later part's first sample plays where the part before it ends, with a crossfade at even power over the
    FADE before it; the last part fades out over FADE at its end."""
    import soundfile as sf

    from cutroom.sound import curves

    x = load(path, sr, channels=2)
    f = int(round(FADE * sr))
    fade_out, fade_in = curves(f)
    y = x[int(round(parts[0][0] * sr)):int(round(parts[0][1] * sr))].copy()
    for a, b in parts[1:]:
        i0, i1 = int(round(a * sr)), int(round(b * sr))
        y[-f:] = y[-f:] * fade_out[:, None] + x[i0 - f:i0] * fade_in[:, None]
        y = np.concatenate([y, x[i0:i1]])
    y[-f:] *= np.linspace(1, 0, f, dtype=np.float32)[:, None]
    sf.write(str(out), y, sr, subtype="FLOAT")
    return len(y) / sr


def mapped(rec, parts):
    """The track's record laid onto its cut: the beats and bars of each part, moved to where the part plays."""
    out = {k: [] for k in ("beats", "bars")}
    at = 0.0
    for a, b in parts:
        for k in out:
            out[k] += [round(t - a + at, 4) for t in rec[k] if a - 1e-4 <= t < b - 1e-4]
        at += b - a
    return {**rec, **out, "seconds": round(at, 4), "end": round(at, 4)}


def seams(beats, times):
    """The beat interval across each seam of a cut, read from the beats tracked on the cut itself: the interval
    that ends on the hit at the seam and the one that starts there, each against the median interval, in ms."""
    beats = np.asarray(beats)
    iv = np.diff(beats)
    median = float(np.median(iv))
    rows = []
    for t in times:
        k = int(np.argmin(np.abs(beats - t)))
        around = [float(iv[m]) for m in (k - 1, k) if 0 <= m < len(iv)]
        rows.append({"at": round(t, 4), "hitMs": round((beats[k] - t) * 1000, 2),
                     "intervalsMs": [round(v * 1000, 2) for v in around], "medianMs": round(median * 1000, 2),
                     "offMs": round(max(abs(v - median) for v in around) * 1000, 2) if around else None})
    return rows
