"""The opening rules and the pace rule (DESIGN.md 4.1 items 2 to 4, 4.2 items 1 to 3, 4.3 items 1, 2 and 6; DESIGN-2.md
4.2 and section 10 item 3).

- candidates.py gates the opening under a profile (OPEN-SLOW, OPEN-FLAT, NO-LAYER, LENGTH, FIRST-FRAME) and stays as it
  was under `calm`.
- NO-LAYER and the Adds check of `cutroom titles` are one rule (cutroom/titles.py repeat_share).
- edl.py under `talk`: the head of the first part within 0.25 s of its first word, the pauses of the first 8 s cut at
  0.45 s and later ones at 0.7 s, the last part ending within 0.8 s of its last word unless it carries a tail. Under
  every profile it warns where a piece starts or ends on a word the transcript gives no length.
- The pace rule: no still stretch over 3 s in the first 8 s or over 6 s after, a second run changes nothing, a
  hand-written zoom is never touched, `calm` gets none, `stream` gets one punch-in at its strongest mark.
- reframe.py: the opening shot frames the face at up to 26 percent with the crop enlarged no more than twice and
  releases at the first cut; the pace rule's punch-ins keep that limit; a fixed rectangle punches in only where it
  holds the face.
- The first-frame score and the cover's time.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from cutroom import firstframe, pace, plan as plans, profiles, titles
from tests.fixture import FIXTURES

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / ".venv" / "bin" / "python"
from cutroom import edl  # noqa: E402
from cutroom.audiosrc import AudioSrc  # noqa: E402

W = json.loads((FIXTURES / "talk.words.json").read_text())["words"]


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def stretches(plan, words, fmt="9x16"):
    """[(start, length)] of every still stretch of a plan, as the pace rule lists the changes of picture."""
    tl = pace.Timeline(plan, words)
    marks = [0.0, *pace.changes(plan, tl, fmt), tl.duration]
    return [(a, b - a) for a, b in zip(marks, marks[1:])]


class Candidates(unittest.TestCase):
    """candidates.py on the fixture talk, in a folder of its own with a brief."""

    def run_find(self, cands, brief=None, *flags):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "candidates.json").write_text(json.dumps(cands))
            shutil.copy(FIXTURES / "talk.words.json", d / "transcript.words.json")
            if brief:
                (d / "brief.json").write_text(json.dumps(brief))
            r = subprocess.run([str(PY), "-m", "cutroom.candidates", str(d / "candidates.json"), *map(str, flags)],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            return {c["id"]: c["_resolved"] for c in json.loads((d / "candidates.json").read_text())}

    def kinds(self, resolved):
        return {w.split()[0] for w in resolved["warnings"]}

    def test_the_opening_gates_under_talk(self):
        out = self.run_find([
            # 13 words over 4.3 s, nothing in its first 3 s, no line for the first frame, 11 s long.
            {"id": "slow", "edit": [{"words": [0, 31]}]},
            # A name in its first 3 s, a short first sentence; the layer adds what the words do not.
            {"id": "lifted", "edit": [{"words": [57, 102]}], "layer": "Sandberg at Berkeley:\nwhat a speech is for",
             "opening": {"words": [57, 62], "cold": False}, "hookFamily": "hook:mystery"},
            # The same opening with a layer that repeats it and an `opening` the edit does not start on.
            {"id": "echo", "edit": [{"words": [57, 102]}], "layer": "and hopefully post them on Instagram",
             "opening": {"words": [70, 76]}},
            # A changed word does not hide a repeat: five of its six words are said, in order.
            {"id": "changed", "edit": [{"words": [57, 102]}], "layer": "and hopefully post it on Instagram"},
        ], {"profile": "talk", "length": [30, 75]})
        self.assertTrue({"OPEN-SLOW", "OPEN-FLAT", "NO-LAYER", "LENGTH"} <= self.kinds(out["slow"]), out["slow"])
        self.assertEqual(out["slow"]["opening"]["words"], 13)
        self.assertNotIn("OPEN-SLOW", self.kinds(out["lifted"]))
        self.assertNotIn("OPEN-FLAT", self.kinds(out["lifted"]))
        self.assertNotIn("NO-LAYER", self.kinds(out["lifted"]))
        self.assertNotIn("OPENING", self.kinds(out["lifted"]))
        self.assertIn("a name ('Instagram.')", out["lifted"]["opening"]["lift"])
        self.assertTrue({"NO-LAYER", "OPENING"} <= self.kinds(out["echo"]), out["echo"])
        self.assertIn("NO-LAYER 83% of the line's words are the first 3 s spoken, in order, so it adds nothing the "
                      "footage lacks", out["changed"]["warnings"])

    def test_no_layer_and_the_titles_adds_check_are_one_rule(self):
        """The fixture talk's first 3 s say "A commencement address is meant to be a dance"."""
        self.assertEqual(titles.repeat_share("Show me the Stripe dashboard", "show me their Stripe dashboard".split()), 0.8)
        plan = json.loads((FIXTURES / "talk.plan.json").read_text())
        lines = ["A commencement address is meant to be a dance", "The commencement address is meant to be a dance",
                 "Sheryl Sandberg at Berkeley, a year after her loss"]
        out = self.run_find([{"id": f"c{n}", "edit": plan["edit"], "layer": line} for n, line in enumerate(lines)],
                            {"profile": "talk"})
        cx = titles.Context({**plan, "profile": "talk"}, W, ["shorts"])
        for n, line in enumerate(lines):
            fails = bool(titles.check_adds({"goes": "layer", "text": line}, cx))
            self.assertEqual("NO-LAYER" in self.kinds(out[f"c{n}"]), fails, line)
            self.assertEqual(fails, n < 2, line)

    def test_length_takes_min_and_max_from_the_flags(self):
        out = self.run_find([{"id": "a", "edit": [{"words": [0, 31]}]}], None, "--min", "15", "--max", "40")
        self.assertTrue(any(w.startswith("LENGTH") and w.endswith("outside the 15 to 40 s the brief names")
                            for w in out["a"]["warnings"]), out["a"]["warnings"])

    def test_calm_gates_no_opening(self):
        out = self.run_find([{"id": "slow", "edit": [{"words": [0, 31]}]}])
        self.assertEqual(self.kinds(out["slow"]) & {"OPEN-SLOW", "OPEN-FLAT", "NO-LAYER", "FIRST-FRAME"}, set())
        self.assertNotIn("opening", out["slow"])

    def test_a_first_frame_with_no_face_is_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            blank = Path(tmp) / "blank.mp4"
            ffmpeg("-f", "lavfi", "-i", "testsrc=size=640x360:rate=6:duration=3", "-pix_fmt", "yuv420p", blank)
            out = self.run_find([{"id": "a", "edit": [{"words": [0, 31]}]}], {"profile": "talk"}, "--video", blank)
            self.assertIn("FIRST-FRAME", self.kinds(out["a"]))
            self.assertEqual(out["a"]["opening"]["firstFrame"], 0.0)
            out = self.run_find([{"id": "a", "edit": [{"words": [0, 31]}]}], {"profile": "talk"}, "--video",
                                FIXTURES / "talk.mp4")
            self.assertNotIn("FIRST-FRAME", self.kinds(out["a"]))
            self.assertGreaterEqual(out["a"]["opening"]["firstFrame"], 0.9)


