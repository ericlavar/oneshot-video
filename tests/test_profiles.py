"""The one table of numbers: calm is today's code, a plan's own value wins, every feed profile keeps
attention's opening and the placements are DESIGN-2.md 4.3's. `cutroom profiles` prints them."""
import inspect
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from cutroom import profiles as P
from cutroom import edl, render, report_cut, report_opening

ROOT = Path(__file__).resolve().parent.parent


class Calm(unittest.TestCase):
    """`calm` holds the values today's code uses, so a plan that names no profile does not change."""

    def test_the_cut_points_are_edl_pys_own_defaults(self):
        own = inspect.signature(edl.resolve).parameters
        self.assertEqual(P.value("calm", "cutPoints"), {"maxPause": own["max_pause"].default, "lead": own["lead"].default,
                                                         "tail": own["tail"].default, "minRun": own["min_run"].default})
        self.assertEqual(P.value("calm", "cutPoints"), {"maxPause": 0.7, "lead": 0.10, "tail": 0.22, "minRun": 0.0})

    def test_the_look_captions_and_layer_are_render_pys(self):
        self.assertEqual(P.value("calm", "look"), {"palette": "paper", "grain": 0.06, "progress": False})
        self.assertEqual(P.value("calm", "captions"), {"preset": "lecture", "band": False, "minPx": None})
        self.assertEqual(P.value("calm", "layer"), {"style": "card"})
        self.assertEqual(P.value("calm", "fps"), render.FPS)
        self.assertEqual(P.value("calm", "loudness")["lufs"], -14)

    def test_a_plan_with_no_profile_reads_as_calm(self):
        plan = {"id": "x", "hook": {"text": "One line", "to": "#3", "treatment": "paper"}, "captions": {"fixes": {"2": "Two"}}}
        r = P.resolve(plan)
        self.assertEqual(r, P.resolve({**plan, "profile": "calm"}))
        self.assertEqual(r["layer"], {"style": "card", "text": "One line", "to": "#3", "treatment": "paper"})
        self.assertNotIn("hook", r)
        self.assertEqual(r["captions"], {"preset": "lecture", "band": False, "minPx": None, "fixes": {"2": "Two"}})
        self.assertEqual((r["maxPause"], r["palette"], r["grain"], r["progress"]), (0.7, "paper", 0.06, False))

    def test_render_hands_calm_captions_to_the_renderer_unchanged(self):
        self.assertEqual(render.caption_props(P.resolve({})["captions"]), {"preset": "lecture", "band": False, "minPx": None})


class PlanWins(unittest.TestCase):
    def test_a_value_written_in_the_plan_wins(self):
        plan = {"profile": "talk", "maxPause": 0.5, "palette": "slate",
                "captions": {"preset": "punch", "minPx": 80}, "layer": {"text": "A claim", "hold": "all"}}
        r = P.resolve(plan)
        self.assertEqual(r["captions"], {"preset": "punch", "band": True, "minPx": 80, "opening": "verdict"})
        self.assertEqual(r["layer"], {"style": "sticker", "size": [72, 88], "hold": "all", "text": "A claim"})
        self.assertEqual((r["maxPause"], r["palette"], r["lead"]), (0.5, "slate", 0.10))

    def test_the_layers_old_name_is_read(self):
        r = P.resolve({"profile": "stream", "hook": {"text": "Who and what", "to": "#9"}})
        self.assertEqual(r["layer"], {"style": "sticker", "size": [72, 88], "hold": "all", "text": "Who and what", "to": "#9"})

    def test_no_layer_is_made_where_the_plan_writes_none(self):
        self.assertNotIn("layer", P.resolve({"profile": "talk"}))

    def test_a_null_written_in_the_plan_wins(self):
        self.assertIsNone(P.resolve({"profile": "stream", "captions": {"minPx": None}})["captions"]["minPx"])

    def test_an_unknown_profile_names_the_nearest(self):
        with self.assertRaises(P.ProfileError) as e:
            P.resolve({"profile": "tlak"})
        self.assertIn("`tlak` is not a profile; did you mean `talk`", str(e.exception))


