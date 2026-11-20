"""The layouts `split` and `strip` (cutroom/layouts.py). The fixture's stream has its face box found once and
kept in project.json; under `stream` it renders as `split`, the face box above the game with the captions on
the seam. The opening report's face line finds the face in the face panel. The fixture's talk under `talk`
takes `strip`, since its speaker crop would be enlarged more than twice: the whole picture in the middle, the
layer's strip above it and the captions under it. Every part the two layouts put text in stays inside the band.
A plan under `calm`, or one that writes its own layout, is never given one.

The face part of split, as render.py lays it out and reframe.py plans its camera with --dry, is enlarged no more
than the profile's `enlargeMax`, its punch-in and the size a cut changes it by included: narrower than the frame
and centred on the palette's ground where the frame's width would pass the limit and at the frame's width where it
would not. A plan's `gameIn` names the rectangle of the recording the game part is taken from; `cutroom plan` stops
on one outside the recording or with no room for the part."""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from cutroom import layouts, plan as plans, profiles, render
from cutroom import report_opening as opening
from tests.fixture import FIXTURES, clip

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / ".venv" / "bin" / "python"
BAND = opening.band_box("9x16")
GROUND = (0x11, 0x11, 0x11)  # the `paper` palette's ground, behind every part
# The proof stream's face box on its 1,920 by 1,080 recording and the fixture's stream's on its 1,280 by 720, as found.
PROOF = ((1920, 1080), {"rect": [1462, 0, 458, 344], "face": [1613, 84, 123, 176]})
FIXTURE = ((1280, 720), {"rect": [24, 481, 384, 215], "face": [182, 552, 72, 95]})


def never():
    raise AssertionError("the choice asked for something it does not need")


class Choice(unittest.TestCase):
    def test_a_stream_with_a_face_box_takes_split(self):
        row = profiles.value("stream", "layout")
        self.assertEqual(layouts.choose(row, "9x16", lambda: True, never), "split")
        self.assertEqual(layouts.choose(row, "9x16", lambda: False, never), "speaker")
        self.assertEqual(layouts.choose(row, "16x9", never, never), "speaker")

    def test_a_talk_takes_strip_where_the_speaker_crop_would_be_enlarged_more_than_twice(self):
        row = profiles.value("talk", "layout")
        self.assertEqual(layouts.choose(row, "9x16", never, lambda: 2.99), "strip")
        self.assertEqual(layouts.choose(row, "9x16", never, lambda: 1.81), "speaker")

    def test_calm_and_a_plan_that_writes_its_layout_are_unchanged(self):
        for profile in ("calm", "attention", "ad", "lecture"):
            self.assertEqual(layouts.choose(profiles.value(profile, "layout"), "9x16", never, never), "speaker", profile)
        self.assertIsNone(layouts.written({}))
        self.assertIsNone(layouts.written({"faceOn": "bottom"}))
        self.assertEqual(layouts.written({"spans": []}), "speaker")
        self.assertEqual(layouts.written({"mode": "follow", "faceFrac": 0.065}), "speaker")
        self.assertEqual(layouts.written({"use": "strip"}), "strip")

    def test_the_plan_takes_use_and_face_on(self):
        p = {"id": "x", "layout": {"9x16": {"use": "split", "faceOn": "bottom"}}}
        self.assertEqual(plans.check(p), [])
        self.assertIn("did you mean `layout.9x16.faceOn`", plans.check({"layout": {"9x16": {"faceOnn": "top"}}})[0])


