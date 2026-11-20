"""cutroom variants and the row. The check of build/plan.md step 16: one parent gives a child per slot, each differing
from it in that slot alone, compared field by field; `package` writes a row.json beside each clip's files, naming
its profile and its title's family. Also: kept titles give children in their slots, a child of a child carries its
whole path, a child reuses its parent's face track and a title child its renders, wrong calls end with code 2 and a
child whose edit changed warns of the references and the titles it leaves out."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from cutroom import variants as V
from tests.fixture import FIXTURES, clip

ROOT = Path(__file__).resolve().parent.parent

# The talk fixture's words 90 to 102: "But I'm not going to tell you today what I learned in life."
KEPT = [
    {"id": "t01", "goes": "title", "family": "claim", "text": "Not what I learned in life", "cover": "What he learned"},
    {"id": "t02", "goes": "layer", "family": "stake", "text": "A commencement speech, the other way round",
     "cover": "Youth and wisdom"},
    {"id": "t03", "goes": "title", "family": "number", "text": "A million photos and one speech", "cover": "What he learned"},
]
PAYS = {"t01": [90, 102], "t02": [0, 12], "t03": [49, 56]}


def parent_plan(folder):
    """The fixture's talk as a parent: a cold open, a layer that leaves as the passage begins, overlays and sounds
    timed to words, a zoom, three kept titles. Written into folder/clips/01-talk with a face track, a render, the
    captions' tokens and the titles' candidates; returns the clip's folder."""
    d = Path(folder) / "clips" / "01-talk"
    d.mkdir(parents=True)
    plan = json.loads(clip("talk", folder).read_text())
    plan.update({
        "profile": "talk",
        "placements": ["shorts", "linkedin"],
        "edit": [{"words": [90, 102], "note": "cold open"}, {"words": [0, 31]}, {"words": [70, 102]}],
        "segments": [{"a": 37.1, "b": 39.6, "w": [90, 102]}],
        "layer": {"text": "Why a commencement speech?", "to": "#0"},
        "overlays": [{"type": "NameTag", "from": "#0+0.4", "to": "#12", "props": {"name": "A speaker"}},
                     {"type": "TextBehind", "from": "#96@2", "to": "#102.e@2", "props": {"text": "today"}}],
        "sfx": [{"at": "#98", "file": "tick", "gain": -24}],
        "camera": {"zooms": [{"t": "#75", "z": 1.06, "kind": "push", "dur": 3}]},
        "titles": {"title": KEPT[0]["text"], "family": "claim", "cover": KEPT[0]["cover"], "kept": KEPT},
    })
    (d / "plan.json").write_text(json.dumps(plan, indent=2))
    (d / "track.json").write_text(json.dumps({"from": 0.0, "to": 40.0, "fps": 6.0, "times": [], "subject": []}))
    (d / "tokens.json").write_text(json.dumps([{"text": w, "start": k * 0.3, "end": k * 0.3 + 0.25, "src": i} for k, (w, i)
                                               in enumerate([("But", 90), ("I'm", 91), ("not", 92), ("A", 0)])]))
    (d / "titles.json").write_text(json.dumps({"candidates": [{**k, "search": [k["text"].split()[0]], "pays": PAYS[k["id"]]}
                                                              for k in KEPT]}))
    (d / "renders").mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=216x384:rate=30:duration=2",
                    "-pix_fmt", "yuv420p", str(d / "renders" / "talk-9x16.mp4")], check=True)
    return d


