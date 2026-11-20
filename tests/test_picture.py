"""Smooth picture and captions (DESIGN-2.md 5.3, the picture and captions tables; build/plan.md row 8).

- A plan with no profile draws the camera the committed code drew, crop for crop.
- Under `talk` each piece of picture starts on the frame its edit time rounds to, so none drifts from its sound.
- The camera under a profile: no move crosses more than a seventh of the frame's width a second, a speaker who walks
  faster gets a cut, every cut inside the camera changes the size by 15 percent with the eyes level and the cut
  report's framing and moves lines pass on what it draws.
- The Moves line reads the pace rule's punch-ins as cuts, not moves; the opening report counts the words a Takeover
  sets on screen as captioned.
- Captions under a profile: a page arrives within its window and never before the first frame, stays its shortest
  time and long enough to read, half a second past its last word when nothing follows, ends on a cut near its end;
  pages read too fast are given their words again where every page, laid in order, then passes; a scrim as dark as
  the picture asks.
- Word pages (`stream`, `ad`, `story`): every page stays a lone word's 0.3 s, and one said faster than 20 characters a
  second passes when it shows for as long as its words take to say; the renderer lays them as the reports read them.
- The frame rate: the stream plays at its own 60, a talk at 30; an insert brought to the clip's rate repeats no frame.
- The pace rule's punch-ins land on a move of the speaker, else on a stressed word.
- The opening's words in their own preset: under `talk` the pages that start inside the first 3 s in `verdict`, the
  rest in the clip's preset, switching between two pages, laid by the renderer as the reports read them; `calm` and
  `lecture` draw one preset, as does a plan whose `captions.opening` is null.
- Every word the edit plays has a caption token, one the transcript gives no length too: in order, each starting after
  the one before it and ending after it starts.
- A word Parakeet hears ends on its last letter, however late Parakeet emits its punctuation.
- Under `talk` the layer's leaving and a Takeover's coming in land on a cut within half a second of them, the
  Takeover's caption zone with it, as `cutroom plan` prints and the render draws; under `calm` nothing moves.
No video is rendered whole: reframe.py runs with --dry, inserts are a second long, the layer and the Takeover are read
from stills of the fixture talk, the rest is numbers.
"""
import hashlib
import json
import math
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from cutroom import camera, captions, pace, profiles
from cutroom import report_cut as cut
from cutroom import report_opening as opening
from tests.fixture import FIXTURES, clip

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / ".venv" / "bin" / "python"
W = json.loads((FIXTURES / "talk.words.json").read_text())["words"]