class Parts(unittest.TestCase):
    BOX = {"rect": [1462, 0, 458, 344], "face": [1613, 84, 123, 176]}  # the proof stream's, as measured

    def test_split_keeps_the_seam_in_the_band_and_the_game_clear_of_the_face_box(self):
        for face_on in ("top", "bottom"):
            with self.subTest(faceOn=face_on):
                s = layouts.split_parts("9x16", (1920, 1080), self.BOX, face_on)
                self.assertTrue(BAND["top"] + 100 < s["seam"] < BAND["bottom"] - 80, s["seam"])
                fx, fy, fw, fh = s["face"]["box"]
                gx, gy, gw, gh = s["game"]["box"]
                self.assertEqual(fy + fh if face_on == "top" else gy + gh, s["seam"])
                self.assertEqual(gy if face_on == "top" else fy, s["seam"])
                for part in (s["face"], s["game"]):  # each plate keeps its rectangle's shape
                    w, h = part["rect"][2:]
                    self.assertAlmostEqual(w / h, part["box"][2] / part["box"][3], delta=0.01)
                x, y, w, h = s["game"]["rect"]
                self.assertLessEqual(x + w, self.BOX["rect"][0])
        # With the face on top the face sits under two lines of the layer at its largest.
        s = layouts.split_parts("9x16", (1920, 1080), self.BOX, "top")
        scale = s["face"]["box"][2] / s["face"]["rect"][2]
        face_top = s["face"]["box"][1] + (self.BOX["face"][1] - s["face"]["rect"][1]) * scale
        self.assertGreater(face_top, BAND["top"] + 250)

    def test_strip_keeps_the_layer_the_picture_and_the_captions_in_the_band(self):
        s = layouts.strip_parts("9x16", (3840, 2160), [72, 88])
        x, y, w, h = s["box"]
        self.assertEqual((x, w), (BAND["x0"], BAND["x1"] - BAND["x0"]))
        self.assertGreaterEqual(y, BAND["top"] + 250)
        self.assertAlmostEqual(w / h, 16 / 9, delta=0.01)
        self.assertEqual(s["captions"], y + h + layouts.GAP)
        self.assertLessEqual(s["captions"] + layouts.CAPTION_ROOM, BAND["bottom"])


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


class Laid(unittest.TestCase):
    """A clip of two pieces, a cold open of 3 s and a passage of 16 s, laid out by render.arrange() from a recording
    whose project.json keeps its face box, the face held in the box's face the whole time; reframe.py plans the face
    part's camera with --dry at 60 frames a second, as a stream plays."""

    SEGMENTS = [{"a": 8.0, "b": 11.0}, {"a": 2.0, "b": 18.0}]
    PUNCH = {"te": 9.0, "untile": 12.0, "z": 1.15, "kind": "punch", "auto": True}   # inside the passage, as the pace rule writes it

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def lay_out(self, size, box, plan, video=None):
        """render.arrange()'s parts of the plan's 9x16 and, where it is split, the face part's camera file."""
        if video is None:   # a tenth of a second of grey: reframe.py --dry reads its size alone
            video = self.dir / f"{size[0]}x{size[1]}.mp4"
            if not video.exists():
                ffmpeg("-f", "lavfi", "-i", f"color=c=gray:size={size[0]}x{size[1]}:rate=60:duration=0.1",
                       "-pix_fmt", "yuv420p", video)
        project = self.dir / f"project-{size[0]}"
        clip_dir = project / "clips" / plan.get("profile", "calm")
        clip_dir.mkdir(parents=True, exist_ok=True)
        (project / "project.json").write_text(json.dumps({"sources": [{"path": str(video), "faceBox": box}]}))
        fx, fy, fw, fh = box["face"]
        times = [k / 6 for k in range(6 * 25)]
        face = {"x": fx, "y": fy, "w": fw, "h": fh, "cx": fx + fw / 2, "cy": fy + fh / 2, "score": 0.9,
                "eyes": [fx + 0.3 * fw, fy + 0.4 * fh, fx + 0.7 * fw, fy + 0.4 * fh]}
        track = clip_dir / "track.json"
        track.write_text(json.dumps({"times": times, "subject": [face] * len(times)}))
        plan = {"id": "x", "formats": ["9x16"], "source": {"video": str(video)}, "segments": self.SEGMENTS, **plan}
        resolved = clip_dir / ".plan.resolved.json"
        resolved.write_text(json.dumps(plan))
        with contextlib.redirect_stdout(io.StringIO()):
            parts = render.arrange(plan, ["9x16"], clip_dir, resolved, track)["9x16"]
        if parts["use"] != "split":
            return parts, None
        x, y, w, h = parts["face"]["box"]
        subprocess.run([str(PY), "-m", "cutroom.reframe", "--plan", resolved, "--format", "9x16", "--track", track,
                        "--out", clip_dir / "plate-9x16.mp4", "--dry", "--rect", ",".join(f"{v:g}" for v in parts["face"]["rect"]),
                        "--size", f"{w}x{h}", "--fps", "60"], check=True, capture_output=True, timeout=300)
        return parts, json.loads((clip_dir / "plate-9x16.camera.json").read_text())


