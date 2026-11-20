"""The make job (cutroom/make.py, DESIGN-2.md 8.5): a plan whose spine is a voice re-timed by a second voice with
nothing else moved; a plan whose spine is a track, with "b" anchors and every cut on a beat; the kit's components and a
component of the project's own named in a plan and drawn in a still; the checks of a story's plan failing on plans made
to break them; a line's pause and the quiet at its edges under the silence a feed profile calls dead; a year said as a
year paying a title's number; both reports on a clip with no camera.

The two voices are made here: the story's script, each word a burst of noise at the times a voice would give it, the
second slower with a gap between its words, so the suite needs no `say`, no transcriber for the voice and no network. The
track is test_music's drum pattern. The suite draws stills and sound, never a whole video: the reports read a stand-in
for the render that ffmpeg makes from a colour and the clip's own voice."""
import json
import os
import shutil
import subprocess
import tempfile
import types
import unittest
from pathlib import Path

import cv2
import numpy as np
import soundfile as sf

from cutroom import beats, broll, make, music, pace, plan as plan_schema, profiles, render, sound
from cutroom import report_cut as rc
from cutroom import report_opening as ro
from cutroom.voice import fit, script_words
from tests.test_music import BAR, P, drums

ROOT = Path(__file__).resolve().parent.parent
CUTROOM = ROOT / "cli" / "cutroom"
SR = 48000

# A story's script: 88 words in seven lines, each with the pause after it.
LINES = [
    ("l1", "In eighteen fifty-nine, the poet Charles Baudelaire called photography the refuge of failed painters.", 0.25),
    ("l2", "Painters too lazy, he wrote, to finish their studies.", None),
    ("l3", "Back then, a portrait meant months of sitting still while a painter copied every detail.", None),
    ("l4", "Then a wooden box with a lens did it in seconds.", None),
    ("l5", "Painting didn't die. It stopped copying the world.", None),
    ("l6", "Monet painted light on water. Renoir painted crowds in motion, the things a camera couldn't catch.", None),
    ("l7", "The camera didn't kill painting. It set painters free to do what no camera could.", None),
]
# The caption breaks that keep every page of both voices at one to three words (the story's own, make.pages()).
BREAKS = [4, 20, 29, 64, 79]
COLOURS = [(40, 90, 200), (200, 60, 40), (40, 170, 90), (210, 180, 40), (150, 60, 170), (30, 160, 170),
           (220, 120, 30), (90, 90, 90), (230, 230, 230), (20, 60, 120), (170, 40, 90), (120, 160, 40),
           (60, 40, 30), (240, 150, 160)]


def cutroom(*args, home):
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(Path(home) / "claude-config"), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([str(CUTROOM), *map(str, args)], capture_output=True, text=True, env=env, timeout=1200)


def spoken(pace_, gap, pauses=None):
    """The script's words with the times a voice of this pace would give them, a line's pause the script's or the one
    `pauses` names for it: (words, seconds of sound)."""
    words, t = [], 0.3
    for line, text, pause in LINES:
        pause = (pauses or {}).get(line, pause)
        for w in script_words(text):
            d = (0.1 + 0.052 * len("".join(c for c in w if c.isalnum()))) * pace_
            words.append({"w": w, "s": round(t, 3), "e": round(t + d, 3), "line": line, "i": len(words)})
            t += d + gap
        t += (pause if pause is not None else profiles.NARRATION["pause"]) - gap
    return words, t + 0.4


VOICES = {"A": spoken(1.0, 0.0), "B": spoken(1.2, 0.05)}


def write_voice(folder, name, said=None):
    """voice.words.json and voice.wav of voice `name` in `folder`, or of the words `said` in its name: each word a
    burst of noise, silence between."""
    words, length = said or VOICES[name]
    rng = np.random.default_rng(len(words))
    x = np.zeros(int(length * SR), np.float32)
    for w in words:
        a, b = int(w["s"] * SR), int(w["e"] * SR)
        x[a:b] = (rng.standard_normal(b - a) * 0.08 * np.hanning(b - a)).astype(np.float32)
    sf.write(folder / "voice.wav", x, SR, subtype="PCM_16")
    (folder / "voice.words.json").write_text(json.dumps({"source": str(folder / "voice.wav"), "from": 0.0,
                                                         "duration": round(length, 3), "language": "en",
                                                         "voice": {"by": "test", "voice": name}, "words": words}))


