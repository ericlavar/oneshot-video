#!/usr/bin/env python3
"""Build the clip's voice track from the plan's segments.

Sound comes from `source.audio` (the microphone, when there is one; see audiosrc.py), cut on the edit
timeline and then cleaned. Under `calm` each piece fades out and in over 12 ms, end to end, so joins never
click. Under every other profile the pieces are joined as cutroom/sound.py says: a crossfade of 12 ms at each
join; once the voice is cleaned, the fader ridden where it would change more than 3 dB across a join and the
room's tone laid under each join. What each join did (the move of the incoming piece, the correlation of its
fades, the voice each side, the ride, the room's tone under it) is written beside the voice as
voice.joins.json, which the cut report reads.

With `--clean auto` (the default) the chain is chosen from the measured signal-to-noise ratio of the joined
voice:

  >= 24 dB  light:  high-pass, gentle FFT denoise, compression (a lavalier, a studio)
  14-24 dB  strong: more denoise, presence lift (a phone near the speaker)
  < 14 dB   rnn:    RNNoise (ffmpeg arnndn) blended with the dry signal, then strong
                    (a phone in a hall, audience noise)

Where the plan's spine is a narration (cutroom/make.py) the sound is that narration, voice.wav beside its
voice.words.json, cut on the same edit; it was made clean, so `--clean auto` leaves it as it is.

A plan cut from takes (cutroom/takes.py) takes each piece's sound from its own take, raised or lowered so each take's
speech meets the level the takes share; the pieces are joined as above. The cleaning chain is chosen for each take from
its own signal-to-noise ratio. Where the takes ask for one chain the joined voice is cleaned as one recording's is;
where they ask for several each piece goes through its own take's, crossing over within 12 ms of a join. Under a join
the room's tone is each side's own take's, crossing over at a join between two takes.

Everything ends at -16 LUFS; the final mix is brought to the platform target later.
If the audio source is a different recording, the sync offset is refined around this
clip first (sub-frame, by cross-correlating 30 s against the picture's own audio).

  audio.py --plan clip/plan.json --out clip/voice.wav [--clean auto|off|light|strong|rnn]
"""
import argparse, atexit, json, shutil, subprocess, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
from cutroom.audiosrc import AudioSrc, snr_db  # noqa: E402

from cutroom import profiles, sound, takes  # noqa: E402

RNN = ROOT / "models" / "rnnoise-sh.rnnn"
CHAINS = {
    "off": "anull",
    "light": "highpass=f=80,afftdn=nr=8:nf=-40:tn=1,acompressor=threshold=-22dB:ratio=2.5:attack=8:release=120:makeup=2",
    "strong": "highpass=f=90,afftdn=nr=16:nf=-35:tn=1,equalizer=f=3200:t=q:w=1.2:g=2,"
              "acompressor=threshold=-24dB:ratio=3.5:attack=5:release=100:makeup=3",
}
CHAINS["rnn"] = (f"highpass=f=90,arnndn=m='{RNN}':mix=0.85," + CHAINS["strong"].split(",", 1)[1]) if RNN.exists() else CHAINS["strong"]


