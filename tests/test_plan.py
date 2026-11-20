"""The plan's schema: a misspelt field stops with its nearest known name; every real plan passes. A project laid
out as the pages lay it: a plan takes the sound `cutroom ingest` writes and, under `stream`, its punch-in at the
loud second `cutroom marks` writes in the project's folder. A loud run whose loudest second is not its first: the
punch-in lands on that second (the run's `peak`) and ends where the run ends."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from cutroom import pace, plan, profiles
from tests.fixture import FIXTURES, clip

ROOT = Path(__file__).resolve().parent.parent
REAL_PLANS = sorted([*ROOT.glob("examples/*.plan.json"), *FIXTURES.glob("*.plan.json")])


def talk():
    return json.loads((FIXTURES / "talk.plan.json").read_text())


class Schema(unittest.TestCase):
    def test_every_real_plan_passes(self):
        self.assertGreaterEqual(len(REAL_PLANS), 3, "the example and the two fixture plans")
        for p in REAL_PLANS:
            with self.subTest(plan=str(p.relative_to(ROOT))):
                self.assertEqual(plan.check(json.loads(p.read_text())), [])

    def test_misspelt_field_names_the_nearest(self):
        p = talk()
        p["captons"] = p.pop("captions")
        self.assertEqual(plan.check(p), ["`captons` is not a field of a plan; did you mean `captions`"])

    def test_misspelt_nested_field_names_its_path(self):
        p = talk()
        p["edit"][1]["keepPause"] = True
        p["layout"] = {"9x16": {"spans": [{"from": 0, "to": "end", "mdoe": "speaker"}]}}
        self.assertEqual(plan.check(p), [
            "`edit[1].keepPause` is not a field of a plan; did you mean `edit[1].keepPauses`",
            "`layout.9x16.spans[0].mdoe` is not a field of a plan; did you mean `layout.9x16.spans[0].mode`",
        ])

    def test_field_with_no_near_name(self):
        p = talk()
        p["zzz"] = 1
        self.assertEqual(plan.check(p), ["`zzz` is not a field of a plan"])

    def test_layer_and_its_old_name_hook(self):
        for name in ("layer", "hook"):
            p = talk()
            p[name] = {"text": "One line", "to": "#13", "treatment": "paper"}
            self.assertEqual(plan.check(p), [], name)

    def test_overrides_hold_the_fields_of_a_plan(self):
        p = talk()
        p["overrides"] = {"16x9": {"captions": {"preset": "lecture"}, "palete": "slate"}}
        self.assertEqual(plan.check(p), ["`overrides.16x9.palete` is not a field of a plan; did you mean `overrides.16x9.palette`"])

    def test_kind(self):
        self.assertEqual(plan.kind(talk()), "clip")
        self.assertEqual(plan.kind({"job": "edit", "edit": [], "overlays": []}), "edit")
        self.assertEqual(plan.kind({"vertical": {}, "inserts": []}), "vertical")


class TheCheckStops(unittest.TestCase):
    """`cutroom plan`, edl.py and render.py stop on a misspelt plan with exit code 2 before they write anything."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.plan = clip("talk", self.tmp.name)
        p = json.loads(self.plan.read_text())
        p["captons"] = p.pop("captions")
        self.plan.write_text(json.dumps(p))
        self.env = {**os.environ, "CLAUDE_CONFIG_DIR": str(Path(self.tmp.name) / "claude"), "PYTHONDONTWRITEBYTECODE": "1"}

    def assert_stops(self, cmd):
        r = subprocess.run(cmd, capture_output=True, text=True, env=self.env, timeout=120)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("`captons` is not a field of a plan; did you mean `captions`", r.stderr)
        self.assertEqual(sorted(f.name for f in self.plan.parent.iterdir()), ["plan.json"])

    def test_cutroom_plan(self):
        self.assert_stops([str(ROOT / "cli" / "cutroom"), "plan", str(self.plan)])

    def test_edl(self):
        self.assert_stops([str(ROOT / ".venv" / "bin" / "python"), "-m", "cutroom.edl", str(self.plan)])

    def test_render(self):
        self.assert_stops([str(ROOT / ".venv" / "bin" / "python"), "-m", "cutroom.render", str(self.plan)])