class Cut(unittest.TestCase):
    """edl.py's cut points under `talk` against `calm`."""

    SRC = AudioSrc({"video": str(FIXTURES / "talk.mp4")})

    def resolve(self, edit, profile, check_audio=False, **plan):
        settings = edl.cut_settings({"profile": profile, **plan})
        return edl.resolve(edit, W, self.SRC, check_audio=check_audio, **settings)

    def test_calm_reads_as_before(self):
        self.assertEqual(edl.cut_settings({}), {"max_pause": 0.7, "early": None, "lead": 0.1, "tail": 0.22, "min_run": 0.0,
                                                "head": 0.45, "end": 0.6})
        committed = json.loads((FIXTURES / "talk.plan.json").read_text())
        self.assertEqual(self.resolve(committed["edit"], "calm", check_audio=True), committed["segments"])

    def test_the_pauses_of_the_first_8_s_are_cut_harder(self):
        # "life." -> "You" (0.53 s) starts about 6 s into this edit; "air." -> "You" (0.69 s) about 8.7 s in.
        talk = self.resolve([{"words": [17, 56]}], "talk")
        calm = self.resolve([{"words": [17, 56]}], "calm")
        starts = [s["w"][0] for s in talk]
        self.assertIn(42, starts)          # cut under talk, in the first 8 s
        self.assertNotIn(49, starts)       # kept: 0.69 s is under talk's 0.7 s after 8 s
        self.assertNotIn(42, [s["w"][0] for s in calm])
        self.assertEqual(edl.cut_settings({"profile": "talk"})["early"], (8.0, 0.45))
        # A plan's own maxPause wins over the profile's budget.
        self.assertIsNone(edl.cut_settings({"profile": "talk", "maxPause": 0.5})["early"])
        self.assertNotIn(42, [s["w"][0] for s in self.resolve([{"words": [17, 56], "maxPause": 0.7}], "talk")])

    def test_speech_starts_at_once_and_the_ending_is_short(self):
        for first in (13, 17, 32, 63, 70, 77):
            seg = self.resolve([{"words": [first, first + 6]}], "talk", check_audio=True)[0]
            self.assertGreaterEqual(seg["a"], W[first]["s"] - 0.25 - 1e-6, first)
        segs = self.resolve([{"words": [57, 62]}], "talk", check_audio=True)
        self.assertLessEqual(segs[-1]["b"] - W[62]["e"], 0.8)
        tail = self.resolve([{"words": [57, 62], "tail": 1.2}], "talk", check_audio=True)
        self.assertGreater(tail[-1]["b"] - W[62]["e"], 0.8)


    def test_a_piece_on_a_word_with_no_length_is_warned(self):
        # "take a million photos": the transcript stacks "million photos" at 19.746 s, while the recording says them
        # from about 19.75 to 21.1 s, so a piece that ends on "photos" ends before it is said.
        self.assertTrue(edl.untimed(W, 55) and edl.untimed(W, 56))
        self.assertFalse(edl.untimed(W, 54) or edl.untimed(W, 57) or edl.untimed(W, 72))
        segs = self.resolve([{"words": [49, 56]}, {"words": [57, 62]}], "talk")
        notes = edl.untimed_edges(segs, W)
        self.assertEqual(len(notes), 1, notes)
        self.assertTrue(notes[0].startswith("the piece #49 to #56 ends on #56 'photos': the transcript gives "
                                            "\"million photos\" (#55 to #56) no length at 19.75 s"), notes[0])
        self.assertEqual(edl.untimed_edges(self.resolve([{"words": [57, 102]}], "calm"), W), [])


