"""B-roll in the plan (DESIGN-2.md 6.1, "How a cutaway is chosen and placed" and "How it is judged"; build/plan.md row
10).

- The schema: a cutaway's own fields pass and a misspelt one stops the plan with the nearest name.
- The placement rules of the profile's `broll` row, each failing on a plan made to break it: the word, the length,
  the end between words, the opening line, the last line, the payoff of a cold open both times it plays, the share,
  a file too small, a video that does not move from `in` or runs out, a still's move too fast. A plan that names no
  profile is not checked; `cutroom plan` ends with 4 where a rule breaks and as before where none does.
- The slots found on the fixture: the joins the camera file leaves unhidden and the still stretches.
- An entry resolved into each format's picture: the whole frame where the camera fills it, the picture's box in
  `strip`, the game's part in `split`; a video fitted from the original at the clip's rate with no repeated frame
  from `in`, with the gains `stock get` measured; a file too small stopped.
- A still's move: its own speed, a written one's, never past the limit.
- The pace rule lays no punch-in under a cutaway and counts it as a change; the opening report's still stretch agrees.
- The cut report's B-roll lines on a cutaway, the scrim over a bright one and the middle-frame sheet.
- Stills rendered over a video cutaway and a still cutaway through the command; the same plan under `calm` draws none.
No video is rendered whole: the inserts and the stand-in renders are a few seconds made by ffmpeg, the rest stills.
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from cutroom import broll, camera, captions, pace, plan as plans, profiles
from cutroom import report_cut as cut
from cutroom import report_opening as opening
from tests.fixture import FIXTURES, clip

ROOT = Path(__file__).resolve().parent.parent
W = json.loads((FIXTURES / "talk.words.json").read_text())["words"]
TALK = broll.rules({"profile": "talk"})


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def game(out, size=(1920, 1080), rate="30", seconds=4, start=2):
    """A moving picture: the fixture stream's game, scaled to `size` at `rate`."""
    ffmpeg("-ss", start, "-t", seconds, "-i", FIXTURES / "stream.mp4", "-an", "-vf",
           f"scale={size[0]}:{size[1]}:force_original_aspect_ratio=increase,crop={size[0]}:{size[1]},fps={rate}",
           "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p", out)
    return out