def cut_words():
    """The words the cutaways start on: each cutaway runs 2.2 to 3.4 s on voice A and 3.9 s at most on voice B, the
    last one to the end the same, every one starting on a word. Chosen once from both voices, as a session chooses
    them on the draft knowing the real voice runs slower."""
    a, b = VOICES["A"][0], VOICES["B"][0]
    end_a, end_b = a[-1]["e"] + 0.25, b[-1]["e"] + 0.25

    def fits(da, db):
        return 2.2 <= da <= 3.4 and db <= 3.9

    def walk(k):
        if fits(end_a - a[k]["s"], end_b - b[k]["s"]):
            return [k]
        for j in range(k + 1, len(a)):
            if a[j]["s"] - a[k]["s"] > 3.4:
                break
            if fits(a[j]["s"] - a[k]["s"], b[j]["s"] - b[k]["s"]):
                rest = walk(j)
                if rest:
                    return [k] + rest
        return None

    found = walk(0)
    if not found:
        raise AssertionError("the two voices give no cuts that fit both")
    return found


def stills_of(folder, n):
    """`n` stills of solid colours, 2400 by 1400, in folder/stock/; their names."""
    (folder / "stock").mkdir(parents=True, exist_ok=True)
    names = []
    for k in range(n):
        img = np.zeros((1400, 2400, 3), np.uint8)
        img[:] = COLOURS[k % len(COLOURS)][::-1]
        cv2.imwrite(str(folder / "stock" / f"still-{k}.png"), img)
        names.append(f"stock/still-{k}.png")
    return names


def story(project, voice="A"):
    """A story project: its brief and a clip folder with the narration of `voice`, the script and a plan whose
    cutaways run wall to wall, each a still on its word with no `for`. Returns the plan's path."""
    clip = project / "clips" / "story"
    clip.mkdir(parents=True, exist_ok=True)
    (project / "brief.json").write_text(json.dumps({"job": "make", "profile": "story", "language": "en"}))
    write_voice(clip, voice)
    ats = cut_words()
    files = stills_of(project, len(ats))
    words = VOICES["A"][0]
    entries = [{"at": "#0-0.5" if k == 0 else f"#{i}", "shows": f"a field of colour {k + 1}",
                "also": ["a flat colour", "a colour field"], "src": files[k], "slot": f"s{k + 1}"}
               for k, i in enumerate(ats)]
    # One cutaway is a video, fitted for the length it plays to the next one's start.
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30:duration=6",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(project / "stock" / "moving.mp4")],
                   check=True)
    entries[6].update({"src": "stock/moving.mp4", "in": 0.5, "shows": "a test pattern moving"})
    plan = {"id": "story", "title": "The camera did not kill painting", "job": "make", "profile": "story",
            "placements": ["shorts", "reels"], "spine": "voice",
            "voice": {"script": [{"id": i, "text": t, **({"pause": p} if p is not None else {})} for i, t, p in LINES],
                      "synthetic": True},
            "edit": [{"words": [0, len(words) - 1], "keepPauses": True}], "formats": ["9x16"],
            "layer": {"text": "The camera did not kill painting"},
            "captions": {"breaks": BREAKS}, "broll": entries}
    (clip / "plan.json").write_text(json.dumps(plan, indent=2))
    return clip / "plan.json"


def resolved(plan_path):
    """(the plan as written, without what `cutroom plan` writes; the segments; each cutaway's word and its edit
    seconds; the timeline)."""
    plan = json.loads(plan_path.read_text())
    words = json.loads((plan_path.parent / "voice.words.json").read_text())["words"]
    tl = pace.Timeline(plan, words)
    placed = [(p["entry"]["at"], round(max(p["from"], 0.0), 3), round(p["to"], 3)) for p in broll.placed(plan, tl)]
    written = {k: v for k, v in plan.items() if k != "segments"}
    return written, plan["segments"], placed, tl