class FacePart(Laid):
    def test_the_face_part_is_held_to_the_enlargement_limit_with_its_punch_in(self):
        limit = profiles.value("stream", "opening")["enlargeMax"]
        for name, (size, box), video in (("the proof's numbers", PROOF, None),
                                         ("the fixture's stream", FIXTURE, FIXTURES / "stream.mp4")):
            for zooms in ([self.PUNCH], []):
                with self.subTest(name, punch=bool(zooms)):
                    parts, cam = self.lay_out(size, box, {"profile": "stream", "camera": {"zooms": zooms}}, video)
                    x, y, w, h = parts["face"]["box"]
                    rect_w = parts["face"]["rect"][2]
                    # Within the limit at its largest zoom (the punch-in or a cut's change of size, 1.15) and as large
                    # as it can be: two pixels wider would pass it.
                    self.assertLessEqual(cam["maxUpscale"], limit)
                    self.assertGreaterEqual(cam["maxUpscale"], limit - 0.01)
                    self.assertGreater((w + 2) / rect_w * 1.15, limit)
                    # Narrower than the frame, centred, its edge on the seam; the game part below it at the frame's width.
                    self.assertLess(w, 1080)
                    self.assertEqual(x, (1080 - w) // 2)
                    self.assertEqual(y + h, parts["seam"])
                    self.assertAlmostEqual(w / h, rect_w / parts["face"]["rect"][3], delta=0.01)
                    self.assertEqual(parts["game"]["box"], [0, parts["seam"], 1080, 1920 - parts["seam"]])
                    if zooms:   # the punch-in keeps its 1.15 on the face
                        crop = cam["crop"]
                        self.assertAlmostEqual(crop[539][2] / crop[540][2], 1.15, places=2)

    def test_a_large_face_box_and_a_plan_with_no_profile_take_the_frames_width(self):
        large = ((3840, 2160), {"rect": [2900, 0, 940, 700], "face": [3300, 150, 200, 260]})
        parts, cam = self.lay_out(*large, {"profile": "stream", "camera": {"zooms": [self.PUNCH]}})
        self.assertEqual(parts["face"], layouts.split_parts("9x16", *large, "top")["face"])
        self.assertEqual(parts["face"]["box"][2], 1080)
        self.assertLessEqual(cam["maxUpscale"], profiles.value("stream", "opening")["enlargeMax"])
        # A plan with no profile that writes split shows the face box at the frame's width.
        parts, _ = self.lay_out(*PROOF, {"layout": {"9x16": {"use": "split"}}, "camera": {"zooms": [self.PUNCH]}})
        self.assertEqual(parts["face"], layouts.split_parts("9x16", *PROOF, "top")["face"])
        self.assertEqual(parts["face"]["box"], [0, 342, 1080, 810])


class GameIn(Laid):
    def test_the_game_part_is_taken_inside_the_plans_rectangle(self):
        for (size, box), video, within, want in ((PROOF, None, [0, 0, 1400, 700], [207.8, 0.0, 984.4, 700.0]),
                                                 (FIXTURE, FIXTURES / "stream.mp4", [420, 0, 860, 720],
                                                  [420.0, 54.2, 860.0, 611.6])):
            with self.subTest(within=within):
                parts, _ = self.lay_out(size, box, {"profile": "stream", "layout": {"9x16": {"gameIn": within}}}, video)
                gx, gy, gw, gh = parts["game"]["rect"]
                # The largest piece of the part's shape in the rectangle, clear of the face box, centred in it.
                self.assertEqual(parts["game"]["rect"], want)
                self.assertAlmostEqual(gw / gh, 1080 / (1920 - parts["seam"]), delta=0.01)
                bx, by, bw, bh = box["rect"]
                self.assertTrue(gx + gw <= bx or gx >= bx + bw or gy + gh <= by or gy >= by + bh, parts["game"]["rect"])
        # Without the field the game part is the largest piece clear of the face box in the whole recording.
        parts, _ = self.lay_out(*PROOF, {"profile": "stream"})
        self.assertEqual(parts["game"]["rect"], [0.0, 21.2, 1459.0, 1037.5])

    def test_cutroom_plan_stops_on_a_rectangle_outside_the_recording_or_with_no_room(self):
        size, box = FIXTURE
        (self.dir / "project").mkdir()
        (self.dir / "project" / "project.json").write_text(json.dumps(
            {"sources": [{"path": str(FIXTURES / "stream.mp4"), "faceBox": box}]}))
        plan = clip("stream", self.dir / "project" / "clips")
        p = json.loads(plan.read_text())
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(self.dir / "claude")}
        for within, said in (([900, 0, 400, 300], "is not a rectangle [x, y, w, h] inside the recording, which is 1280 by "
                                                   "720 pixels"),
                             (box["rect"], "leaves the game part no room clear of the face box"),
                             ([420, 0, 860, 720], None)):
            with self.subTest(within=within):
                plan.write_text(json.dumps({**p, "profile": "stream", "layout": {"9x16": {"gameIn": within}}}))
                r = subprocess.run([str(ROOT / "cli" / "cutroom"), "plan", str(plan)], capture_output=True, text=True,
                                   env=env, timeout=600)
                if said:
                    self.assertEqual(r.returncode, 2, r.stdout[-1000:] + r.stderr[-1000:])
                    self.assertIn(f"`layout.9x16.gameIn` {json.dumps(within)} {said}", r.stderr)
                    self.assertNotIn("segments", json.loads(plan.read_text()))
                else:
                    self.assertEqual(r.returncode, 0, r.stdout[-1000:] + r.stderr[-1000:])
                    self.assertEqual(json.loads(plan.read_text())["layout"]["9x16"]["gameIn"], within)


