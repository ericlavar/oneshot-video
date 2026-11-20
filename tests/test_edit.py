"""The edit job on the same plan (DESIGN-2.md 3.4 item 3; build/plan.md row 18).

A full edit's plan takes a clip's names (`overlays`, `music`), with its old names read through one table and said in
one line; the plan's schema checks it and stops on a misspelt field with the nearest name; the `lecture` profile's
rows reach the edit's code; `cutroom handback --to fcp` writes a Final Cut timeline that xmllint reads; a plan that
names no profile renders its sound and its subtitles as the code at HEAD did. The renders are the fixture's edit, three
seconds of picture and its sound."""
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree as ET

from cutroom import edl, fcpxml, longrender, plan as P, profiles
from cutroom.premiere import Files, clipitem, crop_fit, sub
from tests.fixture import FIXTURES

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / ".venv" / "bin" / "python"
CUTROOM = ROOT / "cli" / "cutroom"
PREVIEW = "0-3"

# What the code at HEAD (528ea6f) wrote for the fixture's edit with its old names and no profile, `--preview 0-3`
# (build/evidence/18-edit/fixture-head.txt): the sound, the captions re-timed on it and the subtitles. Its last step,
# which burns the subtitles in, needs ffmpeg's libass; the files it reads are these.
HEAD = {
    "mix.wav": "f6f6b7f3ab2190dd",
    "tokens.json": "7f94d2f1a6d37bb9",
    "out/talk-edit.srt": "4a60f5771c99cde8",
    "captions-preview-0-3.ass": "081cf4b7f0d842ad",
}


def fixture_edit(folder, old=False, **more):
    """A full edit of the fixture's talk in `folder`, written as longplan.py writes one: a chapter at each part, a
    note over the fourth piece with no subtitles under it, the sound kit's riser as music from word 5, one shot for
    each piece of the edit, the signals and the project. `old` writes it with a full edit's old names; `more` sets
    fields of the plan. Returns the plan's path."""
    d = Path(folder)
    d.mkdir(parents=True, exist_ok=True)
    talk = json.loads((FIXTURES / "talk.plan.json").read_text())
    video, words = str(FIXTURES / "talk.mp4"), str(FIXTURES / "talk.words.json")
    plan = {"id": "talk-edit", "title": "What a commencement speech is for", "job": "edit", "palette": "paper",
            "source": {"video": video, "words": words, "cameras": [{"id": "close", "path": video, "offset": 0.0}]},
            "edit": talk["edit"], "segments": talk["segments"], "cutFillers": True, "maxPause": 0.8, "minRun": 1.2,
            "captions": {"fixes": {}},
            "chapters": [{"title": "Youth and wisdom", "at": "#0"}, {"title": "Today is different", "at": "#70"}],
            "overlays": [{"kind": "note", "from": "#70", "to": "#76.e", "captionsOff": True,
                          "overlays": [{"type": "KeywordChip", "from": 0.2, "props": {"text": "A part was cut", "x": 96,
                                                                                      "y": 90}}]}],
            "angles": [], "audience": [],
            "music": {"file": str(ROOT / "assets" / "sfx" / "riser.wav"), "at": "#5", "gainDb": -12}}
    plan.update(more)
    if old:
        plan = {{"overlays": "inserts", "music": "bed"}.get(k, k): v for k, v in plan.items() if k != "job"}
    off = 0.0
    shots = []
    for s in talk["segments"]:
        n = round(s["b"] - s["a"], 3)
        shots.append({"e0": round(off, 3), "e1": round(off + n, 3), "angle": "close.wide", "cam": "close", "a": s["a"],
                      "crop": None, "text": ""})
        off += n
    shots[-1]["e1"] = round(sum(s["b"] - s["a"] for s in talk["segments"]), 3)
    (d / "edit.shots.json").write_text(json.dumps(shots, indent=1))
    (d / "signals.json").write_text(json.dumps({"speech": [], "screen": {}}))
    (d / "project.json").write_text(json.dumps({
        "primary": video, "audio": {"path": video, "offset": 0.0},
        "sources": [{"path": video, "duration": 40.006633, "width": 1280, "height": 720, "audio": {"channels": 1},
                     "role": "primary"}]}, indent=1))
    path = d / "edit.json"
    path.write_text(json.dumps(plan, indent=1))
    return path