class VoiceSpine(unittest.TestCase):
    """The check of DESIGN-2.md 8.5 on the fixture: the plan as written stays and only its resolved times move."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name)
        cls.plan = story(cls.home / "story")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_a_second_voice_re_times_the_plan_with_nothing_moved(self):
        r = cutroom("plan", self.plan, home=self.home)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("  ! ", r.stdout)
        self.assertIn("100.0%", r.stdout)   # wall to wall
        written_a, segs_a, placed_a, tl_a = resolved(self.plan)
        self.assertNotIn("camera", written_a)   # no camera, so the pace rule wrote no punch-in

        clip = self.plan.parent
        narration = (clip / "voice.wav").read_bytes()
        r = cutroom("stills", self.plan, f"{(placed_a[2][1] + placed_a[2][2]) / 2:.2f}", "--no-retime", home=self.home)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
        self.assertEqual((clip / "voice.wav").read_bytes(), narration)   # the narration stays; the clip's voice is apart
        self.assertTrue((clip / make.EDIT_STEM).is_file())
        still_a = next((clip / "renders").glob("still-9x16-*.png"))
        self.assertColour(still_a, COLOURS[2])
        props = json.loads((clip / "props-9x16.json").read_text())
        self.assertIsNone(props["plate"])
        self.assertEqual(props["face"]["xy"], [])

        write_voice(clip, "B")   # the real voice arrives
        r = cutroom("plan", self.plan, home=self.home)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("  ! ", r.stdout)
        written_b, segs_b, placed_b, tl_b = resolved(self.plan)
        self.assertEqual(written_a, written_b)   # the plan as written is unchanged
        self.assertGreater(segs_b[0]["b"] - segs_b[0]["a"], segs_a[0]["b"] - segs_a[0]["a"] + 3)
        self.assertEqual([a for a, _, _ in placed_a], [a for a, _, _ in placed_b])
        moved = [(fa, fb) for (_, fa, _), (_, fb, _) in zip(placed_a[1:], placed_b[1:])]
        self.assertTrue(all(fb > fa for fa, fb in moved), moved)   # every cut moved with its word
        for (at, a, b), nxt in zip(placed_b, placed_b[1:] + [(None, tl_b.duration, None)]):
            self.assertAlmostEqual(b, nxt[1], places=3)   # wall to wall on the new voice
            if at != "#0-0.5":
                self.assertAlmostEqual(a, tl_b.ref(at), places=3)   # on its word
        # Drawn again at the middle of the same cutaway, now later: the same picture.
        for f in (clip / "renders").glob("still-*.png"):
            f.unlink()
        r = cutroom("stills", self.plan, f"{(placed_b[2][1] + placed_b[2][2]) / 2:.2f}", "--no-retime", home=self.home)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
        self.assertColour(next((clip / "renders").glob("still-9x16-*.png")), COLOURS[2])

    def assertColour(self, still, rgb):
        img = cv2.imread(str(still))
        h, w = img.shape[:2]
        mid = img[int(h * 0.42):int(h * 0.5), int(w * 0.3):int(w * 0.7)].reshape(-1, 3).mean(axis=0)[::-1]
        self.assertLess(float(np.abs(mid - np.array(rgb)).max()), 30, (mid, rgb))


class StoryChecks(unittest.TestCase):
    """`cutroom plan` on a story: each check failing on a plan made to break it and passing on the plan as made."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name)
        cls.good = story(cls.home / "story")
        cls.base = json.loads(cls.good.read_text())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def broken(self, change, *said):
        plan = json.loads(json.dumps(self.base))
        change(plan)
        self.good.write_text(json.dumps(plan, indent=2))
        r = cutroom("plan", self.good, home=self.home)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        for s in said:
            self.assertIn(s, r.stdout)
        return r.stdout

    def test_the_plan_as_made_passes(self):
        self.good.write_text(json.dumps(self.base, indent=2))
        r = cutroom("plan", self.good, home=self.home)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_gap_in_the_picture(self):
        def gap(plan):
            plan["broll"][3]["for"] = 1.3
        out = self.broken(gap, "the picture is empty from", "under `story` the cutaways run wall to wall")
        self.assertIn("broll 4 (s4)", out)

    def test_a_cutaway_far_from_its_word(self):
        def far(plan):
            at = plan["broll"][5]["at"]
            plan["broll"][5]["at"] = f"{at}+1.4"
        self.broken(far, "broll 6 (s6)", "from the word it shows", "a cutaway starts within 1 s of its word")

    def test_a_cutaway_too_long(self):
        def long(plan):
            del plan["broll"][7]
        self.broken(long, "under `story` a cutaway runs 2 to 4 s")

    def test_the_length_band(self):
        def short(plan):
            plan["edit"] = [{"words": [0, 22], "keepPauses": True}]
            plan["broll"] = [e for e in plan["broll"] if int(e["at"].split("-")[0][1:]) < 20]
        self.broken(short, "under `story` it runs 25 to 50 s")

    def test_a_caption_page_of_four_words(self):
        def four(plan):
            plan["captions"] = {}
        self.broken(four, "holds 4 words; under `story` a page holds 1 to 3")

    def test_a_cutaway_with_no_picture(self):
        def none(plan):
            plan["broll"][2].pop("src")
        self.broken(none, "names no file (`src`) and no `graphic`")

    def test_a_named_pause_of_half_a_second(self):
        # The narration is the spine, so its gaps are the video's silences: a pause of 0.5 s after l4, said so by the
        # voice, is one the opening report calls dead. Every other line, on the default pause, passes.
        def half(plan):
            plan["voice"]["script"][3]["pause"] = 0.5
            write_voice(self.good.parent, "A", spoken(1.0, 0.0, {"l4": 0.5}))
        try:
            out = self.broken(half, "between \"seconds.\" and \"Painting\", after line l4",
                              "under `story` no silence runs 0.4 s under -45 dB", "shorten the `pause` after l4")
        finally:
            write_voice(self.good.parent, "A")
        self.assertEqual(out.split("warnings:")[-1].count("the narration is silent"), 1, out)


