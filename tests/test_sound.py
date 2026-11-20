"""Smooth sound (cutroom/sound.py): a tone cut with joins shows no step and no click, the bed never changes
faster than 6 dB in 50 ms and sits 12 LU under the voice, the sound in the file as encoded plays on the sample
the voice put it on. A plan with no profile keeps today's voice and mix sample for sample."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from cutroom import profiles as P
from cutroom import report_cut as rc
from cutroom import render, sound
from tests.fixture import clip

ROOT = Path(__file__).resolve().parent.parent
SR = sound.SR
T = rc.THRESHOLDS["talk"]


def noise(seconds, db, seed=0):
    return (10 ** (db / 20) * np.random.default_rng(seed).standard_normal(int(seconds * SR))).astype(np.float32)


def tone(seconds, db, hz, phase=0.0):
    t = np.arange(int(seconds * SR)) / SR
    return (10 ** (db / 20) * np.sqrt(2) * np.sin(2 * np.pi * hz * t + phase)).astype(np.float32)


def add(x, a, b, db, seed):
    """Noise at `db` added to x from a to b seconds."""
    i, j = int(a * SR), int(b * SR)
    x[i:j] += (10 ** (db / 20) * np.random.default_rng(seed).standard_normal(j - i)).astype(np.float32)


def cut(recording, segments, pad):
    """The pieces of `recording` for `segments` (seconds) with `pad` samples each side and where each starts."""
    pieces = [recording[int(round(a * SR)) - pad:int(round(b * SR)) + pad] for a, b in segments]
    off = np.concatenate([[0.0], np.cumsum([b - a for a, b in segments])])
    return pieces, [int(round(o * SR)) for o in off[:-1]], int(round(off[-1] * SR)), off[1:-1]


class ToneAcrossJoins(unittest.TestCase):
    """A steady tone played in a room, cut into pieces at arbitrary points: one piece runs straight on into the
    next, one is a cold open from later in the recording. Through cutroom's own join code no join steps,
    clicks or lets the floor fall; joined as today's calm joins them, every join does."""

    # The room alone for its first second and a half, then a 440 Hz tone over it.
    recording = np.concatenate([np.zeros(int(1.5 * SR), np.float32), tone(10.5, -20, 440)]) + noise(12.0, -60, seed=1)
    segments = [(9.731, 11.0), (2.0, 3.0137), (5.1234, 6.5), (6.5, 7.25), (3.31, 4.4)]

    def joined(self):
        pad, fade, shift = int(0.04 * SR), int(0.012 * SR), int(0.005 * SR)
        pieces, starts, n, joins = cut(self.recording, self.segments, pad)
        y, rows = sound.join(pieces, starts, n, pad, fade, shift)
        first, _ = sound.quietest_second(self.recording)
        room = sound.looped(self.recording[first:first + SR], n, fade)
        y, _ = sound.fill_floor(y, list(joins), room)
        return y, joins, rows

    def test_no_step_no_click_and_no_fall_at_any_join(self):
        y, joins, rows = self.joined()
        for t in joins:
            with self.subTest(join=round(t, 3)):
                j = rc.join_sound(y, SR, t)
                self.assertLess(j["step"], 1.0)
                self.assertLess(j["click"], 1.0)
                self.assertLess(j["drop"], 1.0)
        # Every incoming piece moved by a period of the tone at most to meet it in phase.
        self.assertTrue(all(abs(r["moveMs"]) <= 1000 / 440 + 0.05 for r in rows), rows)
        self.assertTrue(all(r["rho"] > 0.95 for r in rows))

    def test_the_level_holds_through_every_crossfade(self):
        # 5 ms levels ripple against a 440 Hz period by themselves; through a crossfade they ripple no more.
        _, uncut = rc.levels(self.recording, SR, 5.0, 5.06, 0.005, 0.001)
        y, joins, _ = self.joined()
        for t in joins:
            tt, lv = rc.levels(y, SR, t - 0.03, t + 0.03, 0.005, 0.001)
            self.assertLess(float(lv.max() - lv.min()), float(uncut.max() - uncut.min()) + 0.2, round(t, 3))

    def test_todays_fades_end_to_end_step_and_fall_at_every_join(self):
        fade = int(0.012 * SR)
        parts = []
        for a, b in self.segments:
            x = self.recording[int(round(a * SR)):int(round(b * SR))].copy()
            x[:fade] *= np.linspace(0, 1, fade)
            x[-fade:] *= np.linspace(1, 0, fade)
            parts.append(x)
        y = np.concatenate(parts)
        for t in np.cumsum([b - a for a, b in self.segments])[:-1]:
            j = rc.join_sound(y, SR, float(t))
            self.assertGreater(j["step"], T["joinStepDb"])
            self.assertGreater(j["drop"], T["joinFloorDb"])

    def test_a_hard_cut_in_a_tone_is_a_click(self):
        y = np.concatenate([tone(1.0, -20, 440), tone(1.0, -20, 440, np.pi / 2)])   # the wave jumps to its crest at 1 s
        self.assertGreater(rc.join_sound(y, SR, 1.0)["click"], T["joinClickDb"])


