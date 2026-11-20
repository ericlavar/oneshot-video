"""`cutroom marks` on the fixture's talk: a loud second it must find, a replay graph it must read and a
marked transcript it must write; an even tone has no loud second. The room, a stream's clips and the chat
are read from made-up files. The score of a selection against a replay graph (Rhapsody's measure) is
checked on made-up numbers."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from cutroom import marks
from tests.fixture import FIXTURES

ROOT = Path(__file__).resolve().parent.parent
WORDS = FIXTURES / "talk.words.json"


def graph(values, seconds):
    """A replay graph of len(values) even segments across `seconds`, in yt-dlp's shape."""
    step = seconds / len(values)
    return [{"start_time": k * step, "end_time": (k + 1) * step, "value": v} for k, v in enumerate(values)]


class Marks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.job = self.tmp / "job"
        self.job.mkdir()
        # The fixture's talk with one second of loud noise laid over its speech from 20.0 s, as a shout would be.
        self.shout = self.tmp / "shout.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-i", FIXTURES / "talk.mp4", "-f", "lavfi", "-i", "anoisesrc=d=1:c=white:a=1",
                        "-filter_complex", "[1]adelay=delays=20000:all=1[b];[0:a][b]amix=inputs=2:duration=first:normalize=0",
                        "-ac", "1", "-ar", "48000", "-c:a", "pcm_f32le", self.shout], check=True)

    def marks(self, *args):
        """The --json report of one run, marks.json and the lines of transcript.marked.txt."""
        r = subprocess.run([str(ROOT / "cli" / "cutroom"), "marks", str(self.job), *map(str, args), "--json"],
                           capture_output=True, text=True, env={**os.environ, "CLAUDE_CONFIG_DIR": str(self.tmp / "claude")},
                           timeout=300)
        out = json.loads(r.stdout)
        self.assertEqual((r.returncode, out["exit"]), (0, 0), r.stderr)
        return (out, json.loads((self.job / "marks.json").read_text()),
                (self.job / "transcript.marked.txt").read_text().splitlines())

    def test_a_loud_second_a_replay_graph_and_the_marked_transcript(self):
        # 20 segments of 2 s. The first reads high as every graph's first does; 10 to 12 s and 30 to 34 s are peaks.
        values = [0.9, 0.2, 0.1, 0.3, 0.2, 0.55, 0.2, 0.1, 0.45, 0.2, 0.1, 0.1, 0.2, 0.3, 0.2, 1.0, 0.7, 0.3, 0.2, 0.1]
        (self.tmp / "talk.info.json").write_text(json.dumps({"id": "fixture", "heatmap": graph(values, 40)}))
        out, data, lines = self.marks("--sound", self.shout, "--words", WORDS, "--replay", self.tmp / "talk.info.json")

        loud = [m for m in data["marks"] if m["kind"] == "loud"]
        self.assertEqual(len(loud), 1)
        self.assertEqual((loud[0]["from"], loud[0]["strength"]), (20.0, 1.0))
        self.assertLessEqual(loud[0]["to"], 22.0)
        self.assertGreaterEqual(loud[0]["lu"], 10)  # the shout sounds more than twice as loud as the talk around it

        replay = [(m["from"], m["to"], m["strength"]) for m in data["marks"] if m["kind"] == "replay"]
        self.assertEqual(replay, [(10.0, 12.0, 0.55), (30.0, 34.0, 1.0)])
        self.assertEqual(data["sources"]["replay"]["peaks"], 3)
        self.assertEqual(sorted(data["sources"]), sorted(marks.KINDS))
        self.assertIn("skipped", data["sources"]["chat"])
        self.assertEqual(out["marks"], 3)

        # Each mark sits beside the sentence its start falls in; the transcript's own lines are unchanged.
        self.assertTrue(any(line.startswith("[0:00:18.7 #49] You let your family take a million photos?  << loud 1.00 (+")
                            and line.endswith("LU, 0:00:20 to 0:00:21)") for line in lines))
        # The replay peak starts at 30.0 s and the sentence at 30.4 s, inside the peak's first second, so it takes it.
        self.assertTrue(any(line.startswith("[0:00:30.4 #70]") and line.endswith("<< replay 1.00 (the graph at 1.00, "
                                                                                  "0:00:30 to 0:00:34)") for line in lines))
        self.assertTrue(any(line.startswith("[0:00:08.2 #17]") and "<< replay 0.55" in line for line in lines))
        body = [line.split("  << ")[0] for line in lines if line.startswith("[")]
        self.assertEqual(body, (FIXTURES / "talk.transcript.txt").read_text().splitlines())
        self.assertTrue(lines[0].startswith("# Marks beside the transcript of talk.mp4"))
        self.assertIn(f"# {marks.LEGEND['loud']}", lines)
        self.assertNotIn(f"# {marks.LEGEND['chat']}", lines)

    def test_an_even_sound_has_no_loud_second(self):
        tone = self.tmp / "tone.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=40", tone], check=True)
        _, data, lines = self.marks("--sound", tone, "--words", WORDS)
        self.assertEqual(data["marks"], [])
        self.assertEqual(data["sources"]["loud"]["least"], marks.LOUD_FLOOR)
        self.assertIn("# No source found a mark.", lines)

    def test_the_room_the_clips_and_the_chat(self):
        # A project whose microphone is another file than the picture, so the picture's own sound is the room.
        (self.job / "project.json").write_text(json.dumps({"primary": str(FIXTURES / "talk.mp4"),
                                                           "audio": {"path": str(self.shout), "stream": None, "offset": 0.0}}))
        (self.job / "signals.json").write_text(json.dumps({"audience": [{"who": "audience", "a": 30.5, "b": 33.0}]}))
        (self.job / "talk.words.json").write_text(WORDS.read_text())
        (self.tmp / "clips.txt").write_text("# the most viewed first\n0:05-0:12\n25\n")
        chat = [k * 4.0 for k in range(10)] + [26 + k * 0.25 for k in range(8)]  # a message every 4 s, then 8 in 2 s
        (self.tmp / "chat.txt").write_text("\n".join(f"{t:.2f}" for t in chat) + "\n")
        _, data, lines = self.marks("--clips", self.tmp / "clips.txt", "--chat", self.tmp / "chat.txt")

        by = {k: [m for m in data["marks"] if m["kind"] == k] for k in marks.KINDS}
        self.assertEqual([(m["from"], m["to"], m["strength"]) for m in by["audience"]], [(30.5, 33.0, 1.0)])
        self.assertEqual([(m["from"], m["to"], m["strength"]) for m in by["clip"]], [(5.0, 12.0, 1.0), (25.0, 25.0, 0.5)])
        self.assertEqual(len(by["chat"]), 1)
        self.assertTrue(by["chat"][0]["from"] <= 26 < by["chat"][0]["to"])
        self.assertEqual(by["loud"][0]["from"], 20.0)  # measured on the project's microphone
        self.assertIn("skipped", data["sources"]["replay"])
        self.assertTrue(any(line.startswith("#   1. clip 1.00") for line in lines))

    def test_a_wrong_call(self):
        r = subprocess.run([str(ROOT / "cli" / "cutroom"), "marks", str(self.job)], capture_output=True, text=True,
                           env={**os.environ, "CLAUDE_CONFIG_DIR": str(self.tmp / "claude")}, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("make one with `cutroom words` first", r.stderr)


class Score(unittest.TestCase):
    """Rhapsody's measure on made-up numbers: 10 segments of 10 s, a word every second."""
    GRAPH = graph([0.9, 0.3, 0.6, 0.2, 0.8, 0.1, 0.1, 0.55, 0.2, 0.1], 100)
    WORDS = [{"i": i, "w": "word", "s": float(i), "e": i + 0.5} for i in range(100)]

    def test_peaks(self):
        self.assertEqual(marks.peaks(self.GRAPH), [2, 4, 7])  # the first is set to the second, 0.3
        many = graph([0.51 + 0.01 * k for k in range(25)], 250)
        self.assertEqual(marks.peaks(many), list(range(5, 25)))  # at most the 20 highest

    def test_the_share_of_the_top_picks_on_a_peak(self):
        picks = [{"id": "a", "edit": [{"words": [20, 28]}]},              # middle 24.25 s: segment 2, a peak
                 {"id": "b", "edit": [{"words": [0, 9]}]},                # 4.75 s: segment 0, high only as a first segment
                 {"id": "c", "edit": [{"words": [44, 46]}, {"words": [40, 41]}]},  # 43.25 s: segment 4, a peak
                 {"id": "d", "edit": [{"words": [60, 69]}]},              # 64.75 s: segment 6
                 {"id": "e", "edit": [{"words": [75, 79]}]},              # 77.25 s: segment 7, a peak
                 {"id": "f", "edit": [{"words": [45, 47]}]}]              # a peak, but sixth
        r = marks.landed(picks, self.GRAPH, self.WORDS)
        self.assertEqual((r["top"], r["hits"], r["share"], r["peaks"], r["chance"]), (5, 3, 0.6, 3, 0.3))
        self.assertEqual([p["peak"] for p in r["picks"]], [True, False, True, False, True])
        self.assertEqual([p["segment"] for p in r["picks"]], [2, 0, 4, 6, 7])
        self.assertEqual(marks.landed(picks[:2], self.GRAPH, self.WORDS)["share"], 0.2)  # missing picks are misses

    def test_the_score_command(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        (d / "candidates.json").write_text(json.dumps([{"id": "a", "edit": [{"words": [20, 28]}]}]))
        (d / "heatmap.json").write_text(json.dumps(self.GRAPH))
        (d / "words.json").write_text(json.dumps({"words": self.WORDS}))
        r = subprocess.run([str(ROOT / ".venv" / "bin" / "python"), "-m", "cutroom.marks", "score", d / "candidates.json",
                            d / "heatmap.json", d / "words.json", "--top", "1"], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["share"], 1.0)


if __name__ == "__main__":
    unittest.main()