# The calm camera on the walking subject below, made by the committed reframe.py of 528ea6f: sha256 of its segment
# starts, frame count, enlargement, crops and face places.
CALM = {"9x16": "4aa4976f43eb83ecf161b67129eefd61ee5c06102e824c3b50306967d9ae42ef",
        "16x9": "d3277fe1ec2c74e1c95ae792453cdde45e9582d5fd1a13f592ccad6df992b7d9"}


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def walker(d):
    """A 4K grey picture with a face track that stands 4 s, walks 700 px over 3 s, stands, walks back over 2 s and
    stands, the eyes bobbing 30 px; a plan of three pieces with a punch-in and a push."""
    video = d / "uhd.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=c=gray:size=3840x2160:rate=30:duration=0.1", "-pix_fmt", "yuv420p", video)
    f, times, subject = 110, [], []
    for k in range(6 * 24):
        t = round(k / 6, 3)
        x = 1600 + (0 if t < 4 else min((t - 4) / 3, 1) * 700) - (0 if t < 12 else min((t - 12) / 2, 1) * 700)
        y = 820 + 30 * ((k // 9) % 2)
        times.append(t)
        subject.append({"x": x - f / 2, "y": y, "w": f, "h": f * 1.25, "cx": x, "cy": y + f * 0.62, "score": 0.9,
                        "eyes": [x - 23, y + 50, x + 23, y + 50]})
    (d / "track.json").write_text(json.dumps({"times": times, "subject": subject}))
    return {"source": {"video": str(video)}, "segments": [{"a": 0, "b": 3.37}, {"a": 4.2, "b": 9.9}, {"a": 11.0, "b": 18.43}],
            "camera": {"zooms": [{"te": 5.0, "z": 1.15, "kind": "punch", "untile": 7.0},
                                 {"te": 11.0, "z": 1.06, "kind": "push", "dur": 3}]}}


def reframe(d, plan, fmt="9x16", *flags):
    (d / "plan.json").write_text(json.dumps(plan))
    subprocess.run([str(PY), "-m", "cutroom.reframe", "--plan", d / "plan.json", "--format", fmt, "--track",
                    d / "track.json", "--out", d / "plate.mp4", "--dry", *flags], check=True, capture_output=True, timeout=300)
    return json.loads((d / "plate.camera.json").read_text())


class CameraFile:
    """What the cut report reads of a clip whose only file is its camera file."""

    def __init__(self, cam, layout=()):
        self.camera, self.fps, self.W, self.H = cam, cam["fps"], 1080, 1920
        self.props = {"layout": list(layout)}

    def span_at(self, t):
        return None


class Camera(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.plan = walker(self.d)

    def test_calm_draws_the_camera_it_always_drew(self):
        for fmt, digest in CALM.items():
            c = reframe(self.d, self.plan, fmt)
            got = hashlib.sha256(json.dumps([c[k] for k in ("segStarts", "frames", "maxUpscale", "crop", "face")]).encode())
            self.assertEqual(got.hexdigest(), digest, fmt)
            self.assertNotIn("framingCuts", c)

    def test_each_piece_starts_on_its_edit_time_under_a_profile(self):
        # Pieces of 1.017 s each: rounded on their own they drift a frame every two pieces.
        segs = [{"a": 0.4 * k, "b": 0.4 * k + 1.017} for k in range(8)]
        talk = reframe(self.d, {**self.plan, "segments": segs, "profile": "talk", "camera": {}})
        calm = reframe(self.d, {**self.plan, "segments": segs, "camera": {}})
        off = np.concatenate([[0], np.cumsum([s["b"] - s["a"] for s in segs])])
        self.assertEqual(talk["segStarts"], [int(round(o * 30)) for o in off[:-1]])
        self.assertTrue(all(abs(f / 30 - o) <= 0.5 / 30 + 1e-9 for f, o in zip(talk["segStarts"], off)))
        self.assertEqual(calm["segStarts"], [31 * k for k in range(8)])     # today's: 31 frames each, 0.13 s late at the last

    def test_moves_are_slow_or_cut_and_every_cut_changes_the_size_with_the_eyes_level(self):
        c = reframe(self.d, {**self.plan, "profile": "talk"})
        clip = CameraFile(c)
        t = cut.THRESHOLDS["talk"]
        moves, framing = cut.line_moves(clip, t, True), cut.line_framing(clip, t, True)
        self.assertEqual(moves["level"], "pass", moves["detail"])
        self.assertLessEqual(moves["data"]["fastest"], profiles.PICTURE["moveMax"])
        self.assertEqual(framing["level"], "pass", framing["detail"])
        kinds = {r["kind"] for r in framing["data"]["cuts"]}
        self.assertEqual(kinds, {"edit", "framing"})
        # The walk of 700 px in 3 s outruns a seventh of a 670 px crop a second: the camera cuts inside the piece.
        punches = {150, 210}
        self.assertTrue(set(c["framingCuts"]) - punches, c["framingCuts"])
        # The punch-in is 1.15 on the size its stretch has.
        w = [x[2] for x in c["crop"]]
        self.assertAlmostEqual(w[149] / w[150], 1.15, places=2)

    def test_the_size_steps_by_15_percent_within_the_enlargement_limit(self):
        # Three stretches before their size: plain, one with a punch-in, one that ends punched in.
        stretches = [(1.0, 1.0, 1.0), (1.0, 1.0, 1.15), (1.0, 1.15, 1.15), (1.0, 1.0, 1.0)]
        sizes = camera.levels(stretches, 0.15, 1.24, lambda L, k: True)
        for k in range(1, len(sizes)):
            before, after = sizes[k - 1] * stretches[k - 1][1], sizes[k] * stretches[k][0]
            self.assertGreaterEqual(max(before, after) / min(before, after), 1.15 - 1e-9, sizes)
        self.assertTrue(all(L * s[2] <= 1.24 + 1e-9 for L, s in zip(sizes, stretches)), sizes)
        self.assertEqual(camera.levels([(1.0, 1.0, 1.0)], 0.15, None, lambda L, k: True), [1.0])

    def test_the_follow_never_passes_its_speed_and_cuts_where_it_must(self):
        fps, n = 30, 300
        target = np.concatenate([np.full(100, 1000.0), np.linspace(1000, 1800, 50), np.full(150, 1800.0)])
        scale = np.full(n, 600.0)
        speed = scale / 7 / fps
        path, cuts = camera.follow(target, scale, speed, (0.12, 0.3), camera.cut_costs(n, fps, 4.0, [], 1.2), fps)
        steps = np.abs(np.diff(path))
        self.assertTrue(cuts)
        self.assertLessEqual(max(s for i, s in enumerate(steps, 1) if i not in cuts), speed[0] + 1e-6)
        # The face stays inside the outer zone, to the easing's few pixels.
        self.assertTrue(np.all(np.abs(path - target) <= (0.3 + 0.02) * 600))
        # No cut within a shortest piece of the piece's ends.
        self.assertTrue(all(36 <= c <= n - 36 for c in cuts), cuts)
        still, none = camera.follow(np.full(n, 1000.0), scale, speed, (0.12, 0.3), camera.cut_costs(n, fps, 4.0, [], 1.2), fps)
        self.assertEqual(none, [])
        self.assertLess(np.ptp(still), 1e-6)


class Lines(unittest.TestCase):
    """The two misreadings the report had, each with the reading it gives now."""

    def camera_file(self, punch=True, follow=0.0):
        """Ninety frames of one piece: a punch-in of 1.15 at frame 30 (with no framingCuts, as an older camera file
        has none) and a follow of `follow` widths a second."""
        crop = []
        for f in range(90):
            w = 600 / (1.15 if punch and f >= 30 else 1)
            crop.append([1000 + follow * 600 * f / 30, 400, w, w * 16 / 9])
        return {"fps": 30, "segStarts": [0], "crop": crop, "face": [[540, 700]] * 90, "maxUpscale": 1.0}

    def test_a_punch_in_is_a_cut_and_not_a_move(self):
        clip = CameraFile(self.camera_file())
        t = cut.THRESHOLDS["talk"]
        moves = cut.line_moves(clip, t, True)
        self.assertEqual(moves["level"], "pass", moves["detail"])
        self.assertEqual(moves["data"]["moves"], [])
        framing = cut.line_framing(clip, t, True)
        self.assertEqual([r["kind"] for r in framing["data"]["cuts"]], ["framing"])
        self.assertEqual(framing["level"], "pass", framing["detail"])

    def test_a_fast_follow_is_a_move(self):
        moves = cut.line_moves(CameraFile(self.camera_file(punch=False, follow=0.2)), cut.THRESHOLDS["talk"], True)
        self.assertEqual(moves["level"], "warn")
        self.assertEqual(len(moves["data"]["moves"]), 1)

    def test_words_a_takeover_sets_on_screen_count_as_captioned(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            words = [{"w": f"w{i}" + ("." if i in (5, 9) else ""), "s": 10.0 + 0.4 * i, "e": 10.3 + 0.4 * i}
                     for i in range(10)]
            (d / "words.json").write_text(json.dumps({"words": words}))
            (d / "plan.json").write_text(json.dumps({"id": "t", "source": {"words": str(d / "words.json")},
                                                     "segments": [{"a": 9.9, "b": 14.0, "w": [0, 9]}]}))
            tokens = [{"text": w["w"], "start": round(w["s"] - 9.9, 3), "end": round(w["e"] - 9.9, 3)} for w in words]
            # The captions are hidden from word 6 on, where a Takeover sets words 6 to 9 large on the screen.
            props = {"captions": {"preset": "lecture", "tokens": tokens, "zones": [{"from": 2.5, "to": 4.1, "hide": True}]},
                     "layout": [], "overlays": [{"type": "Takeover", "from": 2.45, "to": 4.1,
                                                 "props": {"words": [{"text": f"w{i}", "at": tokens[i]["start"]}
                                                                     for i in range(6, 10)]}}]}
            (d / "props-9x16.json").write_text(json.dumps(props))
            (d / "plate-9x16.camera.json").write_text(json.dumps({"fps": 30, "segStarts": [0], "crop": [[0, 0, 1, 1]] * 123,
                                                                  "face": [[540, 700]] * 123, "maxUpscale": 1}))
            clip = opening.Clip(d, "9x16", video=d / "none.mp4")
            line = opening.line_captions(clip, opening.THRESHOLDS["talk"], True)
            self.assertEqual(line["data"]["takeoverWords"], 4)
            self.assertGreaterEqual(line["data"]["cover"], 0.99)
            props["overlays"] = []
            (d / "props-9x16.json").write_text(json.dumps(props))
            bare = opening.line_captions(opening.Clip(d, "9x16", video=d / "none.mp4"), opening.THRESHOLDS["talk"], True)
            self.assertLess(bare["data"]["cover"], 0.7)


class Captions(unittest.TestCase):
    T = {**profiles.CAPTION_TIMING, "cps": 20, "fps": 30, "cuts": []}

    def page(self, start, end, text):
        return {"start": start, "end": end, "chars": len(text), "words": len(text.split())}

    def frames(self, p):
        return p["first"], p["endFrame"]

    def test_a_page_arrives_in_its_window_and_holds_half_a_second(self):
        pages = captions.time_pages([self.page(1.0, 2.0, "one two three four")], self.T, 100)
        first, end = self.frames(pages[0])
        self.assertEqual(first, 27)                       # 0.1 s before 1.0 s
        self.assertEqual(end, 75)                         # 2.5 s: half a second past its last word
        lone = captions.time_pages([self.page(1.0, 1.1, "yes"), self.page(1.2, 2.0, "and then more")], self.T, 100)
        self.assertGreaterEqual(lone[0]["endFrame"] - lone[0]["first"], 9)    # 0.3 s for a lone word

    def test_a_page_read_too_fast_takes_time_from_the_next_arrival_within_its_window(self):
        # 25 characters said in 1.1 s, the next page's word at once after: it needs 1.25 s.
        pages = captions.time_pages([self.page(1.0, 2.1, "The river rose overnight."),
                                     self.page(2.15, 3.5, "The town stayed quiet.")], self.T, 100)
        a, b = pages
        self.assertGreaterEqual((a["endFrame"] - a["first"]) / 30, 25 / 20 - 1e-9)
        self.assertLessEqual(b["first"] / 30 - 2.15, 1 / 30 + 1e-9)        # never later than a frame after its word
        self.assertEqual(a["endFrame"], b["first"])

    def test_a_page_ends_on_a_cut_near_its_end(self):
        T = {**self.T, "cuts": [2.3]}
        late = captions.time_pages([self.page(1.0, 2.0, "one two three")], T, 100)[0]
        self.assertEqual(late["endFrame"], 69)            # the cut at 2.3 s, not 2.5
        T = {**self.T, "cuts": [2.85]}
        early = captions.time_pages([self.page(1.0, 2.0, "one two three")], T, 100)[0]
        self.assertEqual(early["endFrame"], round(2.85 * 30))
        # A cut before its last word is said leaves it.
        said = captions.time_pages([self.page(1.0, 2.0, "one two three")], {**self.T, "cuts": [1.9]}, 100)[0]
        self.assertEqual(said["endFrame"], 75)

    def test_a_page_read_too_fast_is_given_its_words_again(self):
        # "We would have moved it like a" / "week ago.": seven words, the preset's most, said at 23 characters a second
        # with the next page's word at once after; together they fit two lines and read at 16.
        words = "We would have moved it like a week ago. In those".split()
        times = [25.52, 25.70, 25.85, 26.00, 26.20, 26.38, 26.62, 26.80, 27.00, 28.00, 28.20]
        tokens = [{"text": w, "start": t, "end": t + 0.16} for w, t in zip(words, times)]
        lecture = opening.presets()["lecture"]
        groups = opening.group_pages(tokens, lecture)
        self.assertEqual([len(g) for g in groups], [7, 2, 2])
        given = captions.balance(groups, lecture, self.T)
        self.assertEqual([" ".join(t["text"] for t in g) for g in given], ["We would have moved it like a week ago.", "In those"])
        # A break the plan wrote is never crossed.
        tokens[6]["breakAfter"] = True
        self.assertEqual([len(g) for g in captions.balance(opening.group_pages(tokens, lecture), lecture, self.T)][:2], [7, 2])

    def test_the_first_page_arrives_on_the_first_frame_at_the_earliest(self):
        page = captions.time_pages([self.page(0.05, 0.5, "one two three")], self.T, 100)[0]
        self.assertEqual(page["first"], 0)
        self.assertEqual(page["endFrame"], 30)            # half a second past its last word, 25 frames at least

    def test_pages_are_given_their_words_again_only_where_every_page_then_passes(self):
        # The fixture's stream opens with 43 characters said in 1.92 s (22 a second) from 0.08 s: pages laid one after
        # another from the first frame cannot show them at 20, whatever words each holds, so the preset's own stay.
        said = [("I've", 0.08, 0.32), ("not", 0.32, 0.48), ("spoken", 0.48, 0.8), ("about", 0.8, 1.04),
                ("this", 1.04, 1.2), ("publicly", 1.2, 1.68), ("before,", 1.68, 2.0), ("and", 2.0, 2.24),
                ("it's", 2.24, 2.56), ("hard,", 2.56, 3.6), ("but", 3.6, 3.76)]
        tokens = [{"text": w, "start": a, "end": b} for w, a, b in said]
        verdict = opening.presets()["verdict"]
        groups = opening.group_pages(tokens, verdict)
        T = {**self.T, "fps": 60}
        self.assertEqual(captions.balance(groups, verdict, T), groups)
        # "about" by itself has the 0.3 s of a lone word inside its own window, but laid after "I've not spoken" it has
        # less: a split is judged with its pages in order.
        alone = [tokens[:3], tokens[3:4], tokens[4:7], tokens[7:10], tokens[10:]]
        laid = captions.Clock(T, 100).lay([(g[0]["start"], len(" ".join(t["text"] for t in g)), len(g), g[-1]["end"])
                                           for g in alone])
        self.assertGreater(laid[1][0] + laid[1][1], laid[2][0])

    def test_the_report_passes_pages_timed_this_way(self):
        tokens, t = [], 0.2
        for k, w in enumerate("The river rose that night. Nobody saw it coming. Roads were all closed.".split()):
            tokens.append({"text": w, "start": round(t, 3), "end": round(t + 0.2, 3)})
            t += 0.24 + (0.3 if w.endswith(".") else 0)
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            words = [{"w": x["text"], "s": x["start"], "e": x["end"]} for x in tokens]
            (d / "words.json").write_text(json.dumps({"words": words}))
            (d / "plan.json").write_text(json.dumps({"id": "t", "source": {"words": str(d / "words.json")},
                                                     "segments": [{"a": 0, "b": 5.0, "w": [0, len(words) - 1]}]}))
            props = {"captions": {"preset": "lecture", "tokens": tokens, "timing": {**self.T, "cuts": [2.0]}},
                     "layout": [], "overlays": []}
            (d / "props-9x16.json").write_text(json.dumps(props))
            (d / "plate-9x16.camera.json").write_text(json.dumps({"fps": 30, "segStarts": [0, 60], "crop": [[0, 0, 1, 1]] * 150,
                                                                  "face": [[540, 700]] * 150, "maxUpscale": 1}))
            clip = opening.Clip(d, "9x16", video=d / "none.mp4")
            th = cut.judged_by("talk")
            for line in (cut.line_caption_timing(clip, th, True), cut.line_caption_speed(clip, th, True)):
                self.assertEqual(line["level"], "pass", line["detail"])

    def test_a_scrim_as_dark_as_the_picture_asks(self):
        lecture = opening.presets()["lecture"]
        text = opening.palettes()["paper"]["text"]
        # Over white, the preset's own scrim of 0.5 leaves its dimmed words unread; the scrim darkens until they read.
        self.assertLess(captions.reads(text, lecture["unspokenOpacity"], 0.5 * 10 + 0.5 * 255), 4.5)
        alpha = captions.scrim_alpha(text, lecture["unspokenOpacity"], 1.0, lecture["scrim"]["bg"], 4.5)
        self.assertGreater(alpha, 0.5)
        self.assertGreaterEqual(captions.reads(text, lecture["unspokenOpacity"], alpha * 10 + (1 - alpha) * 255), 4.5)
        # Over black the preset's own holds; a preset with none draws none.
        self.assertEqual(captions.scrim_alpha(text, lecture["unspokenOpacity"], 0.0, lecture["scrim"]["bg"], 4.5), 0.5)
        self.assertEqual(captions.scrim_alpha(text, 1, 0.0, captions.SCRIM["bg"], 4.5), 0.0)
        self.assertGreater(captions.scrim_alpha(text, 1, 0.8, captions.SCRIM["bg"], 4.5), 0.0)

    def test_the_renderer_times_pages_as_the_reports_read_them(self):
        """layout.ts timePages() and groupPages(), bundled for node, against cutroom/captions.py time_pages() on 200
        pages of words said fast and slow with cuts among them and report_opening.group_pages() on 300 tokens."""
        rng = np.random.default_rng(8)
        pages, t = [], 0.1
        for _ in range(200):
            n = int(rng.integers(1, 8))
            words = ["".join("abcdefghij"[int(c)] for c in rng.integers(0, 10, int(rng.integers(1, 10)))) for _ in range(n)]
            dur = n * float(rng.uniform(0.12, 0.45))
            pages.append({"start": round(t, 3), "end": round(t + dur, 3), "words": words})
            t += dur + float(rng.choice([0.0, 0.02, 0.1, 0.4, 1.2]))
        cuts = sorted(round(float(c), 3) for c in rng.uniform(0, t, 40))
        timing = {**self.T, "cuts": cuts}
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "layout.cjs"
            subprocess.run([str(ROOT / "renderer" / "node_modules" / ".bin" / "esbuild"), "src/captions/layout.ts", "--bundle",
                            "--platform=node", "--format=cjs", f"--outfile={bundle}", "--log-level=warning"],
                           cwd=ROOT / "renderer", check=True, timeout=120)
            script = (f"const L=require({json.dumps(str(bundle))});const pages={json.dumps(pages)}.map(p=>({{...p,"
                      f"words:p.words.map(text=>({{text}}))}}));process.stdout.write(JSON.stringify(L.timePages(pages,"
                      f"{json.dumps(timing)},100).map(p=>[p.showFrom,p.showTo])))")
            drawn = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True,
                                              timeout=120).stdout)
            # The pages themselves, as groupPages() makes them from tokens, which each page's scrim is listed by.
            tokens, t = [], 0.0
            for k in range(300):
                text = "".join("abcdefg"[int(c)] for c in rng.integers(0, 7, int(rng.integers(1, 9))))
                text += str(rng.choice(["", "", "", ",", ".", "?"]))
                dur = float(rng.uniform(0.1, 0.5))
                tokens.append({"text": text, "start": round(t, 3), "end": round(t + dur, 3)})
                t += dur + float(rng.choice([0.0, 0.05, 0.2, 0.35, 0.6]))
            groups = {}
            for name in ("lecture", "verdict", "fireside"):
                preset = opening.presets()[name]
                script = (f"const L=require({json.dumps(str(bundle))});process.stdout.write(JSON.stringify("
                          f"L.groupPages({json.dumps(tokens)},{json.dumps(preset)}).map(g=>g.length)))")
                groups[name] = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True,
                                                         timeout=120).stdout)
                self.assertEqual(groups[name], [len(g) for g in opening.group_pages(tokens, preset)], name)
                # The pages given their words again where they would be read too fast.
                script = (f"const L=require({json.dumps(str(bundle))});process.stdout.write(JSON.stringify("
                          f"L.balancePages(L.groupPages({json.dumps(tokens)},{json.dumps(preset)}),{json.dumps(preset)},"
                          f"{json.dumps(timing)}).map(g=>g.length)))")
                balanced = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True,
                                                     timeout=120).stdout)
                self.assertEqual(balanced, [len(g) for g in captions.balance(opening.group_pages(tokens, preset), preset,
                                                                             timing)], name)
                if name == "lecture":
                    self.assertNotEqual(balanced, groups[name])
        read = captions.time_pages([{"start": p["start"], "end": p["end"], "chars": len(" ".join(p["words"])),
                                     "words": len(p["words"])} for p in pages], timing, 100)
        for (frm, to), p in zip(drawn, read):
            self.assertAlmostEqual(frm, p["from"], places=9)
            self.assertAlmostEqual(to, p["to"], places=9)

    def test_calm_has_no_timing(self):
        self.assertIsNone(captions.timing_props({}, 30, [1.0]))
        self.assertEqual(captions.timing_props({"profile": "talk", "language": "hr"}, 30, [1.0])["cps"], 17)