def stripes(out, size=(2400, 1350)):
    """A still of coloured stripes 100 px wide, darker towards the top."""
    w, h = size
    x = np.arange(w)
    img = np.zeros((h, w, 3), np.uint8)
    img[..., 0] = (x // 100 % 2 * 200)[None, :]
    img[..., 1] = (x * 7 % 255)[None, :]
    img[..., 2] = np.linspace(40, 220, h)[:, None]
    cv2.imwrite(str(out), img)
    return out


def talk_plan(**more):
    p = json.loads((FIXTURES / "talk.plan.json").read_text())
    p["source"]["video"], p["source"]["words"] = str(FIXTURES / "talk.mp4"), str(FIXTURES / "talk.words.json")
    return {**p, "profile": "talk", **more}


# A cutaway that keeps every rule on the fixture talk: from the cut 0.16 s before "Someone" (#17) to just after
# "wisdom." (#26), 2.65 s of 19.4 s.
GOOD = {"at": "#17-0.16", "for": 2.65, "shows": "a racing game", "also": ["kart racing", "video game race"],
        "src": "stock/moving.mp4", "in": 0.5, "slot": "s2"}


class Schema(unittest.TestCase):
    def test_a_cutaways_fields_pass_and_a_misspelt_one_names_the_nearest(self):
        still = {"at": "#77", "for": 2.4, "shows": "stripes", "src": "stock/stripes.jpg",
                 "move": {"from": [0.3, 0.5], "to": [0.5, 0.5], "zoom": 1.1}, "slot": "s3"}
        self.assertEqual(plans.check(talk_plan(broll=[GOOD, still])), [])
        self.assertEqual(plans.check(talk_plan(broll=[{**GOOD, "shws": "x"}])),
                         ["`broll[0].shws` is not a field of a plan; did you mean `broll[0].shows`"])
        self.assertEqual(plans.check(talk_plan(broll=[{**still, "move": {"form": [0, 0]}}])),
                         ["`broll[0].move.form` is not a field of a plan; did you mean `broll[0].move.from`"])

    def test_every_profile_reads_its_numbers_from_one_row(self):
        self.assertIsNone(broll.rules({}))
        self.assertEqual((TALK["share"], TALK["each"], TALK["word"], TALK["shortest"]), (0.125, [2, 4], 1.0, 1.2))
        self.assertEqual(TALK["word"], profiles.CUT_REPORT["brollWord"])
        self.assertEqual(TALK["moveMax"], profiles.CUT_REPORT["moveMax"])
        self.assertEqual(broll.rules({"profile": "stream"})["share"], 0)
        self.assertFalse(broll.rules({"profile": "story"})["clear"])
        self.assertEqual(broll.rules({"profile": "lecture"})["each"], [6, 20])


class Rules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name) / "talk"
        (d / "stock").mkdir(parents=True)
        game(d / "stock" / "moving.mp4")
        game(d / "stock" / "small.mp4", size=(640, 360))
        ffmpeg("-f", "lavfi", "-i", "color=c=gray:size=1920x1080:rate=30:duration=4", "-pix_fmt", "yuv420p",
               d / "stock" / "frozen.mp4")
        stripes(d / "stock" / "stripes.jpg")
        ffmpeg("-i", d / "stock" / "moving.mp4", "-vf", "fps=15,fps=30", "-c:v", "libx264", "-preset", "ultrafast",
               "-pix_fmt", "yuv420p", d / "stock" / "doubled.mp4")   # moving, every frame shown twice
        cls.dir = d

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def check(self, *entries, **more):
        return broll.check(talk_plan(broll=list(entries), **more), W, self.dir)

    def assert_breaks(self, entry, words, **more):
        said = self.check(entry, **more)
        self.assertTrue(any(words in s for s in said), f"{words!r} not in {said}")
        return said

    def test_a_cutaway_that_keeps_every_rule_passes(self):
        self.assertEqual(self.check(GOOD), [])
        tl = pace.Timeline(talk_plan(broll=[GOOD]), W)
        self.assertEqual(broll.spans(talk_plan(broll=[GOOD]), tl), [(6.346, 8.996)])
        self.assertIn("1 cutaway, 2.65 s of 19.42 s (13.6%); `talk` asks about 12.5%",
                      broll.summary(talk_plan(broll=[GOOD]), W))

    def test_it_starts_within_a_second_of_the_word_it_shows(self):
        said = self.assert_breaks({**GOOD, "at": "#24-1.5", "for": 2.47}, "starts -1.50 s from the word it shows (#24")
        self.assertIn("a cutaway starts within 1 s of its word", said[0])
        self.assert_breaks({**GOOD, "at": 6.4, "for": 2.6}, "`at` names no word")
        self.assertEqual(self.check({**GOOD, "at": "#20-0.9", "for": 2.67}), [])

    def test_it_runs_2_to_4_s_and_never_under_the_shortest_piece(self):
        said = self.check({**GOOD, "for": 1.0})
        self.assertTrue(any("shorter than the shortest piece (1.2 s)" in s for s in said), said)
        self.assertTrue(any("runs 1.00 s; under `talk` a cutaway runs 2 to 4 s" in s for s in said), said)
        self.assert_breaks({**GOOD, "for": 4.5}, "runs 4.50 s; under `talk` a cutaway runs 2 to 4 s")

    def test_it_ends_where_no_word_is_being_said(self):
        self.assert_breaks({**GOOD, "for": 2.5}, "ends at 8.85 s inside the word 'wisdom.'")

    def test_it_never_covers_the_opening_line_or_the_last_line(self):
        self.assert_breaks({**GOOD, "at": "#3", "for": 2.4}, 'covers the opening line, "A commencement address')
        self.assert_breaks({**GOOD, "at": "#90", "for": 2.5}, "covers the last line, \"But I'm not going to tell")

    def test_in_a_cold_open_neither_playing_of_the_pulled_line_is_covered(self):
        p = talk_plan()
        segs = p["segments"]
        p["edit"] = [{"words": [13, 16], "note": "cold open"}, {"words": [0, 31]}, {"words": [70, 102]}]
        p["segments"] = [segs[1], *segs]
        tl = pace.Timeline(p, W)
        zones = {what: (a, b) for a, b, what, _ in broll.clear_zones(p, tl)}
        self.assertEqual(set(zones), {"the opening line", "the last line", "the payoff (its first playing)",
                                      "the payoff (its second playing)"})
        self.assertAlmostEqual(zones["the payoff (its second playing)"][0], 1.482 + 4.86, delta=0.2)
        said = broll.check({**p, "broll": [{**GOOD, "at": "#14@2", "for": 2.0}]}, W, self.dir)
        self.assertTrue(any('covers the payoff (its second playing), "You provide the youth."' in s for s in said), said)
        said = broll.check({**p, "broll": [{**GOOD, "at": "#14", "for": 2.0}]}, W, self.dir)
        self.assertTrue(any("covers the payoff (its first playing)" in s for s in said), said)

    def test_the_cutaways_cover_about_an_eighth_and_far_over_warns(self):
        said = self.check(GOOD, {**GOOD, "at": "#77", "for": 3.02, "slot": "s4"})
        self.assertEqual(said, ["the cutaways cover 29.2% of the runtime, more than 1.5 times the 12.5% `talk` asks "
                                "for: take out the cutaways whose words are the least literal"])
        said = broll.check({**talk_plan(broll=[GOOD]), "profile": "stream"}, W, self.dir)
        self.assertTrue(any("under `stream` a clip takes none" in s for s in said), said)

    def test_its_file_is_large_enough_moves_from_in_and_runs_long_enough(self):
        self.assert_breaks({**GOOD, "src": "stock/small.mp4"}, "small.mp4 is 640x360; filling the 1080x1920 box "
                           "would enlarge it 5.33 times, past the 2 the profile allows")
        said = self.assert_breaks({**GOOD, "src": "stock/frozen.mp4"}, "its first five frames from `in` (0.5 s) change "
                                  "by [0.0, 0.0, 0.0, 0.0, 0.0], under 1")
        self.assertTrue(any("frames it plays from `in` (0.5 s) repeat the one before" in s for s in said), said)
        self.assertEqual(len(said), 2)
        said = self.assert_breaks({**GOOD, "src": "stock/doubled.mp4"}, "frames it plays from `in` (0.5 s) repeat the one "
                                  "before (ffmpeg's mpdecimate): choose a span of the file where none does")
        self.assert_breaks({**GOOD, "in": 3.0}, "its file runs 1.00 s from `in` (3 s), shorter than the cutaway's 2.65 s")
        self.assert_breaks({**GOOD, "src": "stock/none.mp4"}, "its file stock/none.mp4 is not there")

    def test_a_stills_move_is_slow(self):
        still = {**GOOD, "src": "stock/stripes.jpg", "in": None}
        self.assertEqual(self.check(still), [])
        self.assert_breaks({**still, "move": {"from": [0.2, 0.5], "to": [0.8, 0.5]}},
                           "its move crosses 0.716 of the frame's width a second in 9x16, faster than 0.143")

    def test_a_plan_that_names_no_profile_is_not_checked(self):
        broken = [{**GOOD, "at": "#0", "for": 9, "src": "stock/none.mp4"}]
        self.assertEqual(broll.check({**talk_plan(broll=broken), "profile": None}, W, self.dir), [])
        self.assertEqual(broll.spans({**talk_plan(broll=broken), "profile": None}, pace.Timeline(talk_plan(), W)), [])
        self.assertEqual(self.check(), [])

    def test_cutroom_plan_names_each_entry_that_breaks_a_rule_and_ends_with_4(self):
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(self.dir / "claude")}
        plan = self.dir / "plan.json"

        def run(p):
            plan.write_text(json.dumps(p))
            r = subprocess.run([str(ROOT / "cli" / "cutroom"), "plan", str(plan)], capture_output=True, text=True,
                               env=env, timeout=600)
            return r.returncode, r.stdout

        code, said = run(talk_plan(broll=[{**GOOD, "at": "#90", "for": 2.5}]))
        self.assertEqual(code, 4, said)
        self.assertIn("! broll 1 (s2) at #90: covers the last line", said)
        code, said = run(talk_plan())
        self.assertEqual(code, 0, said)
        self.assertNotIn("broll", said)


