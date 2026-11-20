"""`cutroom report`: a bug report of the Mac, the tool and a job, written into the job's folder with private paths
taken out (cutroom/bugreport.py). It sends nothing anywhere."""
import getpass
import json
import os
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CUTROOM = ROOT / "cli" / "cutroom"


class Report(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name) / "job"
        self.job.mkdir()
        self.env = {**os.environ, "CLAUDE_CONFIG_DIR": str(Path(tmp.name) / "claude")}
        home, user, host = str(Path.home()), getpass.getuser(), socket.gethostname()
        (self.job / "brief.json").write_text(json.dumps({"job": "edit", "profile": "lecture", "placements": ["youtube"]}))
        (self.job / "edit.json").write_text(json.dumps({
            "id": "talk", "job": "edit", "source": {"video": f"{home}/Movies/talk.mov", "words": f"{home}/talk.words.json",
                                                    "cameras": [{"id": "close", "path": f"{home}/Movies/talk.mov"}]},
            "edit": [], "chapter": []}))
        self.log = self.job / "render.log"
        self.log.write_text("".join(f"line {n}\n" for n in range(100)) + f"Traceback: {home}/x/longrender.py\n"
                            f"{user} on {host} ({host.split('.')[0]})\nwrite to me@example.com\nkey=abc123 sk-def456\n")
        self.private = [home, user, host, host.split(".")[0], "me@example.com", "abc123", "def456"]

    def report(self, *args):
        return subprocess.run([str(CUTROOM), "report", str(self.job), *args], capture_output=True, text=True,
                              env=self.env, timeout=300)

    def test_no_home_folder_and_no_user_name_survive(self):
        before = sorted(p.name for p in self.job.iterdir())
        r = self.report("--title", "render: the last step failed", "--step", "render --preview 20-91",
                        "--log", self.log, "--note", f"seen in {Path.home()}/Movies", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = self.job / "bug-report.md"
        self.assertEqual(json.loads(r.stdout)["files"], [str(out.resolve())])
        self.assertEqual(sorted(p.name for p in self.job.iterdir()), sorted(before + ["bug-report.md"]))
        text = out.read_text()
        for private in self.private:
            self.assertNotIn(private.lower(), text.lower())
        for said in ("# render: the last step failed", "**What failed:** render --preview 20-91", "seen in ~/Movies",
                     "## The log (render.log, its last 80 lines)", "Traceback: ~/x/longrender.py", "<user> on <host>",
                     "<email>", "## The Mac", "## The tool", "cutroom doctor", "## The job",
                     "brief: job edit, profile lecture, placements ['youtube']",
                     "edit.json: a plan of the edit kind, id talk, profile calm; `chapter` is not a field of a plan"):
            self.assertIn(said, text)
        self.assertNotIn("line 19\n", text)

    def test_a_wrong_call(self):
        self.assertEqual(self.report().returncode, 2)   # no --title
        r = self.report("--title", "x", "--log", self.job / "missing.log")
        self.assertEqual(r.returncode, 2)
        self.assertFalse((self.job / "bug-report.md").exists())


if __name__ == "__main__":
    unittest.main()