class WordPages(unittest.TestCase):
    """Under a profile whose captions are one to three words a page every page is a word page: it stays a lone word's
    0.3 s, and one whose words are said faster than 20 characters a second passes the Caption speed line when it shows
    for as long as they take to say. A sentence page (`talk`) keeps five sixths of a second and the rate."""

    # The fixture stream's first 22 words as render.py hands them to the captions, in edit seconds: its two fast
    # stretches, "I've not spoken about this publicly before," and "not to blow my nose on", among them.
    SAID = [("I've", 0.08, 0.32), ("not", 0.32, 0.48), ("spoken", 0.48, 0.8), ("about", 0.8, 1.04), ("this", 1.04, 1.2),
            ("publicly", 1.2, 1.68), ("before,", 1.68, 2.0), ("and", 2.0, 2.24), ("it's", 2.24, 2.56), ("hard,", 2.56, 3.6),
            ("but", 3.6, 3.76), ("I", 3.92, 4.08), ("promise", 4.08, 4.56), ("not", 4.56, 4.8), ("to", 4.8, 4.96),
            ("blow", 4.96, 5.28), ("my", 5.28, 5.44), ("nose", 5.44, 5.76), ("on", 5.76, 6.0), ("this", 6.0, 6.16),
            ("beautiful", 6.16, 6.448), ("robes.", 6.448, 7.438)]

    def tokens(self, said=None):
        return [{"text": w, "start": a, "end": b, **(x[0] if x else {})} for w, a, b, *x in (said or self.SAID)]

    def timing(self, profile, fps):
        return captions.timing_props({"profile": profile}, fps, [])

    def clip(self, d, tokens, timing):
        """A clip folder of one piece whose captions, in the stream's preset, are `tokens` timed by `timing`."""
        fps = timing["fps"]
        n = int((tokens[-1]["end"] + 1) * fps)
        words = [{"w": t["text"], "s": t["start"], "e": t["end"]} for t in tokens]
        (d / "words.json").write_text(json.dumps({"words": words}))
        (d / "plan.json").write_text(json.dumps({"id": "t", "source": {"words": str(d / "words.json")},
                                                 "segments": [{"a": 0, "b": n / fps, "w": [0, len(words) - 1]}]}))
        (d / "props-9x16.json").write_text(json.dumps({"captions": {"preset": "verdict", "tokens": tokens, "timing": timing},
                                                       "layout": [], "overlays": []}))
        (d / "plate-9x16.camera.json").write_text(json.dumps({"fps": fps, "segStarts": [0], "crop": [[0, 0, 1, 1]] * n,
                                                              "face": [[540, 700]] * n, "maxUpscale": 1}))
        return opening.Clip(d, "9x16", video=d / "none.mp4")

    def test_a_word_page_stays_a_lone_words_time(self):
        for name in ("stream", "ad", "story"):
            row = profiles.value(name, "captionTiming")
            self.assertEqual((row["word"], row["page"], row["speech"]), (0.3, 0.3, True), name)
        for name in ("talk", "lecture"):
            row = profiles.value(name, "captionTiming")
            self.assertEqual((row["page"], row["speech"]), (5 / 6, False), name)
        # Three words said in 0.2 s with the next page's first word 0.2 s after: under `stream` the page has its 0.3 s
        # and the next page arrives 0.1 s before its word; under `talk` the next page arrives a frame after its word.
        def pages():
            return [{"start": 1.0, "end": 1.2, "chars": 9, "words": 3}, {"start": 1.4, "end": 2.0, "chars": 10, "words": 3}]
        stream = captions.time_pages(pages(), self.timing("stream", 30), 100)
        self.assertEqual([(p["first"], p["endFrame"]) for p in stream], [(27, 39), (39, 75)])
        self.assertEqual(captions.time_pages(pages(), self.timing("talk", 30), 100)[1]["first"], 43)
        # The cut report reads the same row: on the stream's words "not to blow" and "my nose on", said with no pause
        # between them, every page passes under `stream` and three fall short of five sixths under `talk`.
        with tempfile.TemporaryDirectory() as tmp:
            line = cut.line_caption_timing(self.clip(Path(tmp), self.tokens(), self.timing("stream", 60)),
                                           cut.judged_by("stream"), True)
            self.assertEqual(line["level"], "pass", line["detail"])
            self.assertIn("a page 0.30 to 7 s", line["rule"])
            line = cut.line_caption_timing(self.clip(Path(tmp), self.tokens(), self.timing("talk", 60)),
                                           cut.judged_by("talk"), True)
            self.assertEqual(line["level"], "warn")
            self.assertEqual([r["t"] for r in line["data"]["failing"] if r["short"]], [0.0, 4.467, 5.283])

    def test_a_word_page_said_fast_passes_when_it_shows_as_long_as_its_words_take(self):
        with tempfile.TemporaryDirectory() as tmp:
            # "I've not spoken" is 15 characters said in 0.72 s and "about this publicly before," 27 in 1.2 s: under
            # `stream` each shows for as long as its words take to say, at 20.5 and 22.5 characters a second.
            clip = self.clip(Path(tmp), self.tokens(), self.timing("stream", 60))
            pages, _ = opening.caption_pages(clip)
            self.assertEqual([(round(p["from"] * 60), round(p["to"] * 60)) for p in pages[:2]], [(0, 44), (44, 116)])
            line = cut.line_caption_speed(clip, cut.judged_by("stream"), True)
            self.assertEqual(line["level"], "pass", line["detail"])
            self.assertEqual(line["data"]["over"], [])
            self.assertEqual(line["data"]["atSpeech"], [[0.0, 20.5, 20.8], [0.73, 22.5, 22.5]])
            # Sentence pages over the rate still warn: the same words under `talk`.
            line = cut.line_caption_speed(self.clip(Path(tmp), self.tokens(), self.timing("talk", 60)),
                                          cut.judged_by("talk"), True)
            self.assertEqual((line["level"], line["data"]["over"], line["data"]["atSpeech"]), ("warn", [[0.82, 22.5]], []))
            # A word page shown for less than its words take to say still warns: "lmnop qrstu vwx" is said over 0.41 s
            # and shows for 0.4 s, between a page that needs its 0.3 s and one whose word follows at once.
            said = [("abc", 0.0, 0.05, {"breakAfter": True}), ("lmnop", 0.11, 0.25), ("qrstu", 0.25, 0.4),
                    ("vwx", 0.4, 0.52, {"breakAfter": True}), ("yz", 0.52, 1.0), ("ab", 1.0, 1.5)]
            line = cut.line_caption_speed(self.clip(Path(tmp), self.tokens(said), self.timing("stream", 30)),
                                          cut.judged_by("stream"), True)
            self.assertEqual((line["level"], line["data"]["over"], line["data"]["atSpeech"]),
                             ("warn", [[0.13, 37.5]], [[0.0, 22.5, 60.0]]))

    def test_the_renderer_lays_word_pages_as_the_reports_read_them(self):
        """layout.ts balancePages() and timePages() under `stream`'s row, bundled for node, against cutroom/captions.py
        on the stream's words and on 200 pages of words said fast and slow with cuts among them."""
        rng = np.random.default_rng(18)
        pages, t = [], 0.1
        for _ in range(200):
            n = int(rng.integers(1, 4))
            words = ["".join("abcdefghij"[int(c)] for c in rng.integers(0, 10, int(rng.integers(1, 10)))) for _ in range(n)]
            dur = n * float(rng.uniform(0.08, 0.45))
            pages.append({"start": round(t, 3), "end": round(t + dur, 3), "words": words})
            t += dur + float(rng.choice([0.0, 0.02, 0.1, 0.4, 1.2]))
        timing = {**self.timing("stream", 60), "cuts": sorted(round(float(c), 3) for c in rng.uniform(0, t, 40))}
        stream = self.timing("stream", 60)
        verdict = opening.presets()["verdict"]
        tokens = self.tokens()
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "layout.cjs"
            subprocess.run([str(ROOT / "renderer" / "node_modules" / ".bin" / "esbuild"), "src/captions/layout.ts", "--bundle",
                            "--platform=node", "--format=cjs", f"--outfile={bundle}", "--log-level=warning"],
                           cwd=ROOT / "renderer", check=True, timeout=120)
            script = (f"const L=require({json.dumps(str(bundle))});const pages={json.dumps(pages)}.map(p=>({{...p,"
                      f"words:p.words.map(text=>({{text}}))}}));process.stdout.write(JSON.stringify(L.timePages(pages,"
                      f"{json.dumps(timing)},100).map(p=>[p.showFrom,p.showTo])))")
            drawn = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True,
                                              timeout=120).stdout)
            script = (f"const L=require({json.dumps(str(bundle))});const T={json.dumps(stream)};"
                      f"const P={json.dumps(verdict)};const gs=L.balancePages(L.groupPages({json.dumps(tokens)},P),P,T);"
                      f"process.stdout.write(JSON.stringify(L.timePages(gs.map(g=>({{start:g[0].start,"
                      f"end:g[g.length-1].end,words:g.map(x=>({{text:x.text}}))}})),T,P.leadMs).map(p=>"
                      f"[p.words.map(w=>w.text).join(' '),p.showFrom,p.showTo])))")
            said = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True,
                                             timeout=120).stdout)
        read = captions.time_pages([{"start": p["start"], "end": p["end"], "chars": len(" ".join(p["words"])),
                                     "words": len(p["words"])} for p in pages], timing, 100)
        for (frm, to), p in zip(drawn, read):
            self.assertAlmostEqual(frm, p["from"], places=9)
            self.assertAlmostEqual(to, p["to"], places=9)
        groups = captions.balance(opening.group_pages(tokens, verdict), verdict, stream)
        mine = captions.time_pages([{"start": g[0]["start"], "end": g[-1]["end"], "chars": len(" ".join(x["text"] for x in g)),
                                     "words": len(g)} for g in groups], stream, verdict["leadMs"])
        self.assertEqual([x[0] for x in said], [" ".join(x["text"] for x in g) for g in groups])
        for (_, frm, to), p in zip(said, mine):
            self.assertAlmostEqual(frm, p["from"], places=9)
            self.assertAlmostEqual(to, p["to"], places=9)
        # "about this publicly before," shows from 0.1 s before "about" for the 1.2 s its words take to say.
        self.assertEqual((said[1][0], round(said[1][1] * 60), round(said[1][2] * 60)), ("about this publicly before,", 44, 116))


