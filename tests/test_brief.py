"""`cutroom brief` picks by DESIGN-2.md 4.4: the fixture's stream is `stream` and its talk `talk`, measured
on the frames; a script with no recording is `story` and a song `promo`; with nobody at the terminal and
two profiles left, the likelier is taken and `why` says so. stdin is never a terminal here."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from cutroom import brief
from tests.fixture import FIXTURES

ROOT = Path(__file__).resolve().parent.parent
NEUTRAL = "People who scroll Shorts on the train"  # names no profile, so the footage decides


class Brief(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "script.txt").write_text("A narration of three lines.\n")
        (self.tmp / "song.wav").write_bytes(b"RIFF")

    def brief(self, *args, viewer=NEUTRAL, where="shorts"):
        """The --json report of one run and the brief.json it wrote."""
        r = subprocess.run([str(ROOT / "cli" / "cutroom"), "brief", str(self.tmp / "job"), "--for", viewer, "--where", where,
                            *map(str, args), "--json"], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           env={**os.environ, "CLAUDE_CONFIG_DIR": str(self.tmp / "claude")}, timeout=300)
        out = json.loads(r.stdout)
        self.assertEqual(r.returncode, out["exit"])
        written = json.loads((self.tmp / "job" / "brief.json").read_text()) if out["exit"] == 0 else None
        return out, written

    def test_the_fixtures_stream_is_stream(self):
        out, b = self.brief(FIXTURES / "stream.mp4")
        self.assertEqual((out["exit"], b["profile"], b["job"]), (0, "stream", "cut"))
        self.assertIn("stays in the lower left corner in 30 of 30 frames", b["why"])
        self.assertEqual(out["measured"]["face"]["corner"], "lower left")
        self.assertGreater(out["measured"]["face"]["changeOutside"], out["measured"]["face"]["changeAround"])
        self.assertEqual(out["read"], str(ROOT / "workflows" / "cut.md"))
        self.assertEqual((b["language"], b["length"], b["placements"]), ("en", [15, 40], ["shorts"]))
        self.assertEqual(set(b), {"viewer", "placements", "job", "profile", "why", "length", "language", "disclosure", "caller"})

    def test_the_fixtures_talk_is_talk(self):
        out, b = self.brief(FIXTURES / "talk.mp4")
        self.assertEqual((b["profile"], b["job"]), ("talk", "cut"))
        self.assertIsNone(out["measured"]["face"]["corner"])
        self.assertGreaterEqual(out["measured"]["speech"], brief.SPEECH)
        self.assertIn("its transcript has speech for 67 percent of the time", b["why"])

    def test_a_script_with_no_recording_is_story(self):
        out, b = self.brief("--script", self.tmp / "script.txt")
        self.assertEqual((b["profile"], b["job"], b["why"]), ("story", "make", "no recording and a script"))
        self.assertEqual(out["read"], str(ROOT / "workflows" / "make.md"))

    def test_a_song_with_no_recording_is_promo(self):
        _, b = self.brief("--song", self.tmp / "song.wav", where="screen")
        self.assertEqual((b["profile"], b["job"]), ("promo", "make"))

    def test_with_nobody_to_ask_the_likelier_of_two_is_taken_and_why_says_so(self):
        out, b = self.brief("--script", self.tmp / "script.txt", "--song", self.tmp / "song.wav")
        self.assertEqual(b["profile"], "story")
        self.assertIn("story and promo both fit and nobody was at the terminal to ask, so story, the likelier, was taken",
                      b["why"])
        self.assertEqual(out["warnings"], ["! story and promo both fit; story was taken without asking: pass --profile to choose"])
        # The likelier is the one whose usual placements hold more of --where.
        _, b = self.brief("--script", self.tmp / "script.txt", "--song", self.tmp / "song.wav", where="screen,youtube")
        self.assertEqual(b["profile"], "promo")

    def test_the_caller_and_the_words_come_before_the_footage(self):
        _, b = self.brief(FIXTURES / "talk.mp4", "--profile", "stream", "--caller", "clip-rewards, form:clip",
                          "--disclosure", "Paid partnership", "--length", "15-34")
        self.assertEqual((b["profile"], b["why"], b["caller"]), ("stream", "the caller (clip-rewards, form:clip) named it",
                                                                 "clip-rewards, form:clip"))
        self.assertEqual((b["disclosure"], b["length"]), ("Paid partnership", [15, 34]))
        _, b = self.brief(FIXTURES / "stream.mp4", viewer="Students who missed the whole lecture", where="youtube")
        self.assertEqual((b["profile"], b["job"], b["why"]), ("lecture", "edit", "the words 'whole lecture' name it"))
        _, b = self.brief(FIXTURES / "stream.mp4", viewer="Fans of the podcast", where="shorts")
        self.assertEqual(b["profile"], "talk")
        self.assertIn("talk with two speakers, from the words 'podcast'", b["why"])

    def test_several_recordings_and_a_request_for_the_whole_is_lecture(self):
        _, b = self.brief(FIXTURES / "talk.mp4", FIXTURES / "stream.mp4", viewer="Students who want all of it",
                          where="youtube")
        self.assertEqual((b["profile"], b["why"]), ("lecture", "2 recordings and a request for the whole of them"))

    def test_wrong_calls(self):
        out, _ = self.brief(FIXTURES / "talk.mp4", where="linkdin")
        self.assertEqual(out["exit"], 2)
        self.assertIn("`linkdin` is not a placement; did you mean `linkedin`", out["error"])
        out, _ = self.brief(self.tmp / "missing.mp4")
        self.assertEqual(out["exit"], 2)
        out, _ = self.brief()
        self.assertEqual(out["exit"], 2)
        self.assertIn("nothing to choose by", out["error"])


if __name__ == "__main__":
    unittest.main()
