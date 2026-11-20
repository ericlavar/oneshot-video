"""The two reports' measures, on synthetic sound, plans and caption tokens. No video is rendered."""
import json, tempfile, unittest
from pathlib import Path

import numpy as np

from cutroom import report_cut as cut
from cutroom import report_opening as opening
from tests.fixture import FIXTURES

SR = 48000


def noise(seconds, db, seed=0):
    """White noise at `db` dBFS RMS."""
    return (10 ** (db / 20) * np.random.default_rng(seed).standard_normal(int(seconds * SR))).astype(np.float32)


def tone(seconds, db, hz=1000.0):
    """A sine at `db` dBFS RMS."""
    t = np.arange(int(seconds * SR)) / SR
    return (10 ** (db / 20) * np.sqrt(2) * np.sin(2 * np.pi * hz * t)).astype(np.float32)


class JoinSound(unittest.TestCase):
    def test_a_fade_to_silence_and_back_is_a_step_and_a_drop_of_the_floor(self):
        # The room's floor fades out over 12 ms into the join and back over 12 ms, with nothing under it.
        x = noise(2.0, -40)
        j, f = SR, int(0.012 * SR)
        x[j - f:j] *= np.linspace(1, 0, f, dtype=np.float32)
        x[j:j + f] *= np.linspace(0, 1, f, dtype=np.float32)
        r = cut.join_sound(x, SR, 1.0)
        self.assertGreater(r["step"], cut.THRESHOLDS["talk"]["joinStepDb"])
        self.assertGreater(r["drop"], cut.THRESHOLDS["talk"]["joinFloorDb"])

    def test_a_tone_unbroken_across_a_join_passes(self):
        r = cut.join_sound(tone(2.0, -20), SR, 1.0)
        self.assertLessEqual(r["step"], cut.THRESHOLDS["talk"]["joinStepDb"])
        self.assertLessEqual(r["drop"], cut.THRESHOLDS["talk"]["joinFloorDb"])

    def test_room_noise_with_no_fade_passes(self):
        r = cut.join_sound(noise(2.0, -45, seed=3), SR, 1.0)
        self.assertLessEqual(r["step"], cut.THRESHOLDS["talk"]["joinStepDb"])
        self.assertLessEqual(r["drop"], cut.THRESHOLDS["talk"]["joinFloorDb"])

    def test_a_hard_cut_between_two_floors_is_a_step(self):
        x = np.concatenate([noise(1.0, -50, seed=1), noise(1.0, -30, seed=2)])
        self.assertGreater(cut.join_sound(x, SR, 1.0)["step"], cut.THRESHOLDS["talk"]["joinStepDb"])