def refine_offset(src, plan):
    """Re-measure the audio offset around this clip (drift and a coarse global sync
    both leave tens of milliseconds, which karaoke captions show)."""
    if src.path == str(Path(plan["source"]["video"]).expanduser()):
        return
    from cutroom.ingest import sync

    segs = plan["segments"]
    mid = sorted(s["a"] for s in segs)[len(segs) // 2]
    guess = src.t(mid) - mid
    off, conf = sync(plan["source"]["video"], src.path, probe_at=max(mid - 15, 0), probe_len=30, search=1.5, guess=guess)
    if off is not None and conf > 0.12:
        src.offset += off - guess
        print(f"  audio offset refined at {mid:.0f}s: {off:+.3f}s (confidence {conf:.2f})")


def chain_delay(dry, wet, sr=48000, max_ms=250):
    """Samples by which the cleaning chain delays the voice. afftdn holds back about 25 ms and
    the RNN chain about 35 ms, and ffmpeg does not compensate; measured on the speech itself
    by cross-correlating 30 s of dry and cleaned signal."""
    import numpy as np
    import soundfile as sf

    x, _ = sf.read(dry, dtype="float32", always_2d=True)
    y, _ = sf.read(wet, dtype="float32", always_2d=True)
    x, y = x.mean(axis=1), y.mean(axis=1)
    total = min(len(x), len(y))
    n = min(total, 30 * sr)
    a = max(0, min(total // 3, total - n))
    x, y = x[a:a + n], y[a:a + n]
    size = 1 << int(np.ceil(np.log2(2 * n)))
    cc = np.fft.irfft(np.fft.rfft(y, size) * np.conj(np.fft.rfft(x, size)), size)
    return int(np.argmax(cc[:int(sr * max_ms / 1000)]))


def words_path(plan, plan_path):
    """The words the plan's times are anchored to (the transcript, or a narration's voice.words.json), from a path
    absolute or relative to the clip, its project, the working folder or the source."""
    from cutroom.voice import spine_words

    clip = Path(plan_path).resolve().parent
    p = Path(spine_words(plan)).expanduser()
    for base in ([] if p.is_absolute() else [clip, clip.parent.parent, Path.cwd(), ROOT]):
        if (base / p).exists():
            return base / p
    return p


def words_of(plan, plan_path):
    """The transcript's words, from a path absolute or relative to the clip, its project, the working folder or the source."""
    if plan.get("spine") == "voice":
        return json.loads(words_path(plan, plan_path).read_text())["words"]
    clip = Path(plan_path).resolve().parent
    p = Path(plan["source"]["words"]).expanduser()
    for base in ([] if p.is_absolute() else [clip, clip.parent.parent, Path.cwd(), ROOT]):
        if (base / p).exists():
            p = base / p
            break
    return json.loads(p.read_text())["words"]


def crossfaded(plan, src, row, words, out, gains=None):
    """The pieces joined as cutroom/sound.py says, written to `out`. Returns the room's tone looped to the clip's
    length (None where the row lays none) with where it was found and the joins' rows. `src` is one sound for every
    piece, or a list of each piece's with the gain of each in dB (a plan cut from takes)."""
    import numpy as np

    segs = plan["segments"]
    fade = int(round(row["crossfade"] * sound.SR)) // 2 * 2
    pad = int(0.04 * sound.SR)
    off = np.concatenate([[0.0], np.cumsum([s["b"] - s["a"] for s in segs])])
    starts = [int(round(o * sound.SR)) for o in off[:-1]]
    n = int(round(off[-1] * sound.SR))
    srcs = src if isinstance(src, list) else [src] * len(segs)
    pieces = [sound.extract(p, s["a"] - pad / sound.SR, s["b"] - s["a"] + 2 * pad / sound.SR) * 10 ** (g / 20)
              for p, s, g in zip(srcs, segs, gains or [0.0] * len(segs))]
    y, rows = sound.join(pieces, starts, n, pad, fade, int(round(row["align"] * sound.SR)), edge=int(round(0.012 * sound.SR)))
    sound.write(out, y)
    if isinstance(src, list):
        return (*takes_room(plan, words, starts, n, fade), rows) if row["roomTone"] else (None, None, rows)
    room = sound.room_tone(src, words, min(s["a"] for s in segs), max(s["b"] for s in segs)) if row["roomTone"] else None
    if room:
        print(f"  room tone: the second at {room[1]:.2f} s, {room[2]:.1f} dBFS")
        return sound.looped(room[0], n, fade), {"at": room[1], "dbfs": room[2]}, rows
    return None, None, rows


def takes_room(plan, words, starts, n, fade):
    """The room's tone under a voice cut from takes: under each piece its own take's quietest second (sound.room_tone,
    in the pauses between that take's words near its pieces), looped, each take's at one level, crossing over at even
    power within `fade` samples of a join between two takes. Returns the track and where each tone was found, or
    (None, None) where no take has one."""
    import numpy as np

    segs, tones, found = plan["segments"], {}, []
    for take in takes.of(plan):
        used = [s for s in segs if s["file"] == take["path"]]
        own = [w for w in words if w.get("file") == take["path"]]
        room = sound.room_tone(takes.sound(take), own, min(s["a"] for s in used), max(s["b"] for s in used)) if used else None
        if room:
            x = sound.looped(room[0], n, fade).astype(np.float64)
            tones[take["path"]] = x / max(float(np.sqrt(np.mean(x ** 2))), 1e-12)
            found.append({"file": take["path"], "at": room[1], "dbfs": room[2]})
            print(f"  room tone of {Path(take['path']).name}: the second at {room[1]:.2f} s, {room[2]:.1f} dBFS")
    if not tones:
        return None, None
    track = np.zeros(n)
    for path, tone in tones.items():   # even power across a join between two takes
        track += tone * np.sqrt(spread([s["file"] == path for s in segs], [*starts, n], fade))
    return track.astype(np.float32), found


def takes_sources(plan, clean):
    """Each piece's sound on the project's clock from its own take, the gain in dB that brings its take's speech to the
    level the takes share (their mean) and the chain its take asks for: the one its own signal-to-noise ratio picks, as
    for one recording, or the one `clean` names. One of each a piece, in the plan's order."""
    import numpy as np

    segs, per = plan["segments"], {}
    for take in takes.of(plan):
        used = [s for s in segs if s["file"] == take["path"]]
        if not used:
            continue
        src = takes.sound(take)
        x = np.concatenate([sound.extract(src, s["a"], s["b"] - s["a"]) for s in used])
        snr = snr_db(x, sound.SR)
        hop = int(0.05 * sound.SR)
        speech = float(np.percentile(20 * np.log10(np.sqrt((x[:len(x) // hop * hop].reshape(-1, hop) ** 2).mean(axis=1))
                                                    + 1e-9), 90))   # as snr_db() reads the speech
        per[take["path"]] = (src, speech, clean if clean != "auto" else "light" if snr >= 24 else "strong" if snr >= 14
                             else "rnn", snr)
    level = float(np.mean([p[1] for p in per.values()]))
    for path, (_, speech, chain, snr) in per.items():
        print(f"  {Path(path).name}: voice SNR {snr:.1f} dB -> clean={chain}; its speech at {speech:.1f} dBFS, "
              f"{level - speech:+.1f} dB to the takes' level")
    return ([per[s["file"]][0] for s in segs], [level - per[s["file"]][1] for s in segs],
            [per[s["file"]][2] for s in segs])


def spread(on, edges, fade):
    """A weight over the edit, 1 under the pieces `on` marks and 0 elsewhere, eased over `fade` samples at each change
    (a moving mean), so two weights that sum to 1 cross over within a crossfade of each join."""
    import numpy as np

    n = edges[-1]
    w = np.zeros(n)
    for k, yes in enumerate(on):
        if yes:
            w[edges[k]:edges[k + 1]] = 1.0
    cs = np.concatenate([[0.0], np.cumsum(np.pad(w, (fade // 2, fade - fade // 2)))])
    return (cs[fade:fade + n] - cs[:n]) / fade


def by_chain(joined, plan, chains, tmp):
    """The joined voice with each piece through its own take's chain, where the takes ask for more than one: the whole
    voice goes through each chain, trimmed of the chain's delay; under each piece lies the one its take asks for,
    crossing over within 12 ms of a join where the chain changes."""
    import numpy as np
    import soundfile as sf

    x, sr = sf.read(joined, dtype="float32")
    off = np.concatenate([[0.0], np.cumsum([s["b"] - s["a"] for s in plan["segments"]])])
    edges = [int(round(o * sr)) for o in off[:-1]] + [len(x)]
    y = np.zeros(len(x))
    for chain in sorted(set(chains)):
        wet = tmp / f"voice.{chain}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(joined), "-af", CHAINS[chain], "-ar", str(sr), "-ac", "1",
                        str(wet)], check=True)
        lag = chain_delay(joined, wet)
        w, _ = sf.read(wet, dtype="float32")
        w = np.pad(w[lag:], (0, max(len(x) - len(w) + lag, 0)))[:len(x)]
        y += w * spread([c == chain for c in chains], edges, int(0.012 * sr))
    out = tmp / "joined.chains.wav"
    sf.write(out, y.astype(np.float32), sr, subtype="FLOAT")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--clean", default="auto", choices=["auto", *CHAINS])
    args = ap.parse_args()

    plan = json.loads(Path(args.plan).read_text())
    row = profiles.value(plan.get("profile") or "calm", "joins")
    narration = plan.get("spine") == "voice"
    gains, chains = None, None
    if narration:
        from cutroom.voice import spine_sound

        src = AudioSrc(spine_sound(plan, words_path(plan, args.plan)))
    elif takes.of(plan):   # each piece from its own take, at the takes' level, cleaned by its take's chain
        src, gains, chains = takes_sources(plan, args.clean)
    else:
        src = AudioSrc(plan["source"])
        refine_offset(src, plan)
    tmp = Path(tempfile.mkdtemp(prefix="cutroom-audio-"))
    atexit.register(shutil.rmtree, tmp, True)   # the joined pieces of a long edit run to gigabytes
    joined = tmp / "joined.wav"
    parts, track, room, joins = plan["segments"], None, None, None
    if row["crossfade"]:
        track, room, joins = crossfaded(plan, src, row, words_of(plan, args.plan), joined, gains)
    else:
        parts = []
        fade = row["fade"]
        for k, s in enumerate(plan["segments"]):
            d = s["b"] - s["a"]
            p = tmp / f"s{k:03d}.wav"
            (src[k] if chains else src).extract(s["a"], d, p, rate=48000, extra_filters=(f"volume={gains[k]:.2f}dB," if gains else "")
                                                + f"afade=t=in:d={fade},afade=t=out:st={max(d - fade, 0):.3f}:d={fade}")
            parts.append(p)
        lst = tmp / "list.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in parts))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)], check=True)

    clean = args.clean
    if clean == "auto" and narration:
        clean = "off"
    custom = plan.get("audio", {}).get("chain")   # a hand-made chain for an unusual room (plan "audio": {"chain": ...})
    if chains and len(set(chains)) == 1:
        clean = chains[0]   # the takes ask for one chain: the joined voice is cleaned as one recording's is
    elif chains and not custom:   # each piece through its own take's chain, then the voice to -16 LUFS
        joined, clean = by_chain(joined, plan, chains, tmp), "off"
    if clean == "auto":
        import soundfile as sf

        x, sr = sf.read(joined, dtype="float32")
        snr = snr_db(x, sr)
        clean = "light" if snr >= 24 else "strong" if snr >= 14 else "rnn"
        print(f"  voice SNR {snr:.1f} dB -> clean={clean}")
    chain = (custom or CHAINS[clean]) + ",loudnorm=I=-16:TP=-1.5:LRA=11"
    if custom:
        print("  voice chain: custom")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(joined), "-af", chain, "-ar", "48000", "-ac", "1", args.out], check=True)
    lag = chain_delay(joined, args.out)
    if lag:
        import numpy as np
        import soundfile as sf

        y, sr = sf.read(args.out, dtype="float32")
        sf.write(args.out, np.concatenate([y[lag:], np.zeros(lag, np.float32)]), sr, subtype="PCM_16")
        print(f"  cleaning delay {lag / 48:.1f} ms trimmed")
    if joins is not None:
        import soundfile as sf

        y, sr = sf.read(args.out, dtype="float32")
        times = [j["t"] for j in joins]
        y, levels = sound.keep_level(y, times, row["voiceKeep"], row["voiceSpan"])
        fills = [0.0] * len(joins)
        if track is not None:
            y, fills = sound.fill_floor(y, times, track)
        sf.write(args.out, y, sr, subtype="PCM_16")
        for j, lv, fill in zip(joins, levels, fills):
            j.update({**{k: lv[k] for k in ("before", "after", "rideDb")}, "room": round(fill, 2)})
        print(f"  {len(joins)} joins crossfaded; {sum(bool(j['moveMs']) for j in joins)} moved to meet in phase, "
              f"{sum(j['room'] > 0 for j in joins)} filled with the room's tone, {sum(bool(j['rideDb']) for j in joins)} "
              f"ridden to keep the voice within {row['voiceKeep']} dB")
        Path(args.out).with_suffix(".joins.json").write_text(json.dumps({"room": room, "joins": joins}, indent=1))
    whence = (f"{len(set(s['file'] for s in plan['segments']))} takes, clean="
              + (", ".join(dict.fromkeys(chains)) if len(set(chains)) > 1 else clean) if chains else
              f"source {Path(src.path).name}{'' if src.stream is None else f' stream {src.stream}'}, clean={clean}")
    print(f"voice -> {args.out} ({sum(s['b'] - s['a'] for s in plan['segments']):.1f}s, {len(parts)} segments, {whence})")


if __name__ == "__main__":
    main()