def run(folder, *args):
    """cutroom variants through its module with --json: (exit code, the report)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = V.run([str(folder), *args], as_json=True)
    return code, json.loads(out.getvalue())


def plan_of(folder):
    return json.loads((Path(folder) / "plan.json").read_text())


def changed(parent, child):
    """The fields of a plan in which two plans differ, their id and tree aside, compared one field at a time."""
    return {k for k in set(parent) | set(child) if k not in ("id", "tree") and parent.get(k) != child.get(k)}


class Children(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.dir = parent_plan(self.tmp)
        self.parent = plan_of(self.dir)

    def siblings(self):
        return sorted(p.name for p in self.dir.parent.iterdir())

    def test_each_slot_gives_a_child_that_differs_from_its_parent_in_that_slot_alone(self):
        code, out = run(self.dir, "--opener", "in-order", "--opener", "77-89", "--layer", "Graduates, this one is not advice",
                        "--hold", "all", "--length", "3", "--caption", "fireside", "--layout", "strip", "--title", "t03")
        self.assertIn(code, (0, 4), out)
        kids = out["children"]
        self.assertEqual([c["slot"] for c in kids], ["opener", "opener", "layer", "hold", "length", "caption", "layout",
                                                     "title"])
        p = self.parent
        for c in kids:
            with self.subTest(child=c["id"]):
                d = Path(c["dir"])
                kid = plan_of(d)
                self.assertEqual(d.parent, self.dir.parent)
                self.assertRegex(d.name, rf"^01-talk-{c['slot']}\d$")
                self.assertEqual(kid["id"], d.name.replace("01-", "", 1))
                self.assertEqual(kid["tree"], {"root": "talk", "parent": "talk", "slot": c["slot"],
                                               "path": [{"slot": c["slot"], "id": kid["id"]}]})
                diff = changed(p, kid)
                self.assertTrue(diff, "the child differs from its parent")
                self.assertLessEqual(diff, set(V.SLOTS[c["slot"]]))
                self.assertEqual(sorted(diff), sorted(c["differs"]))
        by = {c["slot"] + str(n): plan_of(c["dir"]) for n, c in enumerate(kids)}
        self.assertEqual(by["opener0"]["edit"], p["edit"][1:])
        self.assertEqual(by["opener1"]["edit"], [{"words": [77, 89], "note": "cold open"}, *p["edit"][1:]])
        for name in ("opener0", "opener1", "length4"):
            self.assertNotIn("segments", by[name], "a child whose edit changed is resolved again")
        self.assertEqual(by["layer2"]["layer"], {**p["layer"], "text": "Graduates, this one is not advice"})
        self.assertEqual(by["hold3"]["layer"], {"text": p["layer"]["text"], "hold": "all"})
        self.assertEqual(by["length4"]["edit"], p["edit"][:2])
        self.assertEqual(by["caption5"]["captions"], {**p["captions"], "preset": "fireside"})
        self.assertEqual(by["layout6"]["layout"], {"9x16": {"use": "strip"}})
        titles = by["title7"]["titles"]
        self.assertEqual((titles["title"], titles["family"]), (KEPT[2]["text"], "number"))
        self.assertEqual([x["id"] for x in titles["kept"]], ["t03", "t01", "t02"])

    def test_kept_titles_give_a_child_in_the_slot_each_goes_to_and_a_cover_line_none(self):
        code, out = run(self.dir, "--kept")
        self.assertEqual(code, 0, out)
        layer, title = (plan_of(c["dir"]) for c in out["children"])
        self.assertEqual([c["slot"] for c in out["children"]], ["layer", "title"])
        self.assertEqual(layer["layer"]["text"], KEPT[1]["text"])
        self.assertEqual({k: layer["titles"][k] for k in ("title", "family", "cover")},
                         {"title": KEPT[0]["text"], "family": "stake", "cover": "Youth and wisdom"})
        self.assertEqual({k: title["titles"][k] for k in ("title", "family", "cover")},
                         {"title": KEPT[2]["text"], "family": "number", "cover": "What he learned"})
        self.assertEqual(title["layer"], self.parent["layer"])

        self.parent["titles"]["kept"][2] = {**KEPT[2], "goes": "cover", "text": "Million photos"}
        (self.dir / "plan.json").write_text(json.dumps(self.parent))
        code, out = run(self.dir, "--kept")
        self.assertEqual([c["slot"] for c in out["children"]], ["layer"], "a kept cover line makes no child")

    def test_a_child_of_a_child_carries_its_whole_path(self):
        run(self.dir, "--kept")
        layer = self.dir.parent / "01-talk-layer1"
        code, out = run(layer, "--opener", "in-order")
        (c,) = out["children"]
        kid = plan_of(c["dir"])
        self.assertEqual(Path(c["dir"]).name, "01-talk-layer1-opener1")
        self.assertEqual(kid["tree"], {"root": "talk", "parent": "talk-layer1", "slot": "opener",
                                       "path": [{"slot": "layer", "id": "talk-layer1"},
                                                {"slot": "opener", "id": "talk-layer1-opener1"}]})
        self.assertEqual(changed(plan_of(layer), kid), {"edit", "segments"})

    def test_a_child_reuses_its_parents_face_track_and_a_title_child_its_renders(self):
        code, out = run(self.dir, "--title", "t03", "--caption", "fireside")
        title, caption = (Path(c["dir"]) for c in out["children"][::-1])
        for d in (title, caption):
            self.assertEqual((d / "track.json").read_bytes(), (self.dir / "track.json").read_bytes())
        self.assertEqual((title / "renders" / "talk-title1-9x16.mp4").read_bytes(),
                         (self.dir / "renders" / "talk-9x16.mp4").read_bytes())
        self.assertFalse((caption / "renders").exists(), "a child that is drawn differently has no render yet")
        self.assertIn(str(title / "renders" / "talk-title1-9x16.mp4"), out["files"])

    def test_running_again_writes_no_second_child(self):
        run(self.dir, "--kept", "--caption", "fireside")
        before = self.siblings()
        code, out = run(self.dir, "--kept", "--caption", "fireside")
        self.assertEqual((code, out["files"], self.siblings()), (0, [], before))
        self.assertEqual([c["new"] for c in out["children"]], [False, False, False])
        code, out = run(self.dir, "--caption", "dusk")
        self.assertEqual(Path(out["children"][0]["dir"]).name, "01-talk-caption2")

    def test_wrong_calls_end_with_code_2_and_write_nothing(self):
        for args, said in [((), "name a slot"),
                           (("--caption", "lecture"), "the parent's caption is lecture already"),
                           (("--caption", "lectur"), "`lectur` is not a caption preset"),
                           (("--opener", "90-102"), "the parent's opener is 90-102 already"),
                           (("--opener", "late"), "--opener takes in-order or FIRST-LAST"),
                           (("--length", "1"), "part 1 is the cold open"),
                           (("--length", "4"), "the edit has parts 1 to 3"),
                           (("--title", "t02"), "`t02` goes to the layer, not to the title"),
                           (("--title", "t01"), "the parent's title is t01 already"),
                           (("--layer", "t03"), "`t03` goes to the title, so its child is in the title slot"),
                           (("--hold", "0"), "--hold takes seconds over 0"),
                           (("--kept", "--title", "t09"), "`t09` is not a kept line")]:
            with self.subTest(args=args):
                code, out = run(self.dir, *args)
                self.assertEqual(code, 2)
                self.assertIn(said, out["error"])
        self.assertEqual(self.siblings(), ["01-talk"])
        in_order = {**self.parent, "edit": self.parent["edit"][1:]}
        (self.dir / "plan.json").write_text(json.dumps(in_order))
        code, out = run(self.dir, "--opener", "in-order")
        self.assertEqual(code, 2)
        self.assertIn("it has no cold open to leave out", out["error"])
        held = {**self.parent, "layer": {"text": "A line"}, "captions": {}}   # `talk` holds a layer 3 s
        (self.dir / "plan.json").write_text(json.dumps(held))
        for args, said in [(("--hold", "3"), "the parent's hold is 3 already"),
                           (("--caption", "lecture"), "the parent's caption is lecture already")]:
            code, out = run(self.dir, *args)
            self.assertEqual(code, 2)
            self.assertIn(said, out["error"])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
            run(self.dir, "--layout", "stage")
        self.assertEqual(e.exception.code, 2)

    def test_a_child_whose_edit_changed_warns_of_the_references_and_titles_it_leaves_out(self):
        code, out = run(self.dir, "--length", "2")
        self.assertEqual(code, 4)
        warned = "\n".join(out["warnings"])
        for line in ["`layer.to` #0 lands in no part of the child", "`overlays[0].from` #0+0.4 lands in no part",
                     "`overlays[0].to` #12 lands in no part",
                     "the kept line t02 pays words 0 to 12, of which 0 to 12 no longer play"]:
            self.assertIn(line, warned)
        self.assertEqual(len(out["warnings"]), 4, warned)

        code, out = run(self.dir, "--opener", "in-order")
        self.assertEqual(code, 4)
        self.assertEqual(out["warnings"], ["! talk-opener1: `layer.to` #0 is the child's first word, so what it ends "
                                           "leaves on the first frame",
                                           "! talk-opener1: `sfx[0].at` #98 lands in the part of words 70 to 102, where "
                                           "the parent's played words 90 to 102"])

        code, out = run(self.dir, "--opener", "77-89")
        self.assertEqual(code, 4)
        self.assertEqual(out["warnings"], ["! talk-opener2: `sfx[0].at` #98 lands in the part of words 70 to 102, where "
                                           "the parent's played words 90 to 102"])

    def test_the_command_writes_the_children(self):
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(self.tmp / "claude")}
        r = subprocess.run([str(ROOT / "cli" / "cutroom"), "variants", str(self.dir), "--caption", "fireside"],
                           capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("talk-caption1", r.stdout)
        self.assertIn("files written:", r.stdout)
        self.assertTrue((self.dir.parent / "01-talk-caption1" / "plan.json").is_file())


class Row(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = parent_plan(Path(tmp.name))
        self.render = self.dir / "renders" / "talk-9x16.mp4"

    def row(self, plan, placements=("shorts", "linkedin")):
        return V.row(plan, self.dir, list(placements), [("9x16", self.render, 2.0)])

    def test_the_row_names_the_clip_its_tree_profile_title_and_family(self):
        row = self.row(plan_of(self.dir))
        self.assertEqual((row["id"], row["form"], row["profile"]), ("talk", "form:clip", "talk"))
        self.assertEqual(row["tree"], {"root": "talk", "parent": None, "slot": None, "path": []})
        self.assertEqual(row["title"], {"text": KEPT[0]["text"], "family": "claim", "cover": "What he learned"})
        self.assertEqual(row["opener"], {"id": "opener:cold-open", "words": [90, 102]})
        self.assertEqual(row["hook"], {"line": "But I'm not"})
        self.assertEqual(row["layer"], {"text": "Why a commencement speech?", "style": "sticker", "to": "#0"})
        self.assertEqual(row["files"], [{"file": "talk-9x16.mp4", "format": "9x16", "placements": ["shorts", "linkedin"],
                                         "seconds": 2.0, "sha256": hashlib.sha256(self.render.read_bytes()).hexdigest()}])
        self.assertEqual((row["length"], row["end"], row["sound"]), (2.0, {"id": "end:none"},
                                                                     {"id": "sound:voice", "lufs": -14}))
        self.assertEqual(row["caption"], {"preset": "lecture", "id": "caption:plain"})
        self.assertEqual(row["source"]["edit"], [[90, 102], [0, 31], [70, 102]])
        self.assertNotIn("voice", row)
        self.assertEqual(set(row["results"]), {"posts", "past3s", "watchShare", "instagram", "youtube", "tiktok"})
        self.assertEqual(row["results"]["youtube"], {"stayedToWatch": None, "averagePercentViewed": None,
                                                     "engagedViews": None})

    def test_a_childs_row_names_its_parent_slot_and_the_family_of_its_line(self):
        run(self.dir, "--kept")
        row = V.row(plan_of(self.dir.parent / "01-talk-layer1"), self.dir.parent / "01-talk-layer1", ["shorts"],
                    [("9x16", self.render, 2.0)])
        self.assertEqual((row["tree"]["parent"], row["tree"]["slot"]), ("talk", "layer"))
        self.assertEqual((row["layer"]["text"], row["title"]["family"]), (KEPT[1]["text"], "stake"))

    def test_a_made_voice_marks_the_row_synthetic(self):
        plan = {**plan_of(self.dir), "spine": "voice", "voice": {"script": [], "synthetic": True}}
        row = self.row(plan)
        self.assertEqual(row["voice"], "synthetic")
        self.assertEqual(row["opener"]["id"], "opener:narrator")

    def test_a_plan_that_names_no_profile_has_a_row_under_calm(self):
        row = self.row({"id": "test", "formats": ["9x16"]}, placements=())
        self.assertEqual((row["profile"], row["title"]["family"], row["opener"]["id"], row["layer"]),
                         ("calm", None, "opener:host-line", None))


class Package(unittest.TestCase):
    def test_package_writes_a_row_beside_each_clips_files_and_keeps_the_results_written_into_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            d = parent_plan(project)
            run(d, "--title", "t03")
            out = project / "exports" / "2026-11-19"

            def package():
                r = subprocess.run([str(ROOT / ".venv" / "bin" / "python"), "-m", "cutroom.package",
                                    str(project), "--date", "2026-11-19"], capture_output=True, text=True, timeout=300)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

            package()
            rows = {name: json.loads((out / name / "row.json").read_text()) for name in ("01-talk", "01-talk-title1")}
            for name, family in (("01-talk", "claim"), ("01-talk-title1", "number")):
                row = rows[name]
                self.assertEqual((row["profile"], row["title"]["family"]), ("talk", family))
                for f in row["files"]:
                    self.assertTrue((out / name / f["file"]).is_file())
            self.assertEqual(rows["01-talk-title1"]["tree"]["slot"], "title")
            self.assertEqual(rows["01-talk"]["files"][0]["sha256"], rows["01-talk-title1"]["files"][0]["sha256"])
            self.assertIn("Hydra's `reel-post/references/packaging.md`", (out / "01-talk" / "post.md").read_text())

            rows["01-talk"]["results"]["past3s"] = 0.61
            (out / "01-talk" / "row.json").write_text(json.dumps(rows["01-talk"]))
            package()
            self.assertEqual(json.loads((out / "01-talk" / "row.json").read_text())["results"]["past3s"], 0.61)


if __name__ == "__main__":
    unittest.main()