def env():
    return {**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
            "CLAUDE_CONFIG_DIR": os.environ.get("CLAUDE_CONFIG_DIR") or str(ROOT / "work" / "claude-config-test")}


def render(plan, *args):
    return subprocess.run([str(PY), "-m", "cutroom.longrender", str(plan), "--preview", PREVIEW, "--jobs", "1",
                           "--concurrency", "2", *args], capture_output=True, text=True, env=env(), timeout=900)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def frames(path, stream):
    """The md5 of every decoded frame of one stream ("v" or "a") of a file."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", f"0:{stream}", "-f", "framemd5", "-"],
                         capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if not line.startswith("#")]


class OldNames(unittest.TestCase):
    """One table of a full edit's old names, read in one place and said in one line."""

    def test_the_table(self):
        self.assertEqual(P.OLD_NAMES, {"inserts": "overlays", "bed": "music"})

    def test_an_old_plan_reads_with_the_new_names_in_its_own_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = json.loads(fixture_edit(tmp, old=True).read_text())
        new, taken = P.renamed(old)
        self.assertEqual(taken, [(k, P.OLD_NAMES[k]) for k in old if k in P.OLD_NAMES])
        self.assertEqual(list(new), [P.OLD_NAMES.get(k, k) for k in old])
        self.assertIs(new["overlays"], old["inserts"])

    def test_reading_one_says_so_in_one_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = fixture_edit(tmp, old=True)
            r = subprocess.run([str(PY), "-c", "import sys; from cutroom import plan; p = plan.load(sys.argv[1]); "
                                "print(sorted(k for k in p if k in ('inserts', 'bed', 'overlays', 'music')))", str(path)],
                               capture_output=True, text=True, cwd=ROOT, env=env())
        self.assertEqual(r.stdout.strip(), "['music', 'overlays']")
        self.assertEqual(r.stderr.strip().splitlines(),
                         ["edit.json holds a full edit's old names: `inserts` is read as `overlays`, `bed` is read as `music`"])

    def test_cutroom_plan_resolves_an_old_plan_as_the_new_and_writes_the_new_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            got = {}
            for old in (True, False):
                path = fixture_edit(Path(tmp) / str(old), old=old)
                r = subprocess.run([str(CUTROOM), "plan", str(path)], capture_output=True, text=True, env=env(), timeout=300)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stderr.count("holds a full edit's old names"), 1 if old else 0)
                plan = json.loads(path.read_text())
                self.assertFalse({"inserts", "bed"} & set(plan))
                got[old] = (plan["segments"], plan["overlays"], plan["music"])
            self.assertEqual(got[True], got[False])

    def test_a_plan_with_the_new_names_says_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = fixture_edit(tmp)
            r = subprocess.run([str(PY), "-c", "import sys; from cutroom import plan; plan.load(sys.argv[1])", str(path)],
                               capture_output=True, text=True, cwd=ROOT, env=env())
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_both_names_of_one_field_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = json.loads(fixture_edit(tmp, old=True).read_text())
        old["overlays"] = []
        self.assertEqual(P.check(old), ["`inserts` is the old name of `overlays`, which the plan holds too"])

    def test_a_clips_plan_has_no_old_names(self):
        clip = json.loads((FIXTURES / "talk.plan.json").read_text())
        self.assertEqual(P.renamed(clip), (clip, []))
        clip["bed"] = {"file": "bed.wav"}
        self.assertEqual([x.split(";")[0] for x in P.check(clip)], ["`bed` is not a field of a plan"])

    def test_the_pages_name_a_full_edits_fields_by_the_new_names(self):
        for page in ("edit/SKILL.md", "references/longform.md"):
            text = (ROOT / page).read_text()
            with self.subTest(page=page):
                self.assertEqual(re.findall(r"`(?:inserts|bed)`|\"(?:inserts|bed)\"|inserts-sheet|an insert\b", text), [])