class FrameRate(unittest.TestCase):
    def test_the_stream_plays_at_its_own_rate_and_a_talk_at_30(self):
        stream = {"source": {"video": str(FIXTURES / "stream.mp4")}}
        self.assertEqual(camera.clip_fps({**stream, "profile": "stream"}), 60)
        self.assertEqual(camera.clip_fps({**stream, "profile": "talk"}), 30)
        self.assertEqual(camera.clip_fps(stream), 30)
        self.assertEqual(camera.clip_fps({"source": {"video": str(FIXTURES / "talk.mp4")}, "profile": "lecture"}), 30)

    def test_a_plate_at_60_has_a_frame_for_each_60th(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "track.json").write_text(json.dumps({"times": [0, 10], "subject": [None, None]}))
            plan = {"source": {"video": str(FIXTURES / "stream.mp4")}, "profile": "stream",
                    "segments": [{"a": 1.0, "b": 3.5}, {"a": 5.0, "b": 6.25}]}
            c = reframe(d, plan, "9x16", "--fps", "60", "--rect", "0,0,384,216", "--size", "1080x608")
            self.assertEqual((c["fps"], c["frames"], c["segStarts"]), (60, 225, [0, 150]))

    def test_an_insert_is_brought_to_the_rate_with_no_repeated_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for rate in (24, 60):
                src = d / f"insert-{rate}.mp4"
                ffmpeg("-f", "lavfi", "-i", f"testsrc2=size=320x240:rate={rate}:duration=1", "-pix_fmt", "yuv420p", src)
                plain = d / f"plain-{rate}.mp4"
                ffmpeg("-i", src, "-vf", "fps=30", plain)
                made = camera.conform(src, 30, d / f"made-{rate}.mp4")
                self.assertEqual(camera.source_fps(made), 30)
                repeated, frames = camera.repeated_frames(made)
                self.assertEqual(repeated, 0, rate)
                self.assertGreaterEqual(frames, 27)
                if rate == 24:
                    self.assertGreater(camera.repeated_frames(plain)[0], 0)   # a plain change of rate repeats frames
            self.assertEqual(camera.conform(d / "made-24.mp4", 30, d / "again.mp4"), d / "made-24.mp4")