class Pause(unittest.TestCase):
    """The narration is the spine, so the quiet between two of its lines is the video's silence: a line's pause with
    the quiet kept at its edges stays under every feed profile's `silenceMin` (cutroom/voice.py fit())."""

    def test_the_default_pause_is_no_silence(self):
        for name in profiles.FEED:
            least = profiles.value(name, "openingReport")["silenceMin"]
            if least:
                self.assertLess(profiles.NARRATION["pause"] + 2 * profiles.NARRATION["edge"], least, name)

    def test_a_line_keeps_its_edges_of_quiet_and_no_more(self):
        # A second of sound, then a quarter of a second of quiet that the transcriber gives to the last word, as it
        # does to the draft's: the line ends `edge` after its sound and the word ends inside it.
        x = np.zeros(int(1.25 * SR), np.float32)
        x[:SR] = np.random.default_rng(1).standard_normal(SR) * 0.1
        y, times, _ = fit(x, [[0.0, 0.5], [0.5, 1.25]], profiles.NARRATION)
        self.assertAlmostEqual(len(y) / SR, 1.0 + profiles.NARRATION["edge"], places=3)
        self.assertLessEqual(times[-1][1], len(y) / SR)


class MusicSpine(unittest.TestCase):
    """A plan whose spine is a track: its clock is the beats, "b" anchors, every cut a beat, the ending on a bar."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name)
        cls.clip = cls.home / "promo" / "clips" / "promo"
        cls.clip.mkdir(parents=True)
        x, cls.truth = drums(bars=12)
        sf.write(cls.clip / "track.wav", x, SR)
        cls.grid = beats.track(cls.clip / "track.wav", BAR)
        (cls.clip / "track.beats.json").write_text(json.dumps(cls.grid))
        cls.plan_path = cls.clip / "plan.json"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def plan(self, **over):
        p = {"id": "promo", "job": "make", "profile": "promo", "spine": "music", "placements": ["shorts"],
             "music": {"file": "track.wav", "beats": "track.beats.json", "licence": "own"},
             "edit": [{"beats": [1, 33]}], "formats": ["9x16"],
             "broll": [{"at": f"b{1 + 4 * k}", "graphic": "Slam", "props": {"text": f"bar {k + 1}", "at": f"b{1 + 4 * k}"},
                        "shows": f"the word bar {k + 1}"} for k in range(8)],
             "overlays": [{"type": "Burst", "from": "b17", "to": "b19", "props": {"at": "b17"}}]}
        p.update(over)
        self.plan_path.write_text(json.dumps(p, indent=2))
        return p

    def test_the_beats_are_the_clock_and_every_cut_is_one(self):
        self.assertEqual(self.grid["bars"][0], self.grid["beats"][0])   # the drum pattern's first beat starts a bar
        self.plan()
        r = cutroom("plan", self.plan_path, home=self.home)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        plan = json.loads(self.plan_path.read_text())
        b = self.grid["beats"]
        self.assertEqual(plan["segments"], [{"a": round(b[0], 4), "b": round(b[32], 4), "w": [0, -1], "beats": [1, 33]}])
        bed = music.laid(plan, self.clip)
        tl = pace.Timeline(plan, [], bed)
        self.assertAlmostEqual(tl.duration, 32 * P, delta=0.01)
        for k, p in enumerate(broll.placed(plan, tl)):
            self.assertAlmostEqual(p["from"], b[4 * k] - b[0], places=3)   # each cut on its beat
            self.assertAlmostEqual(p["to"], b[4 * k + 4] - b[0], places=3)
        self.assertAlmostEqual(tl.ref("b17"), b[16] - b[0], places=3)

    def test_a_cut_off_the_beat_and_an_ending_off_the_bar(self):
        p = self.plan()
        p["broll"][2]["at"] = "b9+0.1"
        self.plan_path.write_text(json.dumps(p))
        r = cutroom("plan", self.plan_path, home=self.home)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("broll 3 at b9+0.1: starts at b9+0.1", r.stdout)
        self.assertIn("not on a beat", r.stdout)
        self.plan(edit=[{"beats": [1, 31]}], broll=[{"at": f"b{1 + 6 * k}", "graphic": "Slam", "props": {"text": "x"}}
                                                    for k in range(5)])
        r = cutroom("plan", self.plan_path, home=self.home)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("the video ends on beat 31 (b31), neither the first beat of a bar", r.stdout)
        self.plan(edit=[{"words": [0, 3]}])
        r = cutroom("plan", self.plan_path, home=self.home)
        self.assertEqual(r.returncode, 2)
        self.assertIn("the edit is one part, {\"beats\": [first, last]}", r.stderr)

    def test_a_still_and_the_sound_of_the_track(self):
        self.plan()
        self.assertEqual(cutroom("plan", self.plan_path, home=self.home).returncode, 0)
        r = cutroom("stills", self.plan_path, "4.3", "--no-retime", home=self.home)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
        img = cv2.imread(str(self.clip / "renders" / "still-9x16-4.3.png"))
        self.assertGreater(int((img[800:1100, 200:880] > 200).all(axis=2).sum()), 2000)   # the Slam of bar 3, in white
        self.assertEqual(json.loads((self.clip / "tokens.json").read_text()), [])
        plan = json.loads(self.plan_path.read_text())
        tl = render.Timeline(plan["segments"], [])
        tl.bed = music.laid(plan, self.clip)
        render.mix_audio(plan, tl, self.clip / "voice.wav", [], self.clip / "mix.wav", self.clip)
        stem = sound.read(self.clip / "mix.bed.wav")
        track = sound.read(self.clip / "track.wav")[int(round(plan["segments"][0]["a"] * SR)):]
        self.assertLess(abs(rc.lag_seconds(track[SR:5 * SR], stem[SR:5 * SR])), 0.0005)   # the track from its first beat
        self.assertEqual(float(np.abs(stem[int(round(tl.duration * SR)) + 10:]).max(initial=0.0)), 0.0)


def kit(project):
    """A story whose cutaways and overlays name the kit's components and one of the project's own: a RouteMap over a
    map file, the project's Glow entering on a Whip and a Shot of the fixture's talk as cutaways; a Scrim, a Slam and a
    Board as overlays. Returns (the plan's path, the plan)."""
    plan_path = story(project)
    (project / "maps").mkdir()
    (project / "maps" / "route.json").write_text(json.dumps({
        "paths": {"West": "M200,300L900,250L950,800L250,850Z", "East": "M1000,250L1700,300L1650,850L1050,800Z"},
        "points": {"Paris": [600, 550], "Boston": [1350, 520]}}))
    (project / "components").mkdir()
    (project / "components" / "Glow.tsx").write_text(
        'import React from "react";\nimport { AbsoluteFill, useCurrentFrame } from "remotion";\n'
        "// A component of the project's own: a magenta field that brightens.\n"
        "export const Glow: React.FC<{ w: number; h: number; level?: number }> = ({ level = 1 }) => {\n"
        "  const frame = useCurrentFrame();\n"
        "  return <AbsoluteFill style={{ background: `rgb(${Math.min(255, 235 + frame) * level}, 0, 255)` }} />;\n"
        "};\n")
    plan = json.loads(plan_path.read_text())
    plan["components"] = {"Glow": "components/Glow.tsx"}
    plan["broll"][1].update({"graphic": "RouteMap", "props": {"map": "maps/route.json", "from": "Paris", "to": "Boston",
                                                              "caption": "PARIS TO BOSTON"}})
    plan["broll"][1].pop("src")
    plan["broll"][2].update({"graphic": "Glow", "props": {"level": 1}, "whip": "right"})
    plan["broll"][2].pop("src")
    plan["broll"][3].update({"graphic": "Shot", "props": {"src": str(ROOT / "tests" / "fixtures" / "talk.mp4"), "in": 4}})
    plan["broll"][3].pop("src")
    w4, w5 = plan["broll"][4]["at"], plan["broll"][5]["at"]
    plan["overlays"] = [
        {"type": "Scrim", "from": w4, "to": f"{w4}+2", "props": {"side": "center", "strength": 0.8}},
        {"type": "Slam", "from": w4, "to": f"{w4}+2", "props": {"text": "1859", "at": w4, "size": 260}},
        {"type": "Board", "from": w5, "to": f"{w5}+2", "props": {"word": "PARIS", "label": "NEXT STOP", "land": f"{w5}+1"}},
    ]
    plan_path.write_text(json.dumps(plan, indent=2))
    return plan_path, plan


class Kit(unittest.TestCase):
    """The kit's components named in a plan, their props checked, drawn as overlays and as a cutaway's picture; a
    component of the project's own, a file in its folder named in the plan, drawn the same way."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name)
        cls.project = cls.home / "kit"
        cls.plan_path, cls.plan = kit(cls.project)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_a_misspelt_prop_stops_the_plan_with_the_nearest_name(self):
        self.assertEqual(plan_schema.check(self.plan), [])
        bad = json.loads(json.dumps(self.plan))
        bad["overlays"][1]["props"]["txt"] = bad["overlays"][1]["props"].pop("text")
        bad["broll"][2]["graphic"] = "Glw"
        problems = plan_schema.check(bad)
        self.assertIn("`overlays[1].props.txt` is not a prop of Slam; did you mean `overlays[1].props.text`", problems)
        self.assertIn("`broll[2].graphic` names `Glw`, which the renderer does not draw; did you mean `Glow`", problems)
        path = self.project / "clips" / "bad" / "plan.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(bad))
        r = cutroom("plan", path, home=self.home)
        self.assertEqual(r.returncode, 2)
        self.assertIn("did you mean `overlays[1].props.text`", r.stderr)

    def test_the_components_drawn_in_stills(self):
        r = cutroom("plan", self.plan_path, home=self.home)
        self.assertIn(r.returncode, (0, 4), r.stdout + r.stderr)
        plan = json.loads(self.plan_path.read_text())
        tl = pace.Timeline(plan, json.loads((self.plan_path.parent / "voice.words.json").read_text())["words"])
        at = {k: (p["from"], p["to"]) for k, p in enumerate(broll.placed(plan, tl))}
        times = [at[1][0] + 2.6 * (at[1][1] - at[1][0]) / 3, at[2][0] + 0.5, at[3][0] + 0.5, at[4][0] + 0.6,
                 at[5][0] + 1.3]
        r = cutroom("stills", self.plan_path, ",".join(f"{t:.2f}" for t in times), "--no-retime", home=self.home)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
        clip = self.plan_path.parent
        shot = [cv2.imread(str(clip / "renders" / f"still-9x16-{t:.2f}.png")) for t in times]
        props = json.loads((clip / "props-9x16.json").read_text())
        route = props["broll"][1]["visual"]
        self.assertEqual((route["kind"], route["graphic"]), ("graphic", "RouteMap"))
        self.assertEqual(route["props"]["from"], {"x": 600, "y": 550, "label": "Paris"})
        self.assertIn("East", route["props"]["paths"])
        self.assertEqual(props["broll"][2]["whip"], "right")
        self.assertTrue(props["broll"][3]["visual"]["props"]["src"].endswith("talk.mp4"))
        # RouteMap: the map's dark blue ground and the accent of the route.
        mid = shot[0][700:1200, 100:980].reshape(-1, 3).astype(int)
        self.assertGreater(int(((mid[:, 0] > mid[:, 2] + 8) & (mid[:, 0] < 120)).sum()), 1000)
        # Glow: the project's own component, a magenta field.
        g = shot[1][900:1000, 400:700].reshape(-1, 3).mean(axis=0)
        self.assertTrue(g[0] > 200 and g[2] > 200 and g[1] < 40, g)
        # Shot: the talk's own footage, not the ground.
        self.assertGreater(float(shot[2][600:1300].std()), 20)
        # Slam over its scrim: a large white 1859 in the middle.
        self.assertGreater(int((shot[3][800:1150, 150:930] > 230).all(axis=2).sum()), 8000)
        # Board: the dark board with its white letters settled.
        self.assertGreater(int((shot[4][850:1100, 100:980] > 230).all(axis=2).sum()), 1500)
        self.assertTrue((clip / ".components.tsx").is_file())


class Titles(unittest.TestCase):
    """The story's number title: a year said as a year ("eighteen fifty-nine") pays its number (cutroom/titles.py)."""

    def test_a_year_said_as_a_year(self):
        from cutroom.titles import numbers

        self.assertIn(1859.0, numbers(["In", "eighteen", "fifty-nine,"]))
        self.assertIn(2026.0, numbers(["twenty", "twenty-six"]))
        self.assertNotIn(1859.0, numbers(["eighteen", "and", "fifty-nine"]))
        self.assertEqual(numbers(["seventy", "seven"]), {77.0})
        self.assertEqual(numbers(["two", "three"]), {5.0})


class Post(unittest.TestCase):
    """A story with no bed the licence allows goes out with its voice alone and its post says so."""

    def test_a_story_with_no_bed(self):
        note = music.trending({"profile": "story", "job": "make"}, ["shorts", "reels"])
        self.assertIn("It carries its voice with no bed", note)
        self.assertIn("YouTube Shorts and Instagram Reels", note)
        self.assertIsNone(music.trending({"profile": "story", "job": "make", "music": {"file": "bed.wav"}}, ["shorts"]))
        self.assertIsNone(music.trending({"profile": "ad"}, ["shorts"]))   # a cut with the bed on is as before


class NoCamera(unittest.TestCase):
    """Both reports on a story with no camera: the camera's lines read n/a, the cutaways stand in its place. The
    render is a stand-in ffmpeg makes from a colour and the clip's own voice; nothing whole is drawn."""

    def test_the_reports_read_a_clip_with_no_camera(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            plan_path = story(home / "story")
            self.assertEqual(cutroom("plan", plan_path, home=home).returncode, 0)
            r = cutroom("stills", plan_path, "1.0", "--no-retime", home=home)
            self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
            clip = plan_path.parent
            plan = json.loads(plan_path.read_text())
            duration = sum(s["b"] - s["a"] for s in plan["segments"])
            tl = render.Timeline(plan["segments"], json.loads((clip / "voice.words.json").read_text())["words"])
            encoded = render.mix_audio(plan, tl, clip / make.EDIT_STEM, [], clip / "mix.wav", clip)
            video = clip / "renders" / "story-9x16.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                            f"testsrc2=size=270x480:rate=30:duration={duration:.3f}", "-i", str(encoded), "-vf",
                            "scale=1080:1920", "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "ultrafast",
                            "-c:a", "copy", "-shortest", str(video)], check=True)
            c = ro.Clip(clip, "9x16")
            self.assertIsNone(c.camera)
            lines = {x["line"]: x for x in rc.report(c, "story")["lines"]}
            self.assertEqual(lines["Framing at every cut"]["level"], "n/a")
            self.assertEqual(lines["Moves"]["level"], "n/a")
            self.assertEqual(lines["Sound against picture"]["level"], "pass", lines["Sound against picture"])
            self.assertEqual(lines["B-roll and its word"]["level"], "pass", lines["B-roll and its word"])
            opening = {x["line"]: x for x in ro.report(c, "story")["lines"]}
            self.assertIn("no camera; the cutaways:", opening["Enlargement"]["detail"])
            self.assertEqual(opening["Enlargement"]["level"], "pass")
            self.assertEqual(opening["Silence"]["level"], "pass", opening["Silence"])   # as `cutroom plan` found


if __name__ == "__main__":
    unittest.main()
