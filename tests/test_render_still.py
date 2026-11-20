"""Stills of the fixture talk render through the command, from the clip's own folder: the plates, pictures
and fonts Remotion reads sit in the clip's public/ folder and the source folder is not written. A plan that
names no profile draws exactly the pixels it drew before profiles; under `talk` the layer is a sticker on
frame 0 inside the band, the captions sit at or above 65 percent of the height and the opening's page at 1 s is
drawn in `verdict`, the page at 5 s in the clip's `lecture`, as a plan whose `captions.opening` is null draws it."""
import hashlib
import json
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

import cv2

from cutroom import report_opening as opening
from tests.fixture import clip

ROOT = Path(__file__).resolve().parent.parent

# The layer the stills carry, a paper card under `calm`.
LAYER = {"text": "What a commencement\nspeech is for", "to": "#13", "treatment": "paper"}
# The pixels a plan with no profile draws: sha256 of each still's decoded pixels (BGR, as cv2 reads them),
# made with the renderer of commit 2029f77 on this Mac. Remotion draws them the same on every run.
CALM = {"0": "6bcce1050081be2e6bab8270b4cb413ec66ea472c7126c60b4305b6883659ea2",
        "2": "48f3d2ff315f1636a9ce0e2fdcfa4869f200ff61cbcc584ef1223363e8461655"}


def tree(folder):
    return sorted((str(p), p.stat().st_mtime_ns) for p in Path(folder).rglob("*"))


class Still(unittest.TestCase):
    def cutroom(self, *args):
        r = subprocess.run([str(ROOT / "cli" / "cutroom"), *map(str, args)], capture_output=True, text=True,
                           env=self.env, timeout=1200)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])

    def test_stills_of_the_talk_under_calm_and_talk(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = clip("talk", tmp)
            p = json.loads(plan.read_text())
            plan.write_text(json.dumps({**p, "hook": LAYER}, indent=2))
            self.env = {**os.environ, "CLAUDE_CONFIG_DIR": str(Path(tmp) / "claude")}
            public_before = tree(ROOT / "renderer" / "public")
            self.cutroom("plan", plan)
            self.cutroom("stills", plan, "0,2")
            renders = plan.parent / "renders"
            with open(renders / "still-9x16-2.png", "rb") as f:
                head = f.read(24)
            self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", head[16:24]), (1080, 1920))
            public = plan.parent / "public"
            self.assertTrue((public / "plate-9x16.mp4").is_file())
            self.assertTrue((public / "fonts" / "InterVariable.woff2").is_file())
            self.assertEqual(tree(ROOT / "renderer" / "public"), public_before)
            for t, digest in CALM.items():
                pixels = cv2.imread(str(renders / f"still-9x16-{t}.png"), cv2.IMREAD_UNCHANGED)
                self.assertEqual(hashlib.sha256(pixels.tobytes()).hexdigest(), digest, f"the calm still at {t} s changed")

            # The same plan under `talk`: the plate and the voice are reused, the props and stills drawn again.
            p = json.loads(plan.read_text())
            plan.write_text(json.dumps({**p, "profile": "talk"}, indent=2))
            self.cutroom("stills", plan, "0,1,5", "--no-retime")
            talk = {t: cv2.imread(str(renders / f"still-9x16-{t}.png")) for t in ("1", "5")}
            frame0 = cv2.imread(str(renders / "still-9x16-0.png"))
            x, y, w, h, lines = opening.find_card(frame0, "#FFFFFF")
            band = opening.band_box("9x16")
            st = opening.sticker_style()
            px = h / (lines * st["lineHeight"] + 2 * st["padY"])
            self.assertTrue(band["top"] <= y and y + h <= 1920 / 3 and band["x0"] <= x and x + w <= band["x1"], (x, y, w, h))
            self.assertAlmostEqual(x + w / 2, 540, delta=2)
            self.assertLessEqual(lines, 2)
            self.assertTrue(72 - 1 <= px <= 88 + 1, px)
            pages, preset = opening.caption_pages(opening.Clip(plan.parent, "9x16", video=renders / "none.mp4"))
            self.assertTrue(pages)
            self.assertTrue(all(pg["baseline"] <= band["bottom"] for pg in pages))
            self.assertGreaterEqual(preset["size"]["v"], 64)
            # The opening's page at 1 s in verdict at its own 76 px, the page at 5 s in lecture at the profile's 64.
            shown = {t: next(pg for pg in pages if pg["from"] <= t < pg["to"]) for t in (1, 5)}
            self.assertEqual([(shown[t]["preset"]["name"], shown[t]["size"]) for t in (1, 5)],
                             [("VERDICT", 76), ("LECTURE", 64)])

            # With `captions.opening: null` the whole clip is lecture: the still at 1 s changes, the one at 5 s does not.
            p = json.loads(plan.read_text())
            plan.write_text(json.dumps({**p, "captions": {**p["captions"], "opening": None}}, indent=2))
            self.cutroom("stills", plan, "1,5", "--no-retime")
            pages, _ = opening.caption_pages(opening.Clip(plan.parent, "9x16", video=renders / "none.mp4"))
            self.assertEqual({pg["preset"]["name"] for pg in pages}, {"LECTURE"})
            for t, same in (("1", False), ("5", True)):
                drawn = cv2.imread(str(renders / f"still-9x16-{t}.png"))
                self.assertEqual(bool((drawn == talk[t]).all()), same, f"the still at {t} s")
