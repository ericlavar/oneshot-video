"""Music and effects (cutroom/beats.py, cutroom/music.py): a drum pattern made in the test, with an accented first
beat a bar at 117.37 beats a minute, cut to 30 s keeps an even beat across its seam and ends on the last beat of a
bar; a bed laid under a plan ends on a bar at the final frame; "b16" is a beat of the plan's music wherever a time is
read; the profile's effects budget warns in `cutroom plan`; a bed of unknown licence is refused; the post notes a
trending sound where the profile burns in no bed; `cutroom music make` and `cutroom sfx make` ask ElevenLabs as its
API pages say, tested against the answers in tests/fixtures/music/ only. No test reaches the network and no audio
file is kept: every sound is made here."""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from cutroom import beats, music, pace, profiles, render, sound
from cutroom import report_cut as rc
from tests.fixture import FIXTURES, clip

ROOT = Path(__file__).resolve().parent.parent
CUTROOM = ROOT / "cli" / "cutroom"
ANSWERS = FIXTURES / "music"
SR = 48000
BPM, LEAD, BAR = 117.37, 0.2, 4
P = 60 / BPM


def drums(bars=28, seed=3):
    """A drum pattern at BPM from LEAD s: a kick and a bright hat on every beat, the kick louder on the first beat of
    each bar, a bass note held over each bar and changing with it, then one last hit on the next bar's first beat and
    its ring. Returns two channels and the true time of every beat."""
    rng = np.random.default_rng(seed)
    n = int((LEAD + (bars * BAR + 1) * P + 1.5) * SR)
    y = np.zeros(n)
    t = np.arange(int(0.4 * SR)) / SR
    roots = [55.0, 73.42, 61.74, 82.41]
    truth = LEAD + P * np.arange(bars * BAR + 1)
    for k, at in enumerate(truth):
        i = int(round(at * SR))
        first = k % BAR == 0
        kick = np.sin(2 * np.pi * (50 + 80 * np.exp(-t * 30)) * t) * np.exp(-t * 9) * (1.0 if first else 0.45)
        hat = np.diff(rng.standard_normal(len(t) + 1)) * np.exp(-t * 60) * 0.18
        y[i:i + len(t)] += (kick + hat)[:n - i]
        if first and k < bars * BAR:
            m = int(BAR * P * SR)
            tt = np.arange(m) / SR
            note = 0.25 * np.sin(2 * np.pi * roots[(k // BAR) % 4] * tt) * np.minimum(1, tt / 0.01) * np.exp(-tt * 0.4)
            y[i:i + m] += note[:n - i]
    y = (y / np.abs(y).max() * 0.8).astype(np.float32)
    return np.stack([y, y], axis=1), truth


def grid(duration=40.5, period=0.5, first=0.25):
    """A beats record written by hand: a beat every `period` s from `first`, a bar every four."""
    b = [round(first + period * k, 4) for k in range(int((duration - first) / period))]
    return {"seconds": duration, "tempo": 60 / period, "period": period, "bar": 4, "beats": b, "bars": b[::4],
            "end": round(b[::4][-1] + 4 * period, 4) if b[::4][-1] + 4 * period <= duration else b[::4][-1]}


def cutroom(*args, env=None, home=None):
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(Path(home or tempfile.gettempdir()) / "claude-config"), **(env or {})}
    return subprocess.run([str(CUTROOM), *map(str, args)], capture_output=True, text=True, env=env, timeout=600)


class Track(unittest.TestCase):
    """The check of build/plan.md row 14 on a track made here, cut through the command."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.song = cls.dir / "drums.wav"
        y, cls.truth = drums()
        sf.write(cls.song, y, SR)
        cls.rec = beats.track(cls.song, BAR)
        r = cutroom("music", "cut", cls.song, "--seconds", 30, "--json", home=cls.dir)
        cls.cut_said = r
        cls.cut = json.loads(r.stdout) if r.stdout.strip() else None
        cls.cut_file = cls.dir / "drums.30s.wav"
        cls.cut_rec = json.loads((cls.dir / "drums.30s.beats.json").read_text()) if cls.cut else None

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def nearest(self, t):
        """The true beat nearest t, its index and how far t is from it in ms."""
        k = int(np.argmin(np.abs(self.truth - t)))
        return k, (t - self.truth[k]) * 1000

    def test_the_tempo_and_every_beat_on_its_hit(self):
        self.assertAlmostEqual(self.rec["tempo"], BPM, delta=0.05)
        self.assertGreaterEqual(len(self.rec["beats"]), len(self.truth))
        for t in self.truth:
            self.assertLess(min(abs(b - t) for b in self.rec["beats"]) * 1000, 2.0, t)

    def test_the_first_beat_of_each_bar_is_the_accented_one(self):
        for t in self.rec["bars"]:
            k, off = self.nearest(t)
            self.assertEqual(k % BAR, 0, t)
            self.assertLess(abs(off), 2.0)
        self.assertEqual(len(self.rec["bars"]), len(self.truth[::BAR]))
        self.assertAlmostEqual(self.rec["end"], self.truth[-1], delta=0.002)   # the last hit begins a bar it never plays

    def test_a_cut_to_30_s_keeps_an_even_beat_across_its_seam(self):
        self.assertEqual(self.cut_said.returncode, 0, self.cut_said.stderr + self.cut_said.stdout)
        self.assertEqual([Path(f).name for f in self.cut["files"]], ["drums.30s.wav", "drums.30s.beats.json"])
        seconds = sf.info(str(self.cut_file)).duration
        self.assertGreaterEqual(seconds, 30.0)
        self.assertLess(seconds, 30.0 + BAR * P)
        (seam,) = self.cut["seams"]
        self.assertLessEqual(seam["offMs"], 3.0)   # tracked on the cut: the beat across the seam against the rest
        # From the truth: the seam joins two bar lines, each a first beat of a bar, cut whole bars apart; the beat that
        # ends on the seam's hit lasts the beat of the track within a few ms.
        head, tail = self.cut_rec["from"]["kept"][0][1], self.cut_rec["from"]["kept"][1][0]
        (kh, oh), (kt, ot) = self.nearest(head), self.nearest(tail)
        self.assertEqual((kh % BAR, kt % BAR), (0, 0))
        self.assertLessEqual(abs(ot - oh), 3.0)
        # The cut plays the source sample for sample on each side of the seam.
        x, _ = sf.read(self.song, dtype="float32")
        y, _ = sf.read(self.cut_file, dtype="float32")
        h, t, f = int(round(head * SR)), int(round(tail * SR)), int(round(beats.FADE * SR))
        np.testing.assert_allclose(y[:h - f], x[:h - f], atol=1e-6)
        np.testing.assert_allclose(y[h:h + SR], x[t:t + SR], atol=1e-6)

    def test_a_cut_to_30_s_ends_on_the_last_beat_of_a_bar(self):
        end_in_source = self.cut_rec["from"]["kept"][1][1]
        k, off = self.nearest(end_in_source)
        self.assertEqual(k % BAR, 0)                 # it ends on a bar line: the next bar's first beat is not played
        self.assertLess(abs(off), 2.0)
        self.assertEqual(self.cut["ending"]["beatsInLastBar"], BAR)
        self.assertAlmostEqual(self.cut["ending"]["afterLastBeatMs"], P * 1000, delta=3.0)
        tracked = beats.track(self.cut_file, BAR)    # read again from the cut: its last beat is the fourth of a bar
        played = [b for b in tracked["beats"] if b < tracked["seconds"] - P / 2]
        last_bar = max(b for b in tracked["bars"] if b < tracked["seconds"] - P / 2)
        self.assertEqual(len([b for b in played if b >= last_bar - 1e-3]), BAR)
        self.assertAlmostEqual(tracked["seconds"] - played[-1], P, delta=0.003)

    def test_the_bed_under_a_plan_ends_on_a_bar_at_the_final_frame(self):
        d = self.dir / "clip"
        d.mkdir(exist_ok=True)
        rng = np.random.default_rng(5)
        voice = (rng.standard_normal(30 * SR) * 0.05).astype(np.float32)
        words = [(s, s + 1.2) for s in np.arange(0.3, 28.5, 1.6)]
        quiet = np.ones(30 * SR, bool)
        for s, e in words:
            quiet[int(s * SR):int(e * SR)] = False
        voice[quiet] *= 0.01
        sf.write(d / "voice.wav", voice, SR)
        (d / "tokens.json").write_text(json.dumps([{"text": "a", "start": s, "end": e} for s, e in words]))
        plan = {"profile": "ad", "segments": [{"a": 0.0, "b": 30.0, "w": [0, 0]}],
                "music": {"file": str(self.cut_file), "beats": str(self.dir / "drums.30s.beats.json"), "licence": "made"}}
        tl = render.Timeline(plan["segments"], [{"w": "a", "s": 0.5, "e": 2.5}])
        tl.bed = music.laid(plan, d)
        lay = tl.bed.lay
        self.assertAlmostEqual(lay["start"] + 30.0, self.cut_rec["seconds"], delta=1e-3)   # the cut's own end is the bar line
        self.assertAlmostEqual(lay["end"] - lay["last"], P, delta=0.003)
        render.mix_audio(plan, tl, d / "voice.wav", [], d / "mix.wav", d)
        stem = sound.read(d / "mix.bed.wav")
        self.assertEqual(float(np.abs(stem[int(30.0 * SR):]).max()), 0.0)   # silent from the final frame
        # The stem plays the cut from where the bed starts in it: the same hits, at the same samples.
        cut = sound.read(self.cut_file)[int(round(lay["start"] * SR)):]
        a, b = 2 * SR, 6 * SR
        self.assertLess(abs(rc.lag_seconds(cut[a:b], stem[a:b])), 0.0005)
        # Its last beat falls by lastBeatDb to the bar line; the cut report reads no change faster than it allows.
        last = int(round(lay["last"] * SR))
        level = lambda x: 10 * np.log10(np.mean(np.asarray(x, np.float64) ** 2) + 1e-20)
        self.assertLess(level(stem[int(30.0 * SR) - SR // 20:int(30.0 * SR)]), level(stem[last:last + SR // 20]) - 12)
        t = rc.THRESHOLDS["ad"]
        clip_ = types.SimpleNamespace(plan=plan, dir=d)
        places, biggest = rc.bed_gain_changes(stem, rc.bed_source(clip_, plan["music"], len(stem)), [],
                                              t["bedChangeDb"], t["bedChangeS"])
        self.assertEqual(places, [], biggest)


class Laying(unittest.TestCase):
    def bed(self, profile="ad", duration=30.0, rec=None):
        with tempfile.NamedTemporaryFile("w", suffix=".beats.json", delete=False) as f:
            json.dump(rec or grid(), f)
        self.addCleanup(os.unlink, f.name)
        return music.Bed("bed.wav", f.name, profile, duration)

    def test_a_bar_line_lands_on_the_video_s_end(self):
        lay = self.bed().lay
        self.assertEqual(lay, {"start": 0.25, "last": 29.5, "end": 30.0})   # the bar line at 30.25 s of the file

    def test_calm_lays_the_bed_from_its_start(self):
        bed = self.bed("calm")
        self.assertIsNone(bed.lay)
        self.assertEqual(bed.start, 0.0)

    def test_a_bed_shorter_than_the_video_loops_as_before(self):
        self.assertIsNone(self.bed(duration=45.0).lay)

    def test_a_bed_with_no_words_plays_at_its_own_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            sound.write(d / "voice.wav", np.zeros(4 * SR, np.float32))
            y, _ = drums(bars=3)
            sf.write(d / "bed.wav", y, SR)
            r = sound.mix(d / "voice.wav", [], d / "bed.wav", [], 4.0, profiles.value("promo", "bed"),
                          profiles.value("promo", "loudness"), d / "mix.wav")
            self.assertEqual(r["bedDb"], 0.0)
            self.assertAlmostEqual(r["lufs"], -14, delta=0.5)


class Anchors(unittest.TestCase):
    """"b16" wherever a time is read: render.py's Timeline, the pace rule's in `cutroom plan` and the cut report's."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "bed.beats.json").write_text(json.dumps(grid()))
        self.plan = {"profile": "ad", "segments": [{"a": 10.0, "b": 25.0, "w": [0, 1]}, {"a": 40.0, "b": 55.0, "w": [2, 3]}],
                     "music": {"file": "bed.wav", "beats": "bed.beats.json", "licence": "own"}}
        self.words = [{"w": "a", "s": 10.5, "e": 11.0}, {"w": "b", "s": 20.0, "e": 21.0},
                      {"w": "c", "s": 41.0, "e": 42.0}, {"w": "d", "s": 50.0, "e": 51.0}]

    def test_render_reads_a_beat_of_the_bed_as_laid(self):
        tl = render.Timeline(self.plan["segments"], self.words)
        tl.bed = music.laid(self.plan, self.dir)
        self.assertEqual(tl.ref("b16"), 7.5)            # 7.75 s into the bed, which starts 0.25 s into its file
        self.assertAlmostEqual(tl.ref("b16+0.1"), 7.6)
        self.assertAlmostEqual(tl.ref("b16-0.05"), 7.45)
        self.assertEqual(tl.ref("b1"), 0.0)
        out = render.resolve_obj({"at": "b4", "from": "b8", "to": "#1"}, tl, self.dir, self.dir)
        self.assertEqual(out, {"at": 1.5, "from": 3.5, "to": 10.0})
        with self.assertRaisesRegex(ValueError, "does not play"):
            tl.ref("b200")
        bare = render.Timeline(self.plan["segments"], self.words)
        with self.assertRaisesRegex(ValueError, "names no music"):
            bare.ref("b16")

    def test_the_pace_rule_reads_the_same_beat(self):
        tl = pace.Timeline(self.plan, self.words, music.laid(self.plan, self.dir))
        self.assertEqual(tl.ref("b16"), 7.5)
        self.assertIsNone(tl.ref("b200"))
        self.assertIsNone(pace.Timeline(self.plan, self.words).ref("b16"))

    def test_the_cut_report_reads_the_same_beat(self):
        clip_ = types.SimpleNamespace(plan=self.plan, dir=self.dir, duration=30.0)
        self.assertEqual(rc.ref_time(clip_, "b16"), 7.5)

    def test_cutroom_plan_reads_beats_and_warns_of_the_bed_and_the_budget(self):
        plan_path = clip("talk", self.dir)
        (plan_path.parent / "bed.beats.json").write_text(json.dumps(grid()))
        plan = json.loads(plan_path.read_text())
        plan.update({"profile": "talk", "music": {"file": "bed.wav", "beats": "bed.beats.json"},
                     "overlays": [{"type": "BigNumber", "from": "b8", "to": "b12", "props": {}}],
                     "sfx": [{"at": "b4", "file": "tick"}, {"at": "#5", "file": "pop-soft"}, {"at": 9.0, "file": "tick"}]})
        plan_path.write_text(json.dumps(plan))
        r = cutroom("plan", plan_path, "--json", home=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        warnings = json.loads(r.stdout)["warnings"]
        self.assertTrue(any("is refused: its licence is not written" in w for w in warnings), warnings)
        self.assertTrue(any(re.search(r"3 sound effects and `talk` allows 2 a minute, 1 in \d+ s", w) for w in warnings),
                        warnings)
        self.assertIn("segments", json.loads(plan_path.read_text()))


class Budget(unittest.TestCase):
    def warns(self, profile, n, duration, **more):
        return music.over_budget({"profile": profile, "sfx": [{"at": 0.0, "file": "tick"}] * n, **more}, duration)

    def test_each_profile_s_budget(self):
        self.assertIsNone(self.warns("stream", 2, 30))
        self.assertIn("allows 2 at most", self.warns("stream", 3, 30))
        self.assertIsNone(self.warns("talk", 2, 45))   # two a minute: 1.5 in 45 s, rounded up
        self.assertIn("allows 2 a minute, 2 in 45 s", self.warns("talk", 3, 45))
        self.assertIsNone(self.warns("ad", 2, 30))
        self.assertIn("allows 3 a minute, 2 in 30 s", self.warns("ad", 3, 30))
        self.assertIn("1 a chapter, 2 in all", self.warns("lecture", 3, 600, chapters=[{}, {}]))

    def test_calm_and_the_profiles_without_a_number_have_no_budget(self):
        for profile in ("calm", "story", "promo"):
            self.assertIsNone(self.warns(profile, 12, 30), profile)


class Licence(unittest.TestCase):
    def test_a_bed_whose_licence_is_unknown_is_refused(self):
        for licence in (None, "unknown", "cc-by"):
            plan = {"profile": "ad", "music": {"file": "song.mp3", **({"licence": licence} if licence else {})}}
            self.assertIn("is refused", music.refused(plan))
        for licence in music.LICENCES:
            self.assertIsNone(music.refused({"profile": "ad", "music": {"file": "song.mp3", "licence": licence}}))
        self.assertIsNone(music.refused({"music": {"file": "song.mp3"}}))   # calm renders as it always has

    def test_render_stops_before_anything_is_drawn(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = clip("talk", tmp)
            plan = json.loads(plan_path.read_text())
            plan.update({"profile": "ad", "music": {"file": "song.mp3"}})
            plan_path.write_text(json.dumps(plan))
            r = cutroom("render", plan_path, home=tmp)
            self.assertEqual(r.returncode, 2)
            self.assertIn("the bed song.mp3 is refused", r.stderr)
            self.assertFalse((plan_path.parent / "voice.wav").exists())


class Post(unittest.TestCase):
    def test_a_trending_sound_where_the_bed_is_off(self):
        note = music.trending({"profile": "talk"}, ["linkedin", "shorts", "x", "reels"])
        self.assertEqual(note, "No music is burned into this video. When posting it to YouTube Shorts and Instagram "
                               "Reels, choose a sound that is trending in the app.")
        self.assertIn("to TikTok,", music.trending({"profile": "stream"}, ["tiktok", "shorts", "reels"]))
        self.assertIsNone(music.trending({"profile": "talk"}, ["linkedin", "x"]))         # no app adds a sound there
        self.assertIsNone(music.trending({"profile": "ad"}, ["reels-ad"]))               # the bed is on
        self.assertIsNone(music.trending({"profile": "talk", "music": {"file": "x.wav"}}, ["shorts"]))   # burned in
        self.assertIsNone(music.trending({}, ["shorts"]))                                 # calm: as before


class Make(unittest.TestCase):
    """`cutroom music make` and `cutroom sfx make` against ElevenLabs' answers as its API pages give them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.asked = []
        y, _ = drums(bars=6)
        sf.write(self.dir / "made.wav", y, SR)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(self.dir / "made.wav"), "-b:a", "128k",
                        str(self.dir / "made.mp3")], check=True)
        self.audio = (self.dir / "made.mp3").read_bytes()

    def answer(self, name):
        answer = json.loads((ANSWERS / f"{name}.json").read_text())

        def post(url, body, key, timeout=600):
            self.asked.append({"url": url, "body": body, "key": key})
            if answer["status"] != 200:
                raise urllib.error.HTTPError(url, answer["status"], answer["reason"], {},
                                             io.BytesIO(json.dumps(answer["body"]).encode()))
            return answer["headers"], self.audio
        return answer, post

    def run_verb(self, run, argv, post, key="a-test-key-never-sent"):
        out = io.StringIO()
        with mock.patch.object(music, "post", post), mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": key or ""}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = run(argv, True)
        return code, json.loads(out.getvalue())

    def test_music_make_asks_the_music_endpoint_and_keeps_the_bed_in_the_project(self):
        answer, post = self.answer("compose")
        asked = answer["request"]
        argv = ["make", asked["body"]["prompt"], "--seconds", "45", "--dir", str(self.dir)]
        code, out = self.run_verb(music.run, argv, post)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.asked, [{"url": asked["url"], "body": asked["body"], "key": "a-test-key-never-sent"}])
        self.assertNotIn("a-test-key-never-sent", json.dumps(out))
        made = Path(out["file"])
        self.assertEqual(made.parent, self.dir / "music")
        self.assertEqual(made.read_bytes(), self.audio)
        record = json.loads(made.with_suffix(".json").read_text())
        self.assertEqual((record["licence"], record["songId"], record["endpoint"]), ("made", "fixture-song-0001", "POST /v1/music"))
        grid_ = json.loads(made.with_suffix(".beats.json").read_text())
        self.assertAlmostEqual(grid_["tempo"], BPM, delta=0.1)
        self.assertEqual(out["warnings"], [])
        code, again = self.run_verb(music.run, argv, post)   # the same request again: kept, never asked twice
        self.assertEqual((code, len(self.asked), again["files"]), (0, 1, []))

    def test_sfx_make_asks_the_sound_effects_endpoint_and_keeps_the_effect(self):
        answer, post = self.answer("sound-generation")
        asked = answer["request"]
        code, out = self.run_verb(music.run_sfx, ["make", asked["body"]["text"], "--seconds", "1.5", "--dir", str(self.dir)], post)
        self.assertEqual(code, 0, out)
        self.assertEqual([(a["url"], a["body"]) for a in self.asked], [(asked["url"], asked["body"])])
        self.assertEqual(Path(out["file"]).parent, self.dir / "sfx")
        self.assertEqual(Path(out["file"]).read_bytes(), self.audio)

    def test_a_refused_request_says_what_elevenlabs_answered(self):
        _, post = self.answer("compose-422")
        code, out = self.run_verb(music.run, ["make", "a bed", "--seconds", "45", "--dir", str(self.dir)], post)
        self.assertEqual(code, 1)
        self.assertEqual(out["error"], "ElevenLabs answered 422 Unprocessable Entity: music_length_ms: Input should be "
                                       "less than or equal to 600000")
        self.assertFalse((self.dir / "music").exists())

    def test_a_length_elevenlabs_does_not_make_is_a_wrong_call(self):
        _, post = self.answer("sound-generation")
        code, out = self.run_verb(music.run_sfx, ["make", "a door", "--seconds", "31", "--dir", str(self.dir)], post)
        self.assertEqual((code, self.asked), (2, []))
        code, out = self.run_verb(music.run, ["make", "a bed", "--seconds", "2", "--dir", str(self.dir)], post)
        self.assertEqual((code, self.asked), (2, []))

    def test_without_a_key_each_ends_with_code_3_and_the_hydra_key_line(self):
        env = {"ELEVENLABS_API_KEY": "", "HOME": str(self.dir)}
        r = cutroom("music", "make", "a bed", "--seconds", "45", "--dir", self.dir, env=env, home=self.dir)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn('hydra key elevenlabs --for "to make a bed for this video"', r.stdout)
        r = cutroom("sfx", "make", "a door slams", "--dir", self.dir, "--json", env=env, home=self.dir)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(json.loads(r.stdout)["missing"][0]["ask"],
                         'hydra key elevenlabs --for "to make a sound effect for this video"')
        self.assertFalse((self.dir / "music").exists() or (self.dir / "sfx").exists())

    def test_the_kit_still_builds_and_lists(self):
        r = cutroom("sfx", "--list", home=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len([line for line in r.stdout.splitlines() if line[:1].isalpha()]), 8)


if __name__ == "__main__":
    unittest.main()