class Slots(unittest.TestCase):
    def camera_file(self, d, plan, sizes):
        """A camera file for the plan whose pieces take the crop widths `sizes`, the eyes level."""
        tl = pace.Timeline(plan, W)
        starts = [int(round(o * 30)) for o in [0.0, *tl.cuts]]
        n = int(round(tl.duration * 30))
        crop = [[0, 0, sizes[sum(f >= s for s in starts) - 1], 720] for f in range(n)]
        (d / "plate-9x16.camera.json").write_text(json.dumps({"fps": 30, "segStarts": starts, "crop": crop,
                                                             "face": [[540, 700]] * n}))

    def test_the_joins_no_framing_hides_and_the_still_stretches(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            p = talk_plan()
            found, notes = broll.slots(p, W, d)
            self.assertEqual([(s["kind"], s["from"], s["to"]) for s in found],
                             [("still", 0.0, 4.864), ("still", 6.346, 10.81), ("still", 12.75, 19.416)])
            self.assertIn("plate-9x16.camera.json, which a render or `cutroom stills` writes", notes[0])
            self.assertEqual(found[1]["words"], "Someone comes up here to be the voice of wisdom. That's supposed to be me.")
            self.assertEqual(found[0]["clear"], [("the opening line", 0.0, 4.5)])
            # The calm camera alternates 1.0 and 1.12 at each cut; one join here changes the size by 15 percent.
            self.camera_file(d, p, [607.5, 680.4, 607.5, 698.6, 623.8])
            found, notes = broll.slots({**p, "profile": None}, W, d)
            self.assertEqual(notes, [])
            self.assertEqual([(s["id"], s["kind"], s["from"]) for s in found],
                             [("s1", "join", 4.867), ("s2", "join", 6.333), ("s3", "join", 12.733)])
            self.assertEqual(found[0]["why"], "the framing changes by 12%, under 15%")
            self.assertEqual(found[0]["words"], "A commencement address is meant to be a dance between youth and "
                                                "wisdom. You provide the youth.")
            said = broll.describe(found[1])
            self.assertTrue(said.startswith("s2   join  6.33 s "), said)
            self.assertIn(' the framing changes by 12%, under 15%\n       "You provide the youth. Someone comes up', said)


class Resolve(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name) / "clip"
        (cls.dir / "stock" / "originals").mkdir(parents=True)
        (cls.dir / "public").mkdir()
        game(cls.dir / "stock" / "moving.mp4")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def stage(self, path):
        dst = self.dir / "public" / Path(path).name
        if not dst.exists():
            os.link(path, dst)
        return dst.name

    def resolve(self, fmt, props=None, entries=(GOOD,)):
        p = talk_plan(broll=list(entries))
        return broll.resolve(p, pace.Timeline(p, W), fmt, props or {}, 30, self.dir, self.stage)

    def test_each_format_gives_the_cutaway_its_box(self):
        self.assertEqual(broll.box("9x16", {}), ([0, 0, 1080, 1920], True))
        self.assertEqual(broll.box("16x9", {}), ([0, 0, 1920, 1080], True))
        self.assertEqual(broll.box("9x16", {"strip": {"box": [65, 432, 950, 534]}}), ([65, 432, 950, 534], True))
        split = {"split": {"face": {"box": [0, 544, 1080, 608]}, "game": {"box": [0, 1152, 1080, 768]}}}
        self.assertEqual(broll.box("9x16", split), ([0, 1152, 1080, 768], False))
        self.assertIsNone(broll.resolve({**talk_plan(broll=[GOOD]), "profile": None}, None, "9x16", {}, 30, self.dir, None))

    def test_a_video_is_fitted_to_each_box_from_in_at_the_clips_rate(self):
        for fmt, props, size in (("9x16", None, (1080, 1920)), ("16x9", None, (1920, 1080)),
                                 ("9x16", {"strip": {"box": [65, 432, 950, 534]}}, (950, 534))):
            with self.subTest(fmt=fmt, size=size):
                [c] = self.resolve(fmt, props)
                self.assertEqual((c["from"], c["to"], c["word"], c["slot"]), (6.346, 8.996, 6.506, "s2"))
                self.assertEqual(c["box"][2:], list(size))
                made = self.dir / "public" / c["visual"]["src"]
                w, h, rate, seconds = broll.probe(made)
                self.assertEqual(((w, h), rate), (size, 30))
                self.assertAlmostEqual(seconds, 2.65 + 1 / 30, delta=0.04)
                self.assertEqual(camera.repeated_frames(made)[0], 0)
                self.assertAlmostEqual(c["enlarge"], broll.enlargement((1920, 1080), size), places=3)
        # Its first frame is the source's at `in`, not its first.
        [c] = self.resolve("16x9")
        made = self.dir / "public" / c["visual"]["src"]
        first = opening.read_frame(made, 0).astype(int)
        at_in = opening.read_frame(self.dir / "stock" / "moving.mp4", 0.5).astype(int)
        at_0 = opening.read_frame(self.dir / "stock" / "moving.mp4", 0.0).astype(int)
        self.assertLess(np.abs(first - at_in).mean(), 4)
        self.assertGreater(np.abs(first - at_0).mean(), 10)

    def test_a_fetched_file_is_cropped_from_its_original_with_the_gains_get_measured(self):
        stock = self.dir / "stock"
        # `stock get` kept the original at its own size and wrote the upright crop, which alone is too small for 16:9.
        game(stock / "originals" / "nasa-x-1920x1080-0s-4s.mp4", seconds=3)
        game(stock / "nasa-x.mp4", size=(540, 960), seconds=3)
        (stock / "originals" / "nasa-x.json").write_text(json.dumps(
            {"file": "stock/nasa-x.mp4", "original": "stock/originals/nasa-x-1920x1080-0s-4s.mp4",
             "gains": [1.2, 1.0, 0.8], "from": 0, "seconds": 4}))
        [c] = self.resolve("16x9", entries=[{**GOOD, "src": "stock/nasa-x.mp4"}])
        made = self.dir / "public" / c["visual"]["src"]
        self.assertEqual(broll.probe(made)[:2], (1920, 1080))
        self.assertEqual(c["enlarge"], 1.0)
        mine = opening.read_frame(made, 0).reshape(-1, 3).mean(axis=0)
        theirs = opening.read_frame(stock / "originals" / "nasa-x-1920x1080-0s-4s.mp4", 0.5).reshape(-1, 3).mean(axis=0)
        self.assertGreater(mine[2] / theirs[2], 1.08)   # red raised (BGR)
        self.assertLess(mine[0] / theirs[0], 0.92)      # blue lowered

    def test_a_file_too_small_for_its_box_stops_the_render(self):
        game(self.dir / "stock" / "small.mp4", size=(640, 360), seconds=3)
        with self.assertRaises(broll.BrollError) as e:
            self.resolve("9x16", entries=[{**GOOD, "src": "stock/small.mp4"}])
        self.assertIn("broll 1 (s2) at #17-0.16: small.mp4 is 640x360; filling the 1080x1920 box would enlarge it "
                      "5.33 times, past the 2 the profile allows: fetch a larger file", str(e.exception))

    def test_a_rate_near_the_clips_plays_its_own_frames_with_none_repeated(self):
        game(self.dir / "stock" / "ntsc.mp4", rate="30000/1001", seconds=3)
        self.assertEqual(camera.rate_filter(29.97, 30), "setpts=N/(30*TB),fps=30")
        self.assertIsNone(camera.rate_filter(30, 30))
        self.assertEqual(camera.rate_filter(60, 30), "fps=30")
        [c] = self.resolve("9x16", entries=[{**GOOD, "src": "stock/ntsc.mp4"}])
        made = self.dir / "public" / c["visual"]["src"]
        self.assertEqual(broll.probe(made)[2], 30)
        self.assertEqual(camera.repeated_frames(made)[0], 0)


class StillMove(unittest.TestCase):
    def test_a_still_pans_along_its_longer_side_at_its_own_slow_speed(self):
        speed, limit = TALK["still"], TALK["enlargeMax"]
        self.assertLess(speed, TALK["moveMax"])
        for size, box, along in (((2400, 1350), (1080, 1920), 0), ((1350, 2400), (1920, 1080), 1)):
            k, a, b = broll.still_move(size, box, 2.5, None, speed, limit)
            self.assertAlmostEqual(k, broll.enlargement(size, box))
            self.assertAlmostEqual(broll.move_speed(a, b, box[0], 2.5), speed)
            self.assertEqual(a[1 - along], b[1 - along])
            # Every frame of the move stays inside the still.
            for c in (a, b):
                self.assertTrue(box[0] - size[0] * k - 1e-6 <= c[0] <= 1e-6 and box[1] - size[1] * k - 1e-6 <= c[1] <= 1e-6)

    def test_a_still_of_the_frames_shape_is_enlarged_for_room_up_to_the_limit(self):
        k, a, b = broll.still_move((1080, 1920), (1080, 1920), 2.5, None, 0.12, 2.0)
        self.assertAlmostEqual(k, 1.3)
        self.assertAlmostEqual(broll.move_speed(a, b, 1080, 2.5), 0.12)
        k, a, b = broll.still_move((540, 960), (1080, 1920), 2.5, None, 0.12, 2.0)
        self.assertEqual((k, broll.move_speed(a, b, 1080, 2.5)), (2.0, 0.0))

    def test_a_written_move_goes_where_it_says(self):
        k, a, b = broll.still_move((2400, 1350), (1080, 1920), 2.0, {"from": [0.4, 0.5], "to": [0.5, 0.5], "zoom": 1.1},
                                   0.12, 2.0)
        self.assertAlmostEqual(k, 1920 / 1350 * 1.1)
        self.assertAlmostEqual(540 - a[0], 0.4 * 2400 * k)
        self.assertAlmostEqual(broll.move_speed(a, b, 1080, 2.0), 0.1 * 2400 * k / 1080 / 2.0)


class Pace(unittest.TestCase):
    def test_no_punch_in_is_laid_under_a_cutaway_and_it_is_a_change_of_picture(self):
        bare = talk_plan()
        pace.fill(bare, W)
        self.assertIn("#26", [z["t"] for z in bare["camera"]["zooms"]])   # 8.43 s, inside 6.35 to 10.81
        p = talk_plan(broll=[GOOD])
        pace.fill(p, W)
        tl = pace.Timeline(p, W)
        for z in p["camera"]["zooms"]:
            self.assertFalse(6.346 < tl.ref(z["t"]) < 8.996, z)
        self.assertNotIn("#26", [z["t"] for z in p["camera"]["zooms"]])
        changes = pace.changes(p, tl, "9x16")
        self.assertTrue({6.346, 8.996} <= set(changes))
        # Under calm the list is not drawn, so it changes nothing.
        calm = {**talk_plan(broll=[GOOD]), "profile": None}
        self.assertEqual(pace.changes(calm, tl, "9x16"), pace.changes({**calm, "broll": []}, tl, "9x16"))

    def test_the_opening_report_counts_the_cutaway_as_the_pace_rule_does(self):
        p = talk_plan(broll=[GOOD])
        tl = pace.Timeline(p, W)
        marks = pace.changes(p, tl, "9x16")
        changes = [{"t": t} for t in marks if not 6.346 <= t <= 8.996]   # the render's changes, without the cutaway's
        stretches = opening.still_stretches(changes, tl.duration, [(6.346, 8.996)])
        self.assertNotIn((6.346, 8.996), stretches)
        self.assertIn((8.996, 10.81), stretches)
        rule = [(a, b) for a, b in zip([0.0, *marks], [*marks, tl.duration]) if not (6.346 <= a and b <= 8.996)]
        self.assertEqual([(round(a, 3), round(b, 3)) for a, b in stretches], [(round(a, 3), round(b, 3)) for a, b in rule])


class Clip:
    """What the cut report reads of a stand-in render and its props."""

    def __init__(self, video, cuts, folder=None):
        self.video, self.fps, self.W, self.H, self.fmt = video, 30.0, 1080, 1920, "9x16"
        self.props = {"layout": [], "broll": cuts, "fps": 30}
        self.plan = {"layout": {}}
        self.dir = folder

    def span_at(self, t):
        return opening.span_at(self.props, t)


class Report(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.dir = Path(cls.tmp.name)
        game(d / "game.mp4", size=(1080, 1920), seconds=4)
        # A stand-in render: grey, the game laid over it from 1.0 to 2.5 s, then grey again, muxed with its sound as
        # render.py muxes a clip (the picture copied beside the sound), where a reader that seeks half a frame early
        # gets the first frame twice.
        ffmpeg("-f", "lavfi", "-i", "color=c=0x404040:size=1080x1920:rate=30:duration=4", "-i", d / "game.mp4",
               "-filter_complex", "[1:v]setpts=PTS-STARTPTS+1/TB[g];[0:v][g]overlay=enable='between(t,1,2.5)':"
               "eof_action=pass[v]", "-map", "[v]", "-t", "4", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt",
               "yuv420p", d / "picture.mp4")
        ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=4:sample_rate=48000", "-c:a", "aac", d / "sound.m4a")
        ffmpeg("-i", d / "picture.mp4", "-i", d / "sound.m4a", "-map", "0:v", "-map", "1:a", "-c", "copy", "-shortest",
               "-movflags", "+faststart", d / "render.mp4")
        # The game at 15 frames a second played at 30: every frame twice.
        ffmpeg("-i", d / "game.mp4", "-vf", "fps=15,fps=30", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt",
               "yuv420p", d / "doubled.mp4")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def cutaway(self, a, b, word, box=(0, 0, 1080, 1920)):
        return {"from": a, "to": b, "at": "#3", "word": word, "box": list(box), "covers": True, "slot": "s1",
                "visual": {"kind": "video", "src": "game.mp4"}}

    def test_motion_at_the_start_repeated_frames_and_the_word(self):
        t = cut.judged_by("talk")
        good = Clip(self.dir / "render.mp4", [self.cutaway(1.0, 2.5, 0.6)])
        for line in (cut.line_broll_motion(good, t, True), cut.line_repeats(good, t, True),
                     cut.line_broll_word(good, t, True)):
            self.assertEqual(line["level"], "pass", line)
        self.assertEqual(cut.line_repeats(good, t, True)["data"]["inserts"][0]["frames"], 45)
        # The five changes are those between the cutaway's own first six frames, frames 30 to 35 of the file.
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.dir / "render.mp4"), "-vf", "scale=270:480", "-f",
                              "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
        fr = np.frombuffer(raw, np.uint8).reshape(-1, 480, 270).astype(np.int16)[30:36]
        own = [round(float(np.abs(fr[k + 1] - fr[k]).mean()), 2) for k in range(5)]
        self.assertEqual(cut.line_broll_motion(good, t, True)["data"]["inserts"][0]["diffs"], own)
        self.assertIn("+0.40 s from #3 at 1.0 s", cut.line_broll_word(good, t, True)["detail"])
        # A cutaway laid over the grey does not move; one that starts 2 s after its word is too late.
        still = Clip(self.dir / "render.mp4", [self.cutaway(2.6, 3.6, 0.6)])
        self.assertEqual(cut.line_broll_motion(still, t, True)["level"], "warn")
        self.assertIn("starts +2.00 s from #3", cut.line_broll_word(still, t, True)["detail"])
        doubled = Clip(self.dir / "doubled.mp4", [self.cutaway(0.5, 2.0, 0.2)])
        self.assertEqual(cut.line_repeats(doubled, t, True)["level"], "warn")
        # Inside its box: a box over the grey part of the frame alone does not move.
        boxed = Clip(self.dir / "render.mp4", [self.cutaway(1.0, 2.5, 0.6)])
        self.assertEqual(cut.insert_box(boxed, cut.inserts(boxed)[0]), (0, 0, 1080, 1920))
        self.assertEqual(opening.span_at(boxed.props, 1.5)["mode"], "broll")
        self.assertIsNone(opening.span_at({**boxed.props, "broll": [{**boxed.props["broll"][0], "covers": False}]}, 1.5))

    def test_the_scrim_over_a_cutaway_is_measured_on_its_own_frames(self):
        d = self.dir / "scrim"
        (d / "public").mkdir(parents=True, exist_ok=True)
        ffmpeg("-f", "lavfi", "-i", "color=c=black:size=1080x1920:rate=30:duration=3", "-pix_fmt", "yuv420p",
               d / "public" / "plate.mp4")
        cv2.imwrite(str(d / "public" / "white.png"), np.full((2200, 1300, 3), 250, np.uint8))
        white = {"from": 1.0, "to": 2.5, "box": [0, 0, 1080, 1920], "covers": True,
                 "visual": {"kind": "still", "src": "white.png", "size": [1300 * 0.9, 2200 * 0.9],
                            "from": [-50.0, -30.0], "to": [-60.0, -30.0]}}
        props = {"format": "9x16", "fps": 30, "durationInFrames": 90, "palette": "paper", "plate": "plate.mp4",
                 "broll": [white]}
        seen = captions.under(d, "9x16", props, (1080, 1920))
        box = [65, 1100, 950, 150]
        dark = captions.page_lum(seen, box, 0.1, 0.4, (1080, 1920))
        bright = captions.page_lum(seen, box, 1.2, 2.2, (1080, 1920))
        self.assertLess(dark, 0.01)
        self.assertGreater(bright, 0.9)
        text = opening.palettes()["paper"]["text"]
        alpha = captions.scrim_alpha(text, 0.55, bright, captions.SCRIM["bg"], 4.5)
        self.assertGreaterEqual(alpha, 0.6)
        r, g, b, _ = captions.rgb_of(captions.SCRIM["bg"])
        grey = alpha * (r + g + b) / 3 + (1 - alpha) * captions.lum_to_grey(bright)
        self.assertGreaterEqual(captions.reads(text, 0.55, grey), 4.5)
        self.assertEqual(captions.scrim_alpha(text, 0.55, dark, captions.SCRIM["bg"], 4.5), 0.0)

    def test_the_middle_frame_sheet_shows_each_cutaway_without_its_captions(self):
        d = self.dir / "sheet"
        (d / "public").mkdir(parents=True, exist_ok=True)
        stripes(d / "public" / "stripes.jpg")
        os.link(self.dir / "game.mp4", d / "public" / "game.mp4")
        k, a, b = broll.still_move((2400, 1350), (1080, 1920), 2.0, None, 0.12, 2.0)
        props = {"fps": 30, "broll": [
            {**self.cutaway(1.0, 2.5, 0.6), "slot": "s2"},
            {"from": 4.0, "to": 6.0, "box": [0, 0, 1080, 1920], "covers": True, "slot": "s5",
             "visual": {"kind": "still", "src": "stripes.jpg", "size": [2400 * k, 1350 * k], "from": a, "to": b}}]}
        out = broll.sheet(d, props, d / "renders" / "x-9x16.broll.jpg")
        sheet = cv2.imread(str(out))
        self.assertEqual(sheet.shape[:2], (388, 2 * 220))
        middle = cv2.cvtColor(broll.picture_at(d, props["broll"][1], 5.0, (216, 384), 30), cv2.COLOR_RGB2BGR)
        def blocks(img):   # the picture in blocks of 8 px, so the sheet's JPEG does not count
            return cv2.resize(img, (img.shape[1] // 8, img.shape[0] // 8), interpolation=cv2.INTER_AREA).astype(int)

        tile = sheet[2 + 40:2 + 344, 220 + 2:220 + 218]
        self.assertLess(np.abs(blocks(tile) - blocks(middle[40:344])).mean(), 4)
        game_mid = opening.read_frame(d / "public" / "game.mp4", 0.733, (216, 384))
        self.assertLess(np.abs(blocks(sheet[2 + 40:2 + 344, 2:218]) - blocks(game_mid[40:344])).mean(), 4)
        self.assertIsNone(broll.sheet(d, {"fps": 30}, d / "none.jpg"))


class Render(unittest.TestCase):
    """Stills of the fixture talk with a video cutaway and a still cutaway, through the command."""

    def cutroom(self, *args, codes=(0,)):
        r = subprocess.run([str(ROOT / "cli" / "cutroom"), *map(str, args)], capture_output=True, text=True,
                           env=self.env, timeout=1200)
        self.assertIn(r.returncode, codes, r.stdout[-3000:] + r.stderr[-3000:])
        return r.stdout

    def test_stills_over_a_video_cutaway_and_a_still_cutaway(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = clip("talk", tmp)
            d = plan.parent
            self.env = {**os.environ, "CLAUDE_CONFIG_DIR": str(Path(tmp) / "claude")}
            (d / "stock").mkdir()
            game(d / "stock" / "moving.mp4")
            stripes(d / "stock" / "stripes.jpg")
            still = {"at": "#77", "for": 2.4, "shows": "stripes", "src": "stock/stripes.jpg", "slot": "s4"}
            p = json.loads(plan.read_text())
            plan.write_text(json.dumps({**p, "profile": "talk", "layout": {"9x16": {"use": "speaker"}},
                                        "broll": [GOOD, still]}, indent=2))
            said = self.cutroom("plan", plan, codes=(4,))   # two cutaways cover more than talk's share and nothing else
            printed = said.split("files written:")[0]   # the command then lists the warnings again
            self.assertEqual([x for x in printed.splitlines() if x.startswith("  ! ")],
                             ["  ! the cutaways cover 24.2% of the runtime, more than 1.5 times the 12.5% `talk` asks "
                              "for: take out the cutaways whose words are the least literal"])
            props_path = d / "props-9x16.json"
            self.cutroom("stills", plan, "7.67,15.4", "--no-retime")
            props = json.loads(props_path.read_text())
            cuts = props["broll"]
            self.assertEqual([(c["box"], c["covers"], c["visual"]["kind"]) for c in cuts],
                             [([0, 0, 1080, 1920], True, "video"), ([0, 0, 1080, 1920], True, "still")])
            for t, c in (("7.67", cuts[0]), ("15.4", cuts[1])):
                with self.subTest(t=t):
                    drawn = cv2.imread(str(d / "renders" / f"still-9x16-{t}.png")).astype(int)
                    want = cv2.cvtColor(broll.picture_at(d, c, float(t), (1080, 1920), 30), cv2.COLOR_RGB2BGR).astype(int)
                    # Above the captions the frame is the cutaway's own picture; the captions are drawn over it.
                    self.assertLess(np.abs(drawn[:1000] - want[:1000]).mean(), 10)
                    self.assertGreater(np.abs(drawn[1000:1300] - want[1000:1300]).max(), 100)
            self.assertEqual(len(props["captions"]["scrims"]), len(opening.caption_pages(
                opening.Clip(d, "9x16", video=d / "renders" / "none.mp4"))[0]))

            # The same plan under calm: the list is not drawn and the frame is the speaker's.
            p = json.loads(plan.read_text())
            plan.write_text(json.dumps({**p, "profile": None}, indent=2))
            said = self.cutroom("stills", plan, "7.67", "--no-retime")
            self.assertIn("this plan names none, so it is drawn as before, without it", said)
            self.assertNotIn("broll", json.loads(props_path.read_text()))
            calm = cv2.imread(str(d / "renders" / "still-9x16-7.67.png")).astype(int)
            want = cv2.cvtColor(broll.picture_at(d, cuts[0], 7.67, (1080, 1920), 30), cv2.COLOR_RGB2BGR).astype(int)
            self.assertGreater(np.abs(calm[:1000] - want[:1000]).mean(), 30)


if __name__ == "__main__":
    unittest.main()