class Room(unittest.TestCase):
    def test_the_quietest_second_is_the_room_and_digital_silence_is_not(self):
        x = np.concatenate([np.zeros(SR), noise(1.0, -30), noise(1.5, -55, seed=2), noise(1.0, -30, seed=3)])
        first, ms = sound.quietest_second(x)
        self.assertGreaterEqual(first, 2 * SR)
        self.assertLessEqual(first, int(2.5 * SR))
        self.assertAlmostEqual(10 * np.log10(ms), -55, delta=0.5)

    def test_the_room_looped_has_no_step_at_its_seams(self):
        x = sound.looped(noise(1.0, -50, seed=4), 4 * SR, int(0.012 * SR))
        for k in (1, 2, 3):
            j = rc.join_sound(x, SR, k * (SR - int(0.012 * SR)) / SR)
            self.assertLessEqual(j["step"], T["joinStepDb"])
            self.assertLessEqual(j["drop"], T["joinFloorDb"])

    def test_a_join_that_falls_under_the_floor_is_filled_from_the_room(self):
        room = noise(4.0, -50, seed=5)
        y = noise(4.0, -50, seed=6)
        y[2 * SR - 600:2 * SR + 600] *= 0.1                       # a hole of 25 ms at the join
        self.assertGreater(rc.join_sound(y, SR, 2.0)["drop"], T["joinFloorDb"])
        y, gains = sound.fill_floor(y, [2.0], room)
        self.assertGreater(gains[0], 0.9)
        self.assertLessEqual(rc.join_sound(y, SR, 2.0)["drop"], T["joinFloorDb"])

    def test_a_join_a_hair_under_the_floor_is_left_as_it_is(self):
        # A 1 kHz tone holds whole periods in 5 ms, so its 5 ms level is flat; the join sits 0.004 dB under the
        # level fill_floor fills up to, too little to lay any tone under.
        y = tone(4.0, -20, 1000)
        y[2 * SR - 480:2 * SR + 480] *= 0.9995 / 10 ** 0.05
        x, gains = sound.fill_floor(y.copy(), [2.0], noise(4.0, -50, seed=5))
        self.assertEqual(gains, [0.0])
        self.assertTrue(np.array_equal(x, y))


class VoiceLevel(unittest.TestCase):
    def speech(self, before_db, after_db):
        x = noise(4.0, -60, seed=7)
        for a, b, db in ((0.6, 1.0, before_db), (1.1, 1.92, before_db), (2.08, 2.9, after_db), (3.0, 3.5, after_db)):
            add(x, a, b, db, int(a * 10))
        return x

    def test_a_jump_of_8_db_across_a_join_is_ridden_to_within_3(self):
        y, rows = sound.keep_level(self.speech(-28, -20), [2.0], 3, 0.4)
        self.assertGreater(rows[0]["rideDb"], 0)
        frames, voiced = sound.voice_frames(y)
        before, after, _, _ = sound.sides(frames, voiced, 2.0, 0.4)
        self.assertLessEqual(abs(after - before), 3.0)

    def test_a_change_within_3_db_is_left_alone(self):
        x = self.speech(-22, -20)
        y, rows = sound.keep_level(x, [2.0], 3, 0.4)
        self.assertEqual(rows[0]["rideDb"], 0)
        self.assertTrue(np.array_equal(x, y))