class Pace(unittest.TestCase):
    def plan(self, profile="talk", **more):
        p = json.loads((FIXTURES / "talk.plan.json").read_text())
        return {**p, "profile": profile, "layer": {"text": "What a commencement\nspeech is for"}, **more}

    def assert_within(self, plan):
        for start, length in stretches(plan, W):
            limit = 3 if start < profiles.FIRST else 6
            self.assertLessEqual(length, limit + 1e-6, f"{length:.2f} s from {start:.2f} s")

    def test_talk_fills_every_long_stretch_and_a_second_run_changes_nothing(self):
        p = self.plan()
        self.assertTrue(any(n > 3 for _, n in stretches(p, W)))
        added, notes = pace.fill(p, W)
        self.assertTrue(added)
        self.assertEqual(notes, [])
        self.assertTrue(all(z["auto"] and z["z"] == 1.15 and z["kind"] == "punch" for z in p["camera"]["zooms"]))
        self.assert_within(p)
        once = json.dumps(p, sort_keys=True)
        pace.fill(p, W)
        self.assertEqual(json.dumps(p, sort_keys=True), once)
        self.assertEqual(plans.check(p), [])

    def test_a_hand_written_zoom_is_never_touched(self):
        hand = {"t": "#90", "z": 1.12, "kind": "punch"}
        push = {"t": "#77", "z": 1.05, "kind": "push", "dur": 3}
        p = self.plan(camera={"cutZoom": [1.0, 1.12], "zooms": [push, hand]})
        pace.fill(p, W)
        zooms = p["camera"]["zooms"]
        self.assertEqual(zooms[:2], [push, hand])
        self.assertTrue(all(z.get("auto") for z in zooms[2:]))
        self.assertEqual(p["camera"]["cutZoom"], [1.0, 1.12])
        self.assert_within(p)
        # The hand-written punch-in counts as a change, so no auto punch-in lands on top of it.
        self.assertNotIn("#90", [z["t"] for z in zooms[2:]])

    def test_calm_and_promo_get_none(self):
        for profile in ("calm", "promo", "lecture"):
            p = self.plan(profile)
            self.assertEqual(pace.fill(p, W), ([], []), profile)
            self.assertNotIn("camera", p)

    def test_a_stream_gets_one_punch_in_at_its_strongest_mark(self):
        p = self.plan("stream")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(pace.fill(p, W, tmp)[0], [])
            # Two marks in the edit; the strongest at 34.0 s of the source plays at 1.09 + ... of the edit.
            (Path(tmp) / "marks.json").write_text(json.dumps({"marks": [
                {"kind": "loud", "from": 19.0, "to": 20.0, "strength": 0.4},
                {"kind": "loud", "from": 34.0, "to": 35.0, "strength": 0.9}]}))
            added, _ = pace.fill(p, W, tmp)
        tl = pace.Timeline(p, W)
        self.assertEqual(len(added), 1)
        self.assertAlmostEqual(added[0]["t"], tl.source_to_edit(34.0)[0], delta=0.01)