class AProjectAsThePagesLayIt(unittest.TestCase):
    """A project laid out as workflows/cut.md lays it: the fixture's stream with one second of loud noise laid over
    its speech from 5.0 s, as a scream would be, put through `cutroom ingest DIR/stream.mp4 --project DIR`, its words
    at DIR/transcript.words.json and `cutroom marks DIR` run on it, so DIR/marks.json holds the loud second. Each
    plan is DIR/clips/ID/plan.json and takes its `source` from DIR/project.json, `audio` as ingest writes it."""

    SHOUT = 5.0

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name) / "project"
        cls.dir.mkdir()
        cls.env = {**os.environ, "CLAUDE_CONFIG_DIR": str(Path(cls.tmp.name) / "claude")}
        recording = cls.dir / "stream.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(FIXTURES / "stream.mp4"), "-f", "lavfi", "-i",
                        "anoisesrc=d=1:c=white:a=1:seed=1", "-filter_complex",
                        f"[1]adelay=delays={int(cls.SHOUT * 1000)}:all=1[b];"
                        "[0:a][b]amix=inputs=2:duration=first:normalize=0[a]",
                        "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", str(recording)], check=True)
        shutil.copy(FIXTURES / "stream.words.json", cls.dir / "transcript.words.json")
        cls.ingest = cls.cutroom("ingest", recording, "--project", cls.dir)
        cls.marks = cls.cutroom("marks", cls.dir)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def cutroom(cls, *args):
        return subprocess.run([str(ROOT / "cli" / "cutroom"), *map(str, args)], capture_output=True, text=True,
                              env=cls.env, timeout=1200)

    def plan(self, name, **more):
        """DIR/clips/<name>/plan.json: the fixture's stream plan with its source from DIR/project.json."""
        self.assertEqual(self.ingest.returncode, 0, self.ingest.stdout[-2000:] + self.ingest.stderr[-2000:])
        project = json.loads((self.dir / "project.json").read_text())
        d = self.dir / "clips" / name
        d.mkdir(parents=True, exist_ok=True)
        p = {**json.loads((FIXTURES / "stream.plan.json").read_text()), "id": name,
             "source": {"video": project["primary"], "audio": project["audio"],
                        "words": str(self.dir / "transcript.words.json")}, **more}
        (d / "plan.json").write_text(json.dumps(p, indent=2))
        return d / "plan.json"

    def resolve(self, path):
        r = self.cutroom("plan", path)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        return r.stdout, json.loads(path.read_text())

    def test_a_plan_takes_the_sound_ingest_writes(self):
        path = self.plan("whole")
        audio = json.loads((self.dir / "project.json").read_text())["audio"]
        self.assertIn("snr", audio)
        self.assertEqual(plan.check(json.loads(path.read_text())), [])
        _, p = self.resolve(path)
        self.assertEqual(p["source"]["audio"], audio)
        self.assertTrue(p["segments"])

    def test_a_stream_punches_in_at_its_reaction(self):
        self.assertEqual(self.marks.returncode, 0, self.marks.stdout[-2000:] + self.marks.stderr[-2000:])
        marks = json.loads((self.dir / "marks.json").read_text())["marks"]
        self.assertEqual([(m["kind"], m["from"]) for m in marks], [("loud", self.SHOUT)])
        out, p = self.resolve(self.plan("reaction", profile="stream"))
        self.assertNotIn("no mark of `cutroom marks` plays in this edit", out)
        words = json.loads((self.dir / "transcript.words.json").read_text())["words"]
        at = pace.Timeline(p, words).source_to_edit(self.SHOUT)
        self.assertEqual(len(at), 1)
        auto = [z for z in p["camera"]["zooms"] if z.get("auto")]
        self.assertEqual([(z["kind"], z["z"]) for z in auto], [("punch", profiles.value("stream", "pace")["punchIn"])])
        self.assertAlmostEqual(auto[0]["t"], at[0], delta=0.01)