class Bed(unittest.TestCase):
    row = P.value("talk", "bed")
    # Words of 0.2 to 0.9 s with gaps of 0.05 to 2 s, the longest at 10 s.
    rng = np.random.default_rng(8)
    words, at = [], 0.3
    while at < 18:
        length = float(rng.uniform(0.2, 0.9))
        words.append((at, at + length))
        at += length + (1.6 if 9.5 < at < 11 else float(rng.choice([0.05, 0.1, 0.3, 0.6, 1.2, 2.0])))

    def test_the_duck_never_changes_the_bed_faster_than_6_db_in_50_ms(self):
        bed = noise(20.0, -30, seed=9)
        g = sound.duck(len(bed), self.words, -10.0, self.row["duckDb"], self.row["attack"], self.row["release"], self.row["gap"])
        places, biggest = rc.bed_gain_changes(bed * 10 ** (g / 20), bed, [], T["bedChangeDb"], T["bedChangeS"])
        self.assertEqual(places, [])
        self.assertLess(biggest, T["bedChangeDb"])

    def test_the_bed_rises_in_a_gap_of_more_than_a_second_and_holds_in_a_shorter_one(self):
        g = sound.duck(20 * SR, [(1.0, 2.0), (2.6, 3.5), (5.0, 6.0)], -10.0, self.row["duckDb"], self.row["attack"],
                       self.row["release"], self.row["gap"])
        self.assertAlmostEqual(g[int(3.0 * SR)], -10.0, delta=0.1)     # a gap of 0.6 s: held down
        self.assertAlmostEqual(g[int(4.9 * SR)], -10.0 + self.row["duckDb"], delta=0.2)   # 1.5 s: up
        self.assertAlmostEqual(g[int(5.05 * SR)], -10.0, delta=0.2)   # 50 ms after the word: given way

    def test_the_bed_sits_12_lu_under_the_voice_while_words_play(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            voice = noise(20.0, -70, seed=10)
            for a, b in self.words:
                add(voice, a, b, -20, int(a * 100))
            sf.write(tmp / "voice.wav", voice, SR)
            sf.write(tmp / "bed.wav", tone(7.0, -18, 220) + noise(7.0, -40, seed=11), SR)
            r = sound.mix(tmp / "voice.wav", [], tmp / "bed.wav", self.words, 20.0, self.row, P.value("talk", "loudness"),
                          tmp / "mix.wav")
            v, bed = rc.split_mix(voice, rc.read_wav(tmp / "mix.wav"))
            self.assertAlmostEqual(float(np.median(rc.bed_under_voice(v, bed, self.words))), 12.0, delta=1.0)
            self.assertTrue(r["encoded"].exists())

    def test_every_profile_but_calm_ducks_within_the_rule(self):
        for p in P.PROFILES:
            row = P.value(p, "bed")
            if p == "calm":
                self.assertEqual((row["gainDb"], row["duckDb"], row["underVoice"]), (-22, 8, None))
                continue
            with self.subTest(profile=p):
                self.assertEqual(row["underVoice"], 12)
                self.assertLess(row["duckDb"] * (1 - np.exp(-T["bedChangeS"] / row["attack"])), T["bedChangeDb"])


class Master(unittest.TestCase):
    def test_a_scream_is_held_within_5_lu_and_the_file_as_encoded_peaks_under_2_dbtp(self):
        x = noise(20.0, -26, seed=12)
        x[8 * SR:11 * SR] *= 4.0                                     # three seconds 12 dB louder
        with tempfile.TemporaryDirectory() as tmp:
            r = sound.master(x, P.value("talk", "loudness"), Path(tmp) / "mix.wav")
            i, tp, top, _ = sound.measure(r["encoded"])
        self.assertAlmostEqual(i, -14, delta=1.0)
        self.assertLessEqual(tp, -2.0)
        self.assertLessEqual(top, -14 + 5)

    def test_ad_masters_to_minus_17(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = sound.master(noise(8.0, -26, seed=13), P.value("ad", "loudness"), Path(tmp) / "mix.wav")
        self.assertAlmostEqual(r["lufs"], -17, delta=0.5)


class Offset(unittest.TestCase):
    """The sound offset a render leaves. cutroom renders the picture muted and ffmpeg flags its AAC encoder's
    priming samples, so the unflagged 2048 samples oneshot-video's master.sh trims after Remotion's own sound never
    reach a cutroom file. What moved the sound was the limiter's 5 ms look-ahead: today's mix plays every sample
    240 samples late. Under a profile the limiter makes it up, as master.sh's does; `calm` keeps today's mix."""

    def render(self, profile):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            voice = noise(3.0, -40, seed=14)
            voice[SR + 123] = 0.5
            voice[2 * SR + 7] = -0.5
            sf.write(d / "voice.wav", voice, SR, subtype="FLOAT")
            (d / "tokens.json").write_text(json.dumps([{"text": "a", "start": 0.5, "end": 2.5}]))
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=64x64:r=30:d=3",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(d / "video.mp4")], check=True)
            plan = {"segments": [{"a": 0.0, "b": 3.0, "w": [0, 0]}], **({"profile": profile} if profile else {})}
            tl = render.Timeline(plan["segments"], [{"w": "a", "s": 0.5, "e": 2.5}])
            encoded = render.mix_audio(plan, tl, d / "voice.wav", [], d / "mix.wav", d)
            render.mux(d / "video.mp4", d / "mix.wav", encoded, d / "out.mp4")
            heard = rc.read_audio(d / "out.mp4", SR)
            loud = sound.measure(d / "out.mp4")
        return [int(np.argmax(np.abs(heard[k * SR - SR // 4:k * SR + SR // 4]))) + k * SR - SR // 4 for k in (1, 2)], loud

    def test_under_a_profile_the_sound_in_the_file_plays_on_its_sample(self):
        clicks, (i, tp, _, _) = self.render("talk")
        self.assertEqual(clicks, [SR + 123, 2 * SR + 7])
        self.assertLessEqual(tp, -2.0)

    def test_calm_keeps_todays_mix_and_its_5_ms(self):
        clicks, _ = self.render(None)
        self.assertEqual([c - k for c, k in zip(clicks, [SR + 123, 2 * SR + 7])], [240, 240])


class Calm(unittest.TestCase):
    """A plan with no profile builds its voice and mix as the committed code did: the hashes of their samples were
    made by audio.py and render.py at commit d4b2252 on the fixture talk, with a 220 Hz bed and two effects."""

    def test_the_voice_and_the_mix_are_todays_sample_for_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = clip("talk", tmp)
            d = plan_path.parent
            subprocess.run([sys.executable, "-m", "cutroom.audio", "--plan", str(plan_path),
                            "--out", str(d / "voice.wav")], check=True, capture_output=True)
            x, _ = sf.read(d / "voice.wav", dtype="int16")
            self.assertEqual(hashlib.sha256(x.tobytes()).hexdigest()[:16], "197dd622a569806b")
            self.assertFalse((d / "voice.joins.json").exists())
            plan = json.loads(plan_path.read_text())
            plan["music"] = {"file": "bed.wav"}
            sf.write(d / "bed.wav", (0.306 * np.sin(2 * np.pi * 220 * np.arange(25 * SR) / SR)).astype(np.float32), SR)
            tl = render.Timeline(plan["segments"], json.loads(Path(plan["source"]["words"]).read_text())["words"])
            (d / "tokens.json").write_text(json.dumps(render.build_tokens(plan, tl)))
            sfx = [{"at": 0.0, "file": "whoosh-soft", "gain": -22}, {"at": 5.25, "file": "tick", "gain": -24}]
            self.assertIsNone(render.mix_audio(plan, tl, d / "voice.wav", sfx, d / "mix.wav", d))
            x, _ = sf.read(d / "mix.wav", dtype="int16")
            self.assertEqual(hashlib.sha256(x.tobytes()).hexdigest()[:16], "c1c4f8fc1164117e")


class TempFolder(unittest.TestCase):
    def test_audio_py_leaves_no_folder_in_the_temporary_folder(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as system_tmp:
            plan_path = clip("talk", tmp)
            subprocess.run([sys.executable, "-m", "cutroom.audio", "--plan", str(plan_path),
                            "--out", str(plan_path.parent / "voice.wav")], check=True, capture_output=True,
                           env={**os.environ, "TMPDIR": system_tmp})
            self.assertTrue((plan_path.parent / "voice.wav").is_file())
            self.assertEqual(list(Path(system_tmp).glob("cutroom-audio-*")), [])

if __name__ == "__main__":
    unittest.main()
