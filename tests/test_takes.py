"""One project, several recordings (DESIGN-2.md 3.4 item 2; cutroom/takes.py): three takes cut from the fixture's talk
are laid end to end by `cutroom ingest --takes` and transcribed by `cutroom words` into one transcript whose words name
their files; a plan of word ranges across the three resolves each piece to its file and the second of it it starts on;
a part across two takes stops the plan; a still of the second take's piece shows that take's frame and the voice is
cleaned by each take's own chain.

The takes share one size and are small. The second is mirrored, so its frame cannot be taken for another's. The
third carries a hiss under its speech, so its signal-to-noise ratio asks for another cleaning chain than the first two.
The suite draws stills and sound, never a whole video."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from tests.fixture import FIXTURES

ROOT = Path(__file__).resolve().parent.parent
CUTROOM = ROOT / "cli" / "cutroom"

# Each take: its name, its stretch of the talk (whole sentences) and what is done to it.
TAKES = [
    ("cap.mp4", 13.30, 18.40, None),                         # "I tell you all the things ... You throw your cap in the air."
    ("dance.mp4", 0.35, 5.40, "hflip"),                      # "A commencement address is ... youth and wisdom."
    ("life.mp4", 36.30, 40.00, "hiss"),                      # "But I'm not going to tell you today what I learned in life."
]


def cutroom(*args, home):
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(Path(home) / "claude-config"), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([str(CUTROOM), *map(str, args)], capture_output=True, text=True, env=env, timeout=1200)


def take(name, a, b, change, folder):
    """A take of the talk from a to b seconds at 640x360: mirrored, or with a hiss laid under its sound."""
    out = Path(folder) / name
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", str(a), "-t", str(b - a), "-i", str(FIXTURES / "talk.mp4")]
    picture = "scale=640:360" + (",hflip" if change == "hflip" else "")
    if change == "hiss":
        cmd += ["-f", "lavfi", "-t", str(b - a), "-i", "anoisesrc=c=white:a=0.05:r=48000", "-filter_complex",
                f"[0:v]{picture}[v];[0:a][1:a]amix=inputs=2:normalize=0[a]", "-map", "[v]", "-map", "[a]"]
    else:
        cmd += ["-vf", picture]
    subprocess.run(cmd + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac",
                          str(out)], check=True)
    return out


def frame(video, t, size):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.4f}", "-i", str(video), "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8)[:size[0] * size[1]].reshape(size[1], size[0]).astype(np.float32)


class Takes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name)
        cls.files = [take(*t, cls.home) for t in TAKES]
        cls.project = cls.home / "ad"
        cls.ingest = cutroom("ingest", *cls.files, "--project", cls.project, "--takes", home=cls.home)
        cls.words = cutroom("words", cls.project, "--out", cls.project / "transcript", "--lang", "en", home=cls.home)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def laid(self):
        self.assertEqual(self.ingest.returncode, 0, self.ingest.stdout[-2000:] + self.ingest.stderr[-2000:])
        return json.loads((self.project / "project.json").read_text())["takes"]

    def transcript(self):
        self.assertEqual(self.words.returncode, 0, self.words.stdout[-2000:] + self.words.stderr[-2000:])
        return json.loads((self.project / "transcript.words.json").read_text())

    def plan(self, name, parts):
        """A plan of word ranges over the project's transcript, in its own clip folder."""
        d = self.project / "clips" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "plan.json").write_text(json.dumps({
            "id": name, "source": {"takes": self.laid(), "words": "transcript.words.json"}, "formats": ["9x16"],
            "edit": [{"words": p} for p in parts]}, indent=2))
        return d / "plan.json"

    def spans(self):
        """Each take's first and last word in the project's transcript."""
        return [t["words"] for t in self.transcript()["takes"]]

    def test_the_takes_lie_end_to_end_on_one_clock(self):
        laid = self.laid()
        self.assertEqual([Path(t["path"]).name for t in laid], [t[0] for t in TAKES])
        self.assertEqual(laid[0]["at"], 0.0)
        for before, after in zip(laid, laid[1:]):
            self.assertAlmostEqual(after["at"], before["at"] + before["duration"], places=3)

    def test_one_transcript_whose_words_name_their_files(self):
        laid, data = self.laid(), self.transcript()
        words = data["words"]
        self.assertEqual([w["i"] for w in words], list(range(len(words))))
        self.assertEqual([t["path"] for t in data["takes"]], [t["path"] for t in laid])
        for t, entry in zip(laid, data["takes"]):
            first, last = entry["words"]
            own = words[first:last + 1]
            self.assertTrue(own and all(w["file"] == t["path"] for w in own))
            self.assertTrue(all(t["at"] <= w["s"] <= w["e"] <= t["at"] + t["duration"] for w in own))
            self.assertEqual(entry["language"], "en")
        self.assertEqual(sum(e["words"][1] - e["words"][0] + 1 for e in data["takes"]), len(words))
        self.assertEqual(" ".join(w["w"] for w in words[data["takes"][1]["words"][0]:][:2]).lower(),
                         "a commencement")
        # Each take is transcribed once: a second run takes all three from the cache by content.
        again = cutroom("words", self.project, "--out", self.project / "again", "--lang", "en", home=self.home)
        self.assertEqual(again.returncode, 0, again.stderr[-2000:])
        self.assertEqual(again.stdout.count("kept from"), 3, again.stdout)
        self.assertEqual(json.loads((self.project / "again.words.json").read_text())["words"], words)

    def test_a_part_across_two_takes_stops_the_plan(self):
        one, two, _ = self.spans()
        r = cutroom("plan", self.plan("seam", [[one[1] - 2, two[0] + 2]]), home=self.home)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("runs across the end of take 1 (cap.mp4) into take 2 (dance.mp4)", r.stderr)
        self.assertIn(f"end it at #{one[1]} and start the next part at #{two[0]}", r.stderr)

    def test_a_plan_across_takes_resolves_each_piece_to_its_file_and_draws_it(self):
        laid = self.laid()
        one, two, three = self.spans()
        plan_path = self.plan("ad", [three, two, one])   # the last take first, then the second, then the first
        r = cutroom("plan", plan_path, home=self.home)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        plan = json.loads(plan_path.read_text())
        W = self.transcript()["words"]
        by_path = {t["path"]: t for t in laid}
        self.assertEqual([by_path[s["file"]]["path"] for s in plan["segments"][:1]], [laid[2]["path"]])
        for s in plan["segments"]:
            t = by_path[s["file"]]
            self.assertEqual(s["file"], W[s["w"][0]]["file"])
            self.assertEqual(s["file"], W[s["w"][1]]["file"])
            self.assertAlmostEqual(s["in"], s["a"] - t["at"], places=3)
            self.assertTrue(t["at"] <= s["a"] < s["b"] <= t["at"] + t["duration"], s)
        self.assertIn("dance.mp4", r.stdout)   # the printed edit names each piece's take and its seconds in it

        # A still in the second take's piece: its picture is that take's frame at the second the plan resolves.
        segs = plan["segments"]
        k = next(i for i, s in enumerate(segs) if s["file"] == laid[1]["path"])
        start = sum(s["b"] - s["a"] for s in segs[:k])
        at = round(start + 0.6 * (segs[k]["b"] - segs[k]["a"]), 2)
        r = cutroom("stills", plan_path, f"{at:g}", home=self.home)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-2000:])
        clip = plan_path.parent
        still = cv2.cvtColor(cv2.imread(str(clip / "renders" / f"still-9x16-{at:g}.png")), cv2.COLOR_BGR2GRAY).astype(np.float32)
        cam = json.loads((clip / "plate-9x16.camera.json").read_text())
        f = int(round(at * cam["fps"]))
        k = max(i for i, s0 in enumerate(cam["segStarts"]) if s0 <= f)
        source_t = segs[k]["in"] + (f - cam["segStarts"][k]) / cam["fps"]
        x, y, w, h = cam["crop"][f]
        band = slice(int(0.1 * 1920), int(0.55 * 1920))   # above the captions
        diffs = {}
        for t in laid:
            img = frame(t["path"], source_t + 0.015, (640, 360))
            M = np.array([[1080 / w, 0, -x * 1080 / w], [0, 1920 / h, -y * 1920 / h]], np.float32)
            crop = cv2.warpAffine(img, M, (1080, 1920), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            diffs[Path(t["path"]).name] = float(np.abs(crop[band] - still[band]).mean())
        self.assertEqual(min(diffs, key=diffs.get), "dance.mp4", diffs)
        self.assertLess(diffs["dance.mp4"] * 3, min(diffs["cap.mp4"], diffs["life.mp4"]), diffs)

        # The voice: each take's pieces from its own file, cleaned by its own take's chain; the hissing take asks for
        # another than the two clean ones, so each piece goes through its own.
        self.assertIn("life.mp4: voice SNR", r.stdout)
        line = next(l for l in r.stdout.splitlines() if l.startswith("voice ->"))
        self.assertIn("3 takes, clean=", line)
        self.assertEqual(len(set(line.split("clean=")[1].rstrip(")").split(", "))), 2, line)
        import soundfile as sf

        voice, sr = sf.read(clip / "voice.wav")
        self.assertAlmostEqual(len(voice) / sr, sum(s["b"] - s["a"] for s in segs), delta=0.05)


if __name__ == "__main__":
    unittest.main()