class PunchIns(unittest.TestCase):
    def test_a_move_starts_where_the_change_rises_through_its_median(self):
        # Still at about 1 grey level, a gesture from 0.5 s, still, another from 1.7 s; the median is 2.65.
        change = np.array([1.0, 1.2, 1.1, 1.3, 1.0, 6, 9, 9, 8, 6, 5, 4, 1.1, 1.2, 1.0, 1.1, 1.2, 7, 8, 9])
        times = np.arange(len(change)) / 10
        self.assertEqual(pace.move_starts(times, change), [0.5, 1.7])
        # A wobble that never rises far over where it lay is no move.
        self.assertEqual(pace.move_starts(times, np.array([2.0, 2.2] * 10)), [])

    def test_a_punch_in_lands_on_a_move_else_a_stressed_word(self):
        plan = {**json.loads((FIXTURES / "talk.plan.json").read_text()), "profile": "talk",
                "layer": {"text": "What a commencement\nspeech is for"}}
        tl = pace.Timeline(plan, W)
        moves = {round(m[0], 2) for m in pace.moves(plan, tl)}
        stressed = pace.stressed(plan, tl)
        self.assertTrue(moves)
        pace.fill(plan, W)
        auto = [z for z in plan["camera"]["zooms"] if z.get("auto")]
        self.assertTrue(auto)
        for z in auto:
            at = z["t"]
            on_move = isinstance(at, (int, float)) and any(abs(at - m) < 0.011 for m in moves)
            on_stress = isinstance(at, str) and int(at[1:].split("@")[0]) in stressed
            self.assertTrue(on_move or on_stress or isinstance(at, str), z)
        self.assertTrue(any(isinstance(z["t"], (int, float)) for z in auto), auto)