class Schema(unittest.TestCase):
    """The plan's schema covers a full edit: a real one passes, a misspelt field names the nearest."""

    def test_an_old_edit_passes_with_its_old_names_and_with_the_new(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = json.loads(fixture_edit(tmp, old=True).read_text())
        self.assertEqual(P.kind(old), "edit")
        self.assertEqual(P.check(old), [])
        self.assertEqual(P.check({**P.renamed(old)[0], "job": "edit"}), [])

    def test_the_fixtures_edit_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            for old in (False, True):
                self.assertEqual(P.check(json.loads(fixture_edit(Path(tmp) / str(old), old=old).read_text())), [])

    def test_job_edit_names_the_job(self):
        self.assertEqual(P.kind({"job": "edit", "edit": [], "overlays": []}), "edit")
        self.assertEqual(P.kind({"edit": [], "overlays": []}), "clip")

    def test_a_misspelt_edit_field_names_the_nearest(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = json.loads(fixture_edit(tmp).read_text())
        plan["chapter"] = plan.pop("chapters")
        plan["overlays"][0]["captionsOf"] = plan["overlays"][0].pop("captionsOff")
        plan["source"]["cameras"][0]["trak"] = "track-close.json"
        plan["music"]["gainDB"] = plan["music"].pop("gainDb")
        self.assertEqual(sorted(P.check(plan)), sorted([
            "`chapter` is not a field of a plan; did you mean `chapters`",
            "`overlays[0].captionsOf` is not a field of a plan; did you mean `overlays[0].captionsOff`",
            "`source.cameras[0].trak` is not a field of a plan; did you mean `source.cameras[0].track`",
            "`music.gainDB` is not a field of a plan; did you mean `music.gainDb`",
        ]))

    def test_a_list_of_beds_is_checked_bed_by_bed(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = json.loads(fixture_edit(tmp).read_text())
        plan["music"] = [plan["music"], {"file": "b.wav", "a": "#9"}]
        self.assertEqual(P.check(plan), ["`music[1].a` is not a field of a plan; did you mean `music[1].at`"])

    def test_the_edits_scripts_stop_on_a_misspelt_plan_before_they_write(self):
        for name, cmd in (("cutroom plan", [str(CUTROOM), "plan"]),
                          ("longrender", [str(PY), "-m", "cutroom.longrender"]),
                          ("multicam", [str(CUTROOM), "render", "multicam"]),
                          ("handback", [str(CUTROOM), "handback"])):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                path = fixture_edit(tmp)
                plan = json.loads(path.read_text())
                plan["anglez"] = plan.pop("angles")
                path.write_text(json.dumps(plan))
                before = sorted(p.name for p in Path(tmp).iterdir())
                r = subprocess.run([*cmd, str(path)], capture_output=True, text=True, env={**env(), "CLAUDE_CONFIG_DIR":
                                   str(Path(tmp) / "claude")}, timeout=120)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("`anglez` is not a field of a plan; did you mean `angles`", r.stderr + r.stdout)
                self.assertEqual(sorted(p.name for p in Path(tmp).iterdir() if p.name != "claude"), before)


class Lecture(unittest.TestCase):
    """The `lecture` profile as DESIGN-2.md 4.2 sets it, in the rows the edit's code reads."""

    def test_the_rows_the_edit_reads(self):
        self.assertEqual(profiles.value("lecture", "job"), ["edit"])
        self.assertEqual(profiles.value("lecture", "pauses"), {"first8": 0.7, "after": 0.7})
        self.assertEqual(profiles.value("lecture", "cutPoints")["minRun"], 1.2)
        self.assertEqual(profiles.value("lecture", "loudness"), {"lufs": -14, "truePeak": -2, "loudest3s": 5})
        self.assertEqual(profiles.value("lecture", "joins"), profiles.JOINS)
        self.assertEqual(profiles.value("lecture", "captionTiming"), profiles.CAPTION_TIMING)
        self.assertEqual(profiles.value("lecture", "subtitles"), {"chars": 84, "lineChars": 42})
        self.assertEqual(profiles.value("lecture", "bed")["music"], False)

    def test_calm_keeps_longrenders_own_numbers(self):
        own = longrender.cues_from.__defaults__
        self.assertEqual(profiles.value("calm", "subtitles"), {"chars": own[0], "lineChars": own[1]})
        self.assertIsNone(profiles.value("calm", "captionTiming"))
        self.assertIsNone(profiles.value("calm", "loudness")["loudest3s"])

    def test_the_pauses_of_an_edit_are_its_profiles(self):
        under = edl.cut_settings({"profile": "lecture", "job": "edit", "edit": []})
        self.assertEqual((under["max_pause"], under["early"], under["min_run"]), (0.7, None, 1.2))
        calm = edl.cut_settings({"job": "edit", "edit": [], "maxPause": 0.8, "minRun": 1.2})
        self.assertEqual((calm["max_pause"], calm["min_run"]), (0.8, 1.2))

    def test_longplan_leaves_the_pauses_to_the_profile(self):
        words = json.loads((FIXTURES / "talk.words.json").read_text())["words"]
        structure = {"talkStart": 0, "talkEnd": len(words) - 1,
                     "chapters": [{"title": "Youth and wisdom", "at": 0}, {"title": "Part II · Today is different", "at": 70}],
                     "proposedCuts": [{"id": "x05", "from": 40, "to": 50, "note": "A part was cut"}],
                     "teaser": [{"from": 70, "to": 76}]}
        for profile, has in ((None, True), ("lecture", False)):
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as tmp:
                d = fixture_edit(Path(tmp) / "talk").parent   # for its project.json
                (d / "edit.json").unlink()
                (d / "structure.json").write_text(json.dumps(structure))
                shutil.copy(FIXTURES / "talk.words.json", d / "transcript.words.json")
                r = subprocess.run([str(CUTROOM), "plan", "edit", str(d), "--approve", "x05", "--teaser",
                                    "--title", "WHAT A SPEECH IS FOR", *(["--profile", profile] if profile else [])],
                                   capture_output=True, text=True, env=env(), timeout=120)
                self.assertEqual(r.returncode, 0, r.stderr)
                plan = json.loads((d / "edit.json").read_text())
                self.assertEqual(P.check(plan), [])
                self.assertEqual((plan["job"], plan.get("profile")), ("edit", profile))
                self.assertEqual(("maxPause" in plan, "minRun" in plan), (has, has))
                self.assertNotIn("inserts", plan)
                self.assertEqual(plan["overlays"][0]["kind"], "title")

    def test_subtitles_under_lecture_are_timed_by_its_row(self):
        words = json.loads((FIXTURES / "talk.words.json").read_text())["words"]
        tokens = [{"text": w["w"], "start": w["s"], "end": w["e"]} for w in words[:60]]
        row = profiles.value("lecture", "subtitles")
        cues = longrender.cues_from(tokens, max_chars=row["chars"], max_line=row["lineChars"])
        timing = {**profiles.CAPTION_TIMING, "cps": 20, "fps": 30, "cuts": [4.0, 9.5]}
        longrender.timed(cues, timing)
        for a, b in zip(cues, cues[1:]):
            self.assertLessEqual(a["end"], b["start"] + 1e-9)
        for c in cues:
            first, last = c["first"], c["last"]
            frame = round(c["start"] * 30 + 0.3)   # the frame the page shows from
            self.assertAlmostEqual(c["start"] * 100, int(round(c["start"] * 100)))
            self.assertLessEqual(c["start"], first + 1 / 30)
            self.assertGreaterEqual(frame / 30, first - 0.1 - 1e-6)
            self.assertLessEqual(c["end"] - c["start"], 7.0 + 1 / 30)
            self.assertGreaterEqual(c["end"], min(last, c["start"] + 5 / 6) - 1 / 30)


class FinalCut(unittest.TestCase):
    """The Final Cut export: V1 is the storyline at its frames, the rest connected clips, markers kept."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        talk, stream = str(FIXTURES / "talk.mp4"), str(FIXTURES / "stream.mp4")
        root = ET.Element("xmeml", version="4")
        seq = sub(root, "sequence", id="sequence-1")
        sub(seq, "name", "fixture")
        sub(seq, "duration", 300)
        r = sub(seq, "rate")
        sub(r, "timebase", 30)
        m = sub(seq, "media")
        video = sub(m, "video")
        sc = sub(sub(video, "format"), "samplecharacteristics")
        sub(sc, "width", 1920)
        sub(sc, "height", 1080)
        files = Files()
        v1, v2 = sub(video, "track"), sub(video, "track")
        cls.punch = crop_fit([480, 90, 640, 360], 1280, 720)   # right of the middle and above it
        clipitem(v1, files, 1, talk, 0, 90, 30, name="wide", fit=crop_fit(None, 1280, 720))
        clipitem(v1, files, 2, talk, 120, 240, 300, name="punch", fit=cls.punch)   # a gap at 90 to 120
        clipitem(v2, files, 3, stream, 150, 210, 0, name="graphic", fit=(100.0, 0.0, 0.0))
        audio = sub(m, "audio")
        a1 = sub(audio, "track")
        clipitem(a1, files, 4, talk, 0, 240, 30, name="voice", audio=True)
        pair = [sub(audio, "track"), sub(audio, "track")]
        for ch, tr in enumerate(pair, 1):
            clipitem(tr, files, 4 + ch, stream, 30, 150, 0, name="bed", audio=True, channel=ch)
        for name, at in (("Start", 0), ("Second", 130), ("Late", 280)):
            mk = sub(seq, "marker")
            sub(mk, "name", name)
            sub(mk, "in", at)
            sub(mk, "out", -1)
        cls.xml = d / "fixture.xml"
        cls.xml.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + ET.tostring(root, encoding="unicode"))
        cls.out, cls.said = fcpxml.convert(cls.xml)
        cls.fcp = ET.parse(cls.out).getroot()
        cls.span, _ = fcpxml.convert(cls.xml, d / "span.fcpxml", span=(4.0, 6.0))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_storyline_holds_v1_at_its_frames_with_its_gaps(self):
        self.assertEqual(self.fcp.get("version"), "1.10")
        fmt = self.fcp.find("resources/format")
        self.assertEqual((fmt.get("width"), fmt.get("height"), fmt.get("frameDuration")), ("1920", "1080", "1/30s"))
        spine = self.fcp.find("library/event/project/sequence/spine")
        got = [(e.tag, e.get("name"), e.get("offset"), e.get("duration")) for e in spine]
        self.assertEqual(got, [("asset-clip", "wide", "0s", "3s"), ("gap", "Gap", "3s", "1s"),
                               ("asset-clip", "punch", "4s", "4s"), ("gap", "Gap", "8s", "2s")])
        self.assertEqual(spine[0].get("start"), "1s")   # in point at frame 30 of a file whose timecode starts at 0

    def test_a_punch_in_is_its_scale_and_position(self):
        clip = self.fcp.find(".//spine/asset-clip[@name='punch']")
        tr = clip.find("adjust-transform")
        s, h, v = self.punch
        self.assertEqual(clip.find("adjust-conform").get("type"), "none")
        self.assertEqual(tr.get("scale"), f"{s / 100:.5f} {s / 100:.5f}")
        self.assertEqual(tr.get("position"), f"{h * 1920 / 1080 * 100:.4f} {-v * 100:.4f}")
        # the crop's centre sits right of and above the source's, so the picture moves left and down (in percent of
        # the frame's height, +y up) to bring it to the middle
        self.assertEqual([round(float(x), 2) for x in tr.get("position").split()], [-44.44, -25.0])

    def test_v2_and_the_sound_are_connected_clips(self):
        punch = self.fcp.find(".//spine/asset-clip[@name='punch']")
        graphic = punch.find("asset-clip[@name='graphic']")
        self.assertEqual((graphic.get("lane"), graphic.get("offset"), graphic.get("duration")), ("1", "11s", "2s"))
        wide = self.fcp.find(".//spine/asset-clip[@name='wide']")
        voice = wide.find("asset-clip[@name='voice']")
        bed = wide.findall("asset-clip[@name='bed']")
        self.assertEqual((voice.get("lane"), voice.get("audioRole"), voice.get("srcEnable")), ("-1", "dialogue", "audio"))
        self.assertEqual([(b.get("lane"), b.get("duration")) for b in bed], [("-2", "4s")])   # a stereo pair is one clip

    def test_markers_are_chapter_markers(self):
        got = [(m.get("value"), m.get("start")) for m in self.fcp.iter("chapter-marker")]
        # each in its parent's own time: the wide shot starts at source second 1, the punch at 10, the last gap at 0
        self.assertEqual(got, [("Start", "1s"), ("Second", "31/3s"), ("Late", "4/3s")])

    def test_a_span_holds_only_its_frames(self):
        root = ET.parse(self.span).getroot()
        seq = root.find("library/event/project/sequence")
        self.assertEqual(seq.get("duration"), "2s")
        spine = seq.find("spine")
        self.assertEqual([(e.tag, e.get("offset"), e.get("duration"), e.get("start")) for e in spine],
                         [("asset-clip", "0s", "2s", "10s")])   # the punch from its own start, source frame 300
        self.assertEqual([m.get("value") for m in root.iter("chapter-marker")], ["Second"])

    def test_xmllint_reads_it(self):
        xmllint = shutil.which("xmllint")
        if not xmllint:
            self.skipTest("xmllint is not on this Mac")
        for f in (self.out, self.span):
            r = subprocess.run([xmllint, "--noout", str(f)], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stderr), (0, ""))


class FixtureEdit(unittest.TestCase):
    """Three seconds of the fixture's edit, rendered from its plan with the old names, with the new names and under
    `lecture`. The subtitles are written but not burned in (`captions.burn`), since ffmpeg here may lack libass."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        unburnt = {"captions": {"fixes": {}, "burn": False}}
        own = {"file": str(ROOT / "assets" / "sfx" / "riser.wav"), "at": "#5", "gainDb": -12, "licence": "own"}
        cls.dirs = {"new": fixture_edit(d / "new", **unburnt).parent, "old": fixture_edit(d / "old", old=True, **unburnt).parent,
                    "lecture": fixture_edit(d / "lecture", profile="lecture", music=own, **unburnt).parent}
        with ThreadPoolExecutor(3) as pool:
            cls.runs = dict(zip(cls.dirs, pool.map(render, [folder / "edit.json" for folder in cls.dirs.values()])))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def video(self, name):
        return self.dirs[name] / "out" / f"talk-edit-preview-{PREVIEW}.mp4"

    def test_each_renders(self):
        for name, r in self.runs.items():
            with self.subTest(name):
                self.assertEqual(r.returncode, 0, r.stderr[-2000:])
                self.assertTrue(self.video(name).is_file())
                self.assertTrue((self.dirs[name] / "out" / "talk-edit.srt").is_file())

    def test_the_old_names_and_the_new_render_alike(self):
        for f in HEAD:
            self.assertEqual(sha(self.dirs["old"] / f), sha(self.dirs["new"] / f), f)
        for stream in ("v", "a"):
            self.assertEqual(frames(self.video("old"), stream), frames(self.video("new"), stream), stream)
        said = "edit.json holds a full edit's old names: `inserts` is read as `overlays`, `bed` is read as `music`"
        self.assertEqual(self.runs["old"].stderr.count(said), 1)
        self.assertNotIn("old names", self.runs["new"].stderr)

    def test_a_plan_with_no_profile_renders_as_at_head(self):
        self.assertEqual({f: sha(self.dirs["new"] / f) for f in HEAD}, HEAD)
        self.assertFalse((self.dirs["new"] / "mix.m4a").exists())

    def test_under_lecture_the_sound_is_its_profiles(self):
        d = self.dirs["lecture"]
        lufs, peak, loudest, _ = longrender.sound.measure(d / "mix.m4a")
        self.assertAlmostEqual(lufs, -14, delta=0.5)
        self.assertLessEqual(peak, -2.0)
        self.assertLessEqual(loudest, -14 + 5)
        joins = json.loads((d / "voice.joins.json").read_text())["joins"]
        self.assertEqual(len(joins), 4)   # the five pieces of the edit, crossfaded

    def test_under_lecture_the_subtitles_are_its_profiles(self):
        def cues(name):
            text = (self.dirs[name] / "out" / "talk-edit.srt").read_text()
            return [tuple(sum(float(x) * k for x, k in zip(re.split("[:,]", t), (3600, 60, 1, 0.001))) for t in pair)
                    for pair in re.findall(r"(\S+) --> (\S+)", text)]
        calm, lecture = cues("new"), cues("lecture")
        self.assertEqual(len(calm), len(lecture))
        self.assertNotEqual(calm, lecture)
        for a, b in lecture:
            self.assertAlmostEqual((a + 0.01) * 30, round((a + 0.01) * 30), delta=0.31)   # on a frame
            self.assertLessEqual(b - a, 7.0 + 1 / 30)

    def test_a_bed_with_no_licence_is_refused_under_lecture(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = render(fixture_edit(tmp, profile="lecture"))
            self.assertEqual(r.returncode, 2)
            self.assertIn("is refused: its licence is not written", r.stderr)
            self.assertFalse((Path(tmp) / "voice.wav").exists())

    def test_handback_writes_a_final_cut_timeline_of_the_span(self):
        r = subprocess.run([str(CUTROOM), "handback", str(self.dirs["new"] / "edit.json"), "--to", "fcp", "--preview",
                            PREVIEW, "--json"], capture_output=True, text=True, env=env(), timeout=600)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        report = json.loads(r.stdout)
        fcp = self.dirs["new"] / "out" / "premiere" / "talk-edit.fcpxml"
        self.assertIn(str(fcp.resolve()), [str(Path(f).resolve()) for f in report["files"]])
        seq = ET.parse(fcp).getroot().find("library/event/project/sequence")
        self.assertEqual(seq.get("duration"), "3s")
        self.assertEqual([e.tag for e in seq.find("spine")], ["asset-clip"])
        xmllint = shutil.which("xmllint")
        if xmllint:
            for f in (fcp, fcp.with_suffix(".xml")):
                self.assertEqual(subprocess.run([xmllint, "--noout", str(f)]).returncode, 0, f)


class FilmLayers(unittest.TestCase):
    """`cutroom handback FILM_DIR` reads a film's timing.ts and lays its layers on a timeline; the renders it would make
    are stood in for by the fixture's files (--skip-render)."""

    def test_a_films_layers_reach_premiere_and_final_cut(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "opener"
            (d / "src").mkdir(parents=True)
            (d / "node_modules").symlink_to(ROOT / "renderer" / "node_modules")
            (d / "src" / "timing.ts").write_text(
                "export const FPS = 30, W = 1920, H = 1080;\nexport const T = { total: 4 };\n"
                "export const SHOTS = [[0, 2, 'city'], [2, 4, 'crowd']];\nexport const SCENES = [[0, 4, 'title']];\n"
                "export const MARKERS = [[2, 'drop']];\n")
            media = d / "out" / "premiere" / "media"
            media.mkdir(parents=True)
            shutil.copy(FIXTURES / "talk.mp4", media / "plates.mp4")
            shutil.copy(FIXTURES / "stream.mp4", media / "graphics.mov")
            r = subprocess.run([str(CUTROOM), "handback", str(d), "--skip-render", "--to", "fcp", "--json"],
                               capture_output=True, text=True, env=env(), timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            report = json.loads(r.stdout)
            self.assertEqual(sorted(Path(f).name for f in report["files"]), ["README.md", "opener.fcpxml", "opener.xml"])
            seq = ET.parse(d / "out" / "premiere" / "opener.xml").getroot().find("sequence")
            v1, v2 = seq.findall("media/video/track")
            self.assertEqual([(c.findtext("name"), c.findtext("start"), c.findtext("end")) for c in v1.findall("clipitem")],
                             [("city", "0", "60"), ("crowd", "60", "120")])
            self.assertEqual([c.findtext("name") for c in v2.findall("clipitem")], ["title"])
            fcp = ET.parse(d / "out" / "premiere" / "opener.fcpxml").getroot()
            self.assertEqual([m.get("value") for m in fcp.iter("chapter-marker")], ["drop"])


def fake_ffmpeg(folder, filters):
    """The environment with an ffmpeg first on the PATH whose list of filters is `filters`; every other call goes to
    this Mac's own ffmpeg."""
    real = shutil.which("ffmpeg")
    bin_dir = Path(folder) / "bin"
    bin_dir.mkdir()
    listing = "Filters:\n  ------\n" + "".join(f" .. {name:16s} V->V       a filter\n" for name in filters)
    fake = bin_dir / "ffmpeg"
    fake.write_text(f'#!/bin/sh\nfor a in "$@"; do [ "$a" = -filters ] && {{ printf %s {shlex.quote(listing)}; exit 0; }}; '
                    f'done\nexec {shlex.quote(real)} "$@"\n')
    fake.chmod(0o755)
    return {**env(), "PATH": f"{bin_dir}:{os.environ['PATH']}"}


class NoSubtitlesFilter(unittest.TestCase):
    """Where ffmpeg has no `ass` filter a full edit cannot burn its subtitles in: longrender.py stops before any work
    with one sentence that names the fix and `cutroom doctor` says so in one line. The filter is taken away by an ffmpeg
    first on the PATH that lists every filter but it."""

    def test_longrender_stops_before_any_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = fixture_edit(Path(tmp) / "talk")
            before = sorted(p.name for p in path.parent.iterdir())
            r = subprocess.run([str(PY), "-m", "cutroom.longrender", str(path), "--preview", PREVIEW],
                               capture_output=True, text=True, env=fake_ffmpeg(tmp, ["null", "overlay"]), timeout=120)
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertEqual(r.stderr.strip().splitlines(), [
                "This Mac's ffmpeg has no `ass` filter, so it cannot burn a full edit's subtitles in: `brew install "
                "ffmpeg-full` and put `$(brew --prefix ffmpeg-full)/bin` first on the PATH, or write "
                "`\"captions\": {\"burn\": false}` in the plan to keep the subtitles in the .srt beside the video."])
            self.assertEqual(sorted(p.name for p in path.parent.iterdir()), before)

    def test_doctor_says_so_in_one_line(self):
        for filters, state in ((["null", "overlay"], "warn"), (["null", "overlay", "ass"], "ok")):
            with self.subTest(state), tempfile.TemporaryDirectory() as tmp:
                r = subprocess.run([str(CUTROOM), "doctor"], capture_output=True, text=True,
                                   env={**fake_ffmpeg(tmp, filters), "CLAUDE_CONFIG_DIR": str(Path(tmp) / "claude")},
                                   timeout=300)
                said = [line.split(None, 1) for line in r.stdout.splitlines() if "ass filter" in line]
                self.assertEqual([s for s, _ in said], [state], r.stdout)
                self.assertEqual("a full edit cannot burn its subtitles in on this Mac" in said[0][1], state == "warn")


class TheSoundKeepsItsCut(unittest.TestCase):
    """oneshot-video's fix to its longrender.py: a sound file made for one cut is never played under another."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.plan = json.loads(fixture_edit(self.tmp.name).read_text())
        self.voice = Path(self.tmp.name) / "voice.wav"
        self.voice.write_bytes(b"made for the first cut")

    def stale(self, plan, which=0):
        return longrender.stale(self.voice, key=longrender.sound_keys(plan, [])[which])

    def test_a_recut_makes_the_voice_the_room_and_the_mix_again(self):
        for which in (0, 1, 2):
            longrender.stamp(self.voice, longrender.sound_keys(self.plan, [])[which])
            self.assertFalse(self.stale(self.plan, which))
            recut = {**self.plan, "segments": self.plan["segments"][:-1]}
            self.assertTrue(self.stale(recut, which), which)

    def test_a_voice_made_before_its_key_was_kept_is_made_again(self):
        self.assertTrue(self.stale(self.plan))

    def test_a_new_profile_or_a_new_bed_makes_the_sound_again(self):
        longrender.stamp(self.voice, longrender.sound_keys(self.plan, [])[0])
        self.assertTrue(self.stale({**self.plan, "profile": "lecture"}))
        longrender.stamp(self.voice, longrender.sound_keys(self.plan, [])[2])
        self.assertTrue(self.stale({**self.plan, "music": {**self.plan["music"], "gainDb": -20}}, 2))
        self.assertFalse(self.stale({**self.plan, "chapters": []}, 2))


if __name__ == "__main__":
    unittest.main()