class FaceBox(unittest.TestCase):
    def test_the_fixtures_face_box_is_found_and_the_talk_has_none(self):
        box = layouts.find_face_box(FIXTURES / "stream.mp4")
        # The fixture lays the talk's face, 384 by 216, at (24, 480) of 1280 by 720 (CREDITS.md).
        for got, built in zip(box["rect"], [24, 480, 384, 216]):
            self.assertAlmostEqual(got, built, delta=3)
        x, y, w, h = box["face"]
        self.assertTrue(24 <= x and x + w <= 408 and 480 <= y and y + h <= 696, box["face"])
        self.assertIsNone(layouts.find_face_box(FIXTURES / "talk.mp4"))

    def test_a_kept_face_box_is_read_and_not_found_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            kept = {"rect": [1, 2, 3, 4], "face": [1, 2, 1, 1]}
            (Path(tmp) / "project.json").write_text(json.dumps(
                {"primary": "x", "sources": [{"path": str(FIXTURES / "stream.mp4"), "faceBox": kept}]}))
            found, layouts.find_face_box = layouts.find_face_box, lambda video: never()
            try:
                self.assertEqual(layouts.face_box(FIXTURES / "stream.mp4", tmp), kept)
            finally:
                layouts.find_face_box = found


def ground(region):
    """The share of a region's pixels that are the bare ground."""
    return float((np.abs(region.astype(int) - GROUND[::-1]).max(axis=2) <= 6).mean())


