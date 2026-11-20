"""The cutroom command: path, exit codes, an unbuilt verb's message, the edit job's steps as words of their verbs,
--json, the skill links (none from a plugin install), hydra-skills, doctor and setup's dry run. Every run points
CLAUDE_CONFIG_DIR at a scratch folder."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from cutroom.cli import TABLE
from tests.fixture import clip

ROOT = Path(__file__).resolve().parent.parent
CUTROOM = ROOT / "cli" / "cutroom"
UNBUILT = {}


class Command(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.config = self.tmp / "claude"

    def cutroom(self, *args, env=None, command=CUTROOM):
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(self.config), **(env or {})}
        return subprocess.run([str(command), *map(str, args)], capture_output=True, text=True, env=env, timeout=300)

    # ---- path and the launcher

    def test_path(self):
        r = self.cutroom("path")
        self.assertEqual((r.returncode, r.stdout), (0, f"{ROOT}\n"))

    def test_path_through_a_link_to_the_launcher(self):
        link = self.tmp / "bin" / "cutroom"
        link.parent.mkdir()
        link.symlink_to(CUTROOM)
        r = self.cutroom("path", command=link)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, str(ROOT)))

    def test_path_json(self):
        r = self.cutroom("path", "--json")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout), {"verb": "path", "exit": 0, "files": [], "warnings": [], "path": str(ROOT)})

    # ---- exit codes

    def test_no_verb_is_a_wrong_call(self):
        r = self.cutroom()
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage: cutroom VERB", r.stderr)

    def test_help_lists_every_verb(self):
        r = self.cutroom("--help")
        self.assertEqual(r.returncode, 0)
        for name in TABLE:
            self.assertIn(f"  {name} ", r.stdout)

    def test_unknown_verb_names_the_nearest(self):
        r = self.cutroom("rendr")
        self.assertEqual(r.returncode, 2)
        self.assertIn("`rendr` is not a verb of cutroom; did you mean `render`", r.stderr)

    def test_unbuilt_verbs_name_their_step(self):
        self.assertTrue(set(UNBUILT) <= set(TABLE))
        for name, step in UNBUILT.items():
            with self.subTest(verb=name):
                r = self.cutroom(name)
                self.assertEqual(r.returncode, 1)
                said = [line for line in r.stderr.splitlines() if not line.startswith("linked the skill")]
                self.assertEqual(said, [f"`cutroom {name}` is not built yet: step {step} of build/plan.md builds it"])

    def test_argparse_errors_are_wrong_calls(self):
        self.assertEqual(self.cutroom("setup", "--bogus").returncode, 2)
        self.assertEqual(self.cutroom("stills", "plan.json").returncode, 2)

    def test_a_thin_call_passes_its_scripts_code_through(self):
        self.assertEqual(self.cutroom("find").returncode, 2)  # candidates.py's own argparse
        r = self.cutroom("ingest", self.tmp / "missing.mov", "--project", self.tmp / "project")
        self.assertEqual(r.returncode, 1)  # ingest.py: no readable video
        self.assertIn("no readable video", r.stderr)

    def test_find_ends_with_4_where_a_candidate_warns(self):
        words = json.loads((ROOT / "tests" / "fixtures" / "talk.words.json").read_text())
        (self.tmp / "transcript.words.json").write_text(json.dumps(words))
        cands = self.tmp / "candidates.json"
        cands.write_text(json.dumps([{"id": "c01", "title": "Youth and wisdom", "edit": [{"words": [0, 11]}]}]))
        r = self.cutroom("find", cands, "--profile", "calm")
        self.assertIn("! TAIL ends on 'and'", r.stdout)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)

    def test_the_edit_jobs_steps_are_words_of_their_verbs(self):
        for words, module in ((["marks", "signals"], "signals"), (["plan", "edit"], "longplan"),
                              (["render", "track"], "track"), (["render", "multicam"], "multicam"),
                              (["render", "grade"], "grade"), (["voice", "breaths"], "breaths")):
            with self.subTest(words=words):
                r = self.cutroom(*words, "--help")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue(r.stdout.startswith(f"usage: {module}.py "), r.stdout)

    # ---- --json for a thin call

    def test_json_wraps_a_thin_call(self):
        r = self.cutroom("sfx", "--list", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual((out["verb"], out["exit"], out["script"], out["files"]), ("sfx", 0, "cutroom/sfx.py", []))
        self.assertTrue(any(line.strip().startswith("tick") for line in out["output"]))

    def test_json_lists_the_files_a_script_wrote(self):
        plan = clip("talk", self.tmp)
        r = self.cutroom("plan", plan, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["files"], [str(plan)])
        self.assertIn("segments", json.loads(plan.read_text()))

    # ---- the skill links

    def test_skill_links_are_made(self):
        self.cutroom("path")
        skills = self.config / "skills"
        self.assertEqual(os.readlink(skills / "cutroom"), str(ROOT))
        self.assertEqual(os.readlink(skills / "cutroom-edit"), str(ROOT / "edit"))

    def test_an_existing_link_is_left_alone(self):
        skills = self.config / "skills"
        skills.mkdir(parents=True)
        (skills / "cutroom").symlink_to(self.tmp / "another-cutroom")
        self.cutroom("path")
        self.assertEqual(os.readlink(skills / "cutroom"), str(self.tmp / "another-cutroom"))
        self.assertEqual(os.readlink(skills / "cutroom-edit"), str(ROOT / "edit"))

    def test_a_plugin_install_makes_no_link(self):
        """Claude Code copies an installed plugin to plugins/cache/<marketplace>/<plugin>/<version> in its config
        folder and loads its skill from there, so cutroom run from that copy links nothing. The same copy elsewhere
        links both skills."""
        skills = self.config / "skills"
        for where, links in ((self.config / "plugins" / "cache" / "cutroom" / "cutroom" / "2.0.0", []),
                             (self.tmp / "elsewhere" / "cutroom", ["cutroom", "cutroom-edit"])):
            with self.subTest(where=where):
                shutil.rmtree(skills, ignore_errors=True)
                for part in ("cli", "cutroom"):
                    shutil.copytree(ROOT / part, where / part, ignore=shutil.ignore_patterns("__pycache__"))
                (where / ".venv").symlink_to(ROOT / ".venv")
                r = self.cutroom("path", command=where / "cli" / "cutroom")
                self.assertEqual((r.returncode, r.stdout.strip()), (0, str(where.resolve())), r.stderr)
                self.assertEqual(sorted(os.listdir(skills)) if skills.is_dir() else [], links)

    # ---- hydra-skills

    def test_hydra_skills_from_the_environment(self):
        r = self.cutroom("hydra-skills", env={"HYDRA_SKILLS": str(self.tmp)})
        self.assertEqual((r.returncode, r.stdout), (0, f"{self.tmp}\n"))

    def test_hydra_skills_from_the_newest_plugin(self):
        plugins = self.tmp / "Library" / "Application Support" / "Hydra" / "marketplace" / "plugins"
        for version in ("1.9.0", "1.10.0", "1.2.7"):
            (plugins / version / "skills").mkdir(parents=True)
        env = {"HOME": str(self.tmp), "HYDRA_SKILLS": ""}
        r = self.cutroom("hydra-skills", env=env)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, str(plugins / "1.10.0" / "skills")))

    def test_hydra_skills_without_hydra(self):
        r = self.cutroom("hydra-skills", env={"HOME": str(self.tmp), "HYDRA_SKILLS": ""})
        self.assertEqual(r.returncode, 1)
        self.assertIn("HYDRA_SKILLS", r.stderr)

    # ---- doctor and setup

    def test_doctor_says_ready_or_names_each_fix(self):
        r = self.cutroom("doctor")
        lines = r.stdout.splitlines()
        rows = [line.split(None, 1) for line in lines[1:-1]]
        self.assertTrue(rows and all(state in ("ok", "MISS", "warn") for state, _ in rows), r.stdout)
        self.assertTrue(all("  ->  " in rest for state, rest in rows if state != "ok"))
        missing = any(state == "MISS" for state, _ in rows)
        warned = any(state == "warn" for state, _ in rows)
        self.assertEqual(lines[-1] == "ready", not missing)
        self.assertEqual(r.returncode, 1 if missing else 4 if warned else 0)

    def test_setup_dry_run_writes_nothing(self):
        prefix = self.tmp / "prefix"
        r = self.cutroom("setup", "--dry-run", "--prefix", prefix)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(prefix.exists())
        for part in (".venv", "models/ggml-large-v3-turbo-q8_0.bin", "models/parakeet-tdt-0.6b-v3-int8",
                     "renderer/node_modules", "bin"):
            self.assertIn(f" {part}", r.stdout)
