"""The fixture is present, small and of the shape the later steps rely on."""
import json
import subprocess
import unittest

from cutroom import plan
from tests.fixture import FIXTURES, NAMES

LIMIT_MB = 8


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate:format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


class Fixture(unittest.TestCase):
    def test_present_and_small(self):
        files = [FIXTURES / f"{n}{ext}" for n in NAMES for ext in (".mp4", ".words.json", ".transcript.txt", ".plan.json")]
        files.append(FIXTURES / "CREDITS.md")
        for f in files:
            self.assertTrue(f.is_file(), f)
        total = sum(f.stat().st_size for f in FIXTURES.iterdir() if f.is_file()) / 1e6
        self.assertLess(total, LIMIT_MB, f"the fixture holds {total:.1f} MB")

    def test_talk_is_forty_seconds_of_picture_and_sound(self):
        p = probe(FIXTURES / "talk.mp4")
        kinds = [s["codec_type"] for s in p["streams"]]
        self.assertEqual(sorted(kinds), ["audio", "video"])
        self.assertAlmostEqual(float(p["format"]["duration"]), 40, delta=0.1)

    def test_stream_is_twenty_seconds_at_sixty_frames(self):
        p = probe(FIXTURES / "stream.mp4")
        video = next(s for s in p["streams"] if s["codec_type"] == "video")
        self.assertEqual((video["width"], video["height"], video["r_frame_rate"]), (1280, 720, "60/1"))
        self.assertIn("audio", [s["codec_type"] for s in p["streams"]])
        self.assertAlmostEqual(float(p["format"]["duration"]), 20, delta=0.1)

    def test_transcripts_have_the_shape_transcribe_writes(self):
        for n in NAMES:
            with self.subTest(fixture=n):
                d = json.loads((FIXTURES / f"{n}.words.json").read_text())
                self.assertEqual((d["source"], d["language"]), (f"tests/fixtures/{n}.mp4", "en"))
                self.assertEqual([w["i"] for w in d["words"]], list(range(len(d["words"]))))
                self.assertTrue(all({"w", "s", "e"} <= set(w) and w["e"] >= w["s"] for w in d["words"]))

    def test_plans_pass_the_schema_and_stay_inside_their_transcript(self):
        for n in NAMES:
            with self.subTest(fixture=n):
                p = json.loads((FIXTURES / f"{n}.plan.json").read_text())
                self.assertEqual(plan.check(p), [])
                count = len(json.loads((FIXTURES / f"{n}.words.json").read_text())["words"])
                self.assertTrue(all(0 <= part["words"][0] <= part["words"][1] < count for part in p["edit"]))

    def test_credits_name_each_source_and_its_licence(self):
        credits = (FIXTURES / "CREDITS.md").read_text()
        for needed in ("Sheryl_Sandberg_Gives_UC_Berkeley_Commencement_Keynote_Speech.webm", "UC Berkeley",
                       "SuperTuxKart_2.x_GP", "kimden STK", "CC BY 3.0", "https://creativecommons.org/licenses/by/3.0/"):
            self.assertIn(needed, credits)