class OpeningCaptions(unittest.TestCase):
    """The opening's words in their own preset (DESIGN.md 4.3 item 5): under every profile built on `attention` the pages
    whose first word starts inside the opening's 3 s are drawn in `verdict`, as word pages, the rest in the clip's
    preset, the switch between two pages. `calm` and `lecture` draw one preset, as does a plan that writes
    `captions.opening: null`."""

    # The fixture talk's first passage, "A commencement address is meant to be a dance between youth and wisdom" to
    # "That's supposed to be me.": its first three pieces. The second passage holds words said at 28 characters a
    # second, which no sentence page shows at 20 whatever the opening.
    FIRST = json.loads((FIXTURES / "talk.plan.json").read_text())["segments"][:3]

    def tokens(self, segments=None):
        """The fixture talk's words as render.py hands them to the captions, in edit seconds."""
        out, off = [], 0.0
        for s in segments or json.loads((FIXTURES / "talk.plan.json").read_text())["segments"]:
            for i in range(s["w"][0], s["w"][1] + 1):
                out.append({"text": W[i]["w"], "start": round(off + max(W[i]["s"], s["a"]) - s["a"], 3),
                            "end": round(off + min(W[i]["e"], s["b"]) - s["a"], 3)})
            off += s["b"] - s["a"]
        return out

    def cap(self, plan):
        """The fixture talk's caption props as render.py makes them for `plan`, timed at 30 frames a second."""
        from cutroom import render

        return {**render.caption_props(profiles.resolve(plan)["captions"]), "tokens": self.tokens(),
                "timing": captions.timing_props(plan, 30, [])}

    def test_the_opening_is_drawn_in_verdict_and_the_switch_falls_between_two_pages(self):
        cap = self.cap({"profile": "talk"})
        self.assertEqual(cap["opening"], {"preset": "verdict", "until": 3, "wordPages": True})
        laid = captions.page_groups(cap, "9x16")
        names = [q["name"] for q, _, _ in laid]
        n = names.count("VERDICT")
        self.assertEqual(names, ["VERDICT"] * n + ["LECTURE"] * (len(names) - n))
        self.assertEqual([[t["text"] for t in g] for _, g, _ in laid[:n]],
                         [["A", "commencement", "address"], ["is", "meant", "to"], ["be", "a", "dance"]])
        self.assertEqual([t for _, g, _ in laid for t in g], cap["tokens"])
        # The opening's pages are the pages verdict lays over all the words as word pages, as under `stream`: the last
        # runs past 3 s whole and the clip's preset takes over on the first page that starts at 3 s or later.
        words = {**cap["timing"], "page": cap["timing"]["word"], "speech": True}
        verdict = captions.page_groups({**cap, "preset": "verdict", "opening": None, "timing": words}, "9x16")
        self.assertEqual([g for _, g, _ in laid[:n]], [g for _, g, _ in verdict[:n]])
        self.assertEqual([w for _, _, w in laid], [True] * n + [False] * (len(laid) - n))
        self.assertTrue(all(g[0]["start"] < 3 for _, g, _ in laid[:n]))
        self.assertGreater(laid[n - 1][1][-1]["end"], 3)
        self.assertGreaterEqual(laid[n][1][0]["start"], 3)
        # Each preset at the profile's smallest size or larger: verdict at its own 76 px, lecture at 64.
        self.assertEqual((laid[0][0]["size"]["v"], laid[n][0]["size"]["v"]), (76, 64))
        # Timed as sentence pages, five sixths of a second each, the three would outrun the speech: "is meant to" would
        # show for 0.67 s before "be a dance" must arrive. As word pages each shows as long as its words take to say.
        pages = [{"start": g[0]["start"], "end": g[-1]["end"], "preset": q, "words": len(g),
                  "chars": len(" ".join(t["text"] for t in g))} for q, g, _ in laid]
        sentences = captions.time_pages([dict(p) for p in pages], cap["timing"], 100)
        self.assertLess(sentences[2]["first"] - sentences[1]["first"], 25)
        timed = captions.time_pages([{**p, "wordPage": w} for p, (_, _, w) in zip(pages, laid)], cap["timing"], 100)
        for p in timed[:n]:
            self.assertGreaterEqual(p["endFrame"] - p["first"], min(p["chars"] / 20, p["end"] - p["start"]) * 30 - 1e-6)

    def test_the_renderer_lays_the_opening_as_the_reports_read_it(self):
        """layout.ts pageGroups() and timePages(), bundled for node, against cutroom/captions.py, under `talk` with the
        clip in `lecture` and in `fireside`, whose lead of 80 ms is shorter than verdict's: each page arrives by the
        lead of the preset that draws it."""
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "layout.cjs"
            subprocess.run([str(ROOT / "renderer" / "node_modules" / ".bin" / "esbuild"), "src/captions/layout.ts", "--bundle",
                            "--platform=node", "--format=cjs", f"--outfile={bundle}", "--log-level=warning"],
                           cwd=ROOT / "renderer", check=True, timeout=120)
            for preset in ("lecture", "fireside"):
                cap = self.cap({"profile": "talk", "captions": {"preset": preset}})
                laid = captions.page_groups(cap, "9x16")
                first, main = laid[0][0], laid[-1][0]
                opens = {"p": first, "until": cap["opening"]["until"], "wordPages": cap["opening"]["wordPages"]}
                script = (f"const L=require({json.dumps(str(bundle))});const T={json.dumps(cap['timing'])};"
                          f"const gs=L.pageGroups({json.dumps(cap['tokens'])},{json.dumps(main)},T,{json.dumps(opens)});"
                          f"process.stdout.write(JSON.stringify(L.timePages(gs.map(([g,q,w])=>({{start:g[0].start,"
                          f"end:g[g.length-1].end,words:g.map(x=>({{text:x.text}})),preset:q,wordPage:w}})),T,"
                          f"{main['leadMs']}).map(p=>[p.preset.name,p.words.map(w=>w.text).join(' '),p.showFrom,p.showTo])))")
                drawn = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True,
                                                  timeout=120).stdout)
                read = captions.time_pages([{"start": g[0]["start"], "end": g[-1]["end"], "preset": q, "wordPage": w,
                                             "words": len(g), "chars": len(" ".join(t["text"] for t in g))}
                                            for q, g, w in laid], cap["timing"], main["leadMs"])
                self.assertEqual([d[:2] for d in drawn], [[q["name"], " ".join(t["text"] for t in g)] for q, g, _ in laid])
                for (_, _, frm, to), p in zip(drawn, read):
                    self.assertAlmostEqual(frm, p["from"], places=9)
                    self.assertAlmostEqual(to, p["to"], places=9)
                # The first page arrives 0.1 s before "A", verdict's lead; the first of the clip's preset by its own.
                k = next(i for i, (q, _, _) in enumerate(laid) if q is main)
                lead = min(main["leadMs"] / 1000, cap["timing"]["lead"])
                self.assertEqual(read[0]["first"], math.ceil((laid[0][1][0]["start"] - 0.1) * 30 - 1e-6))
                self.assertEqual(read[k]["first"], math.ceil((laid[k][1][0]["start"] - lead) * 30 - 1e-6), preset)

    def test_the_reports_read_each_page_in_the_preset_that_draws_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            plan = {**json.loads((FIXTURES / "talk.plan.json").read_text()), "segments": self.FIRST}
            n = int(sum(s["b"] - s["a"] for s in plan["segments"]) * 30)
            (d / "plan.json").write_text(json.dumps({**plan, "profile": "talk",
                                                     "source": {"words": str(FIXTURES / "talk.words.json")}}))
            cap = {**self.cap({"profile": "talk"}), "tokens": self.tokens(self.FIRST)}
            (d / "props-9x16.json").write_text(json.dumps({"captions": cap, "layout": [], "overlays": []}))
            (d / "plate-9x16.camera.json").write_text(json.dumps({"fps": 30, "segStarts": [0], "crop": [[0, 0, 1, 1]] * n,
                                                                  "face": [[540, 700]] * n, "maxUpscale": 1}))
            clip = opening.Clip(d, "9x16", video=d / "none.mp4")
            pages, p = opening.caption_pages(clip)
            self.assertEqual(p["name"], "LECTURE")
            self.assertEqual([(pg["preset"]["name"], pg["size"], pg["wordPage"]) for pg in pages[:4]],
                             [("VERDICT", 76, True)] * 3 + [("LECTURE", 64, False)])
            self.assertTrue(all(pg["baseline"] <= opening.band_box("9x16")["bottom"] for pg in pages))
            line = opening.line_captions(clip, opening.THRESHOLDS["talk"], True)
            self.assertEqual(line["level"], "pass", line["detail"])
            self.assertEqual(line["data"]["presets"], [["verdict", 76, 3], ["lecture", 64, len(pages) - 3]])
            self.assertIn("preset verdict, 76 px, for the 3 pages of the opening, then lecture, 64 px", line["detail"])
            th = cut.judged_by("talk")
            for line in (cut.line_caption_timing(clip, th, True), cut.line_caption_speed(clip, th, True)):
                self.assertEqual(line["level"], "pass", line["detail"])

    def test_calm_and_lecture_draw_one_preset(self):
        for plan in ({}, {"profile": "lecture"}):
            with self.subTest(profile=plan.get("profile", "calm")):
                self.assertNotIn("opening", profiles.resolve(plan)["captions"])
                cap = self.cap(plan)
                self.assertNotIn("opening", cap)
                p = opening.drawn_preset(cap, "9x16")
                groups = opening.group_pages(cap["tokens"], p)
                groups = captions.balance(groups, p, cap["timing"]) if cap["timing"] else groups
                self.assertEqual(captions.page_groups(cap, "9x16"), [(p, g, False) for g in groups])

    def test_a_plan_writes_its_own_opening_or_none(self):
        from cutroom import plan as schema

        self.assertEqual(schema.check({"captions": {"preset": "lecture", "opening": None}}), [])
        self.assertEqual(self.cap({"profile": "talk", "captions": {"opening": "punch"}})["opening"],
                         {"preset": "punch", "until": 3, "wordPages": True})
        self.assertEqual(self.cap({"profile": "stream", "captions": {"opening": "fireside"}})["opening"],
                         {"preset": "fireside", "until": 3})
        self.assertEqual(self.cap({"profile": "talk", "captions": {"opening": "caption:word-key"}})["opening"]["preset"],
                         "verdict")
        cap = self.cap({"profile": "talk", "captions": {"opening": None}})
        self.assertNotIn("opening", cap)
        self.assertEqual({q["name"] for q, _, _ in captions.page_groups(cap, "9x16")}, {"LECTURE"})
        # Where the clip's preset is the opening's, as under `stream`, nothing changes.
        self.assertNotIn("opening", self.cap({"profile": "stream"}))