class Stills(unittest.TestCase):
    """A split still and a strip still, each drawn again with its captions off so the captions are the difference."""

    def cutroom(self, *args):
        r = subprocess.run([str(ROOT / "cli" / "cutroom"), *map(str, args)], capture_output=True, text=True,
                           env=self.env, timeout=1200)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])

    def stills(self, plan, seconds):
        """The stills at `seconds` and, drawn again with the captions off, the box of what the captions add."""
        self.cutroom("plan", plan)
        self.cutroom("stills", plan, seconds)
        renders = plan.parent / "renders"
        shown = {t: cv2.imread(str(renders / f"still-9x16-{t}.png")) for t in seconds.split(",")}
        p = json.loads(plan.read_text())
        plan.write_text(json.dumps({**p, "captions": {**p.get("captions", {}), "off": True}}))
        last = seconds.split(",")[-1]
        self.cutroom("stills", plan, last, "--no-retime")
        bare = cv2.imread(str(renders / f"still-9x16-{last}.png"))
        ys, xs = np.nonzero((np.abs(shown[last].astype(int) - bare.astype(int)).max(axis=2) > 40))
        self.assertTrue(len(ys), "no captions on the still")
        props = json.loads((plan.parent / "props-9x16.json").read_text())
        return shown, (xs.min(), ys.min(), xs.max(), ys.max()), props

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.env = {**os.environ, "CLAUDE_CONFIG_DIR": str(self.tmp / "claude")}

    def test_split_from_the_fixtures_stream(self):
        plan = clip("stream", self.tmp / "project" / "clips")
        p = json.loads(plan.read_text())
        p.pop("captions")
        plan.write_text(json.dumps({**p, "profile": "stream", "layer": {"text": "Sandberg, one year\nafter losing Dave"}}))
        shown, (x0, y0, x1, y1), props = self.stills(plan, "0,1")

        kept = json.loads((self.tmp / "project" / "project.json").read_text())["sources"][0]
        self.assertTrue(Path(kept["path"]).samefile(FIXTURES / "stream.mp4"))
        self.assertEqual(props["split"]["faceOn"], "top")
        seam = props["split"]["seam"]
        fx, fy, fw, fh = props["split"]["face"]["box"]
        gx, gy, gw, gh = props["split"]["game"]["box"]
        self.assertEqual((fy + fh, gy, gy + gh), (seam, seam, 1920))
        frame = shown["1"]
        # The face part holds the face, the game part a picture, the ground above the face part only the layer.
        faces = opening.detect_faces(frame[fy:fy + fh])
        self.assertTrue(faces)
        self.assertGreater(faces[0][1], BAND["top"] + 250 - fy)
        self.assertLess(ground(frame[gy:gy + gh]), 0.05)
        self.assertGreater(ground(frame[:BAND["top"]]), 0.99)
        # The face part, held to the camera's limit, is narrower than the frame, centred, with the bare ground beside it.
        self.assertTrue(0 < fx and fx + fw < 1080 and abs(fx - (1080 - fx - fw)) <= 1, (fx, fw))
        self.assertGreater(ground(frame[fy + fh // 4:fy + fh // 2, :fx - 4]), 0.99)
        self.assertGreater(ground(frame[fy + fh // 4:fy + fh // 2, fx + fw + 4:]), 0.99)
        card = opening.find_card(frame, "#FFFFFF")
        self.assertTrue(card and BAND["top"] <= card[1] and card[1] + card[3] <= fy + 40, card)
        # The captions sit on the seam, inside the band.
        self.assertLess(abs((y0 + y1) / 2 - seam), 30, (y0, y1, seam))
        self.assertTrue(BAND["top"] <= y0 and y1 <= BAND["bottom"] + 30 and BAND["x0"] <= x0 and x1 <= BAND["x1"], (x0, y0, x1, y1))
        # The opening report's face line passes on frame 0.
        c = opening.Clip(plan.parent, "9x16", video=plan.parent / "renders" / "none.mp4")
        face = opening.line_face(c, opening.THRESHOLDS["stream"], True, shown["0"])
        self.assertEqual(face["level"], "pass", face["detail"])

    def test_strip_from_the_fixtures_talk(self):
        plan = clip("talk", self.tmp / "project" / "clips")
        p = json.loads(plan.read_text())
        plan.write_text(json.dumps({**p, "profile": "talk", "layer": {"text": "What a commencement\nspeech is for"}}))
        shown, (x0, y0, x1, y1), props = self.stills(plan, "2")

        self.assertNotIn("split", props)
        x, y, w, h = props["strip"]["box"]
        self.assertAlmostEqual(props["hook"]["to"], props["durationInFrames"] / 30, delta=0.04)  # the layer, all through
        frame = shown["2"]
        # The picture fills its box; the ground surrounds it, under the layer's strip and the captions.
        self.assertLess(ground(frame[y + 4:y + h - 4, x + 4:x + w - 4]), 0.05)
        self.assertGreater(ground(frame[y:y + h, :x - 4]), 0.99)
        self.assertGreater(ground(frame[y:y + h, x + w + 4:]), 0.99)
        card = opening.find_card(frame, "#FFFFFF")
        self.assertTrue(card and BAND["top"] <= card[1] and card[1] + card[3] <= y, (card, y))
        # The captions hang under the picture, inside the band.
        self.assertTrue(y + h < y0 and y1 <= BAND["bottom"] + 30, (y0, y1, y + h))
        self.assertTrue(BAND["x0"] <= x0 and x1 <= BAND["x1"], (x0, x1))


if __name__ == "__main__":
    unittest.main()