class Camera(unittest.TestCase):
    """reframe.py --dry on a 4K picture with a face 110 px wide at its centre."""

    FACE = 110

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.video = self.d / "uhd.mp4"
        ffmpeg("-f", "lavfi", "-i", "color=c=gray:size=3840x2160:rate=30:duration=0.1", "-pix_fmt", "yuv420p", self.video)
        f = self.FACE
        subject = {"x": 1920 - f / 2, "y": 820, "w": f, "h": f * 1.25, "cx": 1920, "cy": 820 + f * 0.62, "score": 0.9,
                   "eyes": [1897, 870, 1943, 870]}
        times = [round(k / 6, 3) for k in range(6 * 12)]
        (self.d / "track.json").write_text(json.dumps({"times": times, "subject": [subject] * len(times)}))

    def camera(self, profile, zooms=(), rect=None, cut_zoom=(1.0, 1.12)):
        plan = {"source": {"video": str(self.video)}, "segments": [{"a": 0, "b": 3}, {"a": 5, "b": 10}],
                "camera": {"cutZoom": list(cut_zoom), "zooms": list(zooms)}}
        if profile:
            plan["profile"] = profile
        (self.d / "plan.json").write_text(json.dumps(plan))
        args = ["--rect", ",".join(map(str, rect)), "--size", "600x600"] if rect else []
        subprocess.run([str(PY), "-m", "cutroom.reframe", "--plan", self.d / "plan.json", "--format", "9x16",
                        "--track", self.d / "track.json", "--out", self.d / "plate.mp4", "--dry", *args],
                       check=True, capture_output=True, timeout=120)
        return json.loads((self.d / "plate.camera.json").read_text())

    def test_the_opening_shot_is_tight_and_releases_at_the_first_cut(self):
        talk, calm = self.camera("talk"), self.camera(None)
        first, later = talk["crop"][10][2], talk["crop"][120][2]
        self.assertAlmostEqual(1080 / first, 2.0, places=2)                  # limited by the enlargement
        self.assertAlmostEqual(self.FACE / first, 0.204, places=3)           # 20 percent, under the 26 it may take
        self.assertAlmostEqual(later, calm["crop"][120][2], places=1)        # the usual framing from the first cut
        self.assertAlmostEqual(self.FACE / calm["crop"][10][2], 0.164, places=3)
        self.assertLessEqual(talk["maxUpscale"], 2.0)

    def test_the_pace_rules_punch_ins_keep_the_limit_and_a_hand_written_one_does_not(self):
        auto = self.camera("talk", [{"te": 6.0, "z": 1.15, "kind": "punch", "auto": True}])
        hand = self.camera("talk", [{"te": 6.0, "z": 1.15, "kind": "punch"}])
        self.assertEqual(auto["maxUpscale"], 2.0)
        self.assertEqual(hand["maxUpscale"], 2.08)
        on_one = self.camera("talk", [{"te": 6.0, "z": 1.15, "kind": "punch", "auto": True}], cut_zoom=(1.0, 1.0))
        self.assertAlmostEqual(on_one["crop"][200][2] / on_one["crop"][120][2], 1 / 1.15, places=3)

    def test_a_rectangle_punches_in_only_where_it_holds_the_face(self):
        zoom = [{"te": 1.0, "z": 1.15, "kind": "punch", "auto": True}]
        face = self.camera("stream", zoom, rect=(1600, 600, 640, 640))
        self.assertAlmostEqual(face["crop"][60][2], 640 / 1.15, places=1)
        self.assertEqual(face["crop"][0][2], 640)
        x, y, w, h = face["crop"][60]
        self.assertTrue(1600 <= x and x + w <= 2240 and 600 <= y and y + h <= 1240)
        game = self.camera("stream", zoom, rect=(0, 0, 640, 640))
        self.assertEqual({c[2] for c in game["crop"]}, {640})