class Bed(unittest.TestCase):
    t = cut.THRESHOLDS["talk"]

    def test_a_bed_stepped_8_db_in_one_frame_fails(self):
        src = tone(4.0, -20, hz=220)
        gain = np.ones_like(src)
        gain[int(2.0 * SR):int(2.0 * SR) + SR // 30] = np.linspace(1, 10 ** (-8 / 20), SR // 30)  # one frame at 30 fps
        gain[int(2.0 * SR) + SR // 30:] = 10 ** (-8 / 20)
        places, biggest = cut.bed_gain_changes(src * gain, src, [], self.t["bedChangeDb"], self.t["bedChangeS"])
        self.assertEqual(len(places), 1)
        self.assertAlmostEqual(places[0], 2.0, delta=0.1)
        self.assertGreater(biggest, 7.5)

    def test_a_bed_eased_8_db_over_400_ms_passes(self):
        src = tone(4.0, -20, hz=220)
        gain = np.ones_like(src)
        ramp = int(0.4 * SR)
        gain[2 * SR:2 * SR + ramp] = 10 ** (np.linspace(0, -8, ramp) / 20)
        gain[2 * SR + ramp:] = 10 ** (-8 / 20)
        places, biggest = cut.bed_gain_changes(src * gain, src, [], self.t["bedChangeDb"], self.t["bedChangeS"])
        self.assertEqual(places, [])
        self.assertLess(biggest, 2.0)

    def test_music_with_its_own_beats_at_a_steady_gain_passes(self):
        # A beat every half second that jumps 12 dB in a few ms belongs to the file, not to the mix.
        src = noise(4.0, -30, seed=4)
        for k in range(8):
            src[k * SR // 2:k * SR // 2 + 2400] *= 4
        places, _ = cut.bed_gain_changes(src * 10 ** (-22 / 20), src, [], self.t["bedChangeDb"], self.t["bedChangeS"])
        self.assertEqual(places, [])

    def test_the_bed_under_the_voice_is_read_by_second(self):
        voice, bed = tone(4.0, -20), tone(4.0, -32)
        under = cut.bed_under_voice(voice, bed, [(0.0, 4.0)])
        self.assertEqual(len(under), 4)
        self.assertAlmostEqual(float(np.median(under)), 12.0, delta=0.5)

    def test_split_mix_finds_the_bed_under_a_late_and_louder_voice(self):
        voice, bed = noise(6.0, -20, seed=5), tone(6.0, -40, hz=220)
        late = 240  # 5 ms, as the limiter in render.py's mix delays it
        mix = 2.0 * np.concatenate([np.zeros(late, np.float32), voice])[:len(voice)] + bed
        v, b = cut.split_mix(voice, mix)
        self.assertLess(float(np.abs(b[SR:-SR] - bed[SR:-SR]).max()), 0.01)


class Sound(unittest.TestCase):
    def test_a_full_scale_1_khz_sine_reads_minus_3_lufs(self):
        # ITU-R BS.1770's own calibration: 0 dBFS at 1 kHz in one channel reads -3.01 LKFS.
        x = (np.sin(2 * np.pi * 1000 * np.arange(3 * SR) / SR)).astype(np.float32)
        self.assertAlmostEqual(float(cut.loudness_by_second(x)[-1]), -3.01, delta=0.05)

    def test_lag_finds_a_delay(self):
        a = noise(3.0, -20, seed=6)
        b = np.concatenate([np.zeros(480, np.float32), a])[:len(a)]
        self.assertAlmostEqual(cut.lag_seconds(a, b), 0.010, places=4)


def write_clip(folder, words, segments, cut_words=(), tokens=(), preset="lecture", zones=()):
    """A clip folder with the files the reports read, holding no render."""
    folder = Path(folder)
    (folder / "words.json").write_text(json.dumps({"words": words}))
    plan = {"id": "t", "source": {"words": str(folder / "words.json")}, "segments": segments, "cut": list(cut_words)}
    (folder / "plan.json").write_text(json.dumps(plan))
    (folder / "props-9x16.json").write_text(json.dumps({"captions": {"preset": preset, "tokens": list(tokens),
                                                                     "zones": list(zones)},
                                                        "layout": [], "overlays": []}))
    starts, n = [], 0
    for s in segments:
        starts.append(n)
        n += int(round((s["b"] - s["a"]) * 30))
    (folder / "plate-9x16.camera.json").write_text(json.dumps({"fps": 30, "segStarts": starts, "frames": n, "maxUpscale": 1.0,
                                                               "crop": [[0, 0, 100, 178]] * n, "face": [[540, 700]] * n}))
    return opening.Clip(folder, "9x16", video=folder / "none.mp4")


class OpeningWords(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # Twelve words, one every 0.3 s from 10 s. The edit opens cold on words 10 and 11, then plays
        # words 0 to 6 with word 3 cut.
        words = [{"w": f"w{i}" + ("." if i == 11 else ""), "s": 10.0 + 0.3 * i, "e": 10.25 + 0.3 * i} for i in range(12)]
        segments = [{"a": 12.9, "b": 13.6, "w": [10, 11]}, {"a": 9.9, "b": 12.0, "w": [0, 6]}]
        self.clip = write_clip(self.tmp.name, words, segments, cut_words=[3])

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_first_word_is_the_cold_open(self):
        r = opening.line_first_word(self.clip, opening.THRESHOLDS["attention"], True, sound_from=0.05)
        self.assertEqual(r["data"]["plan"], 0.1)
        self.assertEqual(r["level"], "pass")

    def test_a_render_still_silent_at_the_first_word_warns(self):
        r = opening.line_first_word(self.clip, opening.THRESHOLDS["attention"], True, sound_from=0.5)
        self.assertEqual(r["level"], "warn")

    def test_words_by_3_s_leave_out_the_cut_word(self):
        r = opening.line_words_by_3s(self.clip, opening.THRESHOLDS["attention"], True)
        self.assertEqual(r["data"]["count"], 8)
        self.assertNotIn("w3 ", r["detail"] + " ")
        self.assertEqual(r["level"], "pass")

    def test_under_calm_a_line_is_a_value(self):
        r = opening.line_words_by_3s(self.clip, opening.THRESHOLDS["attention"], False)
        self.assertEqual(r["level"], "value")

    def test_a_reference_reads_the_nth_playing_of_a_word(self):
        self.assertAlmostEqual(cut.ref_time(self.clip, "#1"), 1.1)
        self.assertAlmostEqual(cut.ref_time(self.clip, "#11.e"), 0.65)
        self.assertAlmostEqual(cut.ref_time(self.clip, "#2+0.5"), 1.9)
        self.assertAlmostEqual(cut.ref_time(self.clip, "end-1"), 1.8)
        self.assertIsNone(cut.ref_time(self.clip, "#3"))


class APartCutByTime(unittest.TestCase):
    """The fixture's stream cut as the proof's stream-1 is: a cold open on the stretch before "One" that ends before it,
    words 10 to 22, then two seconds of the quiet after "robes." as a part that names it. Each part cut by time names a
    word its times leave out."""

    def setUp(self):
        from cutroom import edl

        self.tmp = tempfile.TemporaryDirectory()
        self.words = json.loads((FIXTURES / "stream.words.json").read_text())["words"]
        edit = [{"words": [23, 23], "inAt": "#23-2.5", "outAt": "#23-0.05"}, {"words": [10, 22]},
                {"words": [22, 22], "inAt": "#22.e+1", "outAt": "#22.e+3"}]
        self.segments = edl.resolve(edit, self.words, None, check_audio=False)
        self.clip = write_clip(self.tmp.name, self.words, self.segments)

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_edit_plays_the_words_its_pieces_place_and_no_other(self):
        from cutroom import render

        self.assertEqual([w["i"] for w in self.clip.spoken], list(range(10, 23)))
        tokens = render.build_tokens({"segments": self.segments}, render.Timeline(self.segments, self.words))
        self.assertEqual([t["src"] for t in tokens], [w["i"] for w in self.clip.spoken])

    def test_the_ending_measures_from_the_last_word_that_plays(self):
        passage = self.segments[1]
        last = self.clip.seg_off[1] + min(self.words[22]["e"], passage["b"]) - passage["a"]
        r = opening.line_ending(self.clip, opening.THRESHOLDS["stream"], True, self.clip.duration)
        self.assertAlmostEqual(r["data"]["afterLastWord"], round(self.clip.duration - last, 3))
        self.assertGreater(r["data"]["afterLastWord"], self.clip.duration - self.clip.seg_off[2])

    def test_the_first_word_is_the_first_that_plays(self):
        r = opening.line_first_word(self.clip, opening.THRESHOLDS["stream"], True, sound_from=0.0)
        self.assertIn("'but'", r["detail"])

    def test_a_join_with_no_word_within_reach_has_no_word_to_cut(self):
        """The passage runs 3 s on past "robes." into a quiet part: the join between them has no word within
        `joinReach`, so Whisper is asked about the cold open's join alone and the far join passes."""
        from unittest import mock

        from cutroom import edl

        edit = [{"words": [23, 23], "inAt": "#23-2.5", "outAt": "#23-0.05"}, {"words": [10, 22], "outAt": "#22.e+3"},
                {"words": [22, 22], "inAt": "#22.e+4", "outAt": "#22.e+6"}]
        segments = edl.resolve(edit, self.words, None, check_audio=False)
        with tempfile.TemporaryDirectory() as tmp:
            clip = write_clip(tmp, self.words, segments)
            clip.__dict__["sound"] = np.zeros(int((float(clip.seg_off[-1]) + 1) * cut.SR), dtype=np.float32)
            far = float(clip.seg_off[2])
            self.assertTrue(all(w["e"] < far - cut.profiles.CUT_REPORT["joinReach"] for w in clip.spoken))
            first = " ".join(w["text"] for w in clip.spoken[:3])
            with mock.patch.object(cut, "whisper", return_value=[first]) as heard:
                r = cut.line_join_words(clip, cut.judged_by("stream"), True)
        self.assertEqual(len(heard.call_args[0][0]), 1)
        rows = r["data"]["joins"]
        self.assertEqual([round(x["t"], 2) for x in rows], [round(float(s), 2) for s in clip.seg_off[1:-1]])
        self.assertEqual((rows[-1]["planned"], rows[-1]["ok"]), ("", True))
        self.assertEqual(r["level"], "pass")


class CaptionPages(unittest.TestCase):
    preset = opening.presets()["lecture"]

    def tok(self, text, start, end):
        return {"text": text, "start": start, "end": end}

    def test_pages_break_after_a_sentence_and_on_a_silence(self):
        toks = [self.tok("One", 0.0, 0.2), self.tok("two.", 0.2, 0.4), self.tok("Three", 0.45, 0.6),
                self.tok("four", 0.6, 0.8), self.tok("five", 1.2, 1.4)]
        pages = opening.group_pages(toks, self.preset)
        self.assertEqual([[t["text"] for t in p] for p in pages], [["One", "two."], ["Three", "four"], ["five"]])

    def test_a_page_holds_no_more_than_the_preset_allows(self):
        toks = [self.tok(f"w{k}", 0.1 * k, 0.1 * k + 0.08) for k in range(9)]
        pages = opening.group_pages(toks, self.preset)
        self.assertLessEqual(max(len(p) for p in pages), self.preset["chunk"]["maxWords"])

    def test_a_page_before_the_first_frame_shows_from_frame_0_and_a_page_of_a_millisecond_never_shows(self):
        clip = type("C", (), {"fps": 30.0})()
        self.assertEqual(cut.frames_shown(clip, {"from": -0.1, "to": 0.5}), (0, 15))
        first, end = cut.frames_shown(clip, {"from": 2.01, "to": 2.011})
        self.assertEqual(end - first, 0)

    def test_a_page_is_on_screen_where_no_zone_hides_it(self):
        """One page, "la biblioteca.", whose word the re-timing keeps on screen over a reaction, as in the proof's
        stream-1: a zone hides the captions from 1.5 to 5 s, over the page's middle and end. A zone listed after it
        moves them up over the whole clip. The renderer draws the page until the hiding zone starts, at the moving
        zone's height. The cover counts that part. Past the end card nothing is drawn."""
        with tempfile.TemporaryDirectory() as tmp:
            words = [{"w": "la", "s": 0.5, "e": 0.7}, {"w": "biblioteca.", "s": 0.7, "e": 1.5}]
            tokens = [{"text": "la", "start": 0.5, "end": 0.7}, {"text": "biblioteca.", "start": 0.7, "end": 4.0}]
            clip = write_clip(tmp, words, [{"a": 0.0, "b": 6.0, "w": [0, 1]}], tokens=tokens,
                              zones=[{"from": 1.5, "to": 5.0, "hide": True}, {"from": 0.0, "to": 6.0, "y": 1232}])
            (page,), _ = opening.caption_pages(clip)
            self.assertFalse(page["hidden"])
            self.assertEqual(page["spans"], [[page["from"], 1.5]])
            r = opening.line_captions(clip, opening.THRESHOLDS["stream"], True)
            self.assertEqual(r["data"]["cover"], 1.0)
            self.assertEqual(r["data"]["baselines"], [1232])
            clip.props["end"] = {"from": 1.0}
            (page,), _ = opening.caption_pages(clip)
            self.assertEqual(page["spans"], [[page["from"], 1.0]])

    def test_the_renderer_presets_and_palettes_read_as_data(self):
        presets = opening.presets()
        self.assertEqual(len(presets), 9)
        for p in presets.values():
            self.assertTrue({"maxWords", "maxChars", "maxLines", "combineMs", "breakOnSilenceMs"} <= set(p["chunk"]))
        self.assertTrue(all(pal["text"].startswith("#") for pal in opening.palettes().values()))


class Picture(unittest.TestCase):
    def test_contrast_of_white_on_black_is_21_and_dimmed_words_count(self):
        black = np.zeros((4, 4, 3), np.uint8)
        self.assertAlmostEqual(cut.page_contrast("#FFFFFF", 1, black), 21.0, places=1)
        self.assertLess(cut.page_contrast("#FFFFFF", 0.6, np.full((4, 4, 3), 120, np.uint8)),
                        cut.page_contrast("#FFFFFF", 1, np.full((4, 4, 3), 120, np.uint8)))

    def test_a_face_turned_side_on_reads_as_turned(self):
        facing = [40, 50, 60, 50, 50, 60, 42, 70, 58, 70]
        side = [40, 50, 60, 50, 66, 60, 50, 70, 64, 70]
        self.assertLess(opening.turn(facing), 0.1)
        self.assertGreater(opening.turn(side), opening.THRESHOLDS["attention"]["faceTurnMax"])

    def test_still_stretches_run_from_the_first_frame_to_the_last(self):
        changes = [{"t": 2.0}, {"t": 7.5}]
        self.assertEqual(opening.still_stretches(changes, 10.0), [(0.0, 2.0), (2.0, 7.5), (7.5, 10.0)])


if __name__ == "__main__":
    unittest.main()