class CaptionTokens(unittest.TestCase):
    """The fixture's talk with words its transcript gives no length, stacked as transcribe.py stacks the words it could
    not place: three on the instant the word before them ends, with the word after them given 50 ms there and no word
    in the 1.8 s left of the piece, as a transcriber stacks a sentence it could not place before a stretch with no
    word; one with the word after it given 50 ms on its instant; one at the end of its piece; two whose next word
    starts 78 ms after their instant."""

    def test_every_word_the_edit_plays_has_a_token_with_a_length(self):
        from cutroom import render

        plan = json.loads((FIXTURES / "talk.plan.json").read_text())
        words = json.loads(json.dumps(W))
        changed = set()

        def stack(first, last, start=None, end=None):
            """Words first..last-1 with no length where `first - 1` ends, `last` given 50 ms there; `start` and
            `end` set the times of the word after `last`."""
            at = words[first - 1]["e"]
            for i in range(first, last):
                words[i]["s"] = words[i]["e"] = at
            words[last]["s"], words[last]["e"] = at, round(at + 0.05, 3)
            changed.update(range(first, last + 1))
            if start is not None:
                words[last + 1]["s"], words[last + 1]["e"] = start, end
                changed.add(last + 1)

        stack(9, 12)
        stack(24, 25)
        words[31]["s"] = words[31]["e"] = words[30]["e"]
        changed.add(31)
        stack(98, 100, 38.0, 38.08)
        played = [i for s in plan["segments"] for i in range(s["w"][0], s["w"][1] + 1)]
        toks = render.build_tokens(plan, render.Timeline(plan["segments"], words))
        self.assertEqual([t["src"] for t in toks], played)
        for t, u in zip(toks, toks[1:]):
            self.assertLess(t["start"], u["start"], (t, u))
        for t in toks:
            self.assertGreater(t["end"], t["start"], t)
        # The words the transcript times as the fixture does keep their tokens.
        before = {t["src"]: t for t in render.build_tokens(plan, render.Timeline(plan["segments"], W))}
        self.assertEqual([t for t in toks if t["src"] not in changed], [before[i] for i in played if i not in changed])

    def test_a_word_is_captioned_no_earlier_than_its_piece(self):
        """Parakeet hears the first word of the second piece 0.3 s before the cut that brings it in; its caption starts
        on the cut. The voice is silence of the edit's length, the words Parakeet hears made in the test."""
        import soundfile as sf
        from unittest import mock

        from cutroom import render, transcribe

        plan = json.loads((FIXTURES / "talk.plan.json").read_text())
        toks = render.build_tokens(plan, render.Timeline(plan["segments"], W))
        second = next(t for t in toks if t["piece"] > 0)
        self.assertGreater(second["piece"], 0.3)
        heard = [{"w": t["text"], "s": t["start"] - (0.3 if t is second else 0.0),
                  "e": t["end"] - (0.3 if t is second else 0.0)} for t in toks]
        with tempfile.TemporaryDirectory() as tmp:
            voice = Path(tmp) / "voice.wav"
            sf.write(voice, np.zeros(int((toks[-1]["end"] + 1) * 16000), dtype="float32"), 16000)
            with mock.patch.object(transcribe, "_parakeet", return_value=mock.Mock()), \
                    mock.patch.object(transcribe, "_pk_words", return_value=heard):
                render.retime(toks, str(voice))
        self.assertEqual(second["start"], second["piece"])
        self.assertGreater(second["end"], second["start"])
        for t, h in zip(toks, heard):
            if t is not second:
                self.assertAlmostEqual(t["start"], round(h["s"], 3), places=3)

    def test_a_word_ends_on_its_last_letter_when_its_punctuation_comes_late(self):
        """Parakeet's tokens on the voice of the proof's stream-1, which emit the "!" of "biblioteca" over the scream
        10.64 s after its last letter: the word keeps its "!" and ends within two frames of its last letter."""
        from types import SimpleNamespace

        from cutroom import transcribe

        heard = [(" We", 2.24), (" got", 2.56), (" to", 2.72), (" don", 3.12), ("de", 3.28), (" la", 3.84), (" b", 4.0),
                 ("ib", 4.16), ("lio", 4.32), ("te", 4.4), ("ca", 4.8), ("!", 15.44)]
        words = transcribe._pk_words(SimpleNamespace(tokens=[t for t, _ in heard], timestamps=[s for _, s in heard]), 0.0)
        self.assertEqual([w["w"] for w in words], ["We", "got", "to", "donde", "la", "biblioteca!"])
        self.assertEqual(words[-1]["s"], 4.0)
        self.assertLessEqual(words[-1]["e"], 4.8 + 2 * transcribe.FRAME + 1e-9)