class FirstFrame(unittest.TestCase):
    def frame(self, t=0.5):
        return firstframe.frames(FIXTURES / "talk.mp4", t, 0.1, fps=10)[0][1]

    def test_a_face_turned_to_the_camera_scores_high_and_what_lowers_it(self):
        img = self.frame()
        sharp = firstframe.measure(img, 0.26, frac_of=lambda w: 0.26)
        self.assertTrue(sharp["found"])
        self.assertEqual(sharp["score"], 1.0, sharp)
        soft = firstframe.measure(cv2.GaussianBlur(img, (0, 0), 3), 0.26, frac_of=lambda w: 0.26)
        self.assertLess(soft["terms"]["sharp"], 1.0)
        small = firstframe.measure(img, 0.26)        # the face is 9 percent of the fixture's own width
        self.assertLess(small["score"], sharp["score"])
        self.assertEqual(firstframe.measure(np.full_like(img, 128), 0.26), {"score": 0.0, "found": False})

    def test_the_cover_is_the_best_frame_of_the_first_3_s_under_a_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "clip.mp4"
            # The first 1.5 s blurred past finding a face.
            ffmpeg("-t", "3", "-i", FIXTURES / "talk.mp4", "-vf", "boxblur=30:enable='lt(t,1.5)'", "-an", video)
            self.assertGreaterEqual(firstframe.cover_time({"profile": "talk"}, video), 1.5)
            self.assertEqual(firstframe.cover_time({}, video), 1.0)
            self.assertEqual(firstframe.cover_time({"profile": "talk", "cover": 2.2}, video), 2.2)


if __name__ == "__main__":
    unittest.main()