class Feed(unittest.TestCase):
    """The five feed profiles start from attention, so its opening, layer and caption band hold in all of them."""

    def test_every_feed_profile_starts_from_attention(self):
        self.assertEqual([p for p in P.PROFILES if P.PROFILES[p]["base"] == "attention"], P.FEED)
        self.assertEqual(P.PROFILES["attention"]["base"], "calm")
        self.assertEqual(P.PROFILES["lecture"]["base"], "calm")

    def test_every_feed_profile_carries_attentions_opening_rules(self):
        opening = P.value("attention", "opening")
        for p in P.FEED:
            with self.subTest(profile=p):
                mine = P.value(p, "opening")
                self.assertEqual({k: v for k, v in mine.items() if k != "coldOpenAfter"},
                                 {k: v for k, v in opening.items() if k != "coldOpenAfter"})
                self.assertLessEqual(mine["coldOpenAfter"], opening["coldOpenAfter"])
                layer, captions = P.value(p, "layer"), P.value(p, "captions")
                self.assertEqual((layer["style"], layer["size"]), ("sticker", [72, 88]))
                self.assertTrue(captions["band"])
                self.assertGreaterEqual(captions["minPx"], 64)
                self.assertEqual(P.value(p, "openingReport")["layerMinPx"], 72)
        self.assertEqual(P.value("stream", "captions")["minPx"], 72)

    def test_the_reports_numbers_agree_with_the_profiles(self):
        self.assertEqual(report_opening.THRESHOLDS, P.thresholds("opening"))
        self.assertEqual(report_cut.THRESHOLDS, P.thresholds("cut"))
        for p in P.AUDIENCES:
            with self.subTest(profile=p):
                self.assertEqual(P.value(p, "cutReport")["lufs"], P.value(p, "loudness")["lufs"])
                if P.value(p, "openingReport")["captionMinPx"] is not None:
                    self.assertEqual(P.value(p, "openingReport")["captionMinPx"], P.value(p, "captions")["minPx"])
        self.assertEqual(P.value("ad", "loudness")["lufs"], -17)

    def test_the_six_audience_profiles_fill_every_row_of_the_table(self):
        for p in P.AUDIENCES:
            for row, _ in P.TABLE_ROWS:
                with self.subTest(profile=p, row=row):
                    self.assertIn(row, P.PROFILES[p])
                    self.assertTrue(P.words(p, row))


class Placements(unittest.TestCase):
    def test_the_placements_of_section_4_3(self):
        self.assertEqual(list(P.PLACEMENTS), ["shorts", "tiktok", "reels", "reels-ad", "tiktok-ad", "linkedin", "x",
                                              "youtube", "screen"])
        formats = set(report_opening.SIZES)
        for name, p in P.PLACEMENTS.items():
            with self.subTest(placement=name):
                self.assertTrue(p["from"])
                self.assertLessEqual(set(p["frame"][1]), formats)
                for row, _ in P.PLACEMENT_ROWS:
                    self.assertIn(row, p)
                if "9x16" in p["frame"][1] and name != "linkedin":
                    self.assertEqual(p["clear"][1], P.ZONE)

    def test_every_profiles_usual_placements_are_placements(self):
        for p in P.AUDIENCES:
            self.assertLessEqual(set(P.value(p, "placements")), set(P.PLACEMENTS), p)

    def test_the_renderers_band_is_the_zone(self):
        band = report_opening.ts_object(ROOT / "renderer" / "src" / "theme.ts", "BAND")
        self.assertEqual(band, {"9x16": P.ZONE})
        self.assertEqual(report_opening.band_box("9x16"), {"top": 269, "bottom": 1248, "x0": 65, "x1": 1015})
        self.assertIsNone(report_opening.band_box("16x9"))

    def test_hydras_caption_ids_map_onto_the_presets(self):
        self.assertEqual(render.caption_props({"preset": "caption:word-key", "band": True, "minPx": 64})["preset"], "verdict")
        self.assertEqual(render.caption_props({"preset": "caption:plain"}),
                         {"preset": "lecture", "band": False, "minPx": None, "unspokenOpacity": 1})
        self.assertEqual(P.caption_style("karaoke"), {"preset": "karaoke"})


class Command(unittest.TestCase):
    def cutroom(self, *args):
        with tempfile.TemporaryDirectory() as tmp:
            return subprocess.run([str(ROOT / "cli" / "cutroom"), "profiles", *args], capture_output=True, text=True,
                                  env={**os.environ, "CLAUDE_CONFIG_DIR": str(Path(tmp) / "claude")}, timeout=60)

    def test_profiles_prints_the_tables_of_section_4(self):
        r = self.cutroom()
        self.assertEqual(r.returncode, 0, r.stderr)
        for _, heading in P.TABLE_ROWS:
            self.assertIn(f"\n{heading}\n", r.stdout)
        self.assertIn("  talk     the claim, the number or the stake, held 3 s", r.stdout)
        self.assertIn("  pauses.first8 ", r.stdout)
        for name in P.PLACEMENTS:
            self.assertIn(f"\n{name}\n", r.stdout)
        self.assertIn("Kept clear             the top 14 percent, the bottom 35 percent, 6 percent at each side", r.stdout)

    def test_profiles_json(self):
        r = self.cutroom("--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual((out["verb"], out["exit"]), ("profiles", 0))
        self.assertEqual(list(out["profiles"]), list(P.PROFILES))
        self.assertEqual(out["profiles"]["stream"]["rows"]["captions"]["value"],
                         {"preset": "verdict", "band": True, "minPx": 72, "opening": "verdict"})
        self.assertEqual(out["placements"]["reels"]["clear"]["value"], P.ZONE)


if __name__ == "__main__":
    unittest.main()