class OnCuts(unittest.TestCase):
    """The fixture talk cut as a talk's clips are. Its layer is held 4.6 s, eight frames short of the first cut. Its
    Takeover starts on the first word of the third piece, four frames after the cut; a caption zone covers the same span.
    A NameTag starts on the first word of the second piece. `cutroom plan`, then `cutroom stills` at 11.5 s, between
    that cut and the word, under `talk` and under `calm`."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        plan = clip("talk", tmp.name)
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(Path(tmp.name) / "claude")}
        p = json.loads(plan.read_text())
        span = {"from": "#70", "to": "#76.e+0.3"}
        p.update({"layout": {"9x16": {"use": "speaker"}},
                  "layer": {"text": "What a commencement\nspeech is for", "hold": 4.6},
                  "overlays": [{"type": "Takeover", **span, "props": {"words": [{"text": "Today", "at": "#70"}], "dim": 0.9}},
                               {"type": "NameTag", "from": "#13", "to": "#16", "props": {"name": "A speaker"}}]})
        p["captions"]["zones"] = {"9x16": [{**span, "hide": True}]}
        cls.said, cls.plans, cls.props, cls.dark = {}, {}, {}, {}
        for profile in ("talk", None):
            plan.write_text(json.dumps({**p, "profile": profile}, indent=2))
            for verb, *args in (("plan",), ("stills", "11.5", "--no-retime")):
                r = subprocess.run([str(ROOT / "cli" / "cutroom"), verb, str(plan), *args], capture_output=True,
                                   text=True, env=env, timeout=1200)
                if r.returncode:
                    raise AssertionError(r.stdout[-2000:] + r.stderr[-2000:])
                if verb == "plan":
                    cls.said[profile] = r.stdout
            cls.plans[profile] = json.loads(plan.read_text())
            cls.props[profile] = json.loads((plan.parent / "props-9x16.json").read_text())
            still = cv2.imread(str(plan.parent / "renders" / "still-9x16-11.5.png"))
            cls.dark[profile] = still.mean() / opening.read_frame(plan.parent / "plate-9x16.mp4", 11.5, (1080, 1920)).mean()

    def test_the_layer_leaves_on_a_cut_within_half_a_second(self):
        props = self.props["talk"]
        cut = props["cutFlash"][0]
        self.assertTrue(4.6 < cut <= 4.6 + profiles.CAPTION_TIMING["cut"], cut)
        # It leaves on the frame the piece after the cut starts on.
        on = round(round(cut * 30) / 30, 3)
        self.assertEqual(props["hook"]["to"], on)
        self.assertIn(f"on a cut: the layer leaves at {on:.2f} s, not 4.60 s", self.said["talk"])

    def test_a_takeover_comes_in_on_the_cut_before_it_and_its_caption_zone_with_it(self):
        props, plan = self.props["talk"], self.plans["talk"]
        tl = pace.Timeline(plan, W)
        cut, word, end = props["cutFlash"][1], round(tl.ref("#70"), 3), round(tl.ref("#76.e+0.3"), 3)
        self.assertTrue(cut < 11.5 < word <= cut + profiles.CAPTION_TIMING["cut"], (cut, word))
        on = round(round(cut * 30) / 30, 3)
        takeover, tag = props["overlays"]
        self.assertEqual((takeover["from"], takeover["to"]), (on, end))
        self.assertEqual([(z["from"], z["to"]) for z in props["captions"]["zones"]], [(on, end)])
        self.assertIn(f"on a cut: the Takeover comes in at {on:.2f} s, not {word:.2f} s", self.said["talk"])
        # The render draws the frame dark from the cut: at 11.5 s, before the word, the still holds a tenth of the
        # plate's light under the Takeover's dim of 0.9 and no caption.
        self.assertLess(self.dark["talk"], 0.3)
        # The pace rule reads the Takeover where it is drawn. A NameTag covers no frame: it stays on its word.
        changes = pace.changes(plan, tl, "9x16")
        self.assertIn(cut, changes)
        self.assertNotIn(word, changes)
        self.assertEqual(tag["from"], round(tl.ref("#13"), 3))
        self.assertLess(tag["from"] - props["cutFlash"][0], profiles.CAPTION_TIMING["cut"])

    def test_a_takeover_that_goes_on_a_cut_shows_to_the_frame_before_it(self):
        """A Takeover as its plan resolves, 50.166 to 52.686 s, between the cuts at 50.046 and 52.696 s,
        whose pieces start on frames 1501 and 1581: on them it shows from frame 1501 for the frames Clip.tsx counts,
        round((to - from) x fps), up to frame 1581."""
        drawn = {"overlays": [{"type": "Takeover", "from": 50.166, "to": 52.686}]}
        pace.on_cuts({"profile": "talk"}, drawn, [round(c * 30) / 30 for c in (50.046, 52.696)])
        o = drawn["overlays"][0]
        first = round(o["from"] * 30)
        self.assertEqual((first, first + round((o["to"] - o["from"]) * 30)), (1501, 1581))

    def test_calm_moves_nothing(self):
        props, plan = self.props[None], self.plans[None]
        tl = pace.Timeline(plan, W)
        word = round(tl.ref("#70"), 3)
        # Under calm a cut falls as near to each: 0.26 s after the layer's 4.6 s and 0.13 s before the word.
        self.assertTrue(any(0 < c - 4.6 <= 0.5 for c in props["cutFlash"]), props["cutFlash"])
        self.assertTrue(any(0 < word - c <= 0.5 for c in props["cutFlash"]), props["cutFlash"])
        self.assertEqual(props["hook"]["to"], 4.6)
        self.assertEqual((props["overlays"][0]["from"], props["captions"]["zones"][0]["from"]), (word, word))
        self.assertNotIn("on a cut", self.said[None])


if __name__ == "__main__":
    unittest.main()