class AReactionAtItsLoudestSecond(unittest.TestCase):
    """A loud mark whose loudest second is not its first. The fixture's stream is looped to 240 s, since `cutroom
    marks` takes the one percent of seconds that sit furthest above their minute and a run of three needs that many.
    Its speech is brought 10 dB down and white noise is laid over it from 4.0 to 7.0 s (seeded): at amplitude 0.5, at 1
    from 5.0 s and at 0.5 again from 6.0 s, as a shout that starts before its scream. `cutroom marks DIR --sound
    DIR/stream.mp4` writes one loud mark from 4.0 to 7.0 s with its peak at 5.0 s: the three seconds sit about 17, 20
    and 17 LU above their minute; the louder of the rest sits about 8. A `stream` plan at DIR/clips/ID/plan.json takes
    its punch-in where 5.0 s of the recording plays and ends it where 7.0 s does."""

    START, PEAK, END = 4.0, 5.0, 7.0

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name) / "project"
        cls.dir.mkdir()
        cls.env = {**os.environ, "CLAUDE_CONFIG_DIR": str(Path(cls.tmp.name) / "claude")}
        cls.recording = cls.dir / "stream.mp4"
        noise = [(cls.START, 0.5, 1), (cls.PEAK, 1, 2), (cls.PEAK + 1, 0.5, 3)]
        inputs = [x for _, a, seed in noise for x in ("-f", "lavfi", "-i", f"anoisesrc=d=1:c=white:a={a}:seed={seed}")]
        laid = "".join(f"[{k + 1}]adelay=delays={int(at * 1000)}:all=1[n{k}];" for k, (at, _, _) in enumerate(noise))
        mix = "[v]" + "".join(f"[n{k}]" for k in range(len(noise))) + \
            f"amix=inputs={len(noise) + 1}:duration=first:normalize=0[a]"
        subprocess.run(["ffmpeg", "-v", "error", "-stream_loop", "11", "-i", str(FIXTURES / "stream.mp4"), *inputs,
                        "-filter_complex", "[0:a]volume=0.3[v];" + laid + mix,
                        "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", str(cls.recording)], check=True)
        shutil.copy(FIXTURES / "stream.words.json", cls.dir / "transcript.words.json")
        cls.marks = subprocess.run([str(ROOT / "cli" / "cutroom"), "marks", cls.dir, "--sound", cls.recording],
                                   capture_output=True, text=True, env=cls.env, timeout=600)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_punch_in_lands_on_the_peak_and_ends_with_the_mark(self):
        self.assertEqual(self.marks.returncode, 0, self.marks.stdout[-2000:] + self.marks.stderr[-2000:])
        marks = json.loads((self.dir / "marks.json").read_text())["marks"]
        self.assertEqual([(m["kind"], m["from"], m.get("peak"), m["to"]) for m in marks],
                         [("loud", self.START, self.PEAK, self.END)])

        d = self.dir / "clips" / "reaction"
        d.mkdir(parents=True)
        p = {**json.loads((FIXTURES / "stream.plan.json").read_text()), "id": "reaction", "profile": "stream",
             "source": {"video": str(self.recording), "words": str(self.dir / "transcript.words.json")}}
        (d / "plan.json").write_text(json.dumps(p, indent=2))
        r = subprocess.run([str(ROOT / "cli" / "cutroom"), "plan", str(d / "plan.json")], capture_output=True,
                           text=True, env=self.env, timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        p = json.loads((d / "plan.json").read_text())
        tl = pace.Timeline(p, json.loads((self.dir / "transcript.words.json").read_text())["words"])
        peak, end = tl.source_to_edit(self.PEAK), tl.source_to_edit(self.END)
        self.assertEqual((len(peak), len(end)), (1, 1))
        shortest = (profiles.value("stream", "cutReport") or profiles.CUT_REPORT)["shortest"]
        self.assertGreaterEqual(end[0] - peak[0], shortest)
        auto = [z for z in p["camera"]["zooms"] if z.get("auto")]
        self.assertEqual(len(auto), 1)
        self.assertAlmostEqual(auto[0]["t"], peak[0], delta=0.01)
        self.assertAlmostEqual(auto[0].get("until", -1), end[0], delta=0.01)
        self.assertIn(f"pace: a punch-in of {auto[0]['z']:g} at {auto[0]['t']} s until {auto[0]['until']} s", r.stdout)
