"""The keys (cutroom/keys.py): read from the environment, then from ~/.config/cutroom/keys.env, never written; the
`hydra key` line for each; `cutroom keys` with the job's keys, Hydra's vault read by name and the prefix to run each
verb with; the doctor's optional lines. No value is ever printed."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cutroom import keys

ROOT = Path(__file__).resolve().parent.parent
NAMES = ("PEXELS_API_KEY", "PIXABAY_API_KEY", "COVERR_API_KEY", "ELEVENLABS_API_KEY")


class Keys(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "home"
        self.env = {"HOME": str(self.home), **{n: "" for n in NAMES}}

    def keys_file(self, text):
        f = self.home / ".config" / "cutroom" / "keys.env"
        f.parent.mkdir(parents=True)
        f.write_text(text)

    def test_the_environment_wins_then_the_file(self):
        self.keys_file("# keys for cutroom\nexport PEXELS_API_KEY='pexels-from-file'\nPIXABAY_API_KEY = \"pixabay-from-file\"\n")
        with mock.patch.dict(os.environ, {**self.env, "PEXELS_API_KEY": "pexels-from-env"}):
            self.assertEqual(keys.value("PEXELS_API_KEY"), "pexels-from-env")
            self.assertEqual(keys.value("PIXABAY_API_KEY"), "pixabay-from-file")
            self.assertIsNone(keys.value("COVERR_API_KEY"))
            self.assertEqual([keys.where(n) for n in NAMES], ["environment", "file", None, None])

    def test_without_the_file_nothing_is_read_and_nothing_is_written(self):
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual([keys.value(n) for n in NAMES], [None] * 4)
        self.assertFalse(self.home.exists())

    def test_the_hydra_key_line_names_the_page_and_the_kind_until_hydra_knows_them(self):
        self.assertEqual(keys.ask("PEXELS_API_KEY", "stock"),
                         'hydra key pexels --for "to find B-roll for this video" --page https://www.pexels.com/api/ '
                         '--kind "an API key, which is free"')
        self.assertTrue(keys.ask("PIXABAY_API_KEY").startswith('hydra key pixabay --for "to find B-roll for this video" '
                                                               "--page https://pixabay.com/api/docs/ --kind "))
        self.assertIn("--page https://coverr.co/developers", keys.ask("COVERR_API_KEY"))
        self.assertEqual(keys.ask("ELEVENLABS_API_KEY", "voice"), 'hydra key elevenlabs --for "to speak this video\'s narration"')

    def test_the_doctor_has_one_optional_line_for_each_key_of_the_job(self):
        project = self.tmp / "project"
        project.mkdir()
        (project / "brief.json").write_text(json.dumps({"job": "edit"}))
        with mock.patch.dict(os.environ, {**self.env, "PEXELS_API_KEY": "x"}):
            rows = keys.doctor_rows(project)
            every = keys.doctor_rows()
        self.assertEqual([r[0] for r in rows], [f"{n} for stock (optional)" for n in NAMES[:3]])
        self.assertEqual([r[1] for r in rows], [True, False, False])
        self.assertEqual(rows[1][2], keys.ask("PIXABAY_API_KEY", "stock"))
        self.assertEqual(every[-1][0], "ELEVENLABS_API_KEY for voice, music, sfx (optional)")

    # ---- cutroom keys

    def cutroom_keys(self, *args, env=None, hydra=None):
        """`cutroom keys` with a stand-in `hydra` first on the PATH where `hydra` gives what its `vault list` prints."""
        path = os.environ["PATH"]
        if hydra is not None:
            bin_ = self.tmp / "bin"
            bin_.mkdir(exist_ok=True)
            (bin_ / "hydra").write_text(f"#!/bin/sh\n[ \"$1 $2\" = 'vault list' ] && cat <<'EOF'\n{hydra}\nEOF\n")
            (bin_ / "hydra").chmod(0o755)
            path = f"{bin_}:{path}"
        else:
            path = ":".join(p for p in path.split(":") if not (Path(p) / "hydra").exists())
        run_env = {**os.environ, **self.env, "PATH": path, "CLAUDE_CONFIG_DIR": str(self.tmp / "claude"), **(env or {})}
        return subprocess.run([str(ROOT / "cli" / "cutroom"), "keys", *map(str, args)], capture_output=True, text=True,
                              env=run_env, timeout=120)

    def project(self, job):
        project = self.tmp / job
        project.mkdir()
        (project / "brief.json").write_text(json.dumps({"job": job, "profile": "talk"}))
        return project

    def test_keys_says_where_each_key_is_and_never_its_value(self):
        self.keys_file("PIXABAY_API_KEY=px-secret-456\n")
        vault = "COVERR_API_KEY\nELEVENLABS_API_KEY stopped working: ElevenLabs said \"invalid\". Run hydra key ..."
        r = self.cutroom_keys(self.project("make"), "--json", env={"PEXELS_API_KEY": "pk-secret-123"}, hydra=vault)
        self.assertEqual(r.returncode, 0, r.stderr)
        for secret in ("pk-secret-123", "px-secret-456"):
            self.assertNotIn(secret, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        rows = {row["key"]: row for row in out["keys"]}
        self.assertEqual([(rows[n]["where"], rows[n]["vault"]) for n in NAMES],
                         [("environment", False), ("file", False), (None, True), (None, False)])
        self.assertEqual(out["run"]["stock"], "hydra vault run COVERR_API_KEY -- cutroom stock ...")
        self.assertEqual(out["run"]["voice"], "cutroom voice ...")
        self.assertEqual(rows["ELEVENLABS_API_KEY"]["ask"], keys.ask("ELEVENLABS_API_KEY", "voice"))
        self.assertIsNone(rows["COVERR_API_KEY"]["ask"])
        self.assertEqual(out["vault"], "read with `hydra vault list`")

    def test_keys_without_hydra_reads_the_environment_and_the_file_and_names_every_missing_key_in_the_prefix(self):
        r = self.cutroom_keys(self.project("edit"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("keys for the edit job in", r.stdout)
        self.assertIn("Hydra's vault: not read: hydra is not on this PATH", r.stdout)
        self.assertIn("stock  hydra vault run PEXELS_API_KEY PIXABAY_API_KEY COVERR_API_KEY -- cutroom stock ...", r.stdout)
        self.assertNotIn("ELEVENLABS_API_KEY", r.stdout, "an edit runs no verb that reads it")

    def test_keys_without_a_brief_in_the_folder_is_a_wrong_call(self):
        r = self.cutroom_keys(self.tmp)
        self.assertEqual(r.returncode, 2)
        self.assertIn("brief.json is missing", r.stderr)
